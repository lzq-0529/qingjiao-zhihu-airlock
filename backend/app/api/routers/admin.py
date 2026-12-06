from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...analytics import analytics_settings
from ...core import config
from ...core.audit import record
from ...core.auth import current_admin, hash_password, new_id, user_public
from ...services.chat_agent import chat_status, save_settings
from ...core.db import get_db
from ...core.orm import AppSetting, AuditLog, Session as SessionRow, User
from ...ocr.parse_settings import parse_status, save_settings as save_parse_settings
from ...analytics.site_analytics import to_china
from ...analytics.umami_client import client_from_config
from ...analytics.visibility import build_report

router = APIRouter(prefix="/api/admin", tags=["admin"])


class UserFlagPayload(BaseModel):
    disabled: bool | None = None
    role: str | None = None
    display_name: str | None = None
    password: str | None = None


class CreateUserPayload(BaseModel):
    username: str
    password: str
    display_name: str = ""
    role: str = "user"


class SettingsPayload(BaseModel):
    registration_open: bool | None = None
    api_key: str | None = None
    base_url: str | None = None
    agnes_api_key: str | None = None
    agnes_base_url: str | None = None
    deepseek_api_key: str | None = None
    deepseek_base_url: str | None = None
    dashscope_api_key: str | None = None
    dashscope_base_url: str | None = None
    bai_free_models: bool | None = None
    model: str | None = None
    web_search: bool | None = None
    ocr_engine: str | None = None
    ner_engine: str | None = None
    mineru_token: str | None = None
    mineru_base_url: str | None = None
    mineru_model: str | None = None
    paddleocr_token: str | None = None
    paddleocr_base_url: str | None = None
    paddleocr_model: str | None = None


@router.get("/users")
def list_users(db: Session = Depends(get_db), admin: User = Depends(current_admin)):
    # Trial guests are throwaway accounts; they would bury real users in this list.
    rows = db.scalars(select(User).where(User.role != "guest").order_by(User.created_at.desc())).all()
    return {
        "items": [
            {
                **user_public(row),
                "disabled": row.disabled,
                "marketing_opt_in": bool(row.marketing_opt_in),
                "created_at": to_china(row.created_at).isoformat() if row.created_at else "",
            }
            for row in rows
        ]
    }


@router.get("/users/emails.csv")
def export_emails(db: Session = Depends(get_db), admin: User = Depends(current_admin)):
    rows = db.scalars(
        select(User).where(User.role != "guest", User.email.is_not(None)).order_by(User.created_at.desc())
    ).all()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    is_global = config.is_global_region()
    writer.writerow(
        ["Email", "Display name", "Signed up", "Product email opt-in", "Disabled"]
        if is_global
        else ["邮箱", "显示名", "注册时间", "同意接收产品邮件", "已停用"]
    )
    yes, no = ("Yes", "No") if is_global else ("是", "否")
    for row in rows:
        writer.writerow([
            row.email,
            row.display_name,
            to_china(row.created_at).strftime("%Y-%m-%d %H:%M") if row.created_at else "",
            yes if row.marketing_opt_in else no,
            yes if row.disabled else no,
        ])
    record(db, user_id=admin.id, action="admin_export_emails", target_type="user", target_id="", detail=str(len(rows)))
    # A BOM so Excel opens the Chinese headers as UTF-8.
    return Response(
        "\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="registered-emails.csv"', "Cache-Control": "no-store"},
    )


@router.post("/users")
def create_user(
    payload: CreateUserPayload,
    db: Session = Depends(get_db),
    admin: User = Depends(current_admin),
):
    username = payload.username.strip()
    if len(username) < 2:
        raise HTTPException(status_code=400, detail="用户名至少 2 个字符")
    if len(payload.password) < 6:
        raise HTTPException(status_code=400, detail="密码至少 6 位")
    if payload.role not in {"user", "admin"}:
        raise HTTPException(status_code=400, detail="角色只能是 user 或 admin")
    role = payload.role
    if db.scalar(select(User).where(User.username == username)):
        raise HTTPException(status_code=400, detail="用户名已被使用")
    user = User(
        id=new_id(),
        username=username,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip() or username,
        role=role,
    )
    db.add(user)
    db.flush()
    record(db, user_id=admin.id, action="admin_create_user", target_type="user", target_id=user.id)
    return {**user_public(user), "disabled": user.disabled}


