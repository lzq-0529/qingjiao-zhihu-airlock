from __future__ import annotations

import json
import re
from typing import Iterable, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.audit import record
from ...core.auth import new_id
from ...core.db import get_db, insert_ignoring_duplicates
from ..deps import scoped_user
from ...core.orm import (
    BlacklistEntry,
    CustomEntityCategoryRow,
    CustomEntityTypeRow,
    User,
    UserRedactionPreference,
    WhitelistEntry,
)
from ...domain.field_registry import DEFAULT_PERSONAL_ENTITY_TYPES, SELECTABLE_ENTITY_TYPES
from ...domain.redaction_config import (
    compact_whitelist_value,
    normalize_whitelist_value,
    parse_examples,
    serialize_examples,
)

router = APIRouter(prefix="/api/redaction-config", tags=["redaction-config"])


class CustomTypePayload(BaseModel):
    category_id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    definition: str = Field(default="用户自定义脱敏字段", max_length=1000)
    examples: list[str] = Field(default_factory=list, max_length=500)
    pattern: str | None = Field(default=None, max_length=500)
    enabled: bool = True


class CustomTypePatch(BaseModel):
    category_id: str | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    definition: str | None = Field(default=None, min_length=1, max_length=1000)
    examples: list[str] | None = Field(default=None, max_length=500)
    pattern: str | None = Field(default=None, max_length=500)
    enabled: bool | None = None


