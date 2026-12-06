from __future__ import annotations

import base64
import binascii
import errno
import hashlib
import json
import mimetypes
import os
import re
import threading
import uuid
from weakref import WeakValueDictionary
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, func, inspect, select, update
from sqlalchemy.orm import Session, load_only, object_session

from ..core import config, storage
from . import engine
from .workbook_view_cache import read_workbook_view
from .pending_document_saves import lock_document
from ..core.auth import new_id
from ..core.db import insert_ignoring_duplicates
from ..core.orm import ChatAttachment, Document, EntityRow, PendingDocumentSave, RedactionMapRow, User
from ..domain.models import EntityItem, RedactionMap
from ..domain.file_formats import SUPPORTED_SUFFIXES, classify_file_kind
from ..domain.user_lexicon import lexicon_for


# Restored files carry the real values back and must never reach the model.
CHAT_SAFE_KINDS = {"redacted", "generated", "attachment"}


def guess_kind_from_name(name: str) -> str:
    lower = name.lower()
    if "还原" in name or "_restored." in lower:
        return "restored"
    if "脱敏" in name or "涂黑" in name or "_redacted." in lower or "_blacked_out." in lower or "_masked." in lower:
        return "redacted"
    return "source"


def file_kind(name: str) -> str:
    return classify_file_kind(name)


def owned_document(db: Session, user_id: str, document_id: str) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.user_id != user_id:
        raise HTTPException(status_code=404, detail="文件不存在")
    return doc


def owned_preview_document(db: Session, user_id: str, document_id: str) -> Document:
    # Preview reads need only the owner and storage key. Do not load the several
    # megabytes of source text/workspace JSON that other document actions need.
    doc = db.scalar(select(Document).options(load_only(Document.id, Document.user_id)).where(
        Document.id == document_id, Document.user_id == user_id,
    ))
    if doc is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    return doc


def ensure_or_owned_document(
    db: Session, user: User, document_id: str, workspace: dict[str, Any] | None = None
) -> tuple[Document, dict[str, int] | None]:
    doc = db.get(Document, document_id)
    if doc is not None:
        if doc.user_id != user.id:
            raise HTTPException(status_code=404, detail="文件不存在")
        return doc, None
    ws = workspace if isinstance(workspace, dict) else {}
    sf = ws.get("sourceFile") if isinstance(ws.get("sourceFile"), dict) else {}
    if not sf.get("scratch"):
        raise HTTPException(status_code=404, detail="文件不存在")
    name = str(ws.get("name") or sf.get("name") or "可编辑原文.txt").strip() or "可编辑原文.txt"
    incoming_kind = str(ws.get("kind") or "").strip()
    source_type = str(sf.get("type") or "")
    kind = "restored" if (incoming_kind == "restored" or source_type == "restore-preview") else "source"
    status = "restored" if kind == "restored" else "uploaded"
    parent_id = str(ws.get("parent_id") or "").strip() or None
    if parent_id == document_id:
        parent_id = None
    if parent_id:
        parent = db.get(Document, parent_id)
        if parent is None or parent.user_id != user.id:
            parent_id = None
    # New editable text is an input document just like an upload. Reserve once,
    # in the same transaction as creation; saves of existing documents are free.
    from ..core.guest import enforce_upload_limits

    trial_usage = enforce_upload_limits(db, user, 0, parent_id=parent_id, kind=kind)
    doc = Document(
        id=document_id,
        user_id=user.id,
        parent_id=parent_id,
        name=name,
        kind=kind,
        status=status,
        mime=mimetypes.guess_type(name)[0] or "text/plain",
        size=0,
    )
    db.add(doc)
    db.flush()
    return doc, trial_usage


