from __future__ import annotations
import base64
import hashlib
import io
import json
import re
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, joinedload

from ...services import document_service as docs
from ...services.pending_document_saves import lock_document, require_saved
from ...services.export_names import export_name
from ...core import config, storage
from ...core.audit import record
from ...core.db import get_db
from ...core.messages_en import localize
from ..deps import scoped_user
from ...core.guest import enforce_upload_limits, member_user
from ...domain.models import RedactionMap
from ...core.orm import AuditLog, Document, PendingDocumentSave, User, UserRedactionPreference
from ...domain.user_lexicon import lexicon_for

router = APIRouter(prefix="/api/documents", tags=["documents"])


class WorkspacePayload(BaseModel):
    workspace: dict


class SavePayload(BaseModel):
    workspace: dict | None = None
    pending_token: str = Field(default="", max_length=64)
    account_id: str = Field(default="", max_length=64)


class PendingPayload(BaseModel):
    workspace: dict
    token: str = Field(min_length=1, max_length=64)
    previous_token: str = Field(default="", max_length=64)
    account_id: str = Field(default="", max_length=64)


def _archive_name(name: str) -> str:
    cleaned = re.sub(r"[/\\:\0]+", "_", str(name or "")).strip(" .")
    return cleaned or "未命名文件"


def _unique_archive_name(base: str, used: set[str]) -> str:
    candidate = base
    # ZIP member paths use forward slashes on every host, including collisions.
    path = PurePosixPath(base)
    number = 2
    while candidate.casefold() in used:
        candidate = str(path.with_name(f"{path.stem}-{number}{path.suffix}"))
        number += 1
    used.add(candidate.casefold())
    return candidate


