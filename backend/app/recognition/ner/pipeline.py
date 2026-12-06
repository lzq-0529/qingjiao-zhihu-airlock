from __future__ import annotations

import os
import re
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any, Protocol, cast

from ...domain.models import EntityItem
from ..redactor import detect_entities
from ...core.runtime_paths import app_root, model_cache_dir


def _system_ram_gb() -> float:
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / (1024.0 * 1024.0)
        if hasattr(os, "sysconf"):
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return (pages * page_size) / (1024.0**3)
    except Exception:
        pass
    return 8.0


def _default_ner_concurrency() -> int:
    raw = str(os.environ.get("SZZZ_NER_CONCURRENCY") or "").strip()
    if raw:
        try:
            return max(1, min(8, int(raw)))
        except ValueError:
            pass
    ram = _system_ram_gb()
    if ram <= 4.8:
        return 1
    if ram <= 9.0:
        return 2
    return 4


_ner_semaphore = threading.BoundedSemaphore(_default_ner_concurrency())


def cpu_thread_budget() -> int:
    """One recognition must not grab every core of a shared machine.

    Torch defaults to one intra-op thread per core. On a many-core host that
    turns a short-sentence NER pass into minutes of thread synchronisation.
    """
    configured = str(os.environ.get("SZZZ_TORCH_THREADS") or "").strip()
    try:
        threads = int(configured)
    except ValueError:
        threads = 0
    if threads > 0:
        return threads
    if _system_ram_gb() <= 4.8:
        return min(2, os.cpu_count() or 1)
    return min(8, os.cpu_count() or 1)


def _publish_thread_budget() -> None:
    budget = str(cpu_thread_budget())
    for name in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ.setdefault(name, budget)


# The native thread pools read these once, at their own import time.
_publish_thread_budget()


def limit_torch_threads() -> int:
    budget = cpu_thread_budget()
    try:
        import torch
    except ImportError:
        return budget
    if torch.get_num_threads() != budget:
        torch.set_num_threads(budget)
    try:
        torch.set_num_interop_threads(1)
    except RuntimeError:
        pass  # Only settable before the inter-op pool starts.
    return budget


class EntityRecognizer(Protocol):
    name: str

    def detect(self, text: str) -> list[EntityItem]:
        ...


class RegexRecognizer:
    name = "regex"

    def detect(self, text: str) -> list[EntityItem]:
        return detect_entities(text)


class PresidioRecognizer:
    name = "presidio"

    def __init__(self, analyzer=None, language: str = "zh") -> None:
        self.language = language
        if analyzer is not None:
            self.analyzer = analyzer
            return

        try:
            from presidio_analyzer import AnalyzerEngine
        except ImportError as exc:
            raise RuntimeError(
                "Presidio is optional. Install presidio-analyzer before using "
                "PresidioRecognizer."
            ) from exc

        self.analyzer = AnalyzerEngine()

    def detect(self, text: str) -> list[EntityItem]:
        results = self.analyzer.analyze(text=text, language=self.language)
        items: list[EntityItem] = []

        for index, result in enumerate(results, start=1):
            items.append(
                EntityItem(
                    id=f"PRESIDIO_{index:04d}",
                    original_text=text[result.start : result.end],
                    redacted_text="",
                    entity_type=result.entity_type,
                    source=self.name,
                    confidence=float(result.score),
                    start=result.start,
                    end=result.end,
                )
            )

        return items