def list_documents(db: Session, user_id: str) -> list[dict[str, Any]]:
    # Project only the columns the file list renders. Selecting whole Document
    # rows drags every workspace_json blob through SQLAlchemy and lazy-loads one
    # redaction_maps query per document.
    rows = db.execute(
        select(
            Document.id,
            Document.name,
            Document.kind,
            Document.status,
            Document.parent_id,
            Document.size,
            Document.created_at,
            Document.updated_at,
            func.length(func.coalesce(Document.redacted_text, "")) > 0,
            RedactionMapRow.id.is_not(None),
            func.coalesce(RedactionMapRow.total, 0),
        )
        .outerjoin(RedactionMapRow, RedactionMapRow.document_id == Document.id)
        .where(Document.user_id == user_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
    ).all()
    return [
        {
            "id": row[0],
            "name": row[1],
            "kind": row[2],
            "status": row[3],
            "parent_id": row[4],
            "size": row[5],
            "created_at": row[6].isoformat() if row[6] else "",
            "updated_at": row[7].isoformat() if row[7] else "",
            "has_map": bool(row[9]),
            "entity_count": int(row[10]),
            "chat_safe": row[2] != "restored" and (row[2] in CHAT_SAFE_KINDS or bool(row[8])),
        }
        for row in rows
    ]


def is_chat_ready(doc: Document, brief: dict[str, Any] | None = None) -> bool:
    if doc.kind == "restored":
        return False
    if doc.kind in CHAT_SAFE_KINDS:
        return True
    text = (brief or {}).get("redacted_text") if brief is not None else doc.redacted_text
    return bool(text)


def create_from_upload(
    db: Session,
    user: User,
    filename: str,
    data: bytes,
    *,
    kind: str = "source",
    parent_id: str | None = None,
) -> Document:
    suffix = Path(filename).suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise HTTPException(status_code=400, detail="不支持的文件类型")
    if suffix == ".pdf" and b"%PDF-" not in data[:1024]:
        raise HTTPException(status_code=400, detail="文件内容不是有效的 PDF 文档")
    doc = Document(
        id=new_id(),
        user_id=user.id,
        parent_id=parent_id,
        name=filename,
        kind=kind,
        status="uploaded",
        mime=mimetypes.guess_type(filename)[0] or "application/octet-stream",
        size=len(data),
    )
    db.add(doc)
    db.flush()
    relative = storage.write_bytes(user.id, doc.id, f"original{suffix}", data)
    doc.storage_path = relative
    file_base64 = base64.b64encode(data).decode("ascii")
    try:
        workspace = ingest_bytes(filename, file_base64)
        apply_workspace(db, doc, workspace)
    except Exception:
        storage.remove_document_dir(user.id, doc.id)
        raise
    return doc


def ingest_bytes(filename: str, file_base64: str) -> dict[str, Any]:
    try:
        return _ingest_bytes(filename, file_base64)
    except (RuntimeError, OSError) as error:
        kind = file_kind(filename)
        if kind not in {"docx", "xlsx", "pptx"}: raise
        return {"name":filename, "isDraft":False, "sourceText":"", "redactedText":"", "redactionMap":None,
                "hints":[], "sourceMode":"review", "sourceFile":{"name":filename, "type":kind,
                "originalBase64":file_base64,"parseError":str(error),"redactedBase64":""}}


def _ingest_bytes(filename: str, file_base64: str) -> dict[str, Any]:
    kind = file_kind(filename)
    if kind == "docx":
        payload = engine.read_docx_payload({"filename": filename, "file_base64": file_base64})
        converted_name = payload.get("converted_filename") or filename
        preview_b64 = payload.get("preview_file_base64") or ""
        if converted_name == filename and preview_b64 == file_base64:
            preview_b64 = ""
        return {
            "name": filename,
            "isDraft": False,
            "sourceText": payload.get("source_text") or "",
            "redactedText": "",
            "redactionMap": None,
            "hints": payload.get("redaction_hints") or [],
            "sourceMode": "review" if payload.get("preview_pdf_base64") else "edit",
            "sourceFile": {
                "name": filename,
                "type": "docx",
                "originalBase64": file_base64,
                "previewBase64": preview_b64,
                "previewName": converted_name,
                "previewPdf": payload.get("preview_pdf_base64") or "",
                "previewPdfError": payload.get("preview_pdf_error") or "",
                "redactedName": "",
                "redactedBase64": "",
                "redactedPreviewPdf": "",
                "redactedPreviewPdfError": "",
                "pdfMeta": None,
            },
        }
    if kind == "xlsx":
        payload = engine.read_xlsx_payload({"filename": filename, "file_base64": file_base64})
        converted_name = payload.get("converted_filename") or filename
        preview_b64 = payload.get("preview_file_base64") or ""
        if converted_name == filename and preview_b64 == file_base64:
            preview_b64 = ""
        return {
            "name": filename,
            "isDraft": False,
            "sourceText": payload.get("source_text") or "",
            "redactedText": "",
            "redactionMap": None,
            "hints": payload.get("redaction_hints") or [],
            "sourceMode": "review" if payload.get("workbook") else "edit",
            "sourceFile": {
                "name": filename,
                "type": "xlsx",
                "originalBase64": file_base64,
                "previewBase64": preview_b64,
                "previewName": converted_name,
                "previewHtml": payload.get("preview_html") or "",
                "previewPdf": payload.get("preview_pdf_base64") or "",
                "previewPdfError": payload.get("preview_pdf_error") or "",
                "workbook": payload.get("workbook"),
                "redactedName": "",
                "redactedBase64": "",
                "redactedPreviewHtml": "",
                "redactedPreviewPdf": "",
                "redactedPreviewPdfError": "",
                "redactedWorkbook": None,
                "pdfMeta": None,
            },
        }
    if kind == "pptx":
        payload = engine.pptx_payload({"filename": filename, "file_base64": file_base64})
        converted_name = payload.get("converted_filename") or filename
        preview_b64 = payload.get("preview_file_base64") or ""
        if converted_name == filename and preview_b64 == file_base64:
            preview_b64 = ""
        return {
            "name": filename,
            "isDraft": False,
            "sourceText": payload["source_text"],
            "redactedText": "",
            "redactionMap": None,
            "hints": [],
            "sourceMode": "review",
            "sourceFile": {
                "name": filename,
                "type": "pptx",
                "originalBase64": file_base64,
                "previewBase64": preview_b64,
                "previewName": converted_name,
                "redactedName": "",
                "redactedBase64": "",
                "pdfMeta": None,
            },
        }
    if kind == "image":
        from ..formats.image.image_io import image_pdf
        pdf_bytes, thumb = image_pdf(base64.b64decode(file_base64))
        return {
            "name": filename,
            "isDraft": False,
            "sourceText": f"{filename} 已上传。开启 OCR 后可识别并导出 PDF 脱敏稿。",
            "redactedText": "",
            "redactionMap": None,
            "hints": [],
            "sourceMode": "review",
            "sourceFile": {
                "name": filename,
                "type": "image",
                "originalBase64": file_base64,
                "previewBase64": base64.b64encode(thumb).decode(),
                "previewName": "image.png",
                "ocrPdfBase64": base64.b64encode(pdf_bytes).decode(),
                "redactedName": "",
                "redactedBase64": "",
                "pdfMeta": None,
            },
        }
    if kind == "pdf":
        return {
            "name": filename,
            "isDraft": False,
            "sourceText": f"{filename} 已上传。请点击「识别」开始处理。",
            "redactedText": "",
            "redactionMap": None,
            "hints": [],
            "sourceMode": "review",
            "sourceFile": {
                "name": filename,
                "type": "pdf",
                "originalBase64": file_base64,
                "pdfMeta": None,
                "redactedName": "",
                "redactedBase64": "",
            },
        }
    raw = base64.b64decode(file_base64)
    encodings = ["utf-16"] if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else ["utf-8-sig", "gb18030"]
    text = None
    for encoding in encodings:
        try: text = raw.decode(encoding); break
        except UnicodeDecodeError: pass
    if text is None: raise ValueError("无法识别文本编码，请保存为 UTF-8 后上传。")
    return {
        "name": filename,
        "isDraft": False,
        "sourceText": text,
        "redactedText": "",
        "redactionMap": None,
        "hints": [],
        "sourceMode": "edit",
        "sourceFile": {"name": filename, "type": "text", "pdfMeta": None, "originalBase64": file_base64},
    }


_KEEP_SOURCE_FILE_KEYS = ("highlightVersion",)

# Excel preview HTML and cell grids reach tens of megabytes for a large workbook.
# Inside workspace_json every save re-parsed and rewrote them under SQLite's single
# write lock, starving other requests of connections. They live on disk as JSON and
# to_workbench reads them back. An empty value stays inline as a "cleared" marker.
_VIEW_FILE_NAMES = {
    "previewHtml": "view-preview-html.json",
    "redactedPreviewHtml": "view-redacted-preview-html.json",
    "workbook": "view-workbook.json",
    "redactedWorkbook": "view-redacted-workbook.json",
}
VIEW_KEYS = tuple(_VIEW_FILE_NAMES)
# The workbench renders only the cell grids; the preview HTML stays stored for API clients that ask for it.
GRID_VIEW_KEYS = ("workbook", "redactedWorkbook")

# Blob keys carry whole files as base64. They belong on disk: keeping them in
# workspace_json makes every autosave rewrite a multi-megabyte row and drags the
# same bytes through every query that touches the document table. to_workbench
# reads them back so the API still hands the UI base64.
_DERIVED_BLOB_NAMES = {
    "previewBase64": "blob-preview",
    "previewPdf": "blob-preview.pdf",
    "redactedPreviewPdf": "blob-redacted-preview.pdf",
    "ocrPdfBase64": "blob-ocr.pdf",
    "highlightOriginalBase64": "blob-highlight-original",
    "highlightRedactedBase64": "blob-highlight-redacted",
}
# Exports keep their user-facing filename on disk; the archive endpoint reads them by name.
_NAMED_BLOB_KEYS = {
    "redactedBase64": ("redactedName", "blob-redacted"),
    "restoredBase64": ("restoredName", "blob-restored"),
}
BLOB_KEYS = ("originalBase64", *_NAMED_BLOB_KEYS, *_DERIVED_BLOB_NAMES)


def stored_original(doc: Document) -> Path | None:
    """The uploaded original on disk, if the document still has one."""
    path = _blob_path(doc, {}, "originalBase64")
    return path if path.is_file() else None


def stored_pdf_file(doc: Document) -> Path | None:
    """The stored PDF for a PDF upload, or the derived OCR/preview PDF for an image or Office upload."""
    orig = stored_original(doc)
    if orig is not None and orig.suffix.lower() == ".pdf":
        return orig
    if file_kind(doc.name) == "image":
        ocr_path = _blob_path(doc, {}, "ocrPdfBase64")
        if ocr_path.is_file():
            return ocr_path
    if file_kind(doc.name) in ("docx", "pptx"):
        office_pdf = linked_blob_file(doc, "officeSourcePdf")
        if office_pdf is not None and office_pdf.is_file():
            return office_pdf
    return None


# A stored PDF's (or image OCR PDF's) big blobs travel as same-origin links: binary, cacheable per version, range-readable.
_LINKED_BLOB_KEYS = ("originalBase64", "ocrPdfBase64", "previewPdf", "redactedPreviewPdf", "redactedBase64")
_IMAGE_PDF_BLOB_KEYS = ("ocrPdfBase64", "previewPdf", "redactedPreviewPdf", "redactedBase64")
_OFFICE_PDF_BLOB_KEYS = ("officeSourcePdf", "officeRedactedPdf")


def blob_version(path: Path) -> str:
    if path.name.startswith("cache-office") and path.suffix == ".pdf":
        parts = path.stem.split("-", 2)
        if len(parts) == 3:
            return parts[2]
    stat = path.stat()
    return f"{stat.st_mtime_ns:x}-{stat.st_size:x}"


def _office_source_blob_path(
    doc: Document, source_file: dict[str, Any], key: str, *, verify: bool = True
) -> tuple[Path | None, str]:
    highlight_current = source_file.get("highlightVersion") == "pastel-fill-v2"
    if key == "officeSourcePdf":
        prev = _blob_path(doc, source_file, "previewBase64")
        if prev.is_file():
            return prev, str(source_file.get("previewName") or doc.name)
        orig = _blob_path(doc, source_file, "originalBase64")
        if orig.is_file():
            return orig, doc.name
        if highlight_current:
            hl = _blob_path(doc, source_file, "highlightOriginalBase64")
            if hl.is_file():
                return hl, str(source_file.get("previewName") or doc.name)
        if doc.parent_id:
            parent_dir = storage.document_dir(doc.user_id, doc.parent_id)
            for name in ("blob-preview", f"original{Path(doc.name).suffix}", "blob-highlight-original"):
                cand = parent_dir / name
                if cand.is_file():
                    return cand, doc.name
        return None, doc.name
    if key == "officeRedactedPdf":
        if (file_kind(doc.name) == "docx" and source_file.get("renderedMapRevision") is not None
                and not source_file.get("renderedFileSha256")):
            return None, doc.name
        if (source_file.get("savedReviewRevision") is not None
                and source_file["savedReviewRevision"] != source_file.get("renderedMapRevision")):
            return None, doc.name
        red = _blob_path(doc, source_file, "redactedBase64")
        if red.is_file():
            if verify and source_file.get("renderedFileSha256") and not matches_rendered_bytes(source_file, red.read_bytes()):
                return None, doc.name
            return red, str(source_file.get("redactedName") or doc.name)
        if highlight_current:
            hl = _blob_path(doc, source_file, "highlightRedactedBase64")
            if hl.is_file():
                if (verify and file_kind(doc.name) == "docx" and
                        hashlib.sha256(hl.read_bytes()).hexdigest() != source_file.get("renderedHighlightSha256")):
                    return None, doc.name
                return hl, str(source_file.get("redactedName") or doc.name)
        if doc.parent_id:
            parent_dir = storage.document_dir(doc.user_id, doc.parent_id)
            declared = Path(str(source_file.get("redactedName") or "")).name
            for name in (declared, "blob-redacted", "blob-highlight-redacted"):
                if not name:
                    continue
                cand = parent_dir / name
                if cand.is_file():
                    return cand, str(source_file.get("redactedName") or doc.name)
        return None, doc.name
    return None, doc.name


_preview_locks_guard = threading.Lock()
_preview_locks = WeakValueDictionary()


def _preview_publish_lock(doc, key):
    # The registry retains only locks currently held or referenced by a waiter.
    identity = (doc.user_id, doc.id, key)
    with _preview_locks_guard:
        lock = _preview_locks.get(identity)
        if lock is None:
            lock = threading.Lock()
            _preview_locks[identity] = lock
        return lock


def _preview_file_identity(path):
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def linked_blob_file(doc: Document, key: str) -> Path | None:
    kind = file_kind(doc.name)
    source_file = storage.load_json(doc.workspace_json).get("sourceFile") or {}
    if kind in ("docx", "pptx"):
        if key not in _OFFICE_PDF_BLOB_KEYS:
            return None
        from ..formats.office import office_preview_pdf as office_preview

        if not office_preview.available():
            return None
        src_path, file_name = _office_source_blob_path(doc, source_file, key)
        if src_path is None or not src_path.is_file():
            return None
        ver = f"{blob_version(src_path)}-{office_preview.RENDER_VERSION}"
        cache_pdf = storage.document_file(doc.user_id, doc.id, f"cache-{key}-{ver}.pdf")
        lock = _preview_publish_lock(doc, key)
        try:
            with lock:
                if cache_pdf.is_file():
                    return cache_pdf
                stale = {old: _preview_file_identity(old) for old in cache_pdf.parent.glob(f"cache-{key}-*.pdf")
                         if old != cache_pdf}
            pdf_bytes = office_preview.preview_pdf(src_path.read_bytes(), file_name)
            with lock:
                if ver != f"{blob_version(src_path)}-{office_preview.RENDER_VERSION}":
                    return None
                if cache_pdf.is_file():
                    return cache_pdf
                cache_pdf.parent.mkdir(parents=True, exist_ok=True)
                partial = cache_pdf.with_name(f".{cache_pdf.name}.{uuid.uuid4().hex}.tmp")
                try:
                    partial.write_bytes(pdf_bytes)
                    os.replace(partial, cache_pdf)
                finally:
                    partial.unlink(missing_ok=True)
                for old, identity in stale.items():
                    if identity is None or _preview_file_identity(old) != identity:
                        continue
                    old.unlink(missing_ok=True)
        except Exception:
            return None
        return cache_pdf
    if kind == "pdf":
        if key not in _LINKED_BLOB_KEYS:
            return None
    elif kind == "image":
        if key not in _IMAGE_PDF_BLOB_KEYS:
            return None
    else:
        return None
    path = _blob_path(doc, source_file, key)
    return path if path.is_file() else None


def _is_ultra_large_docx(doc: Document) -> bool:
    return file_kind(getattr(doc, "name", "") or "") == "docx" and len(getattr(doc, "source_text", "") or "") > 500_000


def _blob_links(doc: Document, source_file: dict[str, Any]) -> dict[str, str]:
    kind = file_kind(doc.name)
    if kind in ("docx", "pptx"):
        if _is_ultra_large_docx(doc):
            return {}
        from ..formats.office import office_preview_pdf as office_preview

        if not office_preview.available():
            return {}
        links = {}
        for key in _OFFICE_PDF_BLOB_KEYS:
            src_path, _ = _office_source_blob_path(doc, source_file, key, verify=False)
            if src_path is not None and src_path.is_file():
                links[key] = f"/api/documents/{doc.id}/blob/{key}?v={blob_version(src_path)}-{office_preview.RENDER_VERSION}"
        return links
    if kind == "pdf":
        keys = _LINKED_BLOB_KEYS
    elif kind == "image":
        keys = _IMAGE_PDF_BLOB_KEYS
    else:
        return {}
    links = {}
    for key in keys:
        path = _blob_path(doc, source_file, key)
        if path.is_file():
            links[key] = f"/api/documents/{doc.id}/blob/{key}?v={blob_version(path)}"
    return links


def _blob_path(doc: Document, source_file: dict[str, Any], key: str) -> Path:
    if key == "originalBase64":
        if doc.storage_path:
            return storage.resolve_file(doc.storage_path)
        return storage.document_file(
            doc.user_id, doc.id, f"original{Path(doc.name).suffix or '.bin'}"
        )
    if key in _NAMED_BLOB_KEYS:
        name_key, fallback = _NAMED_BLOB_KEYS[key]
        declared = Path(str(source_file.get(name_key) or "")).name
        return storage.document_file(doc.user_id, doc.id, declared or fallback)
    return storage.document_file(doc.user_id, doc.id, _DERIVED_BLOB_NAMES[key])


def _storage_error(exc: OSError) -> HTTPException:
    if exc.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}:
        return HTTPException(507, "存储空间不足，文件尚未保存。请释放空间后重试保存。")
    return HTTPException(503, "文件写入失败，请检查存储位置后重试保存。")


