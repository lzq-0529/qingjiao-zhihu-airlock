from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any, Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...services import document_service as docs
from ...core.audit import record
from ...core.auth import current_admin, new_id
from ...core import db as db_mod
from ...core.messages_en import localize
from ...services.chat_agent import chat_status, public_models, run_chat, save_settings, stream_chat
from ...core.db import get_db
from ..deps import scoped_user
from ...core.guest import member_user
from ...domain.lexicon import token_aliases
from ...core.orm import ChatAttachment, ChatMessage, ChatThread, Document, User, utcnow
from ...domain.restorer import PLACEHOLDER_PATTERN, replace_tokens_once, token_replacements
from ...domain.user_lexicon import lexicon_for

router = APIRouter(prefix="/api/chat", tags=["chat"])
_PLACEHOLDER_RE = PLACEHOLDER_PATTERN


class ChatPayload(BaseModel):
    thread_id: str | None = None
    content: str
    document_ids: list[str] = []
    title: str = ""
    model: str = ""


class ThreadTitlePayload(BaseModel):
    title: str


def _thread_or_404(db: Session, user_id: str, thread_id: str) -> ChatThread:
    thread = db.get(ChatThread, thread_id)
    if thread is None or thread.user_id != user_id:
        raise HTTPException(status_code=404, detail="会话不存在")
    return thread


def _serialize_thread(thread: ChatThread) -> dict:
    return {
        "id": thread.id,
        "title": thread.title,
        "created_at": thread.created_at.isoformat() if thread.created_at else "",
        "updated_at": thread.updated_at.isoformat() if thread.updated_at else "",
        "document_ids": [item.document_id for item in thread.attachments],
    }


def _serialize_message(
    message: ChatMessage,
    *,
    db: Session | None = None,
    user_id: str = "",
    source_documents: list[dict[str, Any]] | None = None,
) -> dict:
    documents = _message_documents(message)
    payload = {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "documents": documents,
        "created_at": message.created_at.isoformat() if message.created_at else "",
    }
    if db is not None and user_id and message.role == "assistant":
        restoration = _local_restore_reply(
            db,
            user_id,
            message.content,
            source_documents if source_documents is not None else documents,
        )
        if restoration is not None:
            payload["restoration"] = restoration
    return payload


