"""ERNIE 3.0 Medium fine-tuned for PERSON / ORGANIZATION / LOCATION / ADDRESS.

Trained in training/ner-student/ on commercially usable Chinese and English data
labelled by DeepSeek-V4.1-Flash plus hand-labelled hard sentences. The model files
live in .model_cache/ernie-ner/<name>/ (config.json, model.safetensors, vocab.txt).

Output spans are exact slices of the input: token labels are mapped back through
the tokenizer's character offsets.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from ...domain.models import EntityItem
from ...core.config import is_global_region
from ...core.runtime_paths import app_root
from .span_ner import PRODUCT_TYPE as SPAN_PRODUCT_TYPE
from .span_ner import SpanModel, is_span_checkpoint
from .span_ner import product_types as span_product_types
from .span_ner import repair_spans, repair_spans_intl
from ..rules.student_rules import repair_ocr

DEFAULT_MODEL = "v9-electra-span"
GLOBAL_MODEL = "intl-roberta-l12-span"
KINDS = ("PERSON", "ORGANIZATION", "LOCATION", "ADDRESS")
LABELS = ["O"] + [f"{p}-{k}" for k in KINDS for p in ("B", "I")]

# The product drops model place names that are not addresses, so an organisation the
# model types as a place (合肥某产业园运营中心) would leak; its suffix settles the type.
_ORG_SUFFIX = re.compile(
    r"(公司|集团|中心|局|院|所|委员会|委|厅|署|办公室|协会|学会|银行|支行|分行|大学|学院|医院|法院|"
    r"检察院|事务所|研究所|研究院|工作室|合作社|基金会)$"
)
# A single line break is often a hard wrap (OCR, PDF text: 联系人李\n四光), so only
# sentence-final punctuation and blank lines end a piece.
_SENTENCE_END = re.compile(r"[。！？；!?;]+|\n[ \t\u3000]*\n+")
_BLANK_LINE_END = re.compile(r"\n[ \t\u3000]*\n+$")
_NATION_PREFIX = ("中国", "中华")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_WORD = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_ADDRESS_GAP = re.compile(r"^[\s,，、;；]*$")
_MARKUP = frozenset({
    "td", "tr", "th", "br", "hr", "li", "div", "span", "table", "tbody", "thead", "img",
})
_SHORT_ORG_MIN_PROB = 0.7
# Lowest span score a repaired span may come from (span_ner.repair_spans).
_TITLE_FLOOR = 0.05
_ADDRESS_JOIN_LIMIT = 80
_MIN_PROB = {"PERSON": 0.6, "ORGANIZATION": 0.5, "LOCATION": 0.0, "ADDRESS": 0.0}
_TYPE = {"PERSON": "PERSON", "ORGANIZATION": "ORGANIZATION", "LOCATION": "LOCATION", "ADDRESS": "LOCATION"}


def _ocr_repairs(model_id: str) -> bool:
    """UIE and ELECTRA are the checkpoints tuned on broken PDF lines."""
    name = model_id.lower()
    return "uie" in name or "electra" in name


def model_dir() -> Path:
    configured = str(os.environ.get("SZZZ_ERNIE_NER_MODEL") or "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if is_global_region():
        primary = app_root() / ".model_cache" / "ernie-ner" / GLOBAL_MODEL
        if (primary / "span.json").is_file():
            return primary
    return app_root() / ".model_cache" / "ernie-ner" / DEFAULT_MODEL


def configured_types() -> set[str]:
    """Product entity types the configured checkpoint can return."""
    path = model_dir()
    if is_span_checkpoint(path):
        return span_product_types(path)
    return {"PERSON", "ORGANIZATION", "LOCATION"}


def sentence_pieces(text: str, limit: int) -> list[tuple[str, int]]:
    """Group whole sentences into pieces of at most `limit` characters. Cuts fall only
    on sentence ends and line breaks; a single longer sentence is cut at its last
    comma or space before the limit. Paragraphs (line breaks) are never joined."""
    sentences: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        sentences.append((start, match.end()))
        start = match.end()
    if start < len(text):
        sentences.append((start, len(text)))
    pieces: list[tuple[int, int]] = []
    for s, e in sentences:
        while e - s > limit:
            cut = text.rfind("\n", s, s + limit)
            if cut <= s:
                cut = max(text.rfind(c, s, s + limit) for c in "，,、 \t")
            cut = cut + 1 if cut > s else s + limit
            pieces.append((s, cut))
            s = cut
        if pieces and e - pieces[-1][0] <= limit and not _BLANK_LINE_END.search(text[pieces[-1][0] : pieces[-1][1]]):
            pieces[-1] = (pieces[-1][0], e)
        else:
            pieces.append((s, e))
    return [(text[s:e], s) for s, e in pieces if text[s:e].strip()]


def model_view(text: str) -> str:
    """The tokenizer drops whitespace, so table cells (干与同\\t32301202) would run
    together. Tabs become commas and the line breaks around tabbed rows full stops;
    one character each, so offsets are unchanged. Prose line breaks stay, because
    a PDF wraps names across them."""
    if "\t" not in text:
        return text
    lines = text.split("\n")
    tabbed = ["\t" in line for line in lines]
    out: list[str] = []
    for index, line in enumerate(lines):
        out.append(line.replace("\t", "，"))
        if index < len(lines) - 1:
            out.append("。" if tabbed[index] or tabbed[index + 1] else "\n")
    return "".join(out)


_LAYOUT = str.maketrans({"\n": "¶", "\r": "¶", "\t": "|"})


def layout_view(text: str) -> str:
    """Input of models trained with layout marks (config.json "szzz_input": "layout"):
    every line break is ¶ and every tab |, so the model itself sees rows, cells and
    wrapped lines."""
    return text.translate(_LAYOUT)


def decode(label_ids: list[int], probs: list[float], offsets: list[tuple[int, int]]) -> list[tuple[int, int, str, float]]:
    """Token labels to (start, end, kind, mean probability) character spans."""
    spans: list[list[Any]] = []
    current: list[Any] | None = None
    for label_id, prob, (start, end) in zip(label_ids, probs, offsets):
        if start == end:
            current = None
            continue
        label = LABELS[label_id]
        if label == "O":
            current = None
            continue
        prefix, kind = label.split("-", 1)
        if prefix == "B" or current is None or current[2] != kind:
            current = [start, end, kind, [prob]]
            spans.append(current)
        else:
            current[1] = end
            current[3].append(prob)
    return [(s, e, k, sum(p) / len(p)) for s, e, k, p in spans]


def _split_lines(text: str, start: int, end: int, kind: str) -> list[tuple[int, int]]:
    """A span across a line break is one wrapped entity (李\\n四光) unless every line
    already holds a whole one (a list of names, one per line)."""
    if "\n" not in text[start:end]:
        return [(start, end)]
    parts, cursor = [], start
    for line in text[start:end].split("\n"):
        stripped = line.strip()
        if stripped:
            lead = len(line) - len(line.lstrip())
            parts.append((cursor + lead, cursor + lead + len(stripped)))
        cursor += len(line) + 1
    values = [text[s:e] for s, e in parts]
    whole = (
        all(len(v) >= 2 for v in values)
        if kind == "PERSON"
        else all(_ORG_SUFFIX.search(v) for v in values)
    )
    return parts if len(parts) > 1 and whole else [(start, end)]


def _load_adapt(path: Path) -> tuple[dict[str, float], float]:
    """Per-model thresholds written next to a checkpoint as adapt.json."""
    mins = dict(_MIN_PROB)
    short = _SHORT_ORG_MIN_PROB
    file = path / "adapt.json"
    if not file.is_file():
        return mins, short
    data = json.loads(file.read_text(encoding="utf-8"))
    for kind, value in (data.get("min_prob") or {}).items():
        if kind in mins:
            mins[kind] = float(value)
    if data.get("short_org_min_prob") is not None:
        short = float(data["short_org_min_prob"])
    return mins, short


def legal_entity(value: str) -> bool:
    """A one-character fragment, a table tag, or a punctuation-only span is never an entity."""
    value = value.strip().strip("<>/")
    if len(value) < 2 or value.lower() in _MARKUP or not _WORD.search(value):
        return False
    return True


def _merge_addresses(text: str, spans: list[tuple[int, int, str, float]]) -> list[tuple[int, int, str, float]]:
    """Join address pieces split by a line break or a comma. A word in the gap keeps them apart."""
    merged: list[tuple[int, int, str, float]] = []
    for start, end, kind, prob in spans:
        if (
            merged
            and kind == "ADDRESS"
            and merged[-1][2] == "ADDRESS"
            and _ADDRESS_GAP.fullmatch(text[merged[-1][1] : start])
            and end - merged[-1][0] <= _ADDRESS_JOIN_LIMIT
        ):
            prev = merged[-1]
            merged[-1] = (prev[0], end, "ADDRESS", (prev[3] + prob) / 2)
            continue
        merged.append((start, end, kind, prob))
    return merged


def short_org_votes(texts: list[str], spans: list[list[tuple[int, int, str, float]]]) -> dict[str, float]:
    """Mean probability of each two-character organisation over a whole document."""
    probs: dict[str, list[float]] = {}
    for text, found in zip(texts, spans):
        for start, end, kind, prob in found:
            value = text[start:end].strip()
            if kind == "ORGANIZATION" and len(value) == 2:
                probs.setdefault(value, []).append(prob)
    return {value: sum(found) / len(found) for value, found in probs.items()}


def postprocess(
    text: str,
    spans: list[tuple[int, int, str, float]],
    short_org_prob: dict[str, float] | None = None,
    min_prob: dict[str, float] | None = None,
    short_org_min: float | None = None,
) -> list[tuple[int, int, str, float]]:
    """Rules fitted to this model's errors on real documents:
    - a lone character, a table tag (td) or a punctuation-only span is never an entity;
    - unsure names and organisations are dropped (左江花山岩画 → 左江花), except an
      organisation that ends in a suffix (…产业园运营中心);
    - a two-character organisation (技术, 长城, 东巴) must be surer still, on average
      over the document: once kept, the repeat-consistency rule masks every occurrence;
    - a two-character name alone in a table cell gets its last character back;
    - a place ending in an organisation suffix is an organisation (the product drops
      model place names that are not addresses, so it would otherwise leak);
    - address pieces split by a line break or a comma are joined;
    - 国证监会 preceded by 中 is 中国证监会;
    - line-wrapped entities stay whole, one-per-line lists are split;
    - ADDRESS is the product's LOCATION."""
    short_org_prob = short_org_prob or {}
    mins = min_prob or _MIN_PROB
    short_min = _SHORT_ORG_MIN_PROB if short_org_min is None else short_org_min
    kept: list[tuple[int, int, str, float]] = []
    for start, end, kind, prob in spans:
        value = text[start:end].strip()
        if not legal_entity(value):
            continue
        if prob < mins.get(kind, 0.0) and not (kind == "ORGANIZATION" and len(value) >= 4 and _ORG_SUFFIX.search(value)):
            continue
        if kind == "LOCATION" and _ORG_SUFFIX.search(value):
            kind = "ORGANIZATION"
        if kind == "ORGANIZATION" and len(value) == 2 and short_org_prob.get(value, prob) < short_min:
            continue
        if kind == "ORGANIZATION" and start > 0 and any(
            text[start - 1 : start + 1] == prefix for prefix in _NATION_PREFIX
        ):
            start -= 1
        if (
            kind == "PERSON"
            and len(value) == 2
            and _HAN.fullmatch(text[end : end + 1])
            and (end + 1 == len(text) or text[end + 1] in "\t\n\r ")
        ):
            # A name alone in a table cell loses its last character (陈子约\t324… → 陈子).
            end += 1
        for s, e in _split_lines(text, start, end, kind):
            if legal_entity(text[s:e]):
                kept.append((s, e, kind, prob))
    return [(s, e, _TYPE[k], p) for s, e, k, p in _merge_addresses(text, kept)]


