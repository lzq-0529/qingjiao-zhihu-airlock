"""Span-scoring NER (GlobalPointer head) for the v8 checkpoints.

A checkpoint directory holds the encoder (config.json, model.safetensors, vocab.txt),
span_head.pt and span.json (types, head size, longest span). thresholds.json, when present,
holds a score cut per type chosen on the dev gold (recall first); otherwise 0.5.

Every type scores every token pair, so one stretch of text can be an address and,
inside it, an organisation. All levels are returned; the redactor keeps the outermost
selected one and leaves the inner ones out of the replacement map
(docs/ner-entity-judgment-spec.md sections 11 and 15).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

# Model type -> product entity type. Place names (LOCATION) are recognised but not
# masked: only addresses become the product's LOCATION ("地址").
PRODUCT_TYPE = {
    "PERSON": "PERSON",
    "ORGANIZATION": "ORGANIZATION",
    "ADDRESS": "LOCATION",
    "HONORIFIC": "JOB_TITLE",
    "JOB_TITLE": "JOB_TITLE",
    "LEGAL_REGULATION": "LEGAL_REGULATION",
    "POLICY_DOCUMENT": "POLICY_DOCUMENT",
    "PROJECT_NAME": "PROJECT_NAME",
    "FILE_NAME": "FILE_NAME",
    "MONEY": "MONEY",
}
_LAYOUT = str.maketrans({"\n": "¶", "\r": "¶", "\t": "|"})


def _normalize_offsets(
    offsets: list[tuple[int, int]],
    layout_text: str,
    tokens: list[str] | None = None,
) -> list[tuple[int, int]]:
    """Trim leading/trailing whitespace from fast tokenizer offsets (ByteLevel BPE / SentencePiece)."""
    n = len(layout_text)
    out: list[tuple[int, int]] = []
    for idx, (s, e) in enumerate(offsets):
        if tokens is not None and idx < len(tokens) and tokens[idx] == "▁":
            out.append((s, s))
            continue
        s = max(0, min(int(s), n))
        e = max(s, min(int(e), n))
        while s < e and layout_text[s].isspace():
            s += 1
        while e > s and layout_text[e - 1].isspace():
            e -= 1
        out.append((s, e))
    return out


def _resolve_pad_config(path: Path, info: dict[str, Any]) -> tuple[int, str]:
    pad_id = info.get("pad_token_id")
    pad_tok = info.get("pad_token")
    if pad_id is not None and pad_tok is not None:
        return int(pad_id), str(pad_tok)
    cfg = json.loads((path / "config.json").read_text(encoding="utf-8")) if (path / "config.json").is_file() else {}
    tcfg = json.loads((path / "tokenizer_config.json").read_text(encoding="utf-8")) if (path / "tokenizer_config.json").is_file() else {}
    model_type = str(info.get("model_type") or cfg.get("model_type") or "").lower()
    default_id = 1 if "roberta" in model_type else 0
    default_tok = "<pad>" if "roberta" in model_type else "[PAD]"
    if pad_id is None:
        pad_id = cfg.get("pad_token_id", default_id)
    if pad_tok is None:
        raw_pad = tcfg.get("pad_token", default_tok)
        pad_tok = raw_pad["content"] if isinstance(raw_pad, dict) else str(raw_pad)
    return int(pad_id), str(pad_tok)


def is_span_checkpoint(path: Path) -> bool:
    return (path / "span.json").is_file() and (
        (path / "model.onnx").is_file() or (path / "span_head.pt").is_file()
    )


def product_types(path: Path) -> set[str]:
    info = json.loads((path / "span.json").read_text(encoding="utf-8"))
    return {PRODUCT_TYPE[t] for t in info.get("types", []) if t in PRODUCT_TYPE}


def _rope(x: Any) -> Any:
    import torch

    _, length, dim = x.shape
    position = torch.arange(length, device=x.device, dtype=torch.float32)[:, None]
    freq = torch.pow(10000.0, -torch.arange(0, dim, 2, device=x.device, dtype=torch.float32) / dim)
    angle = position * freq
    sin, cos = angle.sin().repeat_interleave(2, -1), angle.cos().repeat_interleave(2, -1)
    rotated = torch.stack([-x[..., 1::2], x[..., ::2]], -1).reshape_as(x)
    return x * cos.to(x.dtype) + rotated * sin.to(x.dtype)


_ROPE_CACHE: dict[tuple[int, int], tuple[Any, Any]] = {}


def _rope_np(x: Any) -> Any:
    import numpy as np

    _, length, dim = x.shape
    cache_key = (int(length), int(dim))
    cached = _ROPE_CACHE.get(cache_key)
    if cached is None:
        position = np.arange(length, dtype=np.float32)[:, None]
        freq = np.power(10000.0, -np.arange(0, dim, 2, dtype=np.float32) / dim)
        angle = position * freq
        sin = np.repeat(np.sin(angle), 2, axis=-1)
        cos = np.repeat(np.cos(angle), 2, axis=-1)
        cached = (cos, sin)
        if len(_ROPE_CACHE) < 64:
            _ROPE_CACHE[cache_key] = cached
    cos, sin = cached
    rotated = np.stack([-x[..., 1::2], x[..., ::2]], axis=-1).reshape(x.shape)
    return x * cos + rotated * sin


class SpanModel:
    """Encoder plus GlobalPointer head; same maths as training/ner-student/span_model.py.
    Uses ONNX Runtime on CPU when model.onnx is present, otherwise PyTorch."""

    def __init__(self, path: Path, device: str = "cpu") -> None:
        info = json.loads((path / "span.json").read_text(encoding="utf-8"))
        self.types = tuple(info["types"])
        self.head_size = int(info["head_size"])
        self.max_span = int(info["max_span"])
        self.max_len = int(info.get("max_len", 512))
        self.device = device
        has_tok_json = (path / "tokenizer.json").is_file()
        self._use_tokenizer_json = has_tok_json
        self.is_intl = bool(
            info.get("do_lower_case") is False
            or (has_tok_json and set(self.types) <= {"PERSON", "ORGANIZATION", "LOCATION", "ADDRESS"})
        )
        cuts = {t: 0.5 for t in self.types}
        thresholds = path / "thresholds.json"
        if thresholds.is_file():
            cuts.update({k: float(v) for k, v in json.loads(thresholds.read_text(encoding="utf-8")).items() if k in cuts})
        self.cuts = cuts

        onnx_file = path / "model.onnx"
        if onnx_file.is_file() and (device == "cpu" or not (path / "span_head.pt").is_file()):
            import onnxruntime as ort

            from .pipeline import cpu_thread_budget

            self._use_onnx = True
            if has_tok_json:
                from tokenizers import Tokenizer

                tok = Tokenizer.from_file(str(path / "tokenizer.json"))
                pad_id, pad_tok = _resolve_pad_config(path, info)
                tok.enable_truncation(max_length=self.max_len)
                tok.enable_padding(pad_id=pad_id, pad_token=pad_tok)
                self.tokenizer = tok
            else:
                from tokenizers import BertWordPieceTokenizer

                tok = BertWordPieceTokenizer(
                    str(path / "vocab.txt"),
                    lowercase=bool(info.get("do_lower_case", True)),
                )
                tok.enable_truncation(max_length=self.max_len)
                tok.enable_padding(pad_id=0, pad_token="[PAD]")
                self.tokenizer = tok
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = cpu_thread_budget()
            opts.inter_op_num_threads = 1
            self.session = ort.InferenceSession(
                str(onnx_file), sess_options=opts, providers=["CPUExecutionProvider"]
            )
            return

        self._use_onnx = False
        import torch
        from transformers import AutoModel, AutoTokenizer, BertTokenizerFast

        if has_tok_json:
            self.tokenizer = AutoTokenizer.from_pretrained(str(path), use_fast=True)
        else:
            self.tokenizer = BertTokenizerFast(
                vocab_file=str(path / "vocab.txt"),
                do_lower_case=bool(info.get("do_lower_case", True)),
            )
        config = json.loads((path / "config.json").read_text(encoding="utf-8"))
        # ELECTRA has no pooler and rejects the argument.
        extra = {} if config.get("model_type") == "electra" else {"add_pooling_layer": False}
        self.encoder = AutoModel.from_pretrained(str(path), **extra).to(device).eval()
        hidden = self.encoder.config.hidden_size
        self.qk = torch.nn.Linear(hidden, self.head_size * 2)
        self.bias = torch.nn.Linear(hidden, len(self.types) * 2)
        head = torch.load(path / "span_head.pt", map_location="cpu")
        self.qk.load_state_dict(head["qk"])
        self.bias.load_state_dict(head["bias"])
        self.qk.to(device).eval()
        self.bias.to(device).eval()

    def _predict_onnx(self, texts: list[str], floor: float | None = None) -> list[list[tuple[int, int, str, float]]]:
        import numpy as np

        if not texts:
            return []
        if len(texts) == 1:
            return self._predict_onnx_bucket(texts, floor=floor)

        # Length-sorted bucketing prevents one long 450-char block from forcing
        # 15 short blocks in the same batch to pad to 512 tokens.
        indexed = sorted(enumerate(texts), key=lambda pair: len(pair[1]))
        results: list[list[tuple[int, int, str, float]]] = [[] for _ in texts]
        batch_size = max(1, min(16, len(indexed)))
        for start in range(0, len(indexed), batch_size):
            chunk = indexed[start : start + batch_size]
            sub_texts = [t for _idx, t in chunk]
            sub_results = self._predict_onnx_bucket(sub_texts, floor=floor)
            for (orig_idx, _t), spans in zip(chunk, sub_results):
                results[orig_idx] = spans
        return results

    def _predict_onnx_bucket(self, texts: list[str], floor: float | None = None) -> list[list[tuple[int, int, str, float]]]:
        import numpy as np

        ltexts = [t.translate(_LAYOUT) for t in texts]
        encoded = self.tokenizer.encode_batch(ltexts)
        ids = np.array([e.ids for e in encoded], dtype=np.int64)
        mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
        qk, bias = self.session.run(["qk", "bias"], {"input_ids": ids, "attention_mask": mask})
        q, k = np.split(qk.astype(np.float32), 2, axis=-1)
        q, k = _rope_np(q), _rope_np(k)
        shared = np.matmul(q, np.swapaxes(k, 1, 2)) / (self.head_size**0.5)
        bias = np.swapaxes(bias.astype(np.float32), 1, 2) / 2.0
        logits = shared[:, None] + bias[:, 0::2, None, :] + bias[:, 1::2, :, None]
        length = ids.shape[1]
        idx = np.arange(length)
        valid = (idx[None, :] >= idx[:, None]) & (idx[None, :] - idx[:, None] < self.max_span)
        pad = mask.astype(bool)
        valid = valid[None] & pad[:, :, None] & pad[:, None, :]
        logits = np.where(valid[:, None], logits, -1e12)
        results = []
        norm_offsets = getattr(self, "_use_tokenizer_json", False)
        for row, ltext in enumerate(ltexts):
            spans = []
            if norm_offsets:
                off = _normalize_offsets(
                    [tuple(o) for o in encoded[row].offsets],
                    ltext,
                    getattr(encoded[row], "tokens", None),
                )
            else:
                off = encoded[row].offsets
            for t, kind in enumerate(self.types):
                cut = self.cuts[kind] if floor is None else min(self.cuts[kind], floor)
                logit_cut = math.log(cut / (1.0 - cut)) if 0 < cut < 1 else 0.0
                s_idx, e_idx = np.nonzero(logits[row, t] > logit_cut)
                for s, e in zip(s_idx.tolist(), e_idx.tolist()):
                    if off[s][0] == off[s][1] or off[e][0] == off[e][1]:
                        continue
                    val = float(logits[row, t, s, e])
                    score = 1.0 / (1.0 + math.exp(-val))
                    spans.append((off[s][0], off[e][1], kind, score))
            results.append(spans)
        return results

    def predict(self, texts: list[str], floor: float | None = None) -> list[list[tuple[int, int, str, float]]]:
        """(start, end, model type, score) character spans for each text, all nesting levels.
        With `floor`, spans down to that score are returned too, for repair_title_mentions."""
        if getattr(self, "_use_onnx", False):
            return self._predict_onnx(texts, floor=floor)
        import torch

        ltexts = [t.translate(_LAYOUT) for t in texts]
        encoded = self.tokenizer(ltexts, truncation=True, max_length=getattr(self, "max_len", 512),
                                 padding=True, return_offsets_mapping=True, return_tensors="pt")
        offsets = encoded.pop("offset_mapping").tolist()
        encoded.pop("token_type_ids", None)
        ids = encoded["input_ids"].to(self.device)
        mask = encoded["attention_mask"].to(self.device)
        with torch.inference_mode():
            hidden = self.encoder(input_ids=ids, attention_mask=mask).last_hidden_state
            q, k = self.qk(hidden).float().chunk(2, -1)
            q, k = _rope(q), _rope(k)
            shared = q @ k.transpose(1, 2) / self.head_size**0.5
            bias = self.bias(hidden).float().transpose(1, 2) / 2
            logits = shared[:, None] + bias[:, 0::2, None, :] + bias[:, 1::2, :, None]
            length = ids.shape[1]
            idx = torch.arange(length, device=ids.device)
            valid = (idx[None, :] >= idx[:, None]) & (idx[None, :] - idx[:, None] < self.max_span)
            pad = mask.bool()
            valid = valid[None] & pad[:, :, None] & pad[:, None, :]
            logits = logits.masked_fill(~valid[:, None], -1e12).cpu()
        results = []
        norm_offsets = getattr(self, "_use_tokenizer_json", False)
        for row, ltext in enumerate(ltexts):
            spans = []
            off = _normalize_offsets([(int(s), int(e)) for s, e in offsets[row]], ltext) if norm_offsets else offsets[row]
            for t, kind in enumerate(self.types):
                cut = self.cuts[kind] if floor is None else min(self.cuts[kind], floor)
                logit_cut = math.log(cut / (1 - cut)) if 0 < cut < 1 else 0.0
                for s, e in (logits[row, t] > logit_cut).nonzero().tolist():
                    if off[s][0] == off[s][1] or off[e][0] == off[e][1]:
                        continue
                    spans.append((off[s][0], off[e][1], kind, float(torch.sigmoid(logits[row, t, s, e]))))
            results.append(spans)
        return results


# Surname + title (张总, 南宫书记) is a person (spec section 2). The models miss it most
# with compound or rare surnames, or type the whole mention as a job title.
_COMPOUND_SURNAMES = (
    "欧阳", "司马", "上官", "诸葛", "夏侯", "皇甫", "尉迟", "公孙", "慕容", "长孙", "宇文",
    "司徒", "令狐", "轩辕", "端木", "东郭", "南宫", "呼延", "独孤", "仲孙", "钟离", "申屠",
    "淳于", "公冶", "宗政", "濮阳", "赫连", "巫马", "澹台", "公羊", "闾丘", "拓跋",
)
# Compound surnames that are also a city or an idiom (濮阳局长, 东郭先生) need the model's vote.
_PLACE_OR_IDIOM = frozenset({"濮阳", "东郭"})
# Leading characters that are also words before a title (原局长, 副总, 常务) are left out.
_SINGLE_SURNAMES = frozenset(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程"
    "苏魏吕丁任沈姚卢姜崔钟谭陆汪范金石廖贾夏韦付傅方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛"
    "郝龚邵万钱严覃武戴莫孔汤易向黎常温康施文牛樊葛邢安齐易乔伍庞颜倪庄聂章鲁岳翟殷詹申欧耿关"
    "兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁"
    "蒲房滕屈饶解牟艾尤阳时穆农司卓古吉缪简车项连芦麦褚娄窦戚岑景党宫费卜冷晏席卫米柏宗瞿桂全"
    "佟应臧闵苟邬边卞姬师和仇栾隋商刁沙荣巫寇桑郎甄丛仲虞敖巩明佘池查麻苑迟邝封蔺鄂蒯宓盖胥钮"
    "聂喻郜禹蓟逄储汲邴糜松井段富巴弓牧隗山谷车侯宓蓬全郗班仰秋仲伊宫宁仇栾暴甘钭厉戎祖武符刘"
)
_TITLES = tuple(sorted({
    "总", "副总", "总经理", "副总经理", "总裁", "副总裁", "总监", "总工", "董", "董事长", "董事",
    "书记", "副书记", "主席", "副主席", "院长", "副院长", "校长", "副校长", "局长", "副局长", "局",
    "处长", "副处长", "处", "科长", "副科长", "部长", "副部长", "厅长", "厅", "主任", "副主任",
    "所长", "行长", "站长", "队长", "组长", "秘书长", "秘书", "经理", "主管", "助理", "老板",
    "老师", "教授", "博士", "医生", "大夫", "护士", "律师", "律", "法官", "检察官", "警官", "师傅",
    "会计", "工", "先生", "女士", "小姐", "同志", "阿姨",
}, key=len, reverse=True))
_NOT_PERSON = frozenset({"高工", "车工", "包工", "童工", "杂工", "钟工", "管工", "电工", "木工", "党委"})
_TITLE_SOURCES = ("PERSON", "JOB_TITLE", "HONORIFIC")


def _title_mention(value: str) -> bool:
    if value in _NOT_PERSON:
        return False
    for surname in _COMPOUND_SURNAMES:
        if value.startswith(surname) and value[len(surname):] in _TITLES:
            return True
    return value[:1] in _SINGLE_SURNAMES and value[1:] in _TITLES


def repair_title_mentions(text: str, spans: list[tuple[int, int, str, float]], cuts: dict[str, float]) -> list[tuple[int, int, str, float]]:
    """Spans scored down to a low floor in, thresholded spans out, with surname + title
    mentions made persons: a person, job title or honorific candidate covering exactly
    such a mention, a compound surname tagged alone before its title, and an untagged
    compound surname + title."""
    kept = [s for s in spans if s[3] >= cuts.get(s[2], 0.5)]
    found: dict[tuple[int, int], float] = {}
    for start, end, kind, score in spans:
        if kind in _TITLE_SOURCES and _title_mention(text[start:end]):
            found[(start, end)] = max(found.get((start, end), 0.0), score)
    for start, end, kind, _ in kept:
        if kind == "PERSON" and text[start:end] in _COMPOUND_SURNAMES:
            title = next((t for t in _TITLES if text.startswith(t, end)), "")
            if title and _title_mention(text[start : end + len(title)]):
                found.setdefault((start, end + len(title)), 0.9)
    for surname in _COMPOUND_SURNAMES:
        if surname in _PLACE_OR_IDIOM:
            continue
        for match in re.finditer(surname, text):
            title = next((t for t in _TITLES if text.startswith(t, match.end())), "")
            if title and len(title) > 1:
                found.setdefault((match.start(), match.end() + len(title)), 0.9)
    if not found:
        return kept
    out = [
        s for s in kept
        if not ((s[0], s[1]) in found and s[2] in _TITLE_SOURCES)
        and not (s[2] == "PERSON" and any(a == s[0] and s[1] < b for a, b in found))
    ]
    out.extend((a, b, "PERSON", max(score, cuts.get("PERSON", 0.5))) for (a, b), score in found.items())
    return out


# A branch is part of the organisation (中国证监会四川监管局); a department is not
# (spec section 3.4), so 部 / 处 / 科 are not here.
_BRANCH_SUFFIX = re.compile(
    r"(分公司|分行|支行|分局|监管局|税务局|营业部|办事处|分所|分院|分中心|分会|派出所|代表处)$"
)


def extend_org_branches(text: str, spans: list[tuple[int, int, str, float]], kept: list[tuple[int, int, str, float]], cuts: dict[str, float]) -> list[tuple[int, int, str, float]]:
    """A kept organisation followed by its branch (中国证监会 + 四川监管局) takes the longest
    organisation candidate from the same start that ends in a branch suffix."""
    have = {(s, e) for s, e, k, _ in kept if k == "ORGANIZATION"}
    out = list(kept)
    for start, end, kind, _ in kept:
        if kind != "ORGANIZATION":
            continue
        longer = [
            (e, score) for s, e, k, score in spans
            if k == "ORGANIZATION" and s == start and e > end and (s, e) not in have and _BRANCH_SUFFIX.search(text[s:e])
        ]
        if longer:
            e, score = max(longer)
            have.add((start, e))
            out.append((start, e, "ORGANIZATION", max(score, cuts.get("ORGANIZATION", 0.5))))
    return out


_SHOP_FOOD_RE = re.compile(
    r"^(烧腊|麻辣烫|米粉|螺蛳粉|煲仔饭|牛肉面|鸭血粉丝|小吃店|小吃|火锅店|火锅|烧烤店|烧烤|面馆|卤味|菜馆|酒楼|茶餐厅|烘焙)"
    r"(?P<branch>（[^）\n]{2,15}店）|\([^)\n]{2,15}店\))?"
)
_BRAND_PROD_RE = re.compile(
    r"(?P<brand>(?:欧阳|司马|上官|诸葛|夏侯|皇甫|尉迟|公孙|慕容|长孙|宇文|司徒|令狐|南宫|呼延|独孤|钟离|申屠|澹台|[\u4e00-\u9fff])[氏家记])"
    r"(?:辣椒酱|酱鸭|桂花糕|剪刀|凉茶|月饼|酥糖|麻花|腐乳|陈醋|膏药|毛笔)"
)
_PAREN_ACRONYM_RE = re.compile(r"^(?P<main>.+?)[（(](?P<acr>[A-Z][A-Z0-9.\-&]{1,15})[）)]$")
_ADDR_RECIPIENT_ORG_RE = re.compile(
    r"^(?P<addr>.+?(?:号|號|弄|院|大厦|大廈|中心|广场|廣場|楼|樓|层|層|室|栋|棟|座|铺|鋪))"
    r"(?P<org>(?:[\u4e00-\u9fff]{2,6}(?:省|市|区|县))?[\u4e00-\u9fff]{2,24}"
    r"(?:有限公司|股份有限公司|集团有限公司|有限责任公司|律师事务所|会计师事务所|医院|大学|学院)"
    r"(?:[\u4e00-\u9fff]{2,10}(?:分公司|分所|支行|分行))?)"
    r"(?:前台|收发室|收件处|门卫|收)?$"
)
_PLATFORMS = frozenset({"抖音", "快手", "小红书", "视频号", "推特", "TikTok", "淘宝", "天猫", "微信", "微博", "巨潮资讯网", "信用中国", "中国政府采购网", "全景路演"})
_COARSE_TOWN_ONLY_RE = re.compile(
    r"^(?:[\u4e00-\u9fff]{2,5}(?:省|市))?(?:[\u4e00-\u9fff]{2,6}(?:县|区|市))?[\u4e00-\u9fff]{2,6}(?:镇|乡|街道|路)$"
)
_FILE_EXT_RE = re.compile(r"\.(?:pdf|docx?|xlsx?|pptx?|txt|md|csv|zip|rar|wps|et|dps|jpg|png)$", re.I)
_INDUSTRY_SUFFIX_RE = re.compile(r"(数据科技|智能装备|新材料|化工|餐饮管理|物业服务|置业|建设工程|知识产权代理|招标咨询|生物科技|信息技术|文化传媒|供应链管理)$")


def repair_spans(text: str, spans: list[tuple[int, int, str, float]], cuts: dict[str, float]) -> list[tuple[int, int, str, float]]:
    """Thresholded spans with the surname + title, organisation branch, shop/brand, address+recipient, and document boundary repairs."""
    base = extend_org_branches(text, spans, repair_title_mentions(text, spans, cuts), cuts)
    out: list[tuple[int, int, str, float]] = []

    for s, e, k, sc in spans:
        if (
            k == "POLICY_DOCUMENT"
            and sc >= 0.15
            and "关于印发《" in text[s:e]
            and text[s:e].endswith(("通知", "决定", "意见", "批复"))
            and not re.search(r"人民政府文件\s*\n|〔\d{4}〕\d+号\s*\n", text[s:e])
        ):
            out.append((s, e, "POLICY_DOCUMENT", max(sc, cuts.get("POLICY_DOCUMENT", 0.5))))
        if k == "POLICY_DOCUMENT" and sc >= 0.15 and "信息披露编报规则第" in text[s:e]:
            out.append((s, e, "POLICY_DOCUMENT", max(sc, cuts.get("POLICY_DOCUMENT", 0.5))))
        if k == "ORGANIZATION" and sc >= 0.15 and text[s:e].endswith("人民政府办公室"):
            out.append((s, e, "ORGANIZATION", max(sc, cuts.get("ORGANIZATION", 0.5))))
        if k == "ORGANIZATION" and sc >= 0.20 and len(text[s:e]) == 4 and any(
            ks == s and ke < e and kk == "LOCATION" and ksc >= 0.5 for ks, ke, kk, ksc in base
        ):
            out.append((s, e, "ORGANIZATION", max(sc, cuts.get("ORGANIZATION", 0.5))))
        if k == "ORGANIZATION" and sc >= 0.30 and text[s:e].isupper() and text[s:e].endswith(("PLC", "LTD", "INC", "CORP", "LLC")):
            out.append((s, e, "ORGANIZATION", max(sc, cuts.get("ORGANIZATION", 0.5))))
        if k == "PROJECT_NAME" and sc >= 0.25 and text[s:e].endswith("项目") and len(text[s:e]) >= 4:
            out.append((s, e, "PROJECT_NAME", max(sc, cuts.get("PROJECT_NAME", 0.5))))
        if k == "JOB_TITLE" and sc >= 0.12 and text[s:e].strip() in ("前台", "Managing Partner", "Chief Operating Officer", "General Counsel"):
            out.append((s, e, "JOB_TITLE", max(sc, cuts.get("JOB_TITLE", 0.5))))
        if k == "PERSON" and sc >= 0.20 and re.fullmatch(r"[A-Z][a-z]+ [A-Z][a-z]+", text[s:e]):
            out.append((s, e, "PERSON", max(sc, cuts.get("PERSON", 0.5))))

    for m in re.finditer(r"([\u4e00-\u9fff])(医生|大夫|律师|老师|教授|主任|书记|局长|处长|科长|院长|校长|师傅|经理|总)(?=说|表示|认为|指出|介绍|也同意|同意|通知|交代|回复)", text):
        ms, me = m.span()
        if ms > 0 and text[ms - 1 : ms + 1] in _COMPOUND_SURNAMES:
            continue
        if m.group(1) in _SINGLE_SURNAMES:
            out.append((ms, me, "PERSON", 0.9))

    addr_ranges = [(s, e) for s, e, k, _ in base if k == "ADDRESS"]
    loc_kept = sorted([(s, e, sc) for s, e, k, sc in base if k == "LOCATION" and not any(a <= s and e <= b for a, b in addr_ranges)])
    for (s1, e1, sc1), (s2, e2, sc2) in zip(loc_kept, loc_kept[1:]):
        if e1 == s2 and (text[s1:e1].endswith(("省", "市", "州", "国")) or text[s1:e1] in ("马来西亚", "印度尼西亚", "新加坡", "澳大利亚")):
            out.append((s1, e2, "LOCATION", max(sc1, sc2, cuts.get("LOCATION", 0.5))))

    brand_prod_spans = []
    for m in _BRAND_PROD_RE.finditer(text):
        bs, be = m.span("brand")
        brand_prod_spans.append((m.start(), m.end(), bs, be))
        out.append((bs, be, "ORGANIZATION", 0.9))

    for m in re.finditer(r"(?:(?<=抄送：)|(?<=抄送:)|(?<=报送：)|(?<=由)|(?<=、)|(?<=，))([省市县区](?:财政局|审计局|发改委|住建局|市场监管局|市监局|海洋渔业局|人社局|教育局|中院|法院))", text):
        out.append((m.start(1), m.end(1), "ORGANIZATION", 0.9))

    org_cores = set()
    for s, e, k, sc in base:
        if k == "ORGANIZATION":
            m_c = re.match(r"^([\u4e00-\u9fff]{2,4})（[\u4e00-\u9fff]{2,4}）(?:企业管理|科技|信息|贸易|实业|投资|咨询)?有限公司$", text[s:e].replace("\n", ""))
            if m_c:
                org_cores.add(m_c.group(1))
    for core in org_cores:
        for m in re.finditer(re.escape(core), text):
            cs, ce = m.span()
            if text[ce:ce+1] not in ("（", "(") and (cs == 0 or text[cs-2:cs] not in ("上海", "北京", "广东", "深圳")):
                out.append((cs, ce, "ORGANIZATION", 0.9))

    for m in re.finditer(r"[「“\"]([A-Z]{3,10})[」”\"]\s*指\s*(?:國家|中国|香港|上海|深圳)[^\n]{2,20}(?:局|會|会|所|院|部|中心)", text):
        out.append((m.start(1), m.end(1), "ORGANIZATION", 0.9))

    for m in re.finditer(r"([A-Z][A-Za-z0-9 \n]{10,80}?Project(?: Under [A-Z]{2,10})?)[（(]([^）)\n]{6,50}?项\s*目)[）)]", text):
        out.append((m.start(1), m.end(1), "PROJECT_NAME", 0.9))
        out.append((m.start(2), m.end(2), "PROJECT_NAME", 0.9))

    full_english_persons = [(s, e) for s, e, k, _ in out if k == "PERSON" and " " in text[s:e]]
    org_spans = [(s, e) for s, e, k, _ in base if k == "ORGANIZATION"]

    for s, e, k, sc in base:
        val = text[s:e]
        fv = "".join(val.split())

        if k == "ORGANIZATION":
            if any(s == ms and e == me for ms, me, _, _ in brand_prod_spans):
                continue
            if fv in _PLATFORMS or fv.endswith(("纪念馆", "博物馆")):
                if fv.endswith("纪念馆") and len(fv) > 3:
                    out.append((s, e, "LOCATION", sc))
                continue
            if val == "Power Grid Network" and text[e:e+30].lstrip().startswith("Strengthening Project"):
                continue
            m_acr = _PAREN_ACRONYM_RE.match(val)
            if m_acr:
                main_part = m_acr.group("main")
                acr_part = m_acr.group("acr")
                acr_s = s + val.rfind(acr_part)
                out.append((s, s + len(main_part), "ORGANIZATION", sc))
                out.append((acr_s, acr_s + len(acr_part), "ORGANIZATION", sc))
                continue
            if "\n" in val:
                lines = val.split("\n")
                if len(lines) == 2 and lines[1].strip().isupper() and lines[1].strip().isalpha():
                    l0 = lines[0].rstrip()
                    l1_s = s + val.find(lines[1].strip())
                    out.append((s, s + len(l0), "ORGANIZATION", sc))
                    out.append((l1_s, l1_s + len(lines[1].strip()), "LOCATION", sc))
                    continue
                if len(lines) == 2 and all(x.strip().endswith(("有限公司", "事务所", "股份有限公司", "集团有限公司")) for x in lines):
                    l0 = lines[0].rstrip()
                    l1_s = s + val.find(lines[1].strip())
                    out.append((s, s + len(l0), "ORGANIZATION", sc))
                    out.append((l1_s, l1_s + len(lines[1].strip()), "ORGANIZATION", sc))
                    continue
            if len(fv) <= 3 and fv.endswith("记"):
                m_shop = _SHOP_FOOD_RE.match(text[e:])
                if m_shop:
                    food_len = len(m_shop.group(1))
                    full_len = m_shop.end()
                    out.append((s, e + food_len, "ORGANIZATION", sc))
                    if m_shop.group("branch"):
                        out.append((s, e + full_len, "ORGANIZATION", sc))
                    continue
            if fv.endswith("店") and s > 0 and text[s - 1] in "（(":
                continue
            if fv == "香港联合交易所" and text[e:e+5] == "上市委员会":
                out.append((s, e + 5, "ORGANIZATION", sc))
                continue
            if len(fv) == 2 and fv[0] in "飞赴去来回在驻留到访" and fv[1] in "京沪穗深津渝粤港":
                continue

        if k == "FILE_NAME":
            has_open = (s > 0 and text[s - 1] in "《〈<“\"") or val.startswith(("《", "〈", "<"))
            has_ext = bool(_FILE_EXT_RE.search(fv))
            if not has_open and not has_ext:
                continue
            if fv in ("上市公司股东大会规则", "香港聯合交易所有限公司證券上市規則", "股票上市规则"):
                out.append((s, e, "POLICY_DOCUMENT", sc))
                continue

        if k == "POLICY_DOCUMENT":
            if re.search(r"人民政府文件\s*\n|〔\d{4}〕\d+号\s*\n", val):
                continue
            if fv.endswith("备案通知书") and fv.startswith("关于"):
                out.append((s, e, "FILE_NAME", sc))
                continue
            if "所載上市發行人董事進行證券交易的標準" in fv or fv.startswith("上市發行人董事進行證券交易的標準"):
                continue

        if k == "LEGAL_REGULATION":
            if any(x in fv for x in ("资产评估准则", "中国资产评估准则", "醫保藥品目錄", "國家醫保目錄", "国家医保药品目录")):
                continue

        if k == "JOB_TITLE":
            if fv == "接诊医师" and text[e:e+1] in ("：", ":"):
                continue
            if fv in ("教师", "教育家") and text[max(0, s-2):s] in ("已故", "著名", "近代"):
                continue

        if k == "ADDRESS":
            if _COARSE_TOWN_ONLY_RE.fullmatch(fv) and not re.search(r"\d|号|號|室|楼|樓|层|層|铺|鋪|村|组|园|園", fv):
                out.append((s, e, "LOCATION", sc))
                continue
            m_rec = _ADDR_RECIPIENT_ORG_RE.match(val)
            if m_rec:
                addr_p = m_rec.group("addr")
                org_p = m_rec.group("org")
                out.append((s, s + len(addr_p), "ADDRESS", sc))
                out.append((s + len(addr_p), s + len(addr_p) + len(org_p), "ORGANIZATION", sc))
                continue

        if k == "PERSON":
            if val.isascii() and " " not in val and any(fs <= s and e <= fe and (fs, fe) != (s, e) for fs, fe in full_english_persons):
                continue
            if len(fv) == 2 and any(os == s and oe > e and _INDUSTRY_SUFFIX_RE.search(text[os:oe]) for os, oe in org_spans):
                continue
            m_en_hon = re.match(r"^(Mr\.|Ms\.|Mrs\.|Dr\.|Prof\.)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)$", val)
            if m_en_hon:
                h_str = m_en_hon.group(1)
                p_str = m_en_hon.group(2)
                p_s = s + val.find(p_str)
                out.append((s, s + len(h_str), "HONORIFIC", sc))
                out.append((p_s, p_s + len(p_str), "PERSON", sc))
                continue
            if len(fv) == 2 and s > 0 and (text[s-1] in _SINGLE_SURNAMES or (s >= 2 and text[s-2:s] in _COMPOUND_SURNAMES)):
                full_s = s - 2 if (s >= 2 and text[s-2:s] in _COMPOUND_SURNAMES) else s - 1
                out.append((full_s, e, "PERSON", sc))
                continue
            if len(fv) == 3 and fv.endswith("爱") and text[e:e+1] in ("吃", "喝", "看", "玩", "买", "去"):
                out.append((s, e - 1, "PERSON", sc))
                continue
            if fv == "鲁迅" and text[e:e+3] == "文学奖":
                continue

        if k == "PROJECT_NAME":
            if re.search(r"第.+届董事会第.+次会议|临时股东大会|年度股东大会", fv):
                continue

        out.append((s, e, k, sc))

    best: dict[tuple[int, int, str], float] = {}
    for s, e, k, sc in out:
        if (s, e, k) not in best or sc > best[(s, e, k)]:
            best[(s, e, k)] = sc
    return [(s, e, k, sc) for (s, e, k), sc in sorted(best.items())]


_INTL_HONORIFIC_PREFIX_RE = re.compile(
    r"^(?:Mr\.|Ms\.|Mrs\.|Miss|Dr\.|Prof\.|Avv\.|Ing\.|Dott\.|Herr|Frau|Mme\.|Sir|Hon\.|Rev\.)\s+"
)
_INTL_JURISDICTION_PREFIX_RE = re.compile(r"^(?:State|Commonwealth|County)\s+of\s+(?=[A-Z])", re.I)
_INTL_US_STATES = frozenset({
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA",
    "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT",
    "VA", "WA", "WV", "WI", "WY", "DC", "PR",
})
_INTL_CITY_ST_ZIP_RE = re.compile(r"\b([A-Z][A-Za-z .'-]{1,26}),\s+([A-Z]{2})\s+(\d{5}(?:-\d{4})?)\b")
_INTL_PO_BOX_RE = re.compile(r"\bP\.?\s*O\.?\s*Box\s+[A-Za-z0-9-]+", re.I)
_INTL_LEADING_UNIT_RE = re.compile(
    r"(?:Suite|Ste\.?|Unit|Floor|Fl\.?|Apt\.?|Room|Rm\.?|Building|Bldg\.?)\s+[A-Za-z0-9#-]+[ \t,\n]{1,4}$",
    re.I,
)
_INTL_MULTILINE_CITY_ZIP_RE = re.compile(
    r"^([ \t]*\n[ \t\n]{0,12}[ \t]*)([A-Z][A-Za-z .'-]{1,26},\s+[A-Za-z]{2,16}[ \t]+\d{5}(?:-\d{4})?)"
)
_INTL_GENERIC_LEGAL_WORDS = frozenset({
    "company", "seller", "buyer", "lender", "borrower", "party", "parties", "tenant", "landlord",
    "licensor", "licensee", "guarantor", "issuer", "agent", "trustee", "servicer", "bank", "board",
    "committee", "agreement", "contract", "plan", "trust", "fund", "seal", "parent", "subsidiary",
    "distributor", "supplier", "vendor", "customer", "client", "consultant", "contractor", "employee",
    "executive", "director", "officer", "manager", "member", "partner", "partners", "holders",
    "shareholders", "stockholders", "lease", "rules", "rule", "note", "notes", "stock", "shares",
    "units", "property", "properties", "facility", "loan", "mortgage", "guaranty", "corporation",
    "llc", "inc", "ltd", "limited", "group", "holdings", "international", "global", "american",
    "national", "united", "states", "usa", "us", "uk", "eu", "canada", "china", "japan", "germany",
    "france", "italy", "spain", "england", "wales", "scotland", "ireland", "switzerland",
    "netherlands", "australia", "delaware", "california", "new york", "texas", "florida", "illinois",
    "nevada", "massachusetts", "pennsylvania", "georgia", "ohio", "virginia", "washington",
    "colorado", "maryland", "michigan", "minnesota", "missouri", "arizona", "north carolina",
    "new jersey", "connecticut", "oregon", "hong kong", "singapore", "london", "paris", "berlin",
    "tokyo", "beijing", "shanghai", "kansas city", "formerly", "collectively", "individually",
    "hereinafter", "herein", "therein", "dba", "fka", "nyse", "nasdaq", "otc", "sec", "irs",
    "fdic", "epa", "fda", "ftc", "north", "south", "east", "west", "central", "europe", "asia",
    "africa", "americas", "emea", "apac",
})
_INTL_PAREN_AFTER_ORG_RE = re.compile(r"^[ \t,]{0,3}\(([^()\n]{2,90})\)")
_INTL_QUOTED_ALIAS_RE = re.compile(r'^(?:hereinafter\s+)?["“]([A-Z][A-Za-z0-9 &.\'-]{1,24})["”]$')
_INTL_BRAND_ITEM_RE = re.compile(r"^[A-Z][A-Za-z0-9&'.-]*(?:[ \t]+[A-Z][A-Za-z0-9&'.-]*){0,3}$")


def repair_spans_intl(
    text: str,
    spans: list[tuple[int, int, str, float]],
    cuts: dict[str, float],
) -> list[tuple[int, int, str, float]]:
    """General English/US/EU span post-processing for overseas cased BPE NER checkpoints."""
    kept = [(s, e, k, sc) for s, e, k, sc in spans if sc >= cuts.get(k, 0.5)]
    score_map = {(s, e, k): sc for s, e, k, sc in spans}
    out: list[tuple[int, int, str, float]] = []

    for s, e, k, sc in kept:
        val = text[s:e]
        if k == "ORGANIZATION" and val.strip().upper() == "SEAL" and s > 0 and text[s - 1] == "(" and text[e : e + 1] == ")":
            continue
        if k == "PERSON":
            m = _INTL_HONORIFIC_PREFIX_RE.match(val)
            if m and e - (s + m.end()) >= 2:
                s = s + m.end()
        if k == "LOCATION":
            m = _INTL_JURISDICTION_PREFIX_RE.match(val)
            if m and e - (s + m.end()) >= 2:
                s = s + m.end()
        if k == "ADDRESS":
            prefix_win = text[max(0, s - 32) : s]
            m = _INTL_LEADING_UNIT_RE.search(prefix_win)
            if m:
                new_s = max(0, s - 32) + m.start()
                if not any(
                    os_ <= new_s and e <= oe and ok == "ADDRESS"
                    for os_, oe, ok, _ in kept
                    if (os_, oe) != (s, e)
                ):
                    s = new_s
        out.append((s, e, k, sc))

    # Merge multi-line ADDRESS split across blank lines before City, State ZIP
    addrs = sorted([(s, e, sc) for s, e, k, sc in out if k == "ADDRESS"])
    drop_addr: set[tuple[int, int]] = set()
    add_addr: list[tuple[int, int, str, float]] = []
    for s, e, sc in addrs:
        tail = text[e : min(len(text), e + 80)]
        m = _INTL_MULTILINE_CITY_ZIP_RE.match(tail)
        if m:
            new_e = e + m.end()
            if not any(as_ <= s and new_e <= ae for as_, ae, _ in addrs):
                drop_addr.add((s, e))
                add_addr.append((s, new_e, "ADDRESS", sc))
    if drop_addr:
        out = [x for x in out if not (x[2] == "ADDRESS" and (x[0], x[1]) in drop_addr)]
        out.extend(add_addr)

    # Recover standalone US mailing lines (City, ST ZIP) and P.O. Box spans as ADDRESS
    addr_ranges = [(s, e) for s, e, k, _ in out if k == "ADDRESS"]
    loc_set = {(s, e) for s, e, k, _ in out if k == "LOCATION"}
    addr_cut = cuts.get("ADDRESS", 0.5)
    for m in _INTL_CITY_ST_ZIP_RE.finditer(text):
        ms, me = m.span()
        city_s, city_e = m.span(1)
        if m.group(2) not in _INTL_US_STATES or any(as_ <= ms and me <= ae for as_, ae in addr_ranges):
            continue
        if (city_s, city_e) in loc_set or score_map.get((ms, me, "ADDRESS"), 0.0) >= 0.12:
            out.append((ms, me, "ADDRESS", max(score_map.get((ms, me, "ADDRESS"), 0.0), addr_cut)))
            addr_ranges.append((ms, me))
    for m in _INTL_PO_BOX_RE.finditer(text):
        ms, me = m.span()
        if any(as_ <= ms and me <= ae for as_, ae in addr_ranges):
            continue
        out.append((ms, me, "ADDRESS", max(score_map.get((ms, me, "ADDRESS"), 0.0), addr_cut)))
        addr_ranges.append((ms, me))

    # Extract parenthetical subsidiary/brand lists and tight declared aliases after high-conf ORG
    orgs_high = [(s, e, sc) for s, e, k, sc in out if k == "ORGANIZATION" and sc >= 0.75]
    org_cut = cuts.get("ORGANIZATION", 0.5)
    retype_loc: set[tuple[int, int]] = set()
    new_orgs: list[tuple[int, int, str, float]] = []
    declared_aliases: set[str] = set()
    for os_, oe, _ in orgs_high:
        m = _INTL_PAREN_AFTER_ORG_RE.match(text[oe:])
        if not m:
            continue
        inner = m.group(1)
        inner_stripped = inner.strip()
        ioff = oe + m.start(1)
        qm = _INTL_QUOTED_ALIAS_RE.match(inner_stripped)
        if qm:
            alias = qm.group(1).strip()
            words_l = [w.lower().strip(".,'") for w in alias.split()]
            if (
                len(alias) >= 2
                and alias.lower() not in _INTL_GENERIC_LEGAL_WORDS
                and not any(w in _INTL_GENERIC_LEGAL_WORDS for w in words_l[-1:])
            ):
                pos = inner.find(alias)
                as_, ae = ioff + pos, ioff + pos + len(alias)
                if (as_, ae) not in loc_set:
                    new_orgs.append((as_, ae, "ORGANIZATION", max(score_map.get((as_, ae, "ORGANIZATION"), 0.0), org_cut)))
                    declared_aliases.add(alias)
            continue
        if (
            "," in inner
            and ";" not in inner
            and ":" not in inner
            and not inner_stripped.lower().startswith(("a ", "an ", "the ", "each ", "as ", "or ", "and ", "formerly", "collectively"))
        ):
            parts = inner.split(",")
            if 2 <= len(parts) <= 6:
                cur, ok, parsed = 0, True, []
                for p in parts:
                    st = p.strip()
                    if not st or not _INTL_BRAND_ITEM_RE.match(st) or st.lower() in _INTL_GENERIC_LEGAL_WORDS or st in _INTL_US_STATES:
                        ok = False
                        break
                    pos = inner.find(st, cur)
                    parsed.append((ioff + pos, ioff + pos + len(st)))
                    cur = pos + len(st)
                if ok:
                    retype_loc.add((ioff, ioff + len(inner)))
                    for ps, pe in parsed:
                        retype_loc.add((ps, pe))
                        new_orgs.append((ps, pe, "ORGANIZATION", max(score_map.get((ps, pe, "ORGANIZATION"), 0.0), org_cut)))
        elif (
            _INTL_BRAND_ITEM_RE.match(inner_stripped)
            and inner_stripped.lower() not in _INTL_GENERIC_LEGAL_WORDS
            and inner_stripped not in _INTL_US_STATES
        ):
            after_p = text[oe + m.end() : oe + m.end() + 2]
            in_semi = after_p.startswith(";") or (";" in text[max(0, os_ - 60) : os_])
            is_s = ioff + (len(inner) - len(inner.lstrip()))
            is_e = is_s + len(inner_stripped)
            if in_semi and (
                score_map.get((is_s, is_e, "ORGANIZATION"), 0.0) >= 0.06
                or score_map.get((is_s, is_e, "LOCATION"), 0.0) >= 0.40
            ):
                retype_loc.add((is_s, is_e))
                new_orgs.append((is_s, is_e, "ORGANIZATION", max(score_map.get((is_s, is_e, "ORGANIZATION"), 0.0), org_cut)))

    if retype_loc:
        out = [x for x in out if not (x[2] == "LOCATION" and (x[0], x[1]) in retype_loc)]
    out.extend(new_orgs)

    # Propagate declared aliases (standalone exact matches) & score-gated standalone core ORG short-names
    outer_orgs = [(s, e) for s, e, k, _ in out if k == "ORGANIZATION"]
    for alias in declared_aliases:
        for am in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(alias)}(?![A-Za-z0-9])", text):
            as_, ae = am.span()
            if not any(os_ <= as_ and ae <= oe for os_, oe in outer_orgs):
                out.append((as_, ae, "ORGANIZATION", max(score_map.get((as_, ae, "ORGANIZATION"), 0.0), org_cut)))
                outer_orgs.append((as_, ae))

    core_words = set()
    for s, e, k, sc in out:
        if k == "ORGANIZATION" and sc >= 0.85:
            ws = text[s:e].split()
            if len(ws) >= 2:
                w0 = ws[0].strip(",.\"()")
                if len(w0) >= 4 and w0[0].isupper() and w0.lower() not in _INTL_GENERIC_LEGAL_WORDS:
                    core_words.add(w0)
    if core_words:
        for s, e, k, sc in spans:
            if k == "ORGANIZATION" and sc >= 0.15 and text[s:e] in core_words:
                if not any(os_ <= s and e <= oe for os_, oe in outer_orgs):
                    out.append((s, e, "ORGANIZATION", max(sc, org_cut)))

    best2: dict[tuple[int, int, str], float] = {}
    for s, e, k, sc in out:
        if (s, e, k) not in best2 or sc > best2[(s, e, k)]:
            best2[(s, e, k)] = sc
    return [(s, e, k, sc) for (s, e, k), sc in sorted(best2.items())]