def _review_choices(mapping: dict, *, propagated_from: dict | None = None) -> tuple:
    # The engine may reproject layout, renumber IDs or re-detect automatic entries
    # without changing the user's revision. Compare just the reviewed decisions.
    original_spans = {}
    for row in (propagated_from or {}).get("items") or []:
        if isinstance(row, dict) and row.get("id"):
            identity = (row["id"], row.get("redacted_text"), row.get("entity_type"))
            original_spans.setdefault(identity, set()).add((row.get("start"), row.get("end")))
    choices = []
    for group in ("items", "exclusions", "regions", "region_exclusions"):
        for item in mapping.get(group) or []:
            if not isinstance(item, dict):
                continue
            if group in {"items", "regions"} and not (
                str(item.get("source") or "").startswith("manual") or item.get("user_modified")
                or (item.get("confirmed") and item.get("source") not in {"blacklist", "custom-example"})
            ):
                continue
            # Re-recognition copies a protected row's ID to its other occurrences.
            # Only the engine may add these spans without advancing the review.
            if group == "items" and original_spans:
                identity = (item.get("id"), item.get("redacted_text"), item.get("entity_type"))
                if identity in original_spans and (item.get("start"), item.get("end")) not in original_spans[identity]:
                    continue
            if group in {"regions", "region_exclusions"}:
                identity = [item.get("page"), item.get("bbox"), item.get("action") or "black_box"]
            else:
                identity = [item.get("start"), item.get("end"), item.get("redacted_text")]
            choices.append(json.dumps([group, identity, item.get("entity_type"), item.get("custom_type_id")],
                                      sort_keys=True, ensure_ascii=False))
    return (sorted(choices), sorted(mapping.get("locked_types") or []))


def _word_render_inputs(mapping: dict, source_text: str) -> tuple:
    # docx_io writes text, scrubs package metadata and applies confirmed regions
    # to embedded media. Per-item output strategies can be selected by ID or text.
    entries = []
    for item in mapping.get("items") or []:
        if not isinstance(item, dict):
            continue
        start, end = item.get("start"), item.get("end")
        original = item.get("original_text")
        if original is None and isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(source_text):
            original = source_text[start:end]
        entries.append((original, *(item.get(key) for key in (
            "id", "start", "end", "entity_type", "redacted_text", "rendered_text", "output_mode"
        ))))
    regions = [
        tuple(region.get(key) for key in (
            "page", "bbox", "page_width", "page_height", "coordinate_space", "action", "recognized_text"
        ))
        for region in mapping.get("regions") or []
        if isinstance(region, dict) and region.get("confirmed") and not region.get("redaction_disabled")
    ]
    return (entries, regions, mapping.get("redaction_mode") or "placeholder", mapping.get("output_policy") or {})


def matches_rendered_bytes(source_file: dict, data: bytes) -> bool:
    digest = source_file.get("renderedFileSha256")
    return bool(digest and digest == hashlib.sha256(data).hexdigest())


def _externalize_blobs(doc: Document, source_file: dict[str, Any], incoming_file: dict[str, Any],
                       previous_file: dict[str, Any], *, from_renderer: bool = False, word_map_changed: bool = False) -> None:
    """Move base64 out of the workspace onto disk. Mutates source_file in place."""
    for key in BLOB_KEYS:
        declared = key in source_file
        raw = source_file.pop(key, None)
        if raw:
            try:
                path = _blob_path(doc, source_file, key)
                path.parent.mkdir(parents=True, exist_ok=True)
                decoded = base64.b64decode(b"".join(raw.encode("ascii").split()), validate=True)
                storage.write_path(path, decoded)
                if key == "redactedBase64":
                    digest = hashlib.sha256(decoded).hexdigest()
                    if not from_renderer and digest == previous_file.get("renderedFileSha256"):
                        # An older UI can echo the previous bytes alongside a newer map.
                        # Preserve their known revision; export regenerates if necessary.
                        source_file["renderedMapRevision"] = -1 if word_map_changed else previous_file.get("renderedMapRevision")
                    elif not from_renderer and file_kind(doc.name) == "docx":
                        # A client file is not proof that the engine applied its submitted map.
                        source_file["renderedMapRevision"] = -1
                    source_file["renderedFileSha256"] = digest
                    if digest != previous_file.get("renderedFileSha256"):
                        source_file.pop("renderedHighlightSha256", None)
                if key == "highlightRedactedBase64" and file_kind(doc.name) == "docx":
                    digest = hashlib.sha256(decoded).hexdigest()
                    if from_renderer or digest == source_file.get("renderedHighlightSha256"):
                        source_file["renderedHighlightSha256"] = digest
                    else:
                        source_file.pop("renderedHighlightSha256", None)
            except OSError as exc:
                raise _storage_error(exc) from exc
            except (binascii.Error, AttributeError, UnicodeError) as exc:
                raise HTTPException(400, "文件内容编码无效，无法保存。") from exc
            if key == "originalBase64" and not doc.storage_path:
                doc.storage_path = str(path.relative_to(config.files_dir()))
            continue
        if key in incoming_file:
            # An explicitly emptied blob clears the stored bytes; a key the client
            # simply omitted leaves them alone.
            try:
                _blob_path(doc, source_file, key).unlink(missing_ok=True)
                if key == "redactedBase64":
                    source_file.pop("renderedFileSha256", None)
                if key == "highlightRedactedBase64":
                    source_file.pop("renderedHighlightSha256", None)
            except OSError as exc:
                raise _storage_error(exc) from exc
        if declared:
            # Keep the "this slot is empty" marker the UI expects; only the bytes move out.
            source_file[key] = ""


def _has_blob(doc: Document, source_file: dict[str, Any], key: str) -> bool:
    if source_file.get(key):
        return True
    try:
        return _blob_path(doc, source_file, key).is_file()
    except Exception:
        return False


def _inline_blobs(doc: Document, source_file: dict[str, Any]) -> None:
    for key in BLOB_KEYS:
        if key in source_file:
            continue
        try:
            path = _blob_path(doc, source_file, key)
            if not path.is_file():
                continue
            data = path.read_bytes()
            if key == "redactedBase64" and source_file.get("renderedFileSha256") and not matches_rendered_bytes(source_file, data):
                continue
            if key == "highlightRedactedBase64" and file_kind(doc.name) == "docx" and (
                    hashlib.sha256(data).hexdigest() != source_file.get("renderedHighlightSha256")):
                continue
            source_file[key] = base64.b64encode(data).decode("ascii")
        except Exception:
            continue


def _view_path(doc: Document, key: str) -> Path:
    return storage.document_file(doc.user_id, doc.id, _VIEW_FILE_NAMES[key])