class CustomCategoryPayload(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class DictionaryEntryInput(BaseModel):
    value: str = Field(min_length=1, max_length=500)
    entity_type: str | None = Field(default=None, max_length=64)
    note: str = Field(default="", max_length=255)


class DictionaryCreatePayload(BaseModel):
    value: str | None = Field(default=None, max_length=500)
    values: list[str] = Field(default_factory=list, max_length=1000)
    entries: list[DictionaryEntryInput] = Field(default_factory=list, max_length=1000)
    entity_type: str = Field(default="ORGANIZATION", min_length=1, max_length=64)
    note: str = Field(default="", max_length=255)
    remove_conflict: bool = False
    reject_conflict: bool = False


class WhitelistCreatePayload(DictionaryCreatePayload):
    entity_type: str = Field(default="ORGANIZATION", min_length=1, max_length=64)


class BlacklistCreatePayload(DictionaryCreatePayload):
    entity_type: str = Field(default="PERSON", min_length=1, max_length=64)


class DictionaryPatch(BaseModel):
    value: str | None = Field(default=None, max_length=500)
    entity_type: str | None = Field(default=None, min_length=1, max_length=64)
    enabled: bool | None = None
    note: str | None = Field(default=None, max_length=255)


WhitelistPatch = DictionaryPatch
BlacklistPatch = DictionaryPatch


class DictionaryBulkPayload(BaseModel):
    ids: list[str] = Field(default_factory=list, max_length=2000)
    action: Literal["enable", "disable", "delete"]


WhitelistBulkPayload = DictionaryBulkPayload
BlacklistBulkPayload = DictionaryBulkPayload


class PersonalPreferencesPayload(BaseModel):
    default_entity_types: list[str] = Field(min_length=1, max_length=200)
    default_extra_rule_ids: list[str] = Field(default_factory=list, max_length=500)
    enable_raner: bool = True
    enable_ocr: bool = True
    seal_region_enabled: bool = True
    signature_region_enabled: bool = True
    qrcode_region_enabled: bool = True
    logo_region_enabled: bool = True


def _json_string_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return list(dict.fromkeys(str(item).strip() for item in parsed if str(item).strip()))


def _preferences_public(row: UserRedactionPreference | None) -> dict:
    if row is None:
        return {
            "configured": False,
            "default_entity_types": list(SELECTABLE_ENTITY_TYPES),
            "default_extra_rule_ids": [],
            "enable_raner": True,
            "enable_ocr": True,
            "seal_region_enabled": True,
            "signature_region_enabled": True,
            "qrcode_region_enabled": True,
            "logo_region_enabled": True,
            "updated_at": "",
        }
    return {
        "configured": True,
        "default_entity_types": _json_string_list(row.default_entity_types_json),
        "default_extra_rule_ids": _json_string_list(row.default_extra_rule_ids_json),
        "enable_raner": row.enable_raner,
        "enable_ocr": row.enable_ocr,
        "seal_region_enabled": bool(getattr(row, "seal_region_enabled", True)),
        "signature_region_enabled": bool(getattr(row, "signature_region_enabled", True)),
        "qrcode_region_enabled": bool(getattr(row, "qrcode_region_enabled", True)),
        "logo_region_enabled": bool(getattr(row, "logo_region_enabled", True)),
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _normalize_preferences(
    db: Session,
    user_id: str,
    payload: PersonalPreferencesPayload,
) -> tuple[list[str], list[str]]:
    from ...recognition.rules.any_rules import catalog_payload

    catalog = catalog_payload()
    type_ids = {str(item["id"]) for item in catalog["types"]}
    type_ids.update(
        db.scalars(
            select(CustomEntityTypeRow.code).where(
                CustomEntityTypeRow.user_id == user_id,
                CustomEntityTypeRow.enabled.is_(True),
            )
        ).all()
    )
    rules = {str(item["id"]): str(item["entity_type"]) for item in catalog["rules"]}
    entity_types = list(
        dict.fromkeys(str(value).strip() for value in payload.default_entity_types if str(value).strip())
    )
    extra_rule_ids = list(
        dict.fromkeys(str(value).strip() for value in payload.default_extra_rule_ids if str(value).strip())
    )
    from ...recognition.rules.field_subtypes import is_subtype_token

    if any(len(value) > 64 for value in [*entity_types, *extra_rule_ids]):
        raise HTTPException(status_code=400, detail="脱敏字段标识无效")
    unknown_types = [value for value in entity_types if value not in type_ids and not is_subtype_token(value)]
    if unknown_types:
        raise HTTPException(status_code=400, detail="个人默认脱敏字段中包含已下线或无权使用的类型")
    # Extension rules became built-in rules; stored ids from older clients are dropped.
    extra_rule_ids = [value for value in extra_rule_ids if value in rules]
    for rule_id in extra_rule_ids:
        entity_type = rules[rule_id]
        if entity_type not in entity_types:
            entity_types.append(entity_type)
    if not entity_types:
        raise HTTPException(status_code=400, detail="请至少选择一个默认脱敏字段")
    return entity_types, extra_rule_ids


def _custom_public(row: CustomEntityTypeRow) -> dict:
    return {
        "id": row.id,
        "category_id": row.category_id,
        "code": row.code,
        "name": row.name,
        "definition": row.definition,
        "examples": list(parse_examples(row.examples_json)),
        "pattern": row.pattern or "",
        "enabled": row.enabled,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _category_public(row: CustomEntityCategoryRow) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _dictionary_public(
    row: WhitelistEntry | BlacklistEntry,
    custom_names: dict[str, str] | None = None,
    *,
    default_type: str = "ORGANIZATION",
) -> dict:
    entity_type = getattr(row, "entity_type", None) or default_type
    return {
        "id": row.id,
        "value": row.value,
        "entity_type": entity_type,
        "field_name": (custom_names or {}).get(entity_type, ""),
        "enabled": row.enabled,
        "note": row.note,
        "created_at": row.created_at.isoformat() if row.created_at else "",
        "updated_at": row.updated_at.isoformat() if row.updated_at else "",
    }


def _whitelist_public(row: WhitelistEntry, custom_names: dict[str, str] | None = None) -> dict:
    return _dictionary_public(row, custom_names, default_type="ORGANIZATION")


def _blacklist_public(row: BlacklistEntry, custom_names: dict[str, str] | None = None) -> dict:
    return _dictionary_public(row, custom_names, default_type="PERSON")


def _custom_name_map(db: Session, user_id: str) -> dict[str, str]:
    rows = db.scalars(
        select(CustomEntityTypeRow).where(CustomEntityTypeRow.user_id == user_id)
    ).all()
    return {row.code: row.name for row in rows}


def _validate_dictionary_entity_type(db: Session, user_id: str, entity_type: str, default: str = "PERSON") -> str:
    from ...recognition.redactor import KNOWN_ENTITY_TYPES

    cleaned = str(entity_type or default).strip() or default
    if cleaned in KNOWN_ENTITY_TYPES:
        return cleaned
    custom_codes = set(
        db.scalars(
            select(CustomEntityTypeRow.code).where(CustomEntityTypeRow.user_id == user_id)
        ).all()
    )
    if cleaned in custom_codes:
        return cleaned
    raise HTTPException(status_code=400, detail="未知字段类型")


_validate_blacklist_entity_type = _validate_dictionary_entity_type


def _owned_custom_type(db: Session, user_id: str, item_id: str) -> CustomEntityTypeRow:
    row = db.get(CustomEntityTypeRow, item_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(status_code=404, detail="脱敏类型不存在")
    return row


def _owned_category(db: Session, user_id: str, item_id: str) -> CustomEntityCategoryRow:
    row = db.get(CustomEntityCategoryRow, item_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(status_code=404, detail="脱敏分类不存在")
    return row


def _owned_dictionary_entry(
    db: Session,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    user_id: str,
    item_id: str,
    label_cn: str,
):
    row = db.get(model_cls, item_id)
    if row is None or row.user_id != user_id:
        raise HTTPException(status_code=404, detail=f"{label_cn}条目不存在")
    return row


def _owned_whitelist_entry(db: Session, user_id: str, item_id: str) -> WhitelistEntry:
    return _owned_dictionary_entry(db, WhitelistEntry, user_id, item_id, "白名单")


def _owned_blacklist_entry(db: Session, user_id: str, item_id: str) -> BlacklistEntry:
    return _owned_dictionary_entry(db, BlacklistEntry, user_id, item_id, "黑名单")


def _clean_examples(values: list[str]) -> list[str]:
    result = list(
        dict.fromkeys(
            str(value).strip()
            for value in values
            if str(value).strip()
        )
    )
    if any(len(value) > 120 for value in result):
        raise HTTPException(status_code=400, detail="单个示例不能超过 120 个字符")
    return result


@router.get("/preferences")
def get_personal_preferences(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _preferences_public(db.get(UserRedactionPreference, user.id))


@router.put("/preferences")
def update_personal_preferences(
    payload: PersonalPreferencesPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    entity_types, extra_rule_ids = _normalize_preferences(db, user.id, payload)
    row = db.get(UserRedactionPreference, user.id)
    if row is None:
        insert_ignoring_duplicates(
            db,
            UserRedactionPreference,
            [
                {
                    "user_id": user.id,
                    "default_entity_types_json": json.dumps(entity_types, ensure_ascii=False),
                    "default_extra_rule_ids_json": json.dumps(extra_rule_ids, ensure_ascii=False),
                    "enable_raner": payload.enable_raner,
                    "enable_ocr": payload.enable_ocr,
                    "seal_region_enabled": payload.seal_region_enabled,
                    "signature_region_enabled": payload.signature_region_enabled,
                    "qrcode_region_enabled": payload.qrcode_region_enabled,
                    "logo_region_enabled": payload.logo_region_enabled,
                }
            ],
        )
        row = db.get(UserRedactionPreference, user.id)
    assert row is not None
    row.default_entity_types_json = json.dumps(entity_types, ensure_ascii=False)
    row.default_extra_rule_ids_json = json.dumps(extra_rule_ids, ensure_ascii=False)
    row.enable_raner = payload.enable_raner
    row.enable_ocr = payload.enable_ocr
    row.seal_region_enabled = payload.seal_region_enabled
    row.signature_region_enabled = payload.signature_region_enabled
    row.qrcode_region_enabled = payload.qrcode_region_enabled
    row.logo_region_enabled = payload.logo_region_enabled
    db.flush()
    record(
        db,
        user_id=user.id,
        action="update_personal_redaction_preferences",
        target_type="personal_settings",
        target_id=user.id,
        detail=f"types:{len(entity_types)},rules:{len(extra_rule_ids)}",
    )
    return _preferences_public(row)


@router.get("/custom-categories")
def list_custom_categories(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    rows = db.scalars(
        select(CustomEntityCategoryRow)
        .where(CustomEntityCategoryRow.user_id == user.id)
        .order_by(CustomEntityCategoryRow.created_at.asc())
    ).all()
    return {"items": [_category_public(row) for row in rows]}


@router.post("/custom-categories")
def create_custom_category(
    payload: CustomCategoryPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="分类名称不能为空")
    duplicate = db.scalar(
        select(CustomEntityCategoryRow).where(
            CustomEntityCategoryRow.user_id == user.id,
            CustomEntityCategoryRow.name == name,
        )
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="同名脱敏分类已存在")
    row = CustomEntityCategoryRow(id=new_id(), user_id=user.id, name=name)
    db.add(row)
    db.flush()
    record(
        db,
        user_id=user.id,
        action="create_custom_category",
        target_type="custom_category",
        target_id=row.id,
        detail=row.name,
    )
    return _category_public(row)


@router.put("/custom-categories/{item_id}")
def update_custom_category(
    item_id: str,
    payload: CustomCategoryPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    row = _owned_category(db, user.id, item_id)
    name = payload.name.strip()
    duplicate = db.scalar(
        select(CustomEntityCategoryRow).where(
            CustomEntityCategoryRow.user_id == user.id,
            CustomEntityCategoryRow.name == name,
            CustomEntityCategoryRow.id != row.id,
        )
    )
    if duplicate:
        raise HTTPException(status_code=400, detail="同名脱敏分类已存在")
    row.name = name
    record(
        db,
        user_id=user.id,
        action="update_custom_category",
        target_type="custom_category",
        target_id=row.id,
        detail=row.name,
    )
    return _category_public(row)


@router.delete("/custom-categories/{item_id}")
def delete_custom_category(
    item_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    row = _owned_category(db, user.id, item_id)
    if db.scalar(
        select(CustomEntityTypeRow).where(CustomEntityTypeRow.category_id == row.id).limit(1)
    ):
        raise HTTPException(status_code=400, detail="请先删除或移动该分类下的脱敏类型")
    name = row.name
    db.delete(row)
    record(
        db,
        user_id=user.id,
        action="delete_custom_category",
        target_type="custom_category",
        target_id=item_id,
        detail=name,
    )
    return {"ok": True}


@router.get("/custom-types")
def list_custom_types(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    rows = db.scalars(
        select(CustomEntityTypeRow)
        .where(CustomEntityTypeRow.user_id == user.id)
        .order_by(CustomEntityTypeRow.created_at.desc())
    ).all()
    return {"items": [_custom_public(row) for row in rows]}


def _validate_custom_pattern(pattern: str | None) -> str:
    cleaned = str(pattern or "").strip()
    if not cleaned:
        return ""
    try:
        re.compile(cleaned)
    except re.error as exc:
        raise HTTPException(status_code=400, detail=f"正则表达式语法无效：{exc}") from exc
    return cleaned


@router.post("/custom-types")
def create_custom_type(
    payload: CustomTypePayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    name = payload.name.strip()
    definition = (payload.definition or "").strip() or "用户自定义脱敏字段"
    if not name:
        raise HTTPException(status_code=400, detail="节点名称和节点定义不能为空")
    pattern = _validate_custom_pattern(payload.pattern)
    existing = db.scalar(
        select(CustomEntityTypeRow).where(
            CustomEntityTypeRow.user_id == user.id,
            CustomEntityTypeRow.name == name,
        )
    )
    if existing:
        raise HTTPException(status_code=400, detail="同名脱敏类型已存在")
    category_id = payload.category_id
    if category_id:
        _owned_category(db, user.id, category_id)
    item_id = new_id()
    row = CustomEntityTypeRow(
        id=item_id,
        user_id=user.id,
        category_id=category_id,
        code=f"CUSTOM_{item_id.replace('-', '')[:16].upper()}",
        name=name,
        definition=definition,
        examples_json=serialize_examples(_clean_examples(payload.examples)),
        pattern=pattern,
        enabled=payload.enabled,
    )
    db.add(row)
    db.flush()
    record(
        db,
        user_id=user.id,
        action="create_custom_type",
        target_type="custom_type",
        target_id=row.id,
        detail=row.name,
    )
    return _custom_public(row)


@router.put("/custom-types/{item_id}")
def update_custom_type(
    item_id: str,
    payload: CustomTypePatch,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    row = _owned_custom_type(db, user.id, item_id)
    if "category_id" in payload.model_fields_set:
        if payload.category_id:
            _owned_category(db, user.id, payload.category_id)
        row.category_id = payload.category_id
    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="节点名称和节点定义不能为空")
        duplicate = db.scalar(
            select(CustomEntityTypeRow).where(
                CustomEntityTypeRow.user_id == user.id,
                CustomEntityTypeRow.name == name,
                CustomEntityTypeRow.id != row.id,
            )
        )
        if duplicate:
            raise HTTPException(status_code=400, detail="同名脱敏类型已存在")
        row.name = name
    if payload.definition is not None:
        clean_def = payload.definition.strip()
        if not clean_def:
            raise HTTPException(status_code=400, detail="节点名称和节点定义不能为空")
        row.definition = clean_def
    if payload.examples is not None:
        row.examples_json = serialize_examples(_clean_examples(payload.examples))
    if payload.pattern is not None:
        row.pattern = _validate_custom_pattern(payload.pattern)
    if payload.enabled is not None:
        row.enabled = payload.enabled
    record(
        db,
        user_id=user.id,
        action="update_custom_type",
        target_type="custom_type",
        target_id=row.id,
        detail=row.name,
    )
    return _custom_public(row)


@router.delete("/custom-types/{item_id}")
def delete_custom_type(
    item_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    row = _owned_custom_type(db, user.id, item_id)
    examples = list(parse_examples(row.examples_json))
    if examples:
        raise HTTPException(
            status_code=400,
            detail=f"自定义字段「{row.name}」下包含 {len(examples)} 个词条，请先清空词条后再删除该字段",
        )
    name = row.name
    code = row.code
    db.delete(row)
    pref = db.get(UserRedactionPreference, user.id)
    if pref is not None:
        current_types = _json_string_list(pref.default_entity_types_json)
        if code in current_types:
            next_types = [t for t in current_types if t != code]
            if next_types:
                pref.default_entity_types_json = json.dumps(next_types, ensure_ascii=False)
    record(
        db,
        user_id=user.id,
        action="delete_custom_type",
        target_type="custom_type",
        target_id=item_id,
        detail=name,
    )
    return {"ok": True}


def _list_dictionary_entries(
    db: Session,
    user_id: str,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    *,
    default_type: str,
) -> dict:
    custom_names = _custom_name_map(db, user_id)
    rows = db.scalars(
        select(model_cls)
        .where(model_cls.user_id == user_id)
        .order_by(model_cls.created_at.desc())
    ).all()
    return {
        "items": [
            _dictionary_public(row, custom_names, default_type=default_type)
            for row in rows
        ]
    }


def _expand_batch_entries(
    db: Session,
    user_id: str,
    payload: DictionaryCreatePayload,
    *,
    default_type: str,
    empty_error: str,
    length_error: str,
) -> list[tuple[str, str, str]]:
    expanded: list[tuple[str, str, str]] = []
    default_validated = _validate_dictionary_entity_type(
        db, user_id, payload.entity_type or default_type, default=default_type
    )
    default_note = str(payload.note or "").strip()
    validated_cache: dict[str, str] = {default_validated: default_validated}

    def resolve_type(raw_type: str | None) -> str:
        candidate = str(raw_type or "").strip() or default_validated
        if candidate not in validated_cache:
            validated_cache[candidate] = _validate_dictionary_entity_type(
                db, user_id, candidate, default=default_type
            )
        return validated_cache[candidate]

    for entry in payload.entries:
        val = str(entry.value or "").strip()
        if not val:
            continue
        etype = resolve_type(entry.entity_type)
        note = str(entry.note if entry.note is not None else default_note).strip()
        expanded.append((val, etype, note))

    if not payload.entries:
        raw_values = ([payload.value] if payload.value else []) + list(payload.values)
        for raw_val in raw_values:
            val = str(raw_val or "").strip()
            if val:
                expanded.append((val, default_validated, default_note))

    if not expanded:
        raise HTTPException(status_code=400, detail=empty_error)
    if any(len(val) > 500 for val, _, _ in expanded):
        raise HTTPException(status_code=400, detail=length_error)
    return expanded


def _find_opposite_conflicts(
    db: Session,
    user_id: str,
    opposite_cls: type[WhitelistEntry] | type[BlacklistEntry],
    wanted_pairs: Iterable[tuple[str, str | None]],
    *,
    only_enabled: bool = True,
    match_type: bool = True,
) -> list[WhitelistEntry | BlacklistEntry]:
    pairs = [(n, et) for n, et in wanted_pairs if n]
    if not pairs:
        return []
    stmt = select(opposite_cls).where(opposite_cls.user_id == user_id)
    if only_enabled:
        stmt = stmt.where(opposite_cls.enabled.is_(True))
    candidates = db.scalars(stmt).all()
    matched: list[WhitelistEntry | BlacklistEntry] = []
    for row in candidates:
        row_norm = row.normalized_value or normalize_whitelist_value(row.value)
        row_compact = compact_whitelist_value(row_norm)
        row_type = str(getattr(row, "entity_type", "") or "").strip()
        for target_norm, target_type in pairs:
            target_compact = compact_whitelist_value(target_norm)
            value_match = row_norm == target_norm or bool(
                row_compact and target_compact and row_compact == target_compact
            )
            if not value_match:
                continue
            if not match_type or not target_type or row_type == target_type:
                matched.append(row)
                break
    return matched


def _upsert_dictionary_entries(
    db: Session,
    user_id: str,
    payload: DictionaryCreatePayload,
    *,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    opposite_cls: type[WhitelistEntry] | type[BlacklistEntry],
    default_type: str,
    label_cn: str,
    target_key: str,
) -> dict:
    entries = _expand_batch_entries(
        db,
        user_id,
        payload,
        default_type=default_type,
        empty_error=f"请填写至少一条{label_cn}内容",
        length_error=f"单条{label_cn}内容不能超过 500 个字符",
    )

    wanted_preview_pairs = [
        (normalize_whitelist_value(val), etype) for val, etype, _ in entries
    ]
    if payload.reject_conflict:
        opposite_label = "黑名单" if label_cn == "白名单" else "白名单"
        conflicts = _find_opposite_conflicts(
            db,
            user_id,
            opposite_cls,
            wanted_preview_pairs,
            only_enabled=True,
            match_type=True,
        )
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail=f"「{conflicts[0].value}」已在脱敏{opposite_label}中（同类型），不能直接加入{label_cn}",
            )

    existing_by_pair: dict[tuple[str, str], WhitelistEntry | BlacklistEntry] = {}
    existing_by_compact_pair: dict[tuple[str, str], WhitelistEntry | BlacklistEntry] = {}
    for row in db.scalars(select(model_cls).where(model_cls.user_id == user_id)).all():
        r_type = str(getattr(row, "entity_type", None) or default_type).strip() or default_type
        existing_by_pair[(row.normalized_value, r_type)] = row
        c_key = compact_whitelist_value(row.normalized_value)
        if c_key and (c_key, r_type) not in existing_by_compact_pair:
            existing_by_compact_pair[(c_key, r_type)] = row

    wanted_pairs: list[tuple[str, str]] = []
    new_rows: list[dict] = []
    for value, entity_type, note in entries:
        normalized = normalize_whitelist_value(value)
        if not normalized or (normalized, entity_type) in wanted_pairs:
            continue
        c_norm = compact_whitelist_value(normalized)
        row = existing_by_pair.get((normalized, entity_type)) or (
            existing_by_compact_pair.get((c_norm, entity_type)) if c_norm else None
        )
        if row is None:
            wanted_pairs.append((normalized, entity_type))
            new_rows.append(
                {
                    "id": new_id(),
                    "user_id": user_id,
                    "value": value,
                    "normalized_value": normalized,
                    "entity_type": entity_type,
                    "enabled": True,
                    "note": note,
                }
            )
        else:
            wanted_pairs.append((row.normalized_value, entity_type))
            row.value = value
            row.entity_type = entity_type
            row.enabled = True
            if note:
                row.note = note
    db.flush()
    insert_ignoring_duplicates(db, model_cls, new_rows)
    disabled_conflicts: list[str] = []
    if wanted_pairs:
        for conflict in _find_opposite_conflicts(
            db,
            user_id,
            opposite_cls,
            wanted_pairs,
            only_enabled=not payload.remove_conflict,
            match_type=not payload.remove_conflict,
        ):
            if payload.remove_conflict:
                db.delete(conflict)
            else:
                if conflict.enabled:
                    disabled_conflicts.append(conflict.value)
                conflict.enabled = False
    wanted_norms = [norm for norm, _ in wanted_pairs]
    rows_by_pair = {
        (row.normalized_value, str(getattr(row, "entity_type", None) or default_type)): row
        for row in db.scalars(
            select(model_cls).where(
                model_cls.user_id == user_id,
                model_cls.normalized_value.in_(wanted_norms),
            )
        )
    }
    changed = [rows_by_pair[pair] for pair in wanted_pairs if pair in rows_by_pair]
    custom_names = _custom_name_map(db, user_id)
    record(
        db,
        user_id=user_id,
        action=f"add_{target_key}",
        target_type=target_key,
        detail=f"{len(changed)} entries",
    )
    return {
        "items": [
            _dictionary_public(row, custom_names, default_type=default_type)
            for row in changed
        ],
        "count": len(changed),
        "conflicts_disabled": disabled_conflicts,
    }


def _update_dictionary_entry(
    db: Session,
    user_id: str,
    item_id: str,
    payload: DictionaryPatch,
    *,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    opposite_cls: type[WhitelistEntry] | type[BlacklistEntry],
    default_type: str,
    label_cn: str,
    target_key: str,
) -> dict:
    row = _owned_dictionary_entry(db, model_cls, user_id, item_id, label_cn)
    next_value = payload.value.strip() if payload.value is not None else row.value
    next_normalized = normalize_whitelist_value(next_value)
    if not next_normalized:
        raise HTTPException(status_code=400, detail=f"{label_cn}内容不能为空")
    next_type = (
        _validate_dictionary_entity_type(db, user_id, payload.entity_type, default=default_type)
        if payload.entity_type is not None
        else (getattr(row, "entity_type", None) or default_type)
    )
    if payload.value is not None or payload.entity_type is not None:
        duplicate = db.scalar(
            select(model_cls).where(
                model_cls.user_id == user_id,
                model_cls.normalized_value == next_normalized,
                model_cls.entity_type == next_type,
                model_cls.id != row.id,
            )
        )
        if duplicate:
            raise HTTPException(status_code=400, detail=f"{label_cn}中已存在相同内容与类型的词条")
        row.value = next_value
        row.normalized_value = next_normalized
        row.entity_type = next_type
    if payload.enabled is not None:
        row.enabled = payload.enabled
    if payload.note is not None:
        row.note = payload.note.strip()
    if row.enabled:
        for conflict in _find_opposite_conflicts(
            db,
            user_id,
            opposite_cls,
            [(row.normalized_value, row.entity_type)],
            only_enabled=True,
            match_type=True,
        ):
            conflict.enabled = False
    custom_names = _custom_name_map(db, user_id)
    record(
        db,
        user_id=user_id,
        action=f"update_{target_key}",
        target_type=target_key,
        target_id=row.id,
        detail=row.value,
    )
    return _dictionary_public(row, custom_names, default_type=default_type)


def _delete_dictionary_entry(
    db: Session,
    user_id: str,
    item_id: str,
    *,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    label_cn: str,
    target_key: str,
) -> dict:
    row = _owned_dictionary_entry(db, model_cls, user_id, item_id, label_cn)
    value = row.value
    db.delete(row)
    record(
        db,
        user_id=user_id,
        action=f"delete_{target_key}",
        target_type=target_key,
        target_id=item_id,
        detail=value,
    )
    return {"ok": True}


def _bulk_dictionary_action(
    db: Session,
    user_id: str,
    payload: DictionaryBulkPayload,
    *,
    model_cls: type[WhitelistEntry] | type[BlacklistEntry],
    opposite_cls: type[WhitelistEntry] | type[BlacklistEntry],
    label_cn: str,
    target_key: str,
) -> dict:
    if not payload.ids:
        raise HTTPException(status_code=400, detail=f"请选择{label_cn}条目")
    rows = db.scalars(
        select(model_cls).where(
            model_cls.user_id == user_id,
            model_cls.id.in_(set(payload.ids)),
        )
    ).all()
    if len(rows) != len(set(payload.ids)):
        raise HTTPException(status_code=404, detail=f"部分{label_cn}条目不存在")
    enabled_pairs: list[tuple[str, str | None]] = []
    for row in rows:
        if payload.action == "delete":
            db.delete(row)
        else:
            row.enabled = payload.action == "enable"
            if row.enabled:
                enabled_pairs.append((row.normalized_value, getattr(row, "entity_type", None)))
    if enabled_pairs:
        for conflict in _find_opposite_conflicts(
            db, user_id, opposite_cls, enabled_pairs, only_enabled=True, match_type=True
        ):
            conflict.enabled = False
    record(
        db,
        user_id=user_id,
        action=f"{payload.action}_{target_key}",
        target_type=target_key,
        detail=f"{len(rows)} entries",
    )
    return {"ok": True, "count": len(rows)}


@router.get("/whitelist")
def list_whitelist(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _list_dictionary_entries(
        db, user.id, WhitelistEntry, default_type="ORGANIZATION"
    )


@router.post("/whitelist")
def create_whitelist_entries(
    payload: WhitelistCreatePayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _upsert_dictionary_entries(
        db,
        user.id,
        payload,
        model_cls=WhitelistEntry,
        opposite_cls=BlacklistEntry,
        default_type="ORGANIZATION",
        label_cn="白名单",
        target_key="whitelist",
    )


@router.put("/whitelist/{item_id}")
def update_whitelist_entry(
    item_id: str,
    payload: WhitelistPatch,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _update_dictionary_entry(
        db,
        user.id,
        item_id,
        payload,
        model_cls=WhitelistEntry,
        opposite_cls=BlacklistEntry,
        default_type="ORGANIZATION",
        label_cn="白名单",
        target_key="whitelist",
    )


@router.delete("/whitelist/{item_id}")
def delete_whitelist_entry(
    item_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _delete_dictionary_entry(
        db,
        user.id,
        item_id,
        model_cls=WhitelistEntry,
        label_cn="白名单",
        target_key="whitelist",
    )


@router.post("/whitelist/bulk")
def bulk_whitelist_action(
    payload: WhitelistBulkPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _bulk_dictionary_action(
        db,
        user.id,
        payload,
        model_cls=WhitelistEntry,
        opposite_cls=BlacklistEntry,
        label_cn="白名单",
        target_key="whitelist",
    )


@router.get("/blacklist")
def list_blacklist(
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _list_dictionary_entries(
        db, user.id, BlacklistEntry, default_type="PERSON"
    )


@router.post("/blacklist")
def create_blacklist_entries(
    payload: BlacklistCreatePayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _upsert_dictionary_entries(
        db,
        user.id,
        payload,
        model_cls=BlacklistEntry,
        opposite_cls=WhitelistEntry,
        default_type="PERSON",
        label_cn="黑名单",
        target_key="blacklist",
    )


@router.put("/blacklist/{item_id}")
def update_blacklist_entry(
    item_id: str,
    payload: BlacklistPatch,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _update_dictionary_entry(
        db,
        user.id,
        item_id,
        payload,
        model_cls=BlacklistEntry,
        opposite_cls=WhitelistEntry,
        default_type="PERSON",
        label_cn="黑名单",
        target_key="blacklist",
    )


@router.delete("/blacklist/{item_id}")
def delete_blacklist_entry(
    item_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _delete_dictionary_entry(
        db,
        user.id,
        item_id,
        model_cls=BlacklistEntry,
        label_cn="黑名单",
        target_key="blacklist",
    )


@router.post("/blacklist/bulk")
def bulk_blacklist_action(
    payload: BlacklistBulkPayload,
    db: Session = Depends(get_db),
    user: User = Depends(scoped_user),
):
    return _bulk_dictionary_action(
        db,
        user.id,
        payload,
        model_cls=BlacklistEntry,
        opposite_cls=WhitelistEntry,
        label_cn="黑名单",
        target_key="blacklist",
    )

