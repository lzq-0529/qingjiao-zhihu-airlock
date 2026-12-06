from __future__ import annotations

import json
import os
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import data_dir


# Set for requests from guests: paid cloud parsers (MinerU, PaddleOCR API) are skipped
# and the local OCR path is used instead.
local_ocr_only: ContextVar[bool] = ContextVar("szzz_local_ocr_only", default=False)

ENGINE_PADDLEOCR = "paddleocr"
ENGINE_PADDLEOCR_API = "paddleocr_api"
ENGINE_MINERU = "mineru"
ENGINE_RAPIDOCR = "rapidocr"
ENGINES = (ENGINE_PADDLEOCR, ENGINE_RAPIDOCR, ENGINE_PADDLEOCR_API, ENGINE_MINERU)
NER_RANER = "raner"
NER_GLINER = "gliner"
NER_ERNIE = "ernie"
NER_ERNIE_RAW = "ernie-raw"
NER_ENGINES = (NER_RANER, NER_GLINER, NER_ERNIE, NER_ERNIE_RAW)
DEFAULT_MINERU_BASE_URL = "https://mineru.net"
DEFAULT_MINERU_MODEL = "vlm"
MINERU_MODELS = ("vlm", "pipeline")
DEFAULT_PADDLEOCR_BASE_URL = "https://paddleocr.aistudio-app.com"
DEFAULT_PADDLEOCR_MODEL = "PaddleOCR-VL-1.6"
PADDLEOCR_MODELS = (
    "PaddleOCR-VL-1.6",
    "PaddleOCR-VL-1.5",
    "PaddleOCR-VL",
    "PP-StructureV3",
    "PP-OCRv6",
    "PP-OCRv5",
)
_MEMORY = Path(":memory:")
_memory_settings: dict[str, Any] = {}


@dataclass
class ParseSettings:
    engine: str = ENGINE_PADDLEOCR
    ner_engine: str = NER_ERNIE
    mineru_token: str = ""
    mineru_base_url: str = DEFAULT_MINERU_BASE_URL
    mineru_model: str = DEFAULT_MINERU_MODEL
    paddleocr_token: str = ""
    paddleocr_base_url: str = DEFAULT_PADDLEOCR_BASE_URL
    paddleocr_model: str = DEFAULT_PADDLEOCR_MODEL


def settings_path() -> Path:
    configured = str(os.environ.get("SZZZ_PARSE_CONFIG") or "").strip()
    if configured:
        return Path(configured)
    return data_dir() / "parse.json"


def _default_ocr_engine(stored_engine: object = None) -> str:
    if str(os.environ.get("SZZZ_EDITION") or "").strip().lower() == "desktop":
        import importlib.util

        normalized = _normalize_engine(stored_engine) if stored_engine else ENGINE_RAPIDOCR
        if normalized == ENGINE_PADDLEOCR and importlib.util.find_spec("paddleocr") is None:
            return ENGINE_RAPIDOCR
        return normalized
    return _normalize_engine(stored_engine or ENGINE_PADDLEOCR)


def load_settings() -> ParseSettings:
    stored = _read_stored()
    env_engine = os.environ.get("SZZZ_PARSE_ENGINE")
    engine = _normalize_engine(env_engine) if env_engine else _default_ocr_engine(stored.get("engine"))
    # The recognizer is always the shipped ELECTRA model; admins cannot change it. The environment
    # variables stay for evaluation scripts and tests that compare engines.
    env_ner = os.environ.get("SZZZ_NER_BACKEND") or os.environ.get("SZZZ_NER")
    return ParseSettings(
        engine=engine,
        ner_engine=_normalize_ner_engine(env_ner) if env_ner else NER_ERNIE,
        mineru_token=str(os.environ.get("MINERU_TOKEN") or stored.get("mineru_token") or "").strip(),
        mineru_base_url=_clean_url(
            os.environ.get("MINERU_BASE_URL") or stored.get("mineru_base_url"),
            DEFAULT_MINERU_BASE_URL,
        ),
        mineru_model=_normalize_mineru_model(os.environ.get("MINERU_MODEL") or stored.get("mineru_model")),
        paddleocr_token=str(
            os.environ.get("PADDLEOCR_ACCESS_TOKEN") or stored.get("paddleocr_token") or ""
        ).strip(),
        paddleocr_base_url=_clean_url(
            os.environ.get("PADDLEOCR_BASE_URL") or stored.get("paddleocr_base_url"),
            DEFAULT_PADDLEOCR_BASE_URL,
        ),
        paddleocr_model=_normalize_paddleocr_model(
            os.environ.get("PADDLEOCR_API_MODEL") or stored.get("paddleocr_model")
        ),
    )