def _snapshot_path(doc: Document) -> Path:
    return storage.document_file(doc.user_id, doc.id, "recognition-snapshot.json")


def _externalize_snapshot(doc: Document, workspace: dict[str, Any]) -> None:
    """Move recognitionSnapshot out of workspace_json onto disk."""
    if "recognitionSnapshot" not in workspace:
        return
    snapshot = workspace.pop("recognitionSnapshot", None)
    path = _snapshot_path(doc)
    try:
        if isinstance(snapshot, dict) and snapshot:
            data = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            if not (path.is_file() and path.read_bytes() == data):
                storage.write_path(path, data)
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        raise _storage_error(exc) from exc


def _sheet_width(sheet: dict[str, Any]) -> int:
    width = len(sheet.get("columns") or [])
    for row in sheet.get("rows") or []:
        if not isinstance(row, dict):
            continue
        for cell in row.get("cells") or []:
            if not isinstance(cell, dict):
                continue
            try:
                end = int(cell.get("c") or 0) + int(cell.get("colspan") or 1)
            except (TypeError, ValueError):
                continue
            width = max(width, end)
    return width


def _as_char_offset(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _sheet_char_range(sheet: dict[str, Any]) -> tuple[int, int]:
    """Character span of one sheet. Stored start/end win; older grids use cell offsets."""
    start = _as_char_offset(sheet.get("start"))
    end = _as_char_offset(sheet.get("end"))
    if start is not None and end is not None and end >= start:
        return start, end
    lo: int | None = None
    hi: int | None = None
    for row in sheet.get("rows") or []:
        if not isinstance(row, dict):
            continue
        for cell in row.get("cells") or []:
            if not isinstance(cell, dict):
                continue
            cell_start = _as_char_offset(cell.get("start"))
            cell_end = _as_char_offset(cell.get("end"))
            if cell_start is None or cell_end is None:
                continue
            lo = cell_start if lo is None else min(lo, cell_start)
            hi = cell_end if hi is None else max(hi, cell_end)
    if lo is None or hi is None:
        return 0, 0
    return lo, hi


def _sheet_with_range(sheet: dict[str, Any], start: int, end: int) -> dict[str, Any]:
    if sheet.get("start") == start and sheet.get("end") == end:
        return sheet
    return {**sheet, "start": start, "end": end}


def project_workbook(value: Any, sheet: int | None) -> Any:
    """Sheet catalog, or one sheet plus every sheet's name and character range.

    A partial echo must not be written back over the stored grid.
    """
    if not isinstance(value, dict):
        return value
    if value.get("partial") and sheet is None and value.get("sheetNames") and value.get("ranges"):
        return value
    sheets = value.get("sheets")
    if not isinstance(sheets, list):
        return value
    names: list[str] = []
    ranges: list[dict[str, Any]] = []
    for index, item in enumerate(sheets):
        if not isinstance(item, dict):
            item = {}
        name = str(item.get("name") or "")
        start, end = _sheet_char_range(item)
        names.append(name)
        ranges.append(
            {
                "index": index,
                "name": name,
                "start": start,
                "end": end,
                "rowCount": len(item.get("rows") or []),
                "columnCount": _sheet_width(item),
            }
        )
    catalog = {
        "sheetCount": len(sheets),
        "partial": True,
        "sheetNames": names,
        "ranges": ranges,
        **({"styleVersion": value["styleVersion"]} if value.get("styleVersion") is not None else {}),
    }
    if sheet is None:
        return {
            **catalog,
            "sheets": [
                {
                    "index": spec["index"],
                    "name": spec["name"],
                    "start": spec["start"],
                    "end": spec["end"],
                    "rowCount": spec["rowCount"],
                    "columnCount": spec["columnCount"],
                }
                for spec in ranges
            ],
        }
    # bool is a subclass of int; True would otherwise select sheet 1.
    if isinstance(sheet, bool) or not isinstance(sheet, int) or sheet < 0 or sheet >= len(sheets) or not isinstance(sheets[sheet], dict):
        raise ValueError("工作表序号超出范围")
    chosen = sheets[sheet]
    start, end = _sheet_char_range(chosen)
    return {
        **catalog,
        "sheetIndex": sheet,
        "activeSheet": sheet,
        "sheets": [_sheet_with_range(chosen, start, end)],
    }


def _externalize_views(doc: Document, source_file: dict[str, Any], incoming_file: dict[str, Any]) -> None:
    """Move Excel preview HTML and cell grids onto disk. Mutates source_file in place."""
    for key in VIEW_KEYS:
        path = _view_path(doc, key)
        value = source_file.get(key)
        if key in {"workbook", "redactedWorkbook"} and isinstance(value, dict) and value.get("partial"):
            # The client echoed a catalog or one sheet. Keep the full grid on disk.
            source_file.pop(key, None)
            continue
        if value:
            data = json.dumps(value, ensure_ascii=False).encode("utf-8")
            try:
                if not (path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    # Readers may open the file mid-save; they must see the old or the new grid, never half.
                    partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
                    partial.write_bytes(data)
                    os.replace(partial, path)
            except Exception:
                # Keep the value inline rather than lose it.
                continue
            source_file.pop(key, None)
        elif key in incoming_file:
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass


def _maybe_refresh_stale_workbook(doc: Document, key: str, path: Path, value: Any) -> Any:
    """Rebuild pre-v2 cached workbooks once so old uploads get accurate original styles."""
    if key != "workbook" or not isinstance(value, dict):
        return value
    from ..formats.xlsx.xlsx_io import WORKBOOK_STYLE_VERSION, extract_xlsx_workbook

    if int(value.get("styleVersion") or 0) >= WORKBOOK_STYLE_VERSION:
        return value
    if file_kind(getattr(doc, "name", "") or "") != "xlsx":
        return value
    try:
        original = stored_original(doc)
    except Exception:
        return value
    if original is None or not original.is_file():
        return value
    try:
        rebuilt = extract_xlsx_workbook(original)
        if not isinstance(rebuilt, dict) or not rebuilt.get("sheets"):
            return value
        data = json.dumps(rebuilt, ensure_ascii=False).encode("utf-8")
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        partial.write_bytes(data)
        os.replace(partial, path)
        return rebuilt
    except Exception:
        return value


def _inline_views(
    doc: Document,
    source_file: dict[str, Any],
    keys: Iterable[str],
    *,
    sheet: int | None = None,
) -> None:
    wanted = set(keys)
    for key in VIEW_KEYS:
        if key not in wanted:
            # Rows saved before views moved to disk still carry them inline.
            if source_file.get(key):
                del source_file[key]
            continue
        if key not in source_file:
            try:
                if key in GRID_VIEW_KEYS:
                    view_path = _view_path(doc, key)
                    loaded = read_workbook_view(view_path, sheet, project_workbook)
                    refreshed = _maybe_refresh_stale_workbook(doc, key, view_path, loaded)
                    source_file[key] = (
                        read_workbook_view(view_path, sheet, project_workbook)
                        if refreshed is not loaded
                        else loaded
                    )
                    continue
                source_file[key] = json.loads(_view_path(doc, key).read_bytes())
            except (OSError, json.JSONDecodeError):
                continue
        if key in {"workbook", "redactedWorkbook"}:
            source_file[key] = project_workbook(source_file.get(key), sheet)


def workbook_sheet(doc: Document, sheet: int, keys: Iterable[str]) -> dict[str, Any]:
    """Only preview grids: no source text, entity maps, HTML or file base64."""
    keys = tuple(keys)
    if not keys or any(key not in GRID_VIEW_KEYS for key in keys):
        raise ValueError("工作表预览类型无效")
    source_file = {}
    if any(not _view_path(doc, key).is_file() for key in keys):
        # Compatibility for old workspaces whose grids have not moved to disk.
        stored = storage.load_json(doc.workspace_json).get("sourceFile") or {}
        source_file = {key: stored[key] for key in keys if key in stored}
    _inline_views(doc, source_file, keys, sheet=sheet)
    if any(not isinstance(source_file.get(key), dict) for key in keys):
        raise HTTPException(status_code=409, detail="工作表预览暂不可用，请重试")
    return {"sourceFile": source_file}


def parse_view_keys(raw: str) -> tuple[str, ...]:
    """`all`, `none`, or a comma-separated list of view keys, as given in a query string."""
    value = str(raw or "").strip()
    if value == "all":
        return VIEW_KEYS
    requested = {part.strip() for part in value.split(",")}
    return tuple(key for key in VIEW_KEYS if key in requested)


def apply_workspace(db: Session, doc: Document, workspace: dict[str, Any], *,
                    validate_map_tokens: bool = False, from_renderer: bool = False) -> None:
    state = inspect(doc)
    if state.persistent and not state.attrs.storage_path.history.has_changes():
        with db.no_autoflush:
            db.execute(update(Document).where(Document.id == doc.id, Document.user_id == doc.user_id)
                       .values(storage_path=Document.storage_path).execution_options(synchronize_session=False))
        # Read the winner's workspace and review after obtaining the writer lock.
        if not state.attrs.workspace_json.history.has_changes():
            db.refresh(doc, ["workspace_json"])
        if doc.redaction_map is not None and not db.is_modified(doc.redaction_map):
            db.refresh(doc.redaction_map)
        elif doc.redaction_map is None:
            db.expire(doc, ["redaction_map"])
    previous = storage.load_json(doc.workspace_json)
    incoming_map_raw = workspace.get("redactionMap") or workspace.get("redaction_map")
    word_map_changed = False
    if isinstance(incoming_map_raw, dict) and doc.redaction_map and doc.redaction_map.payload_json:
        try:
            existing_payload = json.loads(doc.redaction_map.payload_json)
            if isinstance(existing_payload, dict):
                existing_rev = int(existing_payload.get("review_revision") or 0)
                incoming_rev = int(incoming_map_raw.get("review_revision") or 0)
                existing_digest = existing_payload.get("source_digest")
                incoming_digest = incoming_map_raw.get("source_digest")
                same_digest = not existing_digest or not incoming_digest or existing_digest == incoming_digest
                if not same_digest and file_kind(doc.name) == "docx" and (validate_map_tokens or existing_rev > incoming_rev):
                    raise HTTPException(409, "当前复核与已保存的 Word 原件版本不一致，请重新打开文件。")
                if same_digest and existing_rev > incoming_rev:
                    return
                if same_digest and existing_rev == incoming_rev and incoming_rev > 0:
                    submitted = _review_choices(incoming_map_raw, propagated_from=existing_payload if from_renderer else None)
                    if _review_choices(existing_payload) != submitted:
                        raise HTTPException(409, "同一版本已有其他人工复核修改，请重新打开文件核对后再保存。")
                if file_kind(doc.name) == "docx" and existing_rev == incoming_rev:
                    word_map_changed = _word_render_inputs(existing_payload, doc.source_text or "") != _word_render_inputs(
                        incoming_map_raw, str(workspace.get("sourceText", doc.source_text or ""))
                    )
        except (ValueError, TypeError):
            pass
    incoming_file = workspace.get("sourceFile") if isinstance(workspace.get("sourceFile"), dict) else {}
    if validate_map_tokens and file_kind(doc.name) == "docx" and doc.storage_path and "originalBase64" in incoming_file:
        incoming_file = {key: value for key, value in incoming_file.items() if key != "originalBase64"}
    previous_file = previous.get("sourceFile") if isinstance(previous.get("sourceFile"), dict) else {}
    merged_file = {**previous_file, **incoming_file}
    merged_file.pop("savedReviewRevision", None)
    if isinstance(incoming_map_raw, dict):
        merged_file["savedReviewRevision"] = int(incoming_map_raw.get("review_revision") or 0)
    elif previous_file.get("savedReviewRevision") is not None:
        merged_file["savedReviewRevision"] = previous_file["savedReviewRevision"]
    # Only a successful write can associate new bytes with a review revision.
    for key in ("renderedFileSha256", "renderedHighlightSha256"):
        merged_file.pop(key, None)
        if previous_file.get(key):
            merged_file[key] = previous_file[key]
    if not incoming_file.get("redactedBase64"):
        if incoming_file.get("renderedMapRevision") != -1:
            merged_file["renderedMapRevision"] = -1 if word_map_changed else previous_file.get("renderedMapRevision")
        if incoming_file.get("redactedName") != previous_file.get("redactedName") and "redactedName" in incoming_file:
            merged_file.pop("renderedFileSha256", None)
            merged_file["renderedMapRevision"] = -1
    # A link names the blob version of the response that carried it; never store one.
    merged_file.pop("blobUrls", None)
    merged_file.pop("storagePath", None)
    for key in _KEEP_SOURCE_FILE_KEYS:
        if key not in incoming_file and previous_file.get(key):
            merged_file[key] = previous_file[key]
    _externalize_views(doc, merged_file, incoming_file)
    workspace = {**previous, **workspace, "sourceFile": merged_file}
    _externalize_snapshot(doc, workspace)
    doc.source_text = str(workspace.get("sourceText", workspace.get("source_text", doc.source_text or "")))
    doc.redacted_text = str(workspace.get("redactedText", workspace.get("redacted_text", doc.redacted_text or "")))
    if workspace.get("name"):
        doc.name = str(workspace["name"])
    redaction_map = workspace.pop("redactionMap", None) or workspace.pop("redaction_map", None)
    parent_id = str(workspace.get("parent_id") or "").strip()
    if parent_id and parent_id != doc.id:
        parent = db.get(Document, parent_id)
        if parent is not None and parent.user_id == doc.user_id:
            doc.parent_id = parent_id
    incoming_kind = str(workspace.get("kind") or "").strip()
    source_type = str((workspace.get("sourceFile") or {}).get("type") or "")
    if incoming_kind == "restored" or source_type == "restore-preview":
        doc.kind = "restored"
        doc.status = "restored"
    elif incoming_kind in {"generated", "attachment"}:
        doc.kind = incoming_kind
    if redaction_map:
        persist_map(db, doc, redaction_map, validate_tokens=validate_map_tokens)
        if doc.kind != "restored":
            doc.status = "redacted"
            if doc.kind == "source":
                doc.kind = "redacted"
    source_file = workspace.get("sourceFile") or {}
    _externalize_blobs(doc, source_file, incoming_file, previous_file, from_renderer=from_renderer,
                       word_map_changed=word_map_changed)
    if (
        source_file.get("scratch")
        and file_kind(doc.name) == "text"
        and not incoming_file.get("originalBase64")
        and not incoming_file.get("restoredBase64")
    ):
        text_body = (
            (doc.redacted_text or doc.source_text or "")
            if doc.kind == "restored"
            else (doc.source_text or "")
        )
        suffix = Path(doc.name).suffix or ".txt"
        raw_bytes = text_body.encode("utf-8")
        doc.storage_path = storage.write_bytes(doc.user_id, doc.id, f"original{suffix}", raw_bytes)
        doc.size = len(raw_bytes)
    workspace["sourceFile"] = source_file
    workspace["id"] = doc.id
    workspace["kind"] = doc.kind
    workspace["isDraft"] = False
    doc.workspace_json = storage.dump_json(workspace)
    db.flush()


def _link_or_copy(src: Path | None, dst: Path) -> bool:
    if src is None or not src.is_file():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if dst.samefile(src):
                return True
        except OSError:
            pass
        dst.unlink(missing_ok=True)
    try:
        os.link(src, dst)
        return True
    except OSError:
        import shutil

        shutil.copy2(src, dst)
        return True


def restore_from_parent(
    db: Session, user: User, parent_doc: Document, workspace: dict[str, Any]
) -> Document:
    parent_ws = storage.load_json(parent_doc.workspace_json)
    parent_sf = parent_ws.get("sourceFile") or {}
    parent_kind = file_kind(parent_doc.name)
    incoming_sf = (
        dict(workspace.get("sourceFile"))
        if isinstance(workspace.get("sourceFile"), dict)
        else {}
    )
    restored_name = str(
        workspace.get("name")
        or incoming_sf.get("restoredName")
        or incoming_sf.get("name")
        or f"{Path(parent_doc.name).stem}_还原{Path(parent_doc.name).suffix or '.txt'}"
    )
    existing = None
    for candidate in db.scalars(
        select(Document)
        .where(
            Document.user_id == user.id,
            Document.parent_id == parent_doc.id,
            Document.kind == "restored",
        )
        .order_by(Document.updated_at.desc())
    ).all():
        cand_sf = (storage.load_json(candidate.workspace_json).get("sourceFile") or {})
        if not cand_sf.get("scratch"):
            existing = candidate
            break

    if existing is not None:
        doc = existing
        doc.name = restored_name
    else:
        doc = Document(
            id=new_id(),
            user_id=user.id,
            parent_id=parent_doc.id,
            name=restored_name,
            kind="restored",
            status="restored",
            mime=mimetypes.guess_type(restored_name)[0] or parent_doc.mime or "application/octet-stream",
            size=parent_doc.size,
        )
        db.add(doc)
        db.flush()

    if parent_kind in ("docx", "pptx"):
        incoming_sf.setdefault("highlightVersion", parent_sf.get("highlightVersion") or "pastel-fill-v2")
    clean_ws = {
        **workspace,
        "id": doc.id,
        "name": restored_name,
        "kind": "restored",
        "parent_id": parent_doc.id,
        "sourceMode": "review",
        "sourceFile": {
            key: val
            for key, val in incoming_sf.items()
            if key not in BLOB_KEYS and key not in VIEW_KEYS
        },
    }
    apply_workspace(db, doc, clean_ws)

    parent_dir = storage.document_dir(user.id, parent_doc.id)
    target_dir = storage.document_dir(user.id, doc.id)
    target_sf = (storage.load_json(doc.workspace_json).get("sourceFile") or {})
    suffix = Path(restored_name).suffix or Path(parent_doc.name).suffix or ".bin"

    if parent_kind == "image":
        ocr_src = _blob_path(parent_doc, parent_sf, "ocrPdfBase64")
        orig_src = ocr_src if ocr_src.is_file() else stored_original(parent_doc)
        orig_dst = target_dir / "original.pdf"
        if _link_or_copy(orig_src, orig_dst):
            doc.storage_path = str(orig_dst.relative_to(config.files_dir()))
            doc.size = orig_dst.stat().st_size
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "redactedPreviewPdf"))
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "restoredBase64"))
        red_src = _blob_path(parent_doc, parent_sf, "redactedPreviewPdf")
        if not red_src.is_file():
            red_src = _blob_path(parent_doc, parent_sf, "redactedBase64")
        if not red_src.is_file():
            red_src = orig_src
        if red_src and red_src.is_file():
            _link_or_copy(red_src, _blob_path(doc, target_sf, "previewPdf"))
            _link_or_copy(red_src, _blob_path(doc, target_sf, "redactedBase64"))
    elif parent_kind == "pdf":
        orig_src = stored_pdf_file(parent_doc)
        orig_dst = target_dir / "original.pdf"
        if _link_or_copy(orig_src, orig_dst):
            doc.storage_path = str(orig_dst.relative_to(config.files_dir()))
            doc.size = orig_dst.stat().st_size
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "redactedPreviewPdf"))
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "restoredBase64"))
        red_src = _blob_path(parent_doc, parent_sf, "redactedPreviewPdf")
        if not red_src.is_file():
            red_src = _blob_path(parent_doc, parent_sf, "redactedBase64")
        if not red_src.is_file():
            red_src = orig_src
        if red_src and red_src.is_file():
            _link_or_copy(red_src, _blob_path(doc, target_sf, "previewPdf"))
            _link_or_copy(red_src, _blob_path(doc, target_sf, "redactedBase64"))
    elif parent_kind in ("docx", "pptx"):
        prev_src = _blob_path(parent_doc, parent_sf, "previewBase64")
        orig_src = prev_src if prev_src.is_file() else stored_original(parent_doc)
        orig_dst = target_dir / f"original{suffix}"
        if _link_or_copy(orig_src, orig_dst):
            doc.storage_path = str(orig_dst.relative_to(config.files_dir()))
            doc.size = orig_dst.stat().st_size
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "restoredBase64"))
        _link_or_copy(
            _blob_path(parent_doc, parent_sf, "highlightOriginalBase64"),
            _blob_path(doc, target_sf, "highlightOriginalBase64"),
        )
        _link_or_copy(
            _blob_path(parent_doc, parent_sf, "highlightRedactedBase64"),
            _blob_path(doc, target_sf, "highlightRedactedBase64"),
        )
        red_src = _blob_path(parent_doc, parent_sf, "redactedBase64")
        if red_src.is_file():
            _link_or_copy(red_src, _blob_path(doc, target_sf, "redactedBase64"))
        if parent_dir.is_dir():
            for cached_pdf in parent_dir.glob("cache-office*.pdf"):
                _link_or_copy(cached_pdf, target_dir / cached_pdf.name)
    elif parent_kind == "xlsx":
        orig_src = stored_original(parent_doc)
        orig_dst = target_dir / f"original{suffix}"
        if _link_or_copy(orig_src, orig_dst):
            doc.storage_path = str(orig_dst.relative_to(config.files_dir()))
            doc.size = orig_dst.stat().st_size
            _link_or_copy(orig_src, _blob_path(doc, target_sf, "restoredBase64"))
        red_src = _blob_path(parent_doc, parent_sf, "redactedBase64")
        if red_src.is_file():
            _link_or_copy(red_src, _blob_path(doc, target_sf, "redactedBase64"))
        wb_src = _view_path(parent_doc, "workbook")
        if wb_src.is_file():
            _link_or_copy(wb_src, _view_path(doc, "workbook"))
            _link_or_copy(wb_src, _view_path(doc, "redactedWorkbook"))
    else:
        orig_src = stored_original(parent_doc)
        orig_dst = target_dir / f"original{suffix}"
        if _link_or_copy(orig_src, orig_dst):
            doc.storage_path = str(orig_dst.relative_to(config.files_dir()))
            doc.size = orig_dst.stat().st_size
        else:
            text_bytes = (doc.redacted_text or parent_doc.source_text or "").encode("utf-8")
            doc.storage_path = storage.write_bytes(user.id, doc.id, f"original{suffix}", text_bytes)
            doc.size = len(text_bytes)

    db.flush()
    return doc