@router.get("")
def list_docs(db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    return JSONResponse({"items": docs.list_documents(db, user.id)})


@router.get("/workspaces")
def list_workspaces(db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    """Boot payload for the workbench: every workspace, no file bytes."""
    return JSONResponse({"user_id": user.id, "items": docs.list_workspaces(db, user.id)}, headers={"Cache-Control": "no-store"})


@router.get("/pending-saves")
def list_pending_saves(db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    rows = db.scalars(select(PendingDocumentSave).where(PendingDocumentSave.user_id == user.id,
                                                        PendingDocumentSave.workspace_json.is_not(None)))
    # Only the account that actually absorbed this guest may recover its browser-only edits.
    merged_guests = db.scalars(select(AuditLog.target_id).where(
        AuditLog.user_id == user.id, AuditLog.action == "guest_merge", AuditLog.target_type == "guest"
    )).all()
    return JSONResponse({"user_id": user.id, "merged_guest_ids": merged_guests,
                         "items": [{"document_id": row.document_id, "token": row.token,
                                    "workspace": json.loads(row.workspace_json)} for row in rows]},
                        headers={"Cache-Control": "no-store"})


@router.put("/{document_id}/pending-save")
def stage_pending_save(document_id: str, payload: PendingPayload, db: Session = Depends(get_db),
                       user: User = Depends(scoped_user)):
    if payload.account_id and payload.account_id != user.id:
        raise HTTPException(403, "账号已切换，请重新打开工作台。")
    if payload.workspace.get("id") != document_id:
        raise HTTPException(400, "恢复记录与文件不匹配")
    # First save of a scratch file reserves the same quota as its normal upload.
    _, trial_usage = docs.ensure_or_owned_document(db, user, document_id, payload.workspace)
    lock_document(db, user.id, document_id)
    row = db.get(PendingDocumentSave, document_id)
    if row and row.token == payload.token:
        if row.workspace_json is None:
            return {"ok": True, "committed": True}
        if json.loads(row.workspace_json) != payload.workspace:
            raise HTTPException(409, "待保存的修订内容已变化，请核对后保存。")
    else:
        if (row.token if row and row.workspace_json is not None else "") != payload.previous_token:
            raise HTTPException(409, "另一个工作台的待保存修订已变化，请核对后保存。")
        if row is None:
            row = PendingDocumentSave(document_id=document_id, user_id=user.id)
            db.add(row)
        row.token = payload.token
        row.workspace_json = storage.dump_json(payload.workspace)
    db.commit()
    if trial_usage is not None:
        headers = {"X-Szzz-Upload-Limit": str(trial_usage["limit"])}
        if trial_usage["remaining"] == 0:
            headers["X-Szzz-Upload-Limit-Reached"] = "1"
        return JSONResponse({"ok": True, "upload_trial": trial_usage}, headers=headers)
    return {"ok": True}


@router.delete("/{document_id}/pending-save")
def discard_pending_save(document_id: str, token: str, db: Session = Depends(get_db),
                         user: User = Depends(scoped_user)):
    lock_document(db, user.id, document_id)
    row = db.get(PendingDocumentSave, document_id)
    if row and row.token != token:
        raise HTTPException(409, "待保存修订已变化，请刷新后核对。")
    if row:
        db.delete(row)
    db.commit()
    return {"ok": True}


@router.post("/upload")
def upload_doc(
    file: UploadFile = File(...),
    parent_id: str | None = Form(None),
    kind: str | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    # Storage and SQLAlchemy are synchronous. Run the whole request in a worker
    # so a concurrent SQLite writer cannot block the event loop that commits it.
    upload_limit = 200 * 1024 * 1024
    data = file.file.read(upload_limit + 1)
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(data) > upload_limit:
        raise HTTPException(status_code=400, detail="文件不能超过 200MB")
    parent = str(parent_id or "").strip() or None
    if parent:
        docs.owned_document(db, user.id, parent)
    requested_kind = str(kind or "source").strip() or "source"
    allowed_kind = requested_kind
    if allowed_kind not in {"source", "redacted", "restored", "generated", "attachment"}:
        allowed_kind = "source"
    trial_usage = enforce_upload_limits(db, user, len(data), parent_id=parent, kind=allowed_kind)
    doc = docs.create_from_upload(
        db, user, file.filename or "未命名", data, kind=allowed_kind, parent_id=parent
    )
    if requested_kind == "auto":
        docs.mark_chat_upload(db, doc)
        docs.adopt_redacted_upload(db, doc)
    record(db, user_id=user.id, action="upload", target_type="document", target_id=doc.id, detail=doc.name)
    result = docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS)
    if requested_kind == "auto" and not docs.is_chat_ready(doc):
        preference = db.get(UserRedactionPreference, user.id)
        result["quick_scan"] = docs.quick_scan(
            docs.upload_text(doc), enable_model=preference.enable_raner if preference else True
        )
    if trial_usage is not None:
        result["upload_trial"] = trial_usage
        headers = {"X-Szzz-Upload-Limit": str(trial_usage["limit"])}
        if trial_usage["remaining"] == 0:
            headers["X-Szzz-Upload-Limit-Reached"] = "1"
        return JSONResponse(result, headers=headers)
    return result


@router.post("/{document_id}/quote-as-is")
def quote_as_is(document_id: str, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    doc = docs.owned_document(db, user.id, document_id)
    docs.quote_as_is(db, doc)
    record(db, user_id=user.id, action="quote_unredacted", target_type="document", target_id=doc.id, detail=doc.name)
    return docs.to_workbench(doc, views=docs.GRID_VIEW_KEYS)


@router.post("/{document_id}/restore")
def restore_from_doc(
    document_id: str,
    payload: WorkspacePayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    parent_doc = docs.owned_document(db, user.id, document_id)
    raw_map = (
        payload.workspace.get("redactionMap")
        if "redactionMap" in payload.workspace
        else payload.workspace.get("redaction_map")
    )
    if raw_map is not None:
        lexicon_for(db, user.id).reserve_items(RedactionMap.from_dict(raw_map).items)
    doc = docs.restore_from_parent(db, user, parent_doc, payload.workspace)
    record(db, user_id=user.id, action="restore", target_type="document", target_id=doc.id, detail=doc.name)
    return docs.to_workbench(doc, with_blobs=False, views=docs.GRID_VIEW_KEYS)


def _redacted_file(doc, user: User) -> tuple[str, bytes]:
    """The redacted output of one document: the stored export, an on-demand native export, or text."""
    workspace = storage.load_json(doc.workspace_json)
    source_file = workspace.get("sourceFile") or {}
    redacted_name = str(source_file.get("redactedName") or "")
    mode = str(source_file.get("redactionMode") or "")
    if mode == "word_placeholder" and doc.redacted_text:
        from ...formats.docx.docx_export import export_text_to_docx

        with tempfile.TemporaryDirectory() as tmp_dir:
            generated = Path(tmp_dir) / f"{Path(doc.name).stem}_脱敏.docx"
            export_text_to_docx(doc.redacted_text, generated)
            return generated.name, generated.read_bytes()
    from ...services import engine

    kind = docs.file_kind(doc.name)
    stored_map = docs.stored_redaction_map(doc)
    effective_mode = (
        mode
        if mode in {"placeholder", "black_box", "asterisk"}
        else str((stored_map or {}).get("redaction_mode") or "placeholder")
    )
    if kind in {"docx", "xlsx", "pptx", "pdf", "image"}:
        expected_ext = ".pdf" if kind in {"pdf", "image"} else f".{kind}"
        expected_name = engine._output_name(doc.name, effective_mode, expected_ext)
        current_revision = int((stored_map or {}).get("review_revision") or 0)
        if redacted_name == expected_name and source_file.get("renderedMapRevision") == current_revision:
            stored = storage.document_dir(user.id, doc.id) / Path(expected_name).name
            try:
                data = stored.read_bytes() if stored.is_file() else b""
            except (OSError, ValueError):
                data = b""
            if data and docs.matches_rendered_bytes(source_file, data):
                return expected_name, data
        if stored_map:
            if kind in {"pdf", "image"}:
                pdf_path = docs.stored_pdf_file(doc)
                if pdf_path is not None and pdf_path.is_file():
                    pdf_name = f"{Path(doc.name).stem}.pdf" if kind == "image" else doc.name
                    res = engine.export_redacted_pdf_payload(
                        {
                            "filename": pdf_name,
                            "file_base64": base64.b64encode(pdf_path.read_bytes()).decode("ascii"),
                            "redaction_map": stored_map,
                            "source_text": doc.source_text or workspace.get("sourceText"),
                            "pdf_meta": source_file.get("pdfMeta") or {},
                            "redaction_mode": effective_mode,
                        }
                    )
                    return str(res["filename"]), base64.b64decode(res["file_base64"])
            else:
                orig_path = docs.stored_original(doc)
                if orig_path is not None and orig_path.is_file():
                    exporter = {
                        "docx": engine.export_redacted_docx_payload,
                        "xlsx": engine.export_redacted_xlsx_payload,
                        "pptx": lambda p: engine.pptx_payload(p, "export"),
                    }[kind]
                    res = exporter(
                        {
                            "filename": doc.name,
                            "file_base64": base64.b64encode(orig_path.read_bytes()).decode("ascii"),
                            "redaction_map": stored_map,
                            "redaction_mode": effective_mode,
                        }
                    )
                    return str(res["filename"]), base64.b64decode(res["file_base64"])
        if stored_map:
            raise FileNotFoundError("原件不可用，无法生成当前复核版本的脱敏稿")
    if redacted_name:
        stored = storage.document_dir(user.id, doc.id) / Path(redacted_name).name
        if stored.is_file():
            return redacted_name, stored.read_bytes()
    fallback_blob = storage.document_dir(user.id, doc.id) / "blob-redacted"
    if fallback_blob.is_file():
        return redacted_name or doc.name, fallback_blob.read_bytes()
    if doc.redacted_text and kind == "text":
        ext = Path(doc.name).suffix.lower()
        out_ext = ext if ext in {".txt", ".md", ".markdown"} else ".txt"
        return engine._output_name(doc.name, effective_mode, out_ext), doc.redacted_text.encode("utf-8")
    raise FileNotFoundError("尚未生成脱敏稿")


def _restored_file(doc) -> tuple[str, bytes]:
    """A restored document is stored as its own file."""
    if doc.storage_path:
        try:
            return doc.name, storage.read_bytes(doc.storage_path)
        except Exception:
            pass
    if docs.file_kind(doc.name) == "text" and (doc.redacted_text or doc.source_text):
        return doc.name, (doc.redacted_text or doc.source_text).encode("utf-8")
    raise FileNotFoundError("没有还原稿文件")


def _attachment(data: bytes, filename: str, media_type: str) -> Response:
    return Response(
        content=data,
        media_type=media_type,
        headers={"content-disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")},
    )


ARCHIVE_NAMES = (
    {
        "both": "originals_and_redacted.zip",
        "source": "originals.zip",
        "redacted": "redacted.zip",
        "restored": "restored.zip",
    }
    if config.is_global_region()
    else {
        "both": "源文件与脱敏文件.zip",
        "source": "源文件.zip",
        "redacted": "脱敏文件.zip",
        "restored": "还原文件.zip",
    }
)
_ARCHIVE_DIRS = (
    {"source": "originals", "redacted": "redacted", "restored": "restored", "manifest": "manifest.json"}
    if config.is_global_region()
    else {"source": "源文件", "redacted": "脱敏文件", "restored": "还原文件", "manifest": "处理清单.json"}
)


@router.get("/export-names")
def preview_export_names(
    include: str = "redacted",
    ids: str = "",
    redact_names: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(member_user),
):
    """Preview exact native export names without generating bytes or saving options."""
    if include not in ARCHIVE_NAMES:
        raise HTTPException(status_code=400, detail="无效的导出类型")
    requested = list(dict.fromkeys(item.strip() for item in ids.split(",") if item.strip()))
    rows = ([docs.owned_document(db, user.id, item) for item in requested] if requested else [
        docs.owned_document(db, user.id, item["id"]) for item in docs.list_documents(db, user.id)
        if (item.get("kind") == "restored") == (include == "restored")
    ])
    if not rows:
        raise HTTPException(status_code=400, detail="没有可导出的文件")
    if include != "source":
        require_saved(db, user.id, [doc.id for doc in rows])
    used: set[str] = set()
    items = []
    for doc in rows:
        source_name = export_name(doc, redacted=False, redact_names=redact_names) if include != "restored" else doc.name
        redacted_name = export_name(doc, redacted=True, redact_names=redact_names) if include in {"redacted", "both"} else ""
        source_member = _unique_archive_name(f"{_ARCHIVE_DIRS['source']}/{_archive_name(source_name)}", used) if include in {"source", "both"} and doc.storage_path else ""
        redacted_member = _unique_archive_name(f"{_ARCHIVE_DIRS['redacted']}/{_archive_name(redacted_name)}", used) if redacted_name else ""
        items.append({"document_id": doc.id, "source": Path(source_member).name if source_member else "",
                      "redacted": Path(redacted_member).name if redacted_member else "",
                      "source_member": source_member, "redacted_member": redacted_member,
                      "restored": doc.name if include == "restored" else ""})
    return JSONResponse({"items": items, "archive_name": ARCHIVE_NAMES[include], "redact_names": redact_names},
                        headers={"Cache-Control": "no-store"})


def _archive_revision(doc: Document) -> bytes:
    workspace = storage.load_json(doc.workspace_json)
    source = workspace.get("sourceFile") or {}
    state = (
        doc.name, doc.kind, doc.storage_path, doc.source_text, doc.redacted_text, docs.stored_redaction_map(doc),
        workspace.get("sourceDirty"), workspace.get("processingOptionsDirty"), workspace.get("correctionRevision"),
        tuple(source.get(key) for key in (
            "redactionMode", "redactedName", "restoredName", "renderedMapRevision", "renderedFileSha256",
            "pdfMeta", "processingOptions",
        )),
    )
    return hashlib.sha256(json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).digest()


@router.get("/archive")
def download_archive(
    include: str = "both",
    ids: str = "",
    single: bool = False,
    redact_names: bool | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(member_user),
):
    """Download documents as a ZIP. With `single=true` and exactly one redacted or restored
    document, the file itself is returned instead of a one-file archive."""
    if include not in ARCHIVE_NAMES:
        raise HTTPException(status_code=400, detail="include 只能是 source、redacted、restored 或 both")
    requested = list(dict.fromkeys(item.strip() for item in ids.split(",") if item.strip()))
    if requested:
        rows = [docs.owned_document(db, user.id, item) for item in requested]
    else:
        want_restored = include == "restored"
        rows = [
            docs.owned_document(db, user.id, item["id"])
            for item in docs.list_documents(db, user.id)
            if (item.get("kind") == "restored") == want_restored
        ]
    if not rows:
        raise HTTPException(status_code=400, detail="没有可打包的文件")

    revisions = {doc.id: _archive_revision(doc) for doc in rows} if include != "source" else {}

    if revisions:
        require_saved(db, user.id, list(revisions))

    def checked_attachment(data: bytes, name: str, media_type: str):
        archive = media_type == "application/zip"
        record(db, user_id=user.id, action="download_archive", target_type="documents" if archive else "document",
               target_id="" if archive else rows[0].id, detail=f"{include}:{len(rows)}")
        if revisions:
            # The audit INSERT pins SQLite's writer; FOR UPDATE pins the selected
            # document rows on servers with row locks. Keep them until the request commits.
            try:
                db.flush()
                ids = sorted(revisions)
                for offset in range(0, len(ids), 400):
                    group = ids[offset:offset + 400]
                    query = (select(Document).options(joinedload(Document.redaction_map))
                             .where(Document.user_id == user.id, Document.id.in_(group))
                             .order_by(Document.id).with_for_update(of=Document)
                             .execution_options(populate_existing=True))
                    current = db.scalars(query).all()
                    require_saved(db, user.id, group)
                    if len(current) != len(group) or any(_archive_revision(doc) != revisions[doc.id] for doc in current):
                        raise HTTPException(409, "文件在导出期间已修改或移除，请重新下载。")
            except OperationalError as exc:
                if "database is locked" in str(exc.orig).lower():
                    raise HTTPException(503, "文件正在保存，请稍后重新下载。", headers={"Retry-After": "1"}) from exc
                raise
        return _attachment(data, name, media_type)

    if single and len(rows) == 1 and include in {"redacted", "restored"}:
        doc = rows[0]
        try:
            name, data = _redacted_file(doc, user) if include == "redacted" else _restored_file(doc)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if include == "redacted" and redact_names is not None:
            name = export_name(doc, redacted=True, redact_names=redact_names, actual_name=name)
        return checked_attachment(data, name, "application/octet-stream")

    output = io.BytesIO()
    used: set[str] = set()
    manifest = []
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for doc in rows:
            source_name = export_name(doc, redacted=False, redact_names=redact_names) if redact_names is not None and include != "restored" else doc.name
            row = {"document_id": doc.id, "name": source_name, "source": "", "redacted": "", "restored": "", "error": ""}
            if include in {"source", "both"} and doc.storage_path:
                try:
                    member = _unique_archive_name(f"{_ARCHIVE_DIRS['source']}/{_archive_name(source_name)}", used)
                    archive.writestr(member, storage.read_bytes(doc.storage_path))
                    row["source"] = member
                except Exception as exc:
                    row["error"] = localize("源文件读取失败") if redact_names else f"{localize('源文件读取失败')}: {localize(str(exc))}" if config.is_global_region() else f"源文件读取失败：{exc}"
            if include in {"redacted", "both"}:
                try:
                    redacted_name, redacted_bytes = _redacted_file(doc, user)
                    if redact_names is not None:
                        redacted_name = export_name(doc, redacted=True, redact_names=redact_names, actual_name=redacted_name)
                    member = _unique_archive_name(f"{_ARCHIVE_DIRS['redacted']}/{_archive_name(redacted_name)}", used)
                    archive.writestr(member, redacted_bytes)
                    row["redacted"] = member
                except Exception as exc:
                    sep = "; " if config.is_global_region() else "；"
                    row["error"] = (row["error"] + sep if row["error"] else "") + (localize("脱敏文件导出失败") if redact_names else localize(str(exc)))
            if include == "restored":
                try:
                    restored_name, restored_bytes = _restored_file(doc)
                    member = _unique_archive_name(f"{_ARCHIVE_DIRS['restored']}/{_archive_name(restored_name)}", used)
                    archive.writestr(member, restored_bytes)
                    row["restored"] = member
                except Exception as exc:
                    row["error"] = localize(str(exc))
            manifest.append(row)
        archive.writestr(
            _ARCHIVE_DIRS["manifest"],
            json.dumps({"include": include, "items": manifest}, ensure_ascii=False, indent=2),
        )

    return checked_attachment(output.getvalue(), ARCHIVE_NAMES[include], "application/zip")


@router.get("/{document_id}/sheets/{sheet}")
def get_sheet(
    document_id: str,
    sheet: int,
    views: str = "workbook",
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    try:
        body = docs.workbook_sheet(
            docs.owned_preview_document(db, user.id, document_id), sheet, views.split(",")
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


@router.get("/{document_id}")
def get_doc(
    document_id: str,
    blobs: bool = True,
    views: str = "all",
    sheet: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    if isinstance(sheet, bool) or (sheet is not None and sheet < 0):
        raise HTTPException(status_code=400, detail="工作表序号无效")
    try:
        body = docs.to_workbench(
            docs.owned_document(db, user.id, document_id),
            with_blobs=blobs,
            views=docs.parse_view_keys(views),
            sheet=sheet,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return JSONResponse(body)


@router.put("/{document_id}")
def save_doc(
    document_id: str,
    payload: SavePayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    if payload.account_id and payload.account_id != user.id:
        raise HTTPException(403, "账号已切换，请重新打开工作台。")
    try:
        doc, trial_usage = docs.ensure_or_owned_document(db, user, document_id, payload.workspace)
        lock_document(db, user.id, document_id)
        recovery = db.get(PendingDocumentSave, document_id)
        if recovery and recovery.workspace_json is not None:
            if payload.pending_token != recovery.token:
                raise HTTPException(409, "另一个工作台有待保存的修订，请核对后保存。")
            workspace = json.loads(recovery.workspace_json)
            if payload.workspace is not None and workspace != payload.workspace:
                raise HTTPException(409, "待保存的修订内容已变化，请核对后保存。")
            # apply_workspace ignores stale background renders. An interactive save
            # has to preserve its journal entry until the user resolves the conflict.
            db.refresh(doc, ["redaction_map"])
            stored = docs.stored_redaction_map(doc) or {}
            incoming = workspace.get("redactionMap") or {}
            if int(stored.get("review_revision") or 0) > int(incoming.get("review_revision") or 0):
                raise HTTPException(409, "服务器上的复核版本已更新，请核对后再保存。")
            docs.apply_workspace(db, doc, workspace, validate_map_tokens=True)
            recovery.workspace_json = None  # retain only the token for a lost response
        elif payload.pending_token:
            if not recovery or recovery.token != payload.pending_token:
                raise HTTPException(409, "该修订已被处理，请刷新后核对。")
        elif payload.workspace is None:
            raise HTTPException(422, "缺少工作台修订")
        else:
            docs.apply_workspace(db, doc, payload.workspace, validate_map_tokens=True)
        record(db, user_id=user.id, action="save_document", target_type="document", target_id=doc.id)
        db.commit()
    except OperationalError as exc:
        db.rollback()
        if "database is locked" in str(exc.orig).lower():
            raise HTTPException(503, "正在保存其他文件，请稍后重试保存。", headers={"Retry-After": "1"}) from exc
        raise
    # The client already holds the file bytes and Excel views; echoing them back cost megabytes per save.
    result = docs.to_workbench(doc, with_blobs=False, views=())
    headers = {}
    if trial_usage is not None:
        result["upload_trial"] = trial_usage
        headers["X-Szzz-Upload-Limit"] = str(trial_usage["limit"])
        if trial_usage["remaining"] == 0:
            headers["X-Szzz-Upload-Limit-Reached"] = "1"
    return JSONResponse(result, headers=headers)


@router.delete("/{document_id}")
def remove_doc(
    document_id: str,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    deleted_ids = docs.delete_document(db, user.id, document_id)
    record(db, user_id=user.id, action="delete_document", target_type="document", target_id=document_id)
    db.commit()
    for deleted_id in deleted_ids:
        background_tasks.add_task(storage.remove_document_dir, user.id, deleted_id)
    return {"ok": True}


@router.get("/{document_id}/file")
def download_file(document_id: str, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    doc = docs.owned_document(db, user.id, document_id)
    if doc.kind == "restored":
        lock_document(db, user.id, doc.id)
        require_saved(db, user.id, [doc.id])
    if not doc.storage_path:
        raise HTTPException(status_code=404, detail="没有可下载的文件")
    data = storage.read_bytes(doc.storage_path)
    record(db, user_id=user.id, action="download", target_type="document", target_id=doc.id)
    return Response(
        content=data,
        media_type=doc.mime or "application/octet-stream",
        headers={"content-disposition": "attachment; filename*=UTF-8''" + quote(doc.name, safe="")},
    )


@router.get("/{document_id}/blob/{key}")
def get_blob(
    document_id: str,
    key: str,
    request: Request,
    v: str = "",
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    path = docs.linked_blob_file(docs.owned_document(db, user.id, document_id), key)
    if path is None:
        raise HTTPException(status_code=404, detail="文件不存在")
    version = docs.blob_version(path)
    headers = {
        "ETag": f'"{version}"',
        # A link that names the current version points at bytes that never change.
        "Cache-Control": "private, max-age=31536000, immutable" if v == version else "private, no-cache",
    }
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return FileResponse(path, media_type="application/pdf", headers=headers)


@router.get("/{document_id}/brief")
def document_brief(document_id: str, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    return docs.chat_brief(docs.owned_document(db, user.id, document_id))