def save_settings(payload: dict[str, Any]) -> ParseSettings:
    stored = _read_stored()
    if "engine" in payload or "ocr_engine" in payload:
        stored["engine"] = _normalize_engine(payload.get("engine") or payload.get("ocr_engine"))
    stored.pop("ner_engine", None)
    _save_secret(stored, payload, "mineru_token")
    _save_secret(stored, payload, "paddleocr_token")
    if "mineru_base_url" in payload:
        stored["mineru_base_url"] = str(payload.get("mineru_base_url") or "").strip()
    if "mineru_model" in payload:
        stored["mineru_model"] = _normalize_mineru_model(payload.get("mineru_model"))
    if "paddleocr_base_url" in payload:
        stored["paddleocr_base_url"] = str(payload.get("paddleocr_base_url") or "").strip()
    if "paddleocr_model" in payload:
        stored["paddleocr_model"] = _normalize_paddleocr_model(payload.get("paddleocr_model"))
    _write_stored(stored)
    return load_settings()


def parse_status() -> dict[str, Any]:
    from ..core import config

    settings = load_settings()
    mineru_ready = bool(settings.mineru_token)
    paddle_ready = bool(settings.paddleocr_token)
    is_global = config.is_global_region()
    return {
        "ocr_engine": settings.engine,
        "ner_engine": settings.ner_engine,
        "ner_locked": True,
        "ner_engines": [
            {
                "id": NER_ERNIE,
                "name": (
                    "RoBERTa-L12 local model (names, organizations, locations and addresses)"
                    if is_global
                    else "ELECTRA 本地模型（人名 / 机构 / 地址 / 职位 / 法规 / 项目等 10 类）"
                ),
                "hint": (
                    "Locally fine-tuned overseas span detection model (accelerated ONNX); place in .model_cache/ernie-ner/intl-roberta-l12-span."
                    if is_global
                    else "本地微调的片段识别模型，可识别嵌套和英文，CPU 上约 0.5 秒 / 千字；模型需放在 .model_cache/ernie-ner。"
                ),
            },
        ],
        "ocr_engines": [
            {
                "id": ENGINE_PADDLEOCR,
                "name": "Local PaddleOCR" if is_global else "本机 PaddleOCR",
                "needs_key": False,
                "hint": (
                    "Lightweight local model, no key needed, moderate accuracy"
                    if is_global
                    else "轻量本地模型，不用填 Key，精度一般"
                ),
            },
            {
                "id": ENGINE_RAPIDOCR,
                "name": "Local RapidOCR (PP-OCRv6, recommended for scans)" if is_global else "本机 RapidOCR（PP-OCRv6，推荐扫描件）",
                "needs_key": False,
                "hint": (
                    "Runs offline and returns per-character coordinates for the most accurate black boxes"
                    if is_global
                    else "离线运行，返回逐字坐标，涂黑位置最准"
                ),
            },
            {
                "id": ENGINE_PADDLEOCR_API,
                "name": "PaddleOCR official API" if is_global else "PaddleOCR 官方 API",
                "needs_key": True,
                "hint": (
                    "Same as the official website; enter an AI Studio access token"
                    if is_global
                    else "官网同款，填写 AI Studio Access Token"
                ),
            },
            {
                "id": ENGINE_MINERU,
                "name": "MinerU official API" if is_global else "MinerU 官方 API",
                "needs_key": True,
                "hint": (
                    "Uses https://mineru.net after an admin configures a token"
                    if is_global
                    else "管理员填写 Token 后走 https://mineru.net"
                ),
            },
        ],
        "mineru_configured": mineru_ready,
        "mineru_base_url": settings.mineru_base_url,
        "mineru_model": settings.mineru_model,
        "paddleocr_configured": paddle_ready,
        "paddleocr_base_url": settings.paddleocr_base_url,
        "paddleocr_model": settings.paddleocr_model,
        "paddleocr_models": list(PADDLEOCR_MODELS),
        "ready": _engine_ready(settings),
    }


def uses_rapidocr() -> bool:
    return load_settings().engine == ENGINE_RAPIDOCR


def uses_mineru() -> bool:
    return not local_ocr_only.get() and load_settings().engine == ENGINE_MINERU


def uses_paddleocr_api() -> bool:
    return not local_ocr_only.get() and load_settings().engine == ENGINE_PADDLEOCR_API


def require_mineru() -> ParseSettings:
    settings = load_settings()
    if settings.engine != ENGINE_MINERU:
        raise RuntimeError("当前文档解析引擎不是 MinerU")
    if not settings.mineru_token:
        raise RuntimeError(
            "管理员已选择 MinerU，但还没有填写 Token。"
            "请到「系统管理」填写 MinerU Token，申请地址：https://mineru.net/apiManage/token"
        )
    return settings