def _is_placeholder_token(token: str) -> bool:
    t = str(token or "").strip()
    return (t.startswith("{{") and t.endswith("}}")) or (t.startswith("【") and t.endswith("】"))


def _compact_map_for_storage(source_text: str, redaction_map: dict[str, Any]) -> dict[str, Any]:
    """Plan C: keep original_text in the global UserLexicon; per-document items store lightweight
    offsets, token references, and review state without duplicating original_text when recoverable."""
    raw_items = redaction_map.get("items")
    if not isinstance(raw_items, list):
        return redaction_map
    src = str(source_text or "")
    src_len = len(src)
    compact_items: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        entry = {k: v for k, v in item.items() if not (k in {"role", "field_name", "custom_type_id"} and v is None)}
        start = entry.get("start")
        end = entry.get("end")
        orig = str(entry.get("original_text") or "")
        token = str(entry.get("redacted_text") or "")
        slice_matches = (
            isinstance(start, int)
            and isinstance(end, int)
            and 0 <= start < end <= src_len
            and src[start:end] == orig
        )
        if orig and slice_matches:
            entry.pop("original_text", None)
        compact_items.append(entry)
    return {**redaction_map, "items": compact_items}


def _hydrate_stored_map(doc: Document, stored_map: dict[str, Any]) -> dict[str, Any]:
    """Restore original_text and default fields on per-document items from source_text or global UserLexicon."""
    if not isinstance(stored_map, dict):
        return {}
    raw_items = stored_map.get("items")
    if not isinstance(raw_items, list):
        return stored_map
    src = str(doc.source_text or "")
    src_len = len(src)
    token_lookup: dict[str, str] | None = None
    hydrated_items: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        entry.setdefault("role", None)
        entry.setdefault("field_name", None)
        entry.setdefault("custom_type_id", None)
        if not entry.get("original_text"):
            start = entry.get("start")
            end = entry.get("end")
            token = str(entry.get("redacted_text") or "").strip()
            resolved = ""
            if doc.kind != "restored" and isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= src_len:
                cand = src[start:end]
                if cand != token and not _is_placeholder_token(cand):
                    resolved = cand
            if not resolved and token and _is_placeholder_token(token):
                if token_lookup is None:
                    token_lookup = {}
                    sess = object_session(doc)
                    if sess is not None and doc.user_id:
                        try:
                            token_lookup = lexicon_for(sess, doc.user_id, write_through=False).token_to_original()
                        except Exception:
                            token_lookup = {}
                lex_orig = token_lookup.get(token, "")
                if lex_orig:
                    resolved = lex_orig
            entry["original_text"] = resolved
        hydrated_items.append(entry)
    return {**stored_map, "items": hydrated_items}


