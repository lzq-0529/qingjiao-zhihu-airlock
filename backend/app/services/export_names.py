"""Names for an export request, independent of saved recognition/output policies."""
from __future__ import annotations

import hashlib
from pathlib import Path

from ..core import storage
from ..domain.redaction_mode import normalize_mode
from ..domain.strategies import safe_output_name
from . import document_service as docs


def export_name(doc, *, redacted: bool, redact_names: bool, actual_name: str = "") -> str:
    """One stable opaque name per document; exporting never mutates its workspace."""
    if type(redact_names) is not bool:
        raise ValueError("文件名脱敏选项必须是布尔值")
    workspace = storage.load_json(doc.workspace_json)
    source = workspace.get("sourceFile") or {}
    mode = str(source.get("redactionMode") or "")
    if not mode:
        mode = str((docs.stored_redaction_map(doc) or {}).get("redaction_mode") or "placeholder")
    if redacted:
        kind = docs.file_kind(doc.name)
        suffix = Path(actual_name).suffix if actual_name else ""
        if not suffix:
            suffix = ".docx" if mode == "word_placeholder" and doc.redacted_text else {
                "pdf": ".pdf", "image": ".pdf", "cad": ".dxf",
                "docx": ".docx", "xlsx": ".xlsx", "pptx": ".pptx",
            }.get(kind, Path(doc.name).suffix.lower() if Path(doc.name).suffix.lower() in {".txt", ".md", ".markdown"} else ".txt")
    else:
        suffix = Path(doc.name).suffix
    if redact_names:
        from ..core.config import is_global_region

        identity = f"{doc.user_id}\0{doc.id}".encode("utf-8")
        prefix = "document_" if is_global_region() else "文档_"
        stem = prefix + hashlib.sha256(identity).hexdigest()[:16]
    else:
        stem = Path(doc.name).stem
    if not redacted:
        return stem + suffix
    return safe_output_name(stem + suffix, normalize_mode(mode), suffix, {"redact_names": False})