def require_paddleocr_api() -> ParseSettings:
    settings = load_settings()
    if settings.engine != ENGINE_PADDLEOCR_API:
        raise RuntimeError("当前文档解析引擎不是 PaddleOCR 官方 API")
    if not settings.paddleocr_token:
        raise RuntimeError(
            "管理员已选择 PaddleOCR 官方 API，但还没有填写 Access Token。"
            "请到「系统管理」填写，申请地址：https://aistudio.baidu.com/account/accessToken"
        )
    return settings


def _engine_ready(settings: ParseSettings) -> bool:
    if settings.engine == ENGINE_MINERU:
        return bool(settings.mineru_token)
    if settings.engine == ENGINE_PADDLEOCR_API:
        return bool(settings.paddleocr_token)
    return True


def _normalize_engine(value: object) -> str:
    engine = str(value or "").strip().lower().replace("-", "_")
    if engine in {"mineru", "mineru_api"}:
        return ENGINE_MINERU
    if engine in {"rapidocr", "rapid_ocr"}:
        return ENGINE_RAPIDOCR
    if engine in {"paddleocr_api", "paddle_ocr_api", "paddleocrapi", "official", "paddleocr_official"}:
        return ENGINE_PADDLEOCR_API
    return ENGINE_PADDLEOCR


def _normalize_ner_engine(value: object) -> str:
    engine = str(value or "").strip().lower().replace("-", "")
    if engine in {"gliner", "gliner2", "gliner25"}:
        return NER_GLINER
    if engine in {"ernie", "erniemedium"}:
        return NER_ERNIE
    if engine in {"ernieraw", "erniepure"}:
        return NER_ERNIE_RAW
    return NER_RANER


def _normalize_mineru_model(value: object) -> str:
    model = str(value or "").strip()
    if model in MINERU_MODELS:
        return model
    return DEFAULT_MINERU_MODEL


def _normalize_paddleocr_model(value: object) -> str:
    model = str(value or "").strip()
    aliases = {
        "paddleocr-vl-1.6": "PaddleOCR-VL-1.6",
        "paddleocr-vl-1.5": "PaddleOCR-VL-1.5",
        "paddleocr-vl": "PaddleOCR-VL",
        "pp-structurev3": "PP-StructureV3",
        "pp-ocrv6": "PP-OCRv6",
        "pp-ocrv5": "PP-OCRv5",
    }
    return aliases.get(model.lower(), model if model in PADDLEOCR_MODELS else DEFAULT_PADDLEOCR_MODEL)


def _clean_url(value: object, default: str) -> str:
    return str(value or "").strip().rstrip("/") or default


def _save_secret(stored: dict[str, Any], payload: dict[str, Any], key: str) -> None:
    if key not in payload:
        return
    token = str(payload.get(key) or "").strip()
    if token:
        stored[key] = token
    elif payload.get(key) == "":
        stored.pop(key, None)


_PARSE_APP_SETTING_KEY = "parse_settings_json"


def _can_use_app_setting_db(path: Path) -> bool:
    if path == _MEMORY or str(os.environ.get("SZZZ_PARSE_CONFIG") or "").strip():
        return False
    try:
        from ..core import db as db_mod

        return db_mod.SessionLocal is not None
    except Exception:
        return False


def _read_stored() -> dict[str, Any]:
    path = settings_path()
    if path == _MEMORY:
        return dict(_memory_settings)
    if _can_use_app_setting_db(path):
        try:
            from ..core import db as db_mod
            from ..core.orm import AppSetting

            if db_mod.SessionLocal is not None:
                with db_mod.SessionLocal() as session:
                    row = session.get(AppSetting, _PARSE_APP_SETTING_KEY)
                    if row and row.value:
                        parsed = json.loads(row.value)
                        if isinstance(parsed, dict):
                            return parsed
        except Exception:
            pass
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_stored(data: dict[str, Any]) -> None:
    path = settings_path()
    if path == _MEMORY:
        _memory_settings.clear()
        _memory_settings.update(data)
        return
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialized, encoding="utf-8")
    if _can_use_app_setting_db(path):
        try:
            from ..core import db as db_mod
            from ..core.orm import AppSetting

            if db_mod.SessionLocal is not None:
                with db_mod.write_lock():
                    with db_mod.SessionLocal() as session:
                        row = session.get(AppSetting, _PARSE_APP_SETTING_KEY)
                        if row is None:
                            row = AppSetting(key=_PARSE_APP_SETTING_KEY, value=serialized)
                            session.add(row)
                        else:
                            row.value = serialized
                        session.commit()
        except Exception:
            pass