def persist_map(db: Session, doc: Document, redaction_map: dict[str, Any], *, validate_tokens: bool = False) -> None:
    if doc.redaction_map and doc.redaction_map.payload_json:
        try:
            existing_payload = json.loads(doc.redaction_map.payload_json)
            if isinstance(existing_payload, dict):
                existing_rev = int(existing_payload.get("review_revision") or 0)
                incoming_rev = int(redaction_map.get("review_revision") or 0)
                existing_digest = existing_payload.get("source_digest")
                incoming_digest = redaction_map.get("source_digest")
                same_digest = not existing_digest or not incoming_digest or existing_digest == incoming_digest
                if same_digest and existing_rev > incoming_rev:
                    return
        except (ValueError, TypeError):
            pass
    submitted_items = RedactionMap.from_dict(redaction_map).items if validate_tokens else []
    items = redaction_map.get("items") or []
    # Plan C: sync all valid (entity_type, original_text, redacted_text) pairs to the global UserLexicon
    # so mappings are deduplicated per user and remain restorable even if the source document is deleted.
    if doc.user_id and items:
        entity_items: list[EntityItem] = []
        src = str(doc.source_text or "")
        for item in items:
            if not isinstance(item, dict):
                continue
            orig = str(item.get("original_text") or "")
            if not orig:
                s, e = item.get("start"), item.get("end")
                if isinstance(s, int) and isinstance(e, int) and 0 <= s < e <= len(src):
                    orig = src[s:e]
            token = str(item.get("redacted_text") or "").strip()
            etype = str(item.get("entity_type") or "")
            if orig and token and etype and etype != "EMPTY_FIELD":
                entity_items.append(
                    EntityItem(
                        id=str(item.get("id") or ""),
                        original_text=orig,
                        redacted_text=token,
                        entity_type=etype,
                        source=str(item.get("source") or "rule"),
                        confidence=float(item.get("confidence") or 1.0),
                        start=int(item.get("start") or 0),
                        end=int(item.get("end") or 0),
                        confirmed=bool(item.get("confirmed", True)),
                    )
                )
        if entity_items:
            lexicon = lexicon_for(db, doc.user_id)
            if validate_tokens:
                lexicon.check_items(submitted_items)
            lexicon.persist_items(entity_items)

    if doc.redaction_map is None:
        # Two saves of a new document can both see no map yet; whichever inserts second reuses the row.
        insert_ignoring_duplicates(db, RedactionMapRow, [{"id": new_id(), "document_id": doc.id}])
        db.expire(doc, ["redaction_map"])
    compact_map = _compact_map_for_storage(doc.source_text or "", redaction_map)
    doc.redaction_map.payload_json = json.dumps(compact_map, ensure_ascii=False)
    doc.redaction_map.total = int((redaction_map.get("statistics") or {}).get("total") or len(items))
    # Clean up any legacy duplicate rows in the entities table for this document.
    db.execute(delete(EntityRow).where(EntityRow.document_id == doc.id))


def stored_redaction_map(doc: Document) -> dict[str, Any]:
    workspace = storage.load_json(doc.workspace_json)
    raw = workspace.get("redactionMap") or workspace.get("redaction_map") or {}
    if doc.redaction_map and doc.redaction_map.payload_json:
        try:
            stored = json.loads(doc.redaction_map.payload_json)
            if isinstance(stored, dict) and (stored.get("items") or not raw):
                return _hydrate_stored_map(doc, stored)
        except json.JSONDecodeError:
            pass
    return _hydrate_stored_map(doc, raw) if isinstance(raw, dict) and raw else {}


def stored_recognition_snapshot(doc: Document) -> dict[str, Any] | None:
    path = _snapshot_path(doc)
    if path.is_file():
        try:
            loaded = json.loads(path.read_bytes())
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError):
            pass
    workspace = storage.load_json(doc.workspace_json)
    raw = workspace.get("recognitionSnapshot")
    return raw if isinstance(raw, dict) else None


def _clean_restore_stem(name: str) -> str:
    stem = Path(str(name or "").strip()).stem
    stem = re.sub(r"\s*\(\d+\)\s*$", "", stem)
    stem = re.sub(
        r"_(?:占位符脱敏|星号脱敏|涂黑|脱敏|还原|restored|redacted)+$",
        "",
        stem,
        flags=re.IGNORECASE,
    )
    return stem.strip().lower()