def _serialize_messages(db: Session, user_id: str, messages: list[ChatMessage]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    current_documents: list[dict[str, Any]] = []
    for message in messages:
        own_documents = _message_documents(message)
        if message.role == "user" and own_documents:
            current_documents = own_documents
        source_documents = own_documents or (current_documents if message.role == "assistant" else [])
        serialized.append(
            _serialize_message(
                message,
                db=db,
                user_id=user_id,
                source_documents=source_documents,
            )
        )
    return serialized


def _message_documents(message: ChatMessage) -> list[dict]:
    raw = getattr(message, "attachments_json", "") or ""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _historical_alias_original(
    originals: set[str],
    entity_types: set[str],
    document_originals: dict[str, set[str]],
) -> str | None:
    """Resolve only the organization aliases produced by the old shared-token scheme."""
    if len(originals) == 1:
        return next(iter(originals))
    if not entity_types or not entity_types <= {"ORGANIZATION", "ORGANIZATION_ABBR"}:
        return None
    if not any(len(values) > 1 for values in document_originals.values()):
        return None
    fingerprints = {frozenset(values) for values in document_originals.values()}
    if len(fingerprints) > 1:
        return None
    ordered = sorted(originals, key=lambda value: (len(re.sub(r"\s+", "", value)), len(value), value))
    return ordered[0] if re.sub(r"\s+", "", ordered[0]) else None


def _local_restore_reply(
    db: Session,
    user_id: str,
    content: str,
    document_refs: list[dict[str, Any]],
) -> dict[str, Any] | None:
    if not content or not _PLACEHOLDER_RE.search(content):
        return None
    document_refs = document_refs or []

    originals_by_token: dict[str, set[str]] = {}
    entity_types_by_token: dict[str, set[str]] = {}
    originals_by_document_token: dict[str, dict[str, set[str]]] = {}
    document_ids_by_token: dict[str, set[str]] = {}
    document_names: dict[str, str] = {}
    document_order: list[str] = []
    for ref in document_refs:
        if not isinstance(ref, dict):
            continue
        document_id = str(ref.get("id") or "").strip()
        if not document_id or document_id in document_names:
            continue
        document = db.get(Document, document_id)
        if document is None or document.user_id != user_id:
            continue
        document_names[document_id] = document.name
        document_order.append(document_id)
        redaction_map = docs.stored_redaction_map(document)
        if not redaction_map.get("items") and document.parent_id:
            parent = db.get(Document, document.parent_id)
            if parent is not None and parent.user_id == user_id:
                redaction_map = docs.stored_redaction_map(parent)
        for item in redaction_map.get("items") or []:
            if not isinstance(item, dict):
                continue
            token = str(item.get("redacted_text") or "").strip()
            original = str(item.get("original_text") or "")
            entity_type = str(item.get("entity_type") or "")
            if not token or not original or token == original or not _PLACEHOLDER_RE.fullmatch(token):
                continue
            for alias in token_aliases(token):
                originals_by_token.setdefault(alias, set()).add(original)
                entity_types_by_token.setdefault(alias, set()).add(entity_type)
                originals_by_document_token.setdefault(alias, {}).setdefault(document_id, set()).add(original)
                document_ids_by_token.setdefault(alias, set()).add(document_id)

    resolved = {
        token: _historical_alias_original(
            originals,
            entity_types_by_token.get(token, set()),
            originals_by_document_token.get(token, {}),
        )
        for token, originals in originals_by_token.items()
    }
    conflicts = {token for token, original in resolved.items() if original is None}
    mapping = {token: original for token, original in resolved.items() if original is not None}
    # The account table restores placeholders from files not attached here, such as
    # a redacted draft the user uploaded or pasted.
    if any(match.group(0) not in originals_by_token for match in _PLACEHOLDER_RE.finditer(content)):
        for token, original in lexicon_for(db, user_id, write_through=False).token_to_original().items():
            if token not in originals_by_token:
                mapping[token] = original
    replacements = token_replacements(content, mapping)
    if not replacements:
        return None

    used_tokens = {content[start:end] for start, end, _replacement in replacements}
    used_document_ids = {
        document_id
        for token in used_tokens
        for document_id in document_ids_by_token.get(token, set())
    }
    names = [document_names[document_id] for document_id in document_order if document_id in used_document_ids]
    unmatched_count = sum(
        1 for match in _PLACEHOLDER_RE.finditer(content) if match.group(0) not in mapping
    )
    if unmatched_count:
        return None
    return {
        "content": replace_tokens_once(content, mapping),
        "applied_count": len(replacements),
        "document_names": names,
        "unmatched_count": 0,
        "conflict_count": sum(1 for token in conflicts if token in content),
        "resolved_legacy_alias_count": sum(
            1 for token, originals in originals_by_token.items()
            if len(originals) > 1 and token in content and token not in conflicts
        ),
        "complete": True,
        "local_only": True,
    }


@router.get("/status")
def status():
    data = chat_status()
    data["models"] = public_models(data.get("models"))
    return data


@router.post("/settings")
def settings(payload: dict, user: User = Depends(current_admin)):
    try:
        save_settings(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved = chat_status()
    return {
        "ok": True,
        "configured": saved["configured"],
        "model": saved["model"],
        "web_search": saved["web_search"],
        "base_url_set": saved["base_url_set"],
        "deepseek_configured": saved["deepseek_configured"],
        "dashscope_configured": saved["dashscope_configured"],
    }


@router.get("/threads")
def list_threads(db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    rows = db.scalars(
        select(ChatThread).where(ChatThread.user_id == user.id).order_by(ChatThread.updated_at.desc())
    ).all()
    return {"items": [_serialize_thread(row) for row in rows]}


@router.post("/threads")
def create_thread(payload: ThreadTitlePayload | None = None, db: Session = Depends(get_db), user: User = Depends(member_user)):
    raw_title = payload.title.strip() if payload and payload.title else ""
    title = (raw_title or "新对话")[:80]
    thread = ChatThread(id=new_id(), user_id=user.id, title=title)
    db.add(thread)
    db.flush()
    return _serialize_thread(thread)


@router.get("/threads/{thread_id}")
def get_thread(thread_id: str, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    thread = _thread_or_404(db, user.id, thread_id)
    return {
        **_serialize_thread(thread),
        "messages": _serialize_messages(db, user.id, thread.messages),
    }


@router.patch("/threads/{thread_id}")
@router.put("/threads/{thread_id}")
def rename_thread(thread_id: str, payload: ThreadTitlePayload, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    thread = _thread_or_404(db, user.id, thread_id)
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="请填写会话标题")
    thread.title = title[:80]
    thread.updated_at = utcnow()
    db.flush()
    return _serialize_thread(thread)


@router.delete("/threads/{thread_id}")
def delete_thread(thread_id: str, db: Session = Depends(get_db), user: User = Depends(scoped_user)):
    thread = _thread_or_404(db, user.id, thread_id)
    db.delete(thread)
    return {"ok": True}


@router.post("")
def send_message(payload: ChatPayload, db: Session = Depends(get_db), user: User = Depends(member_user)):
    turn = _prepare_turn(db, user, payload)
    try:
        result = run_chat(
            turn.history,
            turn.first_brief,
            extra_briefs=turn.briefs,
            list_files=turn.list_files,
            read_file=turn.read_file,
            save_file=turn.save_file,
            model=payload.model or None,
            user_id=user.id,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _persist_turn(db, user, turn, result)


@router.post("/stream")
async def send_message_stream(payload: ChatPayload, request: Request, user: User = Depends(member_user)):
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="请输入要问的内容")

    async def events():
        if db_mod.SessionLocal is None:
            db_mod.init_db()
        if db_mod.SessionLocal is None:
            yield _sse("error", {"error": localize("数据库未初始化")})
            return
        db = db_mod.SessionLocal()
        turn = None
        persisted = False
        try:
            turn = _prepare_turn(db, user, payload)
            db.commit()
            yield _sse("meta", {"thread": _serialize_thread(turn.thread)})

            async def cancel_check() -> bool:
                return await request.is_disconnected()

            async for event in stream_chat(
                turn.history,
                turn.first_brief,
                extra_briefs=turn.briefs,
                list_files=turn.list_files,
                read_file=turn.read_file,
                save_file=turn.save_file,
                model=payload.model or None,
                user_id=user.id,
                cancel_check=cancel_check,
            ):
                kind = event.get("type")
                if kind == "delta":
                    yield _sse("delta", {"text": event.get("text") or ""})
                elif kind == "status":
                    yield _sse("status", {"text": localize(event.get("text") or "正在思考…")})
                elif kind == "cancelled":
                    _abandon_turn(db, turn)
                    return
                elif kind == "done":
                    payload_out = _persist_turn(db, user, turn, event)
                    db.commit()
                    persisted = True
                    yield _sse("done", payload_out)
            if not persisted:
                if await request.is_disconnected():
                    _abandon_turn(db, turn)
                else:
                    yield _sse("error", {"error": localize("问答中断，没有收到完整回复")})
                    _abandon_turn(db, turn)
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
            yield _sse("error", {"error": localize(detail)})
            _abandon_turn(db, turn)
        except (RuntimeError, ValueError) as exc:
            db.rollback()
            yield _sse("error", {"error": localize(str(exc))})
            _abandon_turn(db, turn)
        except Exception as exc:
            db.rollback()
            yield _sse("error", {"error": localize(str(exc))})
            _abandon_turn(db, turn)
        finally:
            db.close()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def docs_brief_text(brief: dict) -> str:
    from ...services.chat_agent import document_brief

    return document_brief(brief)


def _resolve_document_ids(thread: ChatThread, requested: list[str]) -> list[str]:
    wanted = list(dict.fromkeys(item for item in requested if item))
    if wanted:
        return wanted
    return list(dict.fromkeys(item.document_id for item in thread.attachments if item.document_id))


@dataclass
class ChatTurn:
    thread: ChatThread
    created: bool
    content: str
    history: list[dict[str, str]]
    first_brief: dict[str, Any] | None
    briefs: list[str]
    attached_docs: list[dict[str, Any]]
    list_files: Callable[[], str]
    read_file: Callable[[str], str]
    save_file: Callable[[str, str], str]


def _prepare_turn(db: Session, user: User, payload: ChatPayload) -> ChatTurn:
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=400, detail="请输入要问的内容")
    created = False
    if payload.thread_id:
        thread = _thread_or_404(db, user.id, payload.thread_id)
    else:
        title = payload.title.strip() or content[:24]
        thread = ChatThread(id=new_id(), user_id=user.id, title=title)
        db.add(thread)
        db.flush()
        created = True

    wanted_ids = _resolve_document_ids(thread, payload.document_ids)
    briefs: list[str] = []
    first_brief = None
    attached_docs: list[dict[str, Any]] = []
    attached_doc_ids: set[str] = set()
    ready_ids: list[str] = []
    thread_document_ids = {item.document_id for item in thread.attachments}

    def remember_document(doc: Document, brief: dict[str, Any]) -> None:
        if doc.id not in attached_doc_ids:
            attached_docs.append(
                {
                    "id": brief.get("id") or doc.id,
                    "name": brief.get("name") or doc.name,
                    "kind": brief.get("kind") or doc.kind,
                    "entity_count": len(brief.get("entities") or []),
                }
            )
            attached_doc_ids.add(doc.id)
        if doc.id not in ready_ids:
            ready_ids.append(doc.id)
        if doc.id not in thread_document_ids:
            db.add(ChatAttachment(id=new_id(), thread_id=thread.id, document_id=doc.id))
            thread_document_ids.add(doc.id)

    for document_id in wanted_ids:
        try:
            doc = docs.owned_document(db, user.id, document_id)
        except HTTPException:
            continue
        brief = docs.chat_brief(doc)
        if not docs.is_chat_ready(doc, brief):
            raise HTTPException(
                status_code=400,
                detail=f"「{doc.name}」还没有脱敏稿。请先到「数据脱敏」处理后再引用。",
            )
        remember_document(doc, brief)
        if first_brief is None:
            first_brief = brief
        else:
            briefs.append(docs_brief_text(brief))

    history = [{"role": item.role, "content": item.content} for item in thread.messages]
    history.append({"role": "user", "content": content})

    def list_files() -> str:
        items = [item for item in docs.list_documents(db, user.id) if item.get("chat_safe")]
        if not items:
            return "还没有可引用的脱敏文件。"
        return "\n".join(f"{item['id']} {item['name']} ({item['kind']})" for item in items)

    def read_file(file_id: str) -> str:
        try:
            doc = docs.owned_document(db, user.id, file_id)
        except HTTPException:
            return "找不到这个文件，或它不属于你。"
        brief = docs.chat_brief(doc)
        if not docs.is_chat_ready(doc, brief):
            return "这份文件还没有脱敏稿，不能读取原文。请先到数据脱敏处理。"
        remember_document(doc, brief)
        return docs_brief_text(brief)

    def save_file(name: str, body: str) -> str:
        created_doc = docs.save_generated(db, user, name, body, parent_id=ready_ids[0] if ready_ids else None)
        return f"已保存生成稿 {created_doc.id} {created_doc.name}"

    return ChatTurn(
        thread=thread,
        created=created,
        content=content,
        history=history,
        first_brief=first_brief,
        briefs=briefs,
        attached_docs=attached_docs,
        list_files=list_files,
        read_file=read_file,
        save_file=save_file,
    )


def _persist_turn(db: Session, user: User, turn: ChatTurn, result: dict[str, Any]) -> dict[str, Any]:
    attachments_json = json.dumps(turn.attached_docs, ensure_ascii=False)
    db.add(
        ChatMessage(
            id=new_id(),
            thread_id=turn.thread.id,
            role="user",
            content=turn.content,
            attachments_json=attachments_json,
        )
    )
    db.add(
        ChatMessage(
            id=new_id(),
            thread_id=turn.thread.id,
            role="assistant",
            content=result["reply"],
            attachments_json=attachments_json,
        )
    )
    if turn.thread.title == "新对话":
        turn.thread.title = turn.content[:24]
    turn.thread.updated_at = utcnow()
    record(db, user_id=user.id, action="chat", target_type="thread", target_id=turn.thread.id)
    db.flush()
    db.refresh(turn.thread)
    messages = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.thread_id == turn.thread.id)
        .order_by(ChatMessage.created_at)
    ).all()
    serialized_messages = _serialize_messages(db, user.id, list(messages))
    latest_message = serialized_messages[-1] if serialized_messages else {}
    latest_restoration = (
        latest_message.get("restoration")
        if latest_message.get("role") == "assistant"
        else None
    )
    if latest_restoration:
        record(
            db,
            user_id=user.id,
            action="chat_local_restore",
            target_type="thread",
            target_id=turn.thread.id,
            detail=json.dumps(
                {
                    "applied_count": latest_restoration["applied_count"],
                    "document_names": latest_restoration["document_names"],
                    "unmatched_count": latest_restoration["unmatched_count"],
                },
                ensure_ascii=False,
            ),
        )
    return {
        "thread": _serialize_thread(turn.thread),
        "messages": serialized_messages,
        "reply": result["reply"],
        "model": result.get("model"),
        "web_search": result.get("web_search"),
        "generated": result.get("generated") or [],
    }


def _abandon_turn(db: Session, turn: ChatTurn | None) -> None:
    if turn is None:
        return
    try:
        db.rollback()
        if turn.created:
            fresh = db.get(ChatThread, turn.thread.id)
            if fresh is not None and not fresh.messages:
                db.delete(fresh)
                db.commit()
                return
        db.commit()
    except Exception:
        db.rollback()


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