@router.post("/users/{user_id}")
def update_user(
    user_id: str,
    payload: UserFlagPayload,
    db: Session = Depends(get_db),
    admin: User = Depends(current_admin),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.id == admin.id and payload.disabled:
        raise HTTPException(status_code=400, detail="不能禁用当前超管")
    if payload.role is not None:
        if payload.role not in {"user", "admin"}:
            raise HTTPException(status_code=400, detail="角色只能是 user 或 admin")
        if user.id == admin.id and payload.role != "admin":
            raise HTTPException(status_code=400, detail="不能取消自己的超管身份")
        admins = db.scalars(select(User).where(User.role == "admin", User.disabled.is_(False))).all()
        if user.role == "admin" and payload.role != "admin" and len(admins) <= 1:
            raise HTTPException(status_code=400, detail="至少保留一名超管")
        user.role = payload.role
    if payload.disabled is not None:
        user.disabled = payload.disabled
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip() or user.username
    if payload.password:
        if len(payload.password) < 6:
            raise HTTPException(status_code=400, detail="密码至少 6 位")
        user.password_hash = hash_password(payload.password)
    if payload.disabled is True or payload.password:
        for session_row in db.scalars(
            select(SessionRow).where(SessionRow.user_id == user.id)
        ):
            db.delete(session_row)
    record(db, user_id=admin.id, action="admin_user", target_type="user", target_id=user.id)
    return {**user_public(user), "disabled": user.disabled}


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), admin: User = Depends(current_admin)):
    row = db.get(AppSetting, "registration_open")
    status = chat_status()
    parse = parse_status()
    return {
        "registration_open": (not config.production_mode()) if row is None else row.value != "0",
        **status,
        **parse,
    }


@router.post("/settings")
def update_settings(
    payload: SettingsPayload,
    db: Session = Depends(get_db),
    admin: User = Depends(current_admin),
):
    if payload.registration_open is not None:
        row = db.get(AppSetting, "registration_open")
        if row is None:
            db.add(AppSetting(key="registration_open", value="1" if payload.registration_open else "0"))
        else:
            row.value = "1" if payload.registration_open else "0"
    llm = {}
    if payload.api_key is not None:
        llm["api_key"] = payload.api_key
    if payload.base_url is not None:
        llm["base_url"] = payload.base_url
    if payload.agnes_api_key is not None:
        llm["agnes_api_key"] = payload.agnes_api_key
    if payload.agnes_base_url is not None:
        llm["agnes_base_url"] = payload.agnes_base_url
    if payload.deepseek_api_key is not None:
        llm["deepseek_api_key"] = payload.deepseek_api_key
    if payload.deepseek_base_url is not None:
        llm["deepseek_base_url"] = payload.deepseek_base_url
    if payload.dashscope_api_key is not None:
        llm["dashscope_api_key"] = payload.dashscope_api_key
    if payload.dashscope_base_url is not None:
        llm["dashscope_base_url"] = payload.dashscope_base_url
    if payload.bai_free_models is not None:
        llm["bai_free_models"] = payload.bai_free_models
    if payload.model is not None:
        llm["model"] = payload.model
    if payload.web_search is not None:
        llm["web_search"] = payload.web_search
    if llm:
        try:
            save_settings(llm)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    parse = {}
    if payload.ocr_engine is not None:
        parse["ocr_engine"] = payload.ocr_engine
    if payload.ner_engine is not None:
        parse["ner_engine"] = payload.ner_engine
    if payload.mineru_token is not None:
        parse["mineru_token"] = payload.mineru_token
    if payload.mineru_base_url is not None:
        parse["mineru_base_url"] = payload.mineru_base_url
    if payload.mineru_model is not None:
        parse["mineru_model"] = payload.mineru_model
    if payload.paddleocr_token is not None:
        parse["paddleocr_token"] = payload.paddleocr_token
    if payload.paddleocr_base_url is not None:
        parse["paddleocr_base_url"] = payload.paddleocr_base_url
    if payload.paddleocr_model is not None:
        parse["paddleocr_model"] = payload.paddleocr_model
    if parse:
        save_parse_settings(parse)
    changed_keys = sorted(set(llm) | set(parse) | ({"registration_open"} if payload.registration_open is not None else set()))
    record(
        db,
        user_id=admin.id,
        action="admin_settings",
        target_type="settings",
        detail=",".join(changed_keys),
    )
    return get_settings(db, admin)


class AnalyticsSourcePayload(BaseModel):
    umami_url: str | None = None
    umami_script_url: str | None = None
    umami_username: str | None = None
    umami_password: str | None = None
    umami_api_token: str | None = None
    site_website_id: str | None = None
    site_cn_website_id: str | None = None
    app_website_id: str | None = None
    bing_site_url: str | None = None
    gsc_property: str | None = None
    bing_api_key: str | None = None
    google_service_account: str | None = None


@router.get("/visibility")
def visibility_report(
    days: int = Query(default=28, ge=1, le=365),
    admin: User = Depends(current_admin),
):
    del admin
    return build_report(days, client_from_config())


@router.post("/visibility/source")
def save_visibility_source(
    payload: AnalyticsSourcePayload,
    db: Session = Depends(get_db),
    admin: User = Depends(current_admin),
):
    changes = payload.model_dump(exclude_none=True)
    analytics_settings.save(changes)
    record(
        db,
        user_id=admin.id,
        action="admin_analytics_source",
        target_type="settings",
        detail=",".join(sorted(changes)),
    )
    return analytics_settings.status()


@router.get("/audit")
def list_audit(db: Session = Depends(get_db), admin: User = Depends(current_admin)):
    rows = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(200)).all()
    return {
        "items": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "action": row.action,
                "target_type": row.target_type,
                "target_id": row.target_id,
                "detail": row.detail,
                # Same China time (UTC+8) as 运营分析; SQLite returns these without a zone.
                "created_at": to_china(row.created_at).isoformat() if row.created_at else "",
            }
            for row in rows
        ]
    }