class ModelScopeRaNERRecognizer:
    name = "modelscope-raner"
    # MSRA-trained sibling of base-generic: same backbone/size/speed, but it keeps
    # 行政区划前缀 inside ORGANIZATION spans instead of splitting them off as GPE.
    model_id = "iic/nlp_raner_named-entity-recognition_chinese-base-news"

    _pipeline = None
    _pipeline_model_id = None

    def __init__(self, threshold: float = 0.05, max_chunk_size: int = 450) -> None:
        self.threshold = threshold
        self.max_chunk_size = max_chunk_size
        self.model_id = str(os.environ.get("SZZZ_RANER_MODEL") or self.__class__.model_id).strip()
        cache_dir = _configure_modelscope_cache()

        if (
            self.__class__._pipeline is not None
            and self.__class__._pipeline_model_id == self.model_id
        ):
            self.pipeline = self.__class__._pipeline
            return

        try:
            from modelscope.pipelines import pipeline
            from modelscope.utils.constant import Tasks
        except ImportError as exc:
            raise RuntimeError(
                "增强识别依赖未安装完整。请进入项目的 backend 目录，重新运行默认依赖安装命令："
                "macOS/Linux 使用 .venv/bin/python -m pip install -r requirements.txt "
                "-i https://pypi.tuna.tsinghua.edu.cn/simple；Windows 使用 "
                ".venv\\Scripts\\python.exe -m pip install -r requirements.txt "
                "-i https://pypi.tuna.tsinghua.edu.cn/simple。"
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                "增强识别模型加载失败，通常是依赖版本冲突（例如 numpy 与 torch、transformers 不匹配）。"
                "请按 apps/china/web/backend/requirements-ner.txt 重建 apps/china/web/backend/.venv 后重试。"
                f"原始错误：{str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
            ) from exc

        limit_torch_threads()
        model_path = _resolve_modelscope_model_path(cache_dir, self.model_id)
        self.pipeline = pipeline(Tasks.named_entity_recognition, model_path)
        _disable_max_length_padding(self.pipeline)
        self.__class__._pipeline = self.pipeline
        self.__class__._pipeline_model_id = self.model_id

    def detect(self, text: str) -> list[EntityItem]:
        if len(text) <= self.max_chunk_size:
            return self._deduplicate(self._detect_chunk_safely(text, offset=0))

        chunks = _split_text(text, self.max_chunk_size)
        # Context windows bridge cuts inside long paragraphs. Never join distinct
        # table cells / paragraphs; document adapters call this per semantic block.
        overlap = min(64, self.max_chunk_size // 2)
        windows = list(chunks)
        for chunk, offset in chunks[1:]:
            if offset > 0 and text[offset - 1] not in "\n\r":
                start = max(0, offset - overlap)
                windows.append((text[start:min(len(text), offset + overlap)], start))
        candidates = []
        for pack in _pack_windows(windows, self.max_chunk_size):
            if len(pack) == 1:
                chunk, offset = pack[0]
                candidates.extend(self._detect_chunk_safely(chunk, offset=offset))
            else:
                candidates.extend(self._detect_packed(text, pack))
        return self._deduplicate(candidates)

    def _detect_packed(self, text: str, pack: list[tuple[str, int]]) -> list[EntityItem]:
        """One model call covers several short blocks. A span the model runs across a
        block boundary is cut at the boundary, so distinct paragraphs or cells never
        merge into one entity."""
        joined = "\n".join(chunk for chunk, _ in pack)
        bounds: list[tuple[int, int, int]] = []
        cursor = 0
        for chunk, offset in pack:
            bounds.append((cursor, cursor + len(chunk), offset))
            cursor += len(chunk) + 1
        items: list[EntityItem] = []
        for item in self._detect_chunk_safely(joined, offset=0):
            for start, end, offset in bounds:
                low, high = max(item.start, start), min(item.end, end)
                if low >= high:
                    continue
                source_start, source_end = offset + low - start, offset + high - start
                value = text[source_start:source_end]
                trimmed = value.strip()
                if not trimmed:
                    continue
                source_start += len(value) - len(value.lstrip())
                source_end = source_start + len(trimmed)
                items.append(replace(item, original_text=trimmed, start=source_start, end=source_end))
        return items

    def _detect_chunk_safely(self, text: str, offset: int) -> list[EntityItem]:
        try:
            return self._detect_chunk(text, offset=offset)
        except RuntimeError as error:
            if not _is_sequence_length_error(error) or len(text) < 4:
                raise
            candidates: list[EntityItem] = []
            for chunk, chunk_offset in _overflow_windows(text, offset):
                candidates.extend(self._detect_chunk_safely(chunk, chunk_offset))
            return candidates

    @staticmethod
    def _deduplicate(candidates: list[EntityItem]) -> list[EntityItem]:
        items = []
        for candidate in sorted(candidates, key=lambda x: (-(x.end-x.start), -x.confidence)):
            if not any(x.entity_type == candidate.entity_type and x.start < candidate.end and candidate.start < x.end for x in items):
                items.append(candidate)
        return sorted(items, key=lambda x:x.start)

    def _detect_chunk(self, text: str, offset: int) -> list[EntityItem]:
        result = cast(dict[str, Any], self.pipeline(text))
        items: list[EntityItem] = []

        for index, entity in enumerate(result.get("output", []), start=1):
            confidence = float(entity.get("prob") or 0)
            if confidence < self.threshold:
                continue

            local_start, local_end = int(entity["start"]), int(entity["end"])
            if not 0 <= local_start < local_end <= len(text): continue
            start = offset + local_start
            end = offset + local_end
            entity_type = _map_raner_type(str(entity.get("type") or "UNKNOWN"))

            items.append(
                EntityItem(
                    id=f"RANER_{index:04d}",
                    original_text=text[start - offset : end - offset],
                    redacted_text="",
                    entity_type=entity_type,
                    source=self.name,
                    confidence=confidence,
                    start=start,
                    end=end,
                )
            )

        return items


class GLiNER25Recognizer:
    """Zero-shot NER via fastino/gliner2.5-multi-v1 (mDeBERTa, multilingual)."""

    name = "gliner2.5-multi"
    model_id = "fastino/gliner2.5-multi-v1"
    labels = {
        "person": "中国人名、复姓或英文人名，不含称谓",
        "organization": "公司、律所、法院、机关、学校、银行等机构全称",
        "organization_abbreviation": "组织机构的简称、缩写或文内约定简称",
        "project_name": "工程、采购、招标、建设或专项项目的完整名称",
        "honorific": "姓名之后的先生、女士等称谓",
        "job_title": "董事长、合伙人、律师、项目经理等职位或职务",
        "file_name": "带扩展名或明确标注为文件、附件的文件名称",
        "legal_regulation": "法律、行政法规、司法解释的正式名称",
        "location": "具体街道、门牌、楼栋和房间组成的地址",
        "date": "具体日期，如2024年3月1日、2024-03-01",
        "time": "一天中的具体时刻或起止时间，不含日期和时长",
    }
    type_map = {
        "person": "PERSON",
        "organization": "ORGANIZATION",
        "organization_abbreviation": "ORGANIZATION_ABBR",
        "project_name": "PROJECT_NAME",
        "honorific": "JOB_TITLE",
        "job_title": "JOB_TITLE",
        "file_name": "FILE_NAME",
        "legal_regulation": "LEGAL_REGULATION",
        "location": "LOCATION",
        "date": "DATE",
        "time": "TIME",
    }
    _extractor = None

    def __init__(self, threshold: float = 0.35, chunk_size: int = 384) -> None:
        self.threshold = threshold
        self.chunk_size = chunk_size
        cache = _gliner_cache_dir()
        cache.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("HF_HOME", str(cache))
        os.environ.setdefault("HUGGINGFACE_HUB_CACHE", str(cache / "hub"))
        if self.__class__._extractor is not None:
            self.extractor = self.__class__._extractor
            return
        try:
            from gliner2 import AutoExtractor
        except ImportError as exc:
            raise RuntimeError(
                "GLiNER2.5 未安装。请在 backend 目录执行："
                '.venv/bin/python -m pip install "gliner2[local]"'
            ) from exc
        device = _gliner_device()
        if device == "cpu":
            limit_torch_threads()
        model_path = _resolve_gliner_model_path()
        self.extractor = AutoExtractor.from_pretrained(model_path, map_location=device)
        # The default whitespace splitter treats a run of Chinese characters as one
        # word, so entity boundaries could only fall on punctuation.
        self.extractor.set_word_splitter("char")
        self.__class__._extractor = self.extractor

    def detect(self, text: str, custom_specs: Any = None) -> list[EntityItem]:
        if not text:
            return []
        labels = dict(self.labels)
        type_map = dict(self.type_map)
        custom_by_code = {}
        for spec in custom_specs or ():
            code = str(spec.code)
            labels[code] = (
                f"{spec.name}：{spec.definition}"
                + (f"。示例：{'、'.join(spec.examples[:5])}" if spec.examples else "")
            )
            type_map[code.casefold()] = code
            custom_by_code[code] = spec
        kwargs = {
            "include_spans": True,
            "include_confidence": True,
        }
        if len(text) > 1200:
            raw = self.extractor.extract_entities_long(
                text,
                labels,
                chunk_size=self.chunk_size,
                chunk_overlap=64,
                **kwargs,
            )
        else:
            raw = self.extractor.extract_entities(text, labels, **kwargs)
        return self._items_from_result(text, raw, type_map=type_map, custom_by_code=custom_by_code)

    def _items_from_result(
        self,
        text: str,
        raw: dict,
        *,
        type_map: dict[str, str] | None = None,
        custom_by_code: dict[str, Any] | None = None,
    ) -> list[EntityItem]:
        items: list[EntityItem] = []
        entities = (raw or {}).get("entities") or {}
        resolved_types = type_map or self.type_map
        custom_types = custom_by_code or {}
        index = 0
        for label, hits in entities.items():
            entity_type = resolved_types.get(str(label).casefold()) or resolved_types.get(str(label))
            if not entity_type:
                continue
            custom_spec = custom_types.get(entity_type)
            for hit in hits or []:
                span_text = str(hit.get("text") or "")
                start = int(hit.get("start") if hit.get("start") is not None else -1)
                end = int(hit.get("end") if hit.get("end") is not None else -1)
                if start < 0 or end <= start:
                    start = text.find(span_text)
                    end = start + len(span_text) if start >= 0 else -1
                if start < 0 or end <= start:
                    continue
                confidence = float(hit.get("confidence") or hit.get("score") or 1.0)
                if confidence < self.threshold:
                    continue
                index += 1
                items.append(
                    EntityItem(
                        id=f"GLINER_{index:04d}",
                        original_text=text[start:end],
                        redacted_text="",
                        entity_type=entity_type,
                        source="custom-gliner" if custom_spec else self.name,
                        confidence=confidence,
                        start=start,
                        end=end,
                        field_name=custom_spec.name if custom_spec else None,
                        custom_type_id=custom_spec.id if custom_spec else None,
                    )
                )
        return items


def configured_ner_backend() -> str:
    from ...ocr.parse_settings import load_settings

    value = str(
        os.environ.get("SZZZ_NER_BACKEND")
        or os.environ.get("SZZZ_NER")
        or load_settings().ner_engine
    ).strip().lower()
    if value in {"gliner", "gliner2", "gliner2.5", "gliner25"}:
        return "gliner"
    if value in {"ernie", "ernie-medium", "erniemedium"}:
        return "ernie"
    if value in {"ernie-raw", "ernieraw", "ernie-pure"}:
        return "ernie-raw"
    return "raner"


def ner_model_available(backend: str | None = None) -> bool:
    """Return True only when the configured local NER model weights & runtime are actually present."""
    import importlib.util

    chosen = backend or configured_ner_backend()
    if chosen in ("ernie", "ernie-raw"):
        from .ernie_ner import model_dir

        path = model_dir()
        if not ((path / "config.json").is_file() or (path / "span.json").is_file()):
            return False
        return (
            importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("transformers") is not None
        )
    if chosen == "gliner":
        local = _gliner_cache_dir() / "gliner2.5-multi-v1"
        return (
            (local / "config.json").is_file()
            and (local / "model.safetensors").is_file()
            and importlib.util.find_spec("torch") is not None
        )
    return importlib.util.find_spec("modelscope") is not None


def configured_ner_supported_types(*, enable_raner: bool = False) -> set[str]:
    if not enable_raner or not ner_model_available():
        return set()
    backend = configured_ner_backend()
    if backend == "gliner":
        from ...domain.redaction_config import active_custom_types

        return set(GLiNER25Recognizer.type_map.values()) | {
            str(spec.code) for spec in active_custom_types()
        }
    if backend in ("ernie", "ernie-raw"):
        from .ernie_ner import configured_types

        return configured_types()
    return {"PERSON", "ORGANIZATION", "LOCATION"}


class ConfiguredNERRecognizer:
    """One adapter so every document format uses the configured NER backend."""

    def __init__(self, *, enable_raner: bool = False) -> None:
        from ...domain.redaction_config import active_custom_types

        self.backend = configured_ner_backend()
        self.custom_specs = active_custom_types()
        if not enable_raner or not ner_model_available(self.backend):
            self.recognizer = None
        elif self.backend == "gliner":
            self.recognizer: Any = GLiNER25Recognizer()
        elif self.backend in ("ernie", "ernie-raw"):
            from .ernie_ner import ErnieNERRecognizer

            self.recognizer = ErnieNERRecognizer(raw=self.backend == "ernie-raw")
        else:
            self.recognizer = ModelScopeRaNERRecognizer()

    @property
    def enabled(self) -> bool:
        return self.recognizer is not None

    def detect(self, text: str) -> list[EntityItem]:
        if self.recognizer is None:
            return []
        try:
            with _ner_semaphore:
                if self.backend == "gliner":
                    return self.recognizer.detect(text, custom_specs=self.custom_specs)
                return self.recognizer.detect(text)
        except (RuntimeError, ImportError, OSError):
            # Gracefully degrade to QingJiao regex + cross-border ISO rules if local weights are missing.
            self.recognizer = None
            return []

    def supported_types(self) -> set[str]:
        return configured_ner_supported_types(enable_raner=self.enabled)


def _gliner_cache_dir() -> Path:
    return app_root() / ".model_cache" / "huggingface"


def _resolve_gliner_model_path() -> str:
    local = _gliner_cache_dir() / "gliner2.5-multi-v1"
    if (local / "config.json").exists() and (local / "model.safetensors").exists():
        return str(local)
    return GLiNER25Recognizer.model_id


def _gliner_device() -> str:
    configured = str(os.environ.get("SZZZ_GLINER_DEVICE") or "").strip().lower()
    if configured:
        return configured
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    # MPS runs out of memory on long documents (1.5 GB single allocations were
    # seen); opt in with SZZZ_GLINER_DEVICE=mps.
    return "cpu"


def _map_raner_type(entity_type: str) -> str:
    mapping = {
        "PER": "PERSON",
        "ORG": "ORGANIZATION",
        "CORP": "ORGANIZATION",
        "GRP": "ORGANIZATION",
        "LOC": "LOCATION",
        "GPE": "LOCATION",
    }
    return mapping.get(entity_type, entity_type)


def _configure_modelscope_cache() -> Path:
    cache_dir = model_cache_dir()
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MODELSCOPE_CACHE", str(cache_dir))
    return cache_dir


def _resolve_modelscope_model_path(cache_dir: Path, model_id: str) -> str:
    hyphenated = model_id.replace("/", "--")
    candidates = [
        cache_dir / "models" / model_id,
        cache_dir / "models" / hyphenated / "snapshots" / "master",
        cache_dir / "models" / hyphenated,
    ]
    for local_path in candidates:
        if not local_path.is_dir():
            continue
        if any(
            (local_path / name).exists()
            for name in ("configuration.json", "config.json", "pytorch_model.bin")
        ):
            return str(local_path)
    print(
        "首次启用增强识别，正在从国内 ModelScope 下载 RaNER 模型，"
        "下载完成后会缓存在项目的 .model_cache/modelscope 目录。",
        flush=True,
    )
    return model_id


def _disable_max_length_padding(ner_pipeline: Any) -> None:
    """ModelScope pads every input to 512 tokens, so a 40-character block costs
    as much as a full one. Entities and offsets are identical without it."""
    tokenizer = getattr(getattr(ner_pipeline, "preprocessor", None), "nlp_tokenizer", None)
    kwargs = getattr(tokenizer, "tokenize_kwargs", None)
    if isinstance(kwargs, dict):
        kwargs["padding"] = False


def _pack_windows(windows: list[tuple[str, int]], limit: int) -> list[list[tuple[str, int]]]:
    packs: list[list[tuple[str, int]]] = []
    current: list[tuple[str, int]] = []
    size = 0
    for chunk, offset in windows:
        needed = len(chunk) + (1 if current else 0)
        if current and size + needed > limit:
            packs.append(current)
            current, size, needed = [], 0, len(chunk)
        current.append((chunk, offset))
        size += needed
    if current:
        packs.append(current)
    return packs


def _split_text(text: str, max_chunk_size: int) -> list[tuple[str, int]]:
    chunks: list[tuple[str, int]] = []
    if max_chunk_size <= 0:
        return [(text, 0)] if text else []

    for paragraph, offset in _iter_paragraphs(text):
        if len(paragraph) <= max_chunk_size:
            if paragraph:
                chunks.append((paragraph, offset))
            continue
        chunks.extend(_split_long_segment(paragraph, offset, max_chunk_size))

    return chunks


def _is_sequence_length_error(error: RuntimeError) -> bool:
    message = str(error).lower()
    tensor_mismatch = "size of tensor" in message and "must match" in message
    explicit_limit = "sequence length" in message and any(
        marker in message for marker in ("maximum", "max", "too long", "exceed")
    )
    position_overflow = "position" in message and "index out of range" in message
    return tensor_mismatch or explicit_limit or position_overflow


def _overflow_windows(text: str, offset: int) -> list[tuple[str, int]]:
    """Split a tokenizer-expanded chunk while retaining boundary context."""
    middle = len(text) // 2
    radius = max(1, len(text) // 4)
    boundaries = "。！？；.!?;\n"
    nearby = [
        position + 1
        for marker in boundaries
        for position in (text.rfind(marker, max(0, middle - radius), middle + radius),)
        if position >= 0
    ]
    if nearby:
        middle = min(nearby, key=lambda position: abs(position - middle))
    middle = min(len(text) - 1, max(1, middle))
    overlap = min(64, max(1, len(text) // 4))
    left_end = min(len(text) - 1, middle + overlap)
    right_start = max(1, middle - overlap)
    windows = [
        (text[:left_end], offset),
        (text[right_start:], offset + right_start),
    ]
    return [(chunk, start) for chunk, start in windows if 0 < len(chunk) < len(text)]


def _iter_paragraphs(text: str) -> list[tuple[str, int]]:
    paragraphs: list[tuple[str, int]] = []
    start = 0

    for match in re.finditer(r"\n\s*\n+", text):
        end = match.end()
        paragraphs.append((text[start:end], start))
        start = end

    if start < len(text):
        paragraphs.append((text[start:], start))

    return paragraphs


def _split_long_segment(
    text: str, offset: int, max_chunk_size: int
) -> list[tuple[str, int]]:
    chunks: list[tuple[str, int]] = []
    start = 0
    sentence_endings = "。！？；.!?;\n"

    while start < len(text):
        end = min(start + max_chunk_size, len(text))
        if end < len(text):
            boundary = max(text.rfind(mark, start, end) for mark in sentence_endings)
            if boundary > start + max_chunk_size // 2:
                end = boundary + 1

        chunks.append((text[start:end], offset + start))
        start = end

    return chunks