def _extract_upload_restore_tokens(payload: dict[str, Any], target_kind: str) -> set[str]:
    from ..domain.restorer import PLACEHOLDER_PATTERN

    raw_text = str((payload or {}).get("redacted_text") or "")
    if raw_text:
        return set(PLACEHOLDER_PATTERN.findall(raw_text))
    raw_b64 = str((payload or {}).get("file_base64") or "").strip()
    if not raw_b64 or target_kind != "pdf":
        return set()
    try:
        import fitz

        pdf_bytes = base64.b64decode(raw_b64, validate=False)
        if not pdf_bytes:
            return set()
        with fitz.open(stream=pdf_bytes, filetype="pdf") as d:
            text = "\n".join((p.get_text("text") or "") for p in d)
        return set(PLACEHOLDER_PATTERN.findall(text))
    except Exception:
        return set()


def _match_restore_source_document(
    db: Session,
    user: User,
    payload: dict[str, Any],
    explicit_doc: Document | None,
) -> Document | None:
    filename = str((payload or {}).get("filename") or "").strip()
    if not filename:
        return explicit_doc
    target_kind = file_kind(filename)
    target_stem = _clean_restore_stem(filename)
    upload_tokens = _extract_upload_restore_tokens(payload, target_kind)

    if explicit_doc is not None:
        exp_kind = file_kind(explicit_doc.name)
        exp_compatible = exp_kind == target_kind or (target_kind == "pdf" and exp_kind == "image")
        exp_stem = _clean_restore_stem(explicit_doc.name)
        if exp_compatible and target_stem and exp_stem == target_stem:
            return explicit_doc

    candidates = db.scalars(
        select(Document)
        .where(Document.user_id == user.id, Document.kind != "restored")
        .order_by(Document.updated_at.desc())
    ).all()
    if not candidates:
        return explicit_doc

    best_doc: Document | None = None
    best_score = -1
    for cand in candidates:
        cand_kind = file_kind(cand.name)
        compatible = cand_kind == target_kind or (target_kind == "pdf" and cand_kind == "image")
        if not compatible:
            continue
        score = 0
        cand_stem = _clean_restore_stem(cand.name)
        if target_stem and cand_stem:
            if target_stem == cand_stem:
                score += 1000
            elif re.match(rf"^{re.escape(cand_stem)}[-_\s(]", target_stem) or re.match(
                rf"^{re.escape(target_stem)}[-_\s(]", cand_stem
            ):
                score += 400
        if upload_tokens:
            cand_map = stored_redaction_map(cand)
            cand_tokens = {
                str(it.get("redacted_text") or "")
                for it in [*(cand_map.get("items") or []), *(cand_map.get("exclusions") or [])]
                if isinstance(it, dict) and it.get("redacted_text")
            }
            overlap = len(upload_tokens & cand_tokens)
            score += overlap * 25
        if explicit_doc is not None and cand.id == explicit_doc.id:
            score += 50
        if score > best_score:
            best_score = score
            best_doc = cand

    if best_doc is not None and best_score > 0:
        return best_doc
    return explicit_doc


def bind_restore_payload(db: Session, user: User, payload: dict[str, Any]) -> dict[str, Any]:
    """Restoration reads the account's placeholder table (bound by the caller); a
    linked document only adds its own map, which decides how its tokens read."""
    incoming_map = (payload or {}).get("redaction_map")
    if incoming_map is not None:
        engine.RedactionMap.from_dict(incoming_map)
    document_id = str((payload or {}).get("document_id") or "").strip()
    has_explicit_id = bool(document_id and document_id != "draft" and not document_id.startswith("doc_"))
    explicit_doc = db.get(Document, document_id) if has_explicit_id else None
    if has_explicit_id and (explicit_doc is None or explicit_doc.user_id != user.id):
        bound = dict(payload)
        bound["redaction_map"] = None
        return bound

    doc = _match_restore_source_document(db, user, payload, explicit_doc)
    if doc is None:
        return payload

    stored = stored_redaction_map(doc)
    bound = dict(payload)
    bound["source_document_id"] = doc.id
    try:
        orig_pdf = linked_blob_file(doc, "originalBase64")
        if orig_pdf is None or not orig_pdf.is_file():
            orig_pdf = linked_blob_file(doc, "ocrPdfBase64")
        if orig_pdf is not None and orig_pdf.is_file():
            bound["_original_pdf_path"] = str(orig_pdf)
    except Exception:
        pass
    base_items = list(stored.get("items") or [])
    seen_tokens = {
        str(item.get("redacted_text") or "")
        for item in base_items
        if isinstance(item, dict) and item.get("redacted_text")
    }
    for exc_item in stored.get("exclusions") or []:
        if isinstance(exc_item, dict):
            tok = str(exc_item.get("redacted_text") or "")
            if tok and tok not in seen_tokens:
                seen_tokens.add(tok)
                base_items.append(exc_item)
    if base_items:
        if isinstance(incoming_map, dict) and incoming_map.get("items"):
            extra_items = [
                item
                for item in incoming_map["items"]
                if isinstance(item, dict)
                and str(item.get("redacted_text") or "") not in seen_tokens
            ]
            bound["redaction_map"] = {**stored, "items": [*base_items, *extra_items]}
        else:
            bound["redaction_map"] = {**stored, "items": base_items}
    elif isinstance(incoming_map, dict) and incoming_map.get("items"):
        bound["redaction_map"] = incoming_map
    else:
        bound["redaction_map"] = None
    return bound