RAW_SOURCE = "ernie-raw"


def raw_spans(text: str, spans: list[tuple[int, int, str, float]]) -> list[tuple[int, int, str, float]]:
    """Pure-model spans, plus the fragments that are never an entity: one character,
    a table tag, or punctuation. Place names are not masked, so only addresses
    become LOCATION. Edge whitespace is not part of a span."""
    out = []
    for s, e, k, p in spans:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if s < e and k != "LOCATION" and legal_entity(text[s:e]):
            out.append((s, e, "LOCATION" if k == "ADDRESS" else k, p))
    return out


class ErnieNERRecognizer:
    _loaded: dict[str, Any] = {}

    def __init__(self, threshold: float = 0.05, max_chunk_size: int = 450, batch_size: int = 16, *, raw: bool = False) -> None:
        self.threshold = threshold
        self.max_chunk_size = max_chunk_size
        self.batch_size = batch_size
        self.model_id = str(model_dir())
        self.span = is_span_checkpoint(Path(self.model_id))
        self.raw = raw or self.span
        self.name = RAW_SOURCE if self.raw else "ernie-ner"
        self.min_prob, self.short_org_min = _load_adapt(Path(self.model_id))
        if self.model_id not in self.__class__._loaded:
            self.__class__._loaded[self.model_id] = self._load_span(Path(self.model_id)) if self.span else self._load(Path(self.model_id))
        if self.span:
            self.span_model = self.__class__._loaded[self.model_id]
        else:
            self.tokenizer, self.model, self.device = self.__class__._loaded[self.model_id]

    @staticmethod
    def _load_span(path: Path) -> SpanModel:
        from .pipeline import limit_torch_threads

        device = str(os.environ.get("SZZZ_ERNIE_DEVICE") or "").strip().lower()
        if not device:
            try:
                import torch

                device = "cuda" if torch.cuda.is_available() else "cpu"
            except ImportError:
                device = "cpu"
        if device == "cpu":
            limit_torch_threads()
        return SpanModel(path, device)

    @staticmethod
    def _load(path: Path):
        if not (path / "config.json").is_file():
            raise RuntimeError(
                f"ERNIE 实体识别模型不在 {path}。请把模型目录（config.json、model.safetensors、vocab.txt）"
                "放到该位置，或用 SZZZ_ERNIE_NER_MODEL 指向它。"
            )
        import torch
        from transformers import AutoModelForTokenClassification, BertTokenizerFast

        from .pipeline import limit_torch_threads

        device = str(os.environ.get("SZZZ_ERNIE_DEVICE") or "").strip().lower()
        if not device:
            device = "cuda" if torch.cuda.is_available() else "cpu"
        if device == "cpu":
            limit_torch_threads()
        tokenizer = BertTokenizerFast(vocab_file=str(path / "vocab.txt"), do_lower_case=True)
        model = AutoModelForTokenClassification.from_pretrained(str(path), torch_dtype=torch.float32)
        return tokenizer, model.to(device).eval(), device

    def detect(self, text: str) -> list[EntityItem]:
        if self.span:
            return self._detect_span(text)
        pieces = sentence_pieces(text, self.max_chunk_size)
        texts = [piece for piece, _ in pieces]
        raw: list[list[tuple[int, int, str, float]]] = []
        for i in range(0, len(texts), self.batch_size):
            raw.extend(self._predict(texts[i : i + self.batch_size]))
        votes = short_org_votes(texts, raw)
        items: list[EntityItem] = []
        for (piece, offset), spans in zip(pieces, raw):
            if not self.raw and _ocr_repairs(self.model_id):
                spans = repair_ocr(piece, spans)
            chosen = raw_spans(piece, spans) if self.raw else postprocess(
                piece, spans, votes, self.min_prob, self.short_org_min
            )
            for start, end, kind, prob in chosen:
                if prob < self.threshold:
                    continue
                items.append(
                    EntityItem(
                        id=f"ERNIE_{len(items) + 1:04d}",
                        original_text=piece[start:end],
                        redacted_text="",
                        entity_type=kind,
                        source=self.name,
                        confidence=float(prob),
                        start=offset + start,
                        end=offset + end,
                    )
                )
        return items

    def _detect_span(self, text: str) -> list[EntityItem]:
        """All nesting levels go out; the redactor keeps the outermost selected span."""
        is_intl = bool(getattr(self.span_model, "is_intl", False))
        chunk_limit = 1200 if is_intl and self.max_chunk_size == 450 else self.max_chunk_size
        pieces = sentence_pieces(text, chunk_limit)
        if not pieces:
            return []
        repair_fn = repair_spans_intl if is_intl else repair_spans
        unique_texts = list(dict.fromkeys(p for p, _ in pieces))
        spans_by_text: dict[str, list[tuple[int, int, str, float]]] = {}
        for i in range(0, len(unique_texts), self.batch_size):
            batch_texts = unique_texts[i : i + self.batch_size]
            found = self.span_model.predict(batch_texts, floor=_TITLE_FLOOR)
            for piece_text, spans in zip(batch_texts, found):
                spans_by_text[piece_text] = repair_fn(piece_text, spans, self.span_model.cuts)
        items: list[EntityItem] = []
        for piece, offset in pieces:
            for start, end, kind, score in spans_by_text.get(piece, ()):
                product = SPAN_PRODUCT_TYPE.get(kind)
                while start < end and piece[start].isspace():
                    start += 1
                while end > start and piece[end - 1].isspace():
                    end -= 1
                if product is None or start >= end or not legal_entity(piece[start:end]):
                    continue
                items.append(
                    EntityItem(
                        id=f"ERNIE_{len(items) + 1:04d}",
                        original_text=piece[start:end],
                        redacted_text="",
                        entity_type=product,
                        source=self.name,
                        confidence=score,
                        start=offset + start,
                        end=offset + end,
                    )
                )
        return items

    def _predict(self, texts: list[str]) -> list[list[tuple[int, int, str, float]]]:
        import torch

        view = layout_view if getattr(self.model.config, "szzz_input", "") == "layout" else model_view
        texts = [view(text) for text in texts]
        encoded = self.tokenizer(texts, truncation=True, max_length=512, padding=True, return_offsets_mapping=True, return_tensors="pt")
        offsets = encoded.pop("offset_mapping").tolist()
        encoded.pop("token_type_ids", None)
        with torch.inference_mode():
            logits = self.model(**{k: v.to(self.device) for k, v in encoded.items()}).logits.float()
        prob = logits.softmax(-1)
        best = prob.argmax(-1).tolist()
        conf = prob.max(-1).values.tolist()
        mask = encoded["attention_mask"].tolist()
        results = []
        for row in range(len(texts)):
            n = sum(mask[row])
            spans = [(s, e) for s, e in offsets[row][:n]]
            results.append(decode(best[row][:n], conf[row][:n], spans))
        return results