def list_workspaces(db: Session, user_id: str) -> list[dict[str, Any]]:
    """Every workspace for the user, without file bytes or Excel views.

    The workbench needs each document's map, hints and sourceFile metadata to
    render the queue, but none of the bytes or cell grids until one is opened.
    """
    rows = db.scalars(
        select(Document)
        .where(Document.user_id == user_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
    ).all()
    return [to_workbench(row, with_blobs=False, views=()) for row in rows]


def _display_storage_path(doc: Document, source_file: dict[str, Any]) -> str:
    if not config.desktop_edition():
        return ""
    try:
        candidates: list[Path] = []
        if doc.kind == "restored":
            candidates.append(_blob_path(doc, source_file, "restoredBase64"))
        if source_file.get("redactedName"):
            candidates.append(_blob_path(doc, source_file, "redactedBase64"))
        if doc.storage_path:
            candidates.append(storage.resolve_file(doc.storage_path))
        chosen = next((p for p in candidates if p.is_file()), candidates[0] if candidates else None)
        if chosen is None:
            return ""
        resolved = chosen.resolve()
        home = Path.home().resolve()
        try:
            return f"~/{resolved.relative_to(home).as_posix()}"
        except ValueError:
            return str(resolved)
    except Exception:
        return ""


def to_workbench(
    doc: Document,
    *,
    with_blobs: bool = True,
    views: Iterable[str] = VIEW_KEYS,
    sheet: int | None = None,
) -> dict[str, Any]:
    workspace = storage.load_json(doc.workspace_json)
    workspace.pop("recognitionSnapshot", None)
    workspace.setdefault("id", doc.id)
    workspace.setdefault("name", doc.name)
    workspace.setdefault("isDraft", False)
    workspace.setdefault("sourceText", doc.source_text)
    workspace.setdefault("redactedText", doc.redacted_text)
    workspace.setdefault("hints", [])
    workspace.setdefault("sourceMode", "edit")
    workspace.setdefault("exported", {"redacted": False, "map": False, "report": False})
    workspace.setdefault("excelView", {"zoom": 1, "fit": True, "scrollLeft": 0, "scrollTop": 0})
    workspace["kind"] = doc.kind
    workspace["status"] = doc.status
    workspace["parent_id"] = doc.parent_id
    if doc.created_at:
        workspace["created_at"] = doc.created_at.isoformat()
    hydrated_map = stored_redaction_map(doc)
    if hydrated_map:
        workspace["redactionMap"] = hydrated_map
        workspace.pop("recognitionError", None)
    source_file = workspace.get("sourceFile") or {"name": doc.name, "type": file_kind(doc.name)}
    # Older UI revisions temporarily changed OCR images into type=pdf while
    # retaining the original PNG/TIFF bytes. Keep the source image identity;
    # the OCR PDF is the derived file used for redaction and preview, and it
    # now lives on disk rather than inline in the workspace.
    if file_kind(doc.name) == "image" and _has_blob(doc, source_file, "ocrPdfBase64"):
        source_file["name"] = doc.name
        source_file["type"] = "image"
    _inline_views(doc, source_file, views, sheet=sheet)
    if with_blobs:
        if _is_ultra_large_docx(doc):
            # Ultra-large Word files (>500k chars) are rendered with the virtualized
            # PageDocumentView; skipping multi-MB base64 inlining keeps upload/open snappy.
            source_file["inlineTextOnly"] = True
        else:
            _inline_blobs(doc, source_file)
            if (file_kind(doc.name) == "docx" and hydrated_map
                    and (not source_file.get("renderedFileSha256") or
                         source_file.get("renderedMapRevision") != int(hydrated_map.get("review_revision") or 0))):
                source_file.pop("redactedBase64", None)
                source_file.pop("highlightRedactedBase64", None)
    else:
        if _is_ultra_large_docx(doc):
            source_file["inlineTextOnly"] = True
        links = _blob_links(doc, source_file)
        if links:
            source_file["blobUrls"] = links
    storage_path = _display_storage_path(doc, source_file)
    if storage_path:
        source_file["storagePath"] = storage_path
    source_file.pop("renderedFileSha256", None)
    source_file.pop("renderedHighlightSha256", None)
    source_file.pop("savedReviewRevision", None)
    workspace["sourceFile"] = source_file
    return workspace


def chat_brief(doc: Document) -> dict[str, Any]:
    workspace = storage.load_json(doc.workspace_json)
    redaction_map = stored_redaction_map(doc)
    entities = []
    stats: dict[str, int] = {}
    for item in redaction_map.get("items") or []:
        typ = str(item.get("entity_type") or "")
        entities.append(
            {
                "entity_type": typ,
                "redacted_text": item.get("redacted_text"),
            }
        )
        if typ:
            stats[typ] = stats.get(typ, 0) + 1
    return {
        "id": doc.id,
        "name": doc.name,
        "kind": doc.kind,
        "redacted_text": mask_known_values(
            doc.redacted_text or workspace.get("redactedText") or "", redaction_map
        ),
        "entities": entities,
        "entity_stats": stats,
    }


_PLACEHOLDER_SPAN = re.compile(r"(\{\{[^{}\r\n]{1,80}\}\}|【[^【】\r\n]{1,40}】)")


def mask_known_values(text: str, redaction_map: dict[str, Any]) -> str:
    """Hide every other occurrence of a value this document already redacts somewhere."""
    kept = {str(item.get("original_text") or "") for item in redaction_map.get("exclusions") or []}
    tokens: dict[str, str] = {}
    for item in redaction_map.get("items") or []:
        value = str(item.get("original_text") or "")
        token = str(item.get("redacted_text") or "")
        if token and value not in kept and len(set(re.sub(r"\s+", "", value))) >= 2:
            tokens.setdefault(value, token)
    if not text or not tokens:
        return text
    pattern = re.compile("|".join(re.escape(value) for value in sorted(tokens, key=len, reverse=True)))
    parts = _PLACEHOLDER_SPAN.split(text)
    return "".join(
        part if index % 2 else pattern.sub(lambda match: tokens[match.group(0)], part)
        for index, part in enumerate(parts)
    )


def save_generated(
    db: Session,
    user: User,
    name: str,
    content: str,
    *,
    parent_id: str | None = None,
) -> Document:
    filename = name if name.endswith(".md") or name.endswith(".txt") else f"{name}.md"
    data = content.encode("utf-8")
    doc = create_from_upload(db, user, filename, data, kind="generated", parent_id=parent_id)
    workspace = to_workbench(doc)
    workspace["redactedText"] = content
    workspace["sourceText"] = content
    workspace["kind"] = "generated"
    doc.kind = "generated"
    doc.status = "generated"
    doc.redacted_text = content
    apply_workspace(db, doc, workspace)
    return doc


# Only the typed brace tokens this workbench exports; bracketed forms like 【附件1】 occur in ordinary text.
_EXPORTED_TOKEN = re.compile(r"\{\{[^{}\r\n_][^{}\r\n]{0,39}?_\d{3,}\}\}")
# Download names: <stem>_redacted / _blacked_out / _masked (and Chinese suffixes), plus browser " (1)".
_EXPORTED_SUFFIX = re.compile(r"_(?:redacted|blacked_out|masked|脱敏|涂黑|星号脱敏|占位符脱敏)(?:_\d+)?(?:\s*\(\d+\))?$")
_MASKED_EXPORT_SUFFIX = re.compile(r"_(?:blacked_out|masked|涂黑|星号脱敏)(?:_\d+)?(?:\s*\(\d+\))?$")
_QUICK_SCAN_TYPES = (
    "PERSON", "ORGANIZATION", "PHONE", "EMAIL", "ID_CARD", "BANK_ACCOUNT", "SOCIAL_CREDIT_CODE",
    "LAWYER_LICENSE_NUMBER", "CASE_NUMBER", "LOCATION",
)
# Enough to tell whether a file holds personal data without holding up the upload on long files.
_QUICK_SCAN_CHARS = 20000


def mark_chat_upload(db: Session, doc: Document) -> None:
    """Files added from 问答 stay out of the workbench's file list until someone redacts them there."""
    workspace = storage.load_json(doc.workspace_json)
    workspace["origin"] = "chat"
    doc.workspace_json = storage.dump_json(workspace)
    db.flush()


def adopt_redacted_upload(db: Session, doc: Document) -> None:
    """Treat an upload that is a copy exported from one of the account's redaction jobs as redacted.

    A copy carrying placeholders hangs under the job whose map covers most of them, so answers
    built on it restore through that job's map. A blacked-out or asterisk export has no
    placeholders; it is accepted only when its name matches a job and none of that job's
    redacted values survive in its text.
    """
    text = upload_text(doc)
    tokens = set(_EXPORTED_TOKEN.findall(text))
    if tokens:
        parent = _redaction_job_for(db, doc, tokens)
        if parent is not None:
            text = mask_known_values(text, stored_redaction_map(parent))
    else:
        parent = _masked_export_job_for(db, doc, text)
        if parent is None:
            return
    if parent is not None:
        doc.parent_id = parent.id
    _mark_chat_safe(db, doc, "redacted", text)


def upload_text(doc: Document) -> str:
    """What chat would read from an upload. Ingest leaves only a notice for PDFs and images,
    so a PDF's text layer is read from the stored file; an image has none until OCR."""
    kind = file_kind(doc.name)
    if kind == "image":
        return ""
    if kind == "pdf":
        from ..formats.pdf.pdf_redact import extract_pdf_plain

        try:
            return extract_pdf_plain(storage.resolve_file(doc.storage_path)).strip()
        except Exception:
            return ""
    return doc.source_text or ""


def quick_scan(text: str, *, enable_model: bool) -> dict[str, Any]:
    """Count of high-risk values, shown before a user sends an unrecognised file as is.

    Names and organisations only come from the NER model, so it runs whenever the user has
    增强识别 on; regex alone would call a file full of names clean.
    """
    if not (text or "").strip():
        return {"total": 0, "types": [], "chars": 0, "truncated": False}
    from ..recognition.redactor import DISPLAY_LABELS

    sample = text[:_QUICK_SCAN_CHARS]
    result = engine.redact_text_payload(
        {"text": sample, "enable_raner": enable_model, "entity_types": list(_QUICK_SCAN_TYPES)}
    )
    counts: dict[str, int] = {}
    for item in (result.get("redaction_map") or {}).get("items") or []:
        typ = str(item.get("entity_type") or "")
        counts[typ] = counts.get(typ, 0) + 1
    types = [
        {"type": typ, "label": DISPLAY_LABELS.get(typ, typ), "count": count}
        for typ, count in sorted(counts.items(), key=lambda entry: -entry[1])
    ]
    return {
        "total": sum(counts.values()),
        "types": types,
        "chars": len(re.sub(r"\s+", "", text)),
        "truncated": len(text) > len(sample),
    }


def quote_as_is(db: Session, doc: Document) -> None:
    """The user has decided this file needs no redaction; let chat read its text unchanged."""
    if doc.kind == "restored":
        raise HTTPException(status_code=400, detail="还原稿含有真实信息，不能直接发给大模型。")
    if is_chat_ready(doc):
        return
    text = upload_text(doc)
    if not text.strip():
        raise HTTPException(status_code=400, detail="这份文件里没有读到文字，请先到「数据脱敏」识别后再引用。")
    _mark_chat_safe(db, doc, "attachment", text)


def _mark_chat_safe(db: Session, doc: Document, kind: str, text: str) -> None:
    doc.kind = kind
    doc.redacted_text = text
    workspace = storage.load_json(doc.workspace_json)
    workspace.update({"redactedText": text, "kind": kind, "parent_id": doc.parent_id})
    doc.workspace_json = storage.dump_json(workspace)
    db.flush()


def _masked_export_job_for(db: Session, doc: Document, text: str) -> Document | None:
    stem = Path(doc.name).stem
    visible = re.sub(r"\s+", "", text or "")
    # With no readable text there is nothing to check the job's values against.
    if not visible or not _MASKED_EXPORT_SUFFIX.search(stem):
        return None
    base = _MASKED_EXPORT_SUFFIX.sub("", stem)
    candidates = db.scalars(
        select(Document)
        .join(RedactionMapRow, RedactionMapRow.document_id == Document.id)
        .where(Document.user_id == doc.user_id, Document.id != doc.id, Document.kind != "restored")
        .order_by(Document.updated_at.desc())
    ).all()
    for candidate in candidates:
        if Path(candidate.name).stem != base:
            continue
        originals = {
            re.sub(r"\s+", "", str(item.get("original_text") or ""))
            for item in stored_redaction_map(candidate).get("items") or []
        }
        originals = {value for value in originals if len(value) >= 2}
        if originals and not any(value in visible for value in originals):
            return candidate
    return None


def _redaction_job_for(db: Session, doc: Document, tokens: set[str]) -> Document | None:
    stem = _EXPORTED_SUFFIX.sub("", Path(doc.name).stem)
    candidates = db.scalars(
        select(Document)
        .join(RedactionMapRow, RedactionMapRow.document_id == Document.id)
        .where(Document.user_id == doc.user_id, Document.id != doc.id, Document.kind != "restored")
        .order_by(Document.updated_at.desc())
    ).all()
    best, best_score = None, (0, False)
    for candidate in candidates:
        known = {str(item.get("redacted_text") or "") for item in stored_redaction_map(candidate).get("items") or []}
        score = (len(tokens & known), Path(candidate.name).stem == stem)
        if score > best_score:
            best, best_score = candidate, score
    # Tokens are numbered per account, so a job sharing only a few of them is not the source.
    if best is None or best_score[0] * 2 < len(tokens):
        return None
    return best


def delete_document(db: Session, user_id: str, document_id: str) -> list[str]:
    lock_document(db, user_id, document_id)
    doc = owned_document(db, user_id, document_id)
    deleted_ids: list[str] = []
    children = list(
        db.scalars(select(Document).where(Document.user_id == user_id, Document.parent_id == document_id))
    )
    for child in children:
        deleted_ids.extend(delete_document(db, user_id, child.id))
    db.execute(delete(ChatAttachment).where(ChatAttachment.document_id == document_id))
    db.execute(delete(PendingDocumentSave).where(PendingDocumentSave.document_id == document_id))
    db.delete(doc)
    deleted_ids.append(document_id)
    return deleted_ids
