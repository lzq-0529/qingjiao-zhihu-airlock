from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from typing import Any


from .field_registry import MERGED_ENTITY_TYPES as _MERGED_ENTITY_TYPES


TOOL_VERSION = "0.1.0"


@dataclass(frozen=True)
class EntityItem:
    id: str
    original_text: str
    redacted_text: str
    entity_type: str
    source: str
    confidence: float
    start: int
    end: int
    confirmed: bool = False
    role: str | None = None
    field_name: str | None = None
    custom_type_id: str | None = None
    rule_id: str | None = None
    subtype: str | None = None
    rendered_text: str | None = None
    output_mode: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class RegionItem:
    """A page-space proposal used for irreversible visual redaction."""

    id: str
    page: int
    bbox: tuple[float, float, float, float]
    entity_type: str
    source: str
    confidence: float
    confirmed: bool = False
    redaction_disabled: bool = False
    action: str = "black_box"
    recognized_text: str = ""
    model_version: str | None = None
    page_width: float | None = None
    page_height: float | None = None
    coordinate_space: str = "pdf_points"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["bbox"] = list(self.bbox)
        return data


@dataclass
class RedactionMap:
    source_file: str | None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    tool_version: str = TOOL_VERSION
    items: list[EntityItem] = field(default_factory=list)
    exclusions: list[EntityItem] = field(default_factory=list)
    regions: list[RegionItem] = field(default_factory=list)
    region_exclusions: list[RegionItem] = field(default_factory=list)
    pdf_layout: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    source_digest: str | None = None
    source_binary_digest: str | None = None
    redaction_mode: str = "placeholder"
    locked_types: list[str] = field(default_factory=list)
    review_revision: int = 0
    output_policy: dict[str, Any] = field(default_factory=dict)
    column_rules: list[dict[str, Any]] = field(default_factory=list)
    cad_entity_snapshots: dict[str, dict[str, str]] = field(default_factory=dict)

    @property
    def statistics(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for item in self.items:
            counts[item.entity_type] = counts.get(item.entity_type, 0) + 1
        return {
            "total": len(self.items),
            "region_total": len(self.regions),
            **counts,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_file": self.source_file,
            "created_at": self.created_at,
            "tool_version": self.tool_version,
            "items": [item.to_dict() for item in self.items],
            "exclusions": [item.to_dict() for item in self.exclusions],
            "regions": [item.to_dict() for item in self.regions],
            "region_exclusions": [item.to_dict() for item in self.region_exclusions],
            "pdf_layout": {
                item_id: [dict(mark) for mark in marks]
                for item_id, marks in self.pdf_layout.items()
            },
            "source_digest": self.source_digest,
            "source_binary_digest": self.source_binary_digest,
            "redaction_mode": self.redaction_mode,
            "locked_types": list(dict.fromkeys(self.locked_types)),
            "review_revision": self.review_revision,
            "output_policy": self.output_policy,
            "column_rules": self.column_rules,
            "cad_entity_snapshots": self.cad_entity_snapshots,
            "restorable": self.restorable,
            "statistics": self.statistics,
        }

    @property
    def restorable(self) -> bool:
        from .strategies import map_is_restorable
        return map_is_restorable(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RedactionMap":
        if not isinstance(data, dict):
            raise ValueError("脱敏映射表格式无效")
        allowed = {item.name for item in fields(EntityItem)}
        region_allowed = {item.name for item in fields(RegionItem)}
        required_item_keys = (
            "id",
            "original_text",
            "redacted_text",
            "entity_type",
            "source",
            "confidence",
            "start",
            "end",
        )

        def parse_items(key: str) -> list[EntityItem]:
            raw_list = data.get(key)
            if raw_list is None:
                return []
            if not isinstance(raw_list, (list, tuple)):
                raise ValueError(f"脱敏映射字段 {key} 格式无效")
            parsed: list[EntityItem] = []
            for raw in raw_list:
                if not isinstance(raw, dict):
                    raise ValueError("脱敏映射条目格式无效")
                if any(k not in raw or raw[k] is None for k in required_item_keys):
                    raise ValueError("脱敏映射条目缺少必要字段")
                for str_key in ("id", "original_text", "redacted_text", "entity_type", "source"):
                    if not isinstance(raw.get(str_key), str):
                        raise ValueError(f"脱敏映射条目字段 {str_key} 类型无效")
                for opt_str_key in ("role", "field_name", "custom_type_id", "rule_id", "subtype", "rendered_text", "output_mode"):
                    val = raw.get(opt_str_key)
                    if val is not None and not isinstance(val, str):
                        raise ValueError(f"脱敏映射条目字段 {opt_str_key} 类型无效")
                if isinstance(raw.get("start"), bool) or isinstance(raw.get("end"), bool) or isinstance(raw.get("confidence"), bool):
                    raise ValueError("脱敏映射条目数值字段类型无效")
                try:
                    start = int(raw["start"])
                    end = int(raw["end"])
                    confidence = float(raw["confidence"])
                except (TypeError, ValueError) as exc:
                    raise ValueError("脱敏映射条目数值字段格式无效") from exc
                kwargs: dict[str, Any] = {
                    name: _MERGED_ENTITY_TYPES.get(value, value) if name == "entity_type" else value
                    for name, value in raw.items()
                    if name in allowed
                }
                kwargs["start"] = start
                kwargs["end"] = end
                kwargs["confidence"] = confidence
                kwargs["confirmed"] = bool(raw.get("confirmed", False))
                parsed.append(EntityItem(**kwargs))
            return parsed

        def parse_regions(key: str) -> list[RegionItem]:
            raw_list = data.get(key)
            if raw_list is None:
                return []
            if not isinstance(raw_list, (list, tuple)):
                raise ValueError(f"脱敏区域字段 {key} 格式无效")
            result: list[RegionItem] = []
            for raw in raw_list:
                if not isinstance(raw, dict):
                    continue
                values = {name: value for name, value in raw.items() if name in region_allowed}
                bbox = values.get("bbox")
                if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                    continue
                try:
                    values["bbox"] = tuple(float(value) for value in bbox)
                    values["page"] = int(values.get("page") or 0)
                    values["confidence"] = float(values.get("confidence") or 0)
                    for str_key in ("id", "entity_type", "source"):
                        if not isinstance(values.get(str_key), str):
                            raise TypeError(str_key)
                    if values["page"] < 1:
                        continue
                    x0, y0, x1, y1 = values["bbox"]
                    if x1 <= x0 or y1 <= y0:
                        continue
                    result.append(RegionItem(**values))
                except (TypeError, ValueError):
                    continue
            return result

        def parse_pdf_layout() -> dict[str, list[dict[str, Any]]]:
            raw_layout = data.get("pdf_layout")
            if raw_layout is None:
                return {}
            if not isinstance(raw_layout, dict):
                raise ValueError("pdf_layout 格式无效")
            result: dict[str, list[dict[str, Any]]] = {}
            for raw_id, raw_marks in raw_layout.items():
                item_id = str(raw_id or "").strip()
                if not item_id or not isinstance(raw_marks, list):
                    continue
                marks: list[dict[str, Any]] = []
                for raw_mark in raw_marks:
                    if not isinstance(raw_mark, dict):
                        continue
                    bbox = raw_mark.get("bbox")
                    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
                        continue
                    try:
                        page = int(raw_mark.get("page") or 0)
                        values = [float(value) for value in bbox]
                    except (TypeError, ValueError):
                        continue
                    if (
                        page < 1
                        or any(value < 0 or value > 1 for value in values)
                        or values[2] <= values[0]
                        or values[3] <= values[1]
                    ):
                        continue
                    marks.append(
                        {
                            "page": page,
                            "bbox": values,
                            "coordinate_space": "normalized",
                        }
                    )
                if marks:
                    result[item_id] = marks
            return result

        try:
            review_revision = max(0, int(data.get("review_revision") or 0))
        except (TypeError, ValueError):
            review_revision = 0
        raw_locked_types = data.get("locked_types")
        if raw_locked_types is None:
            locked_types: list[str] = []
        elif isinstance(raw_locked_types, (list, tuple, set)):
            if any(not isinstance(t, str) for t in raw_locked_types):
                raise ValueError("锁定字段类型格式无效")
            locked_types = list(
                dict.fromkeys(
                    value
                    for value in raw_locked_types
                    if value.strip()
                )
            )
        else:
            raise ValueError("锁定字段类型格式无效")
        source_file = data.get("source_file")
        if source_file is not None and not isinstance(source_file, str):
            raise ValueError("source_file 格式无效")
        from .strategies import configure_output_policy
        from .column_rules import normalize_column_rules
        cad_snapshots = data.get("cad_entity_snapshots", {})
        if not isinstance(cad_snapshots, dict) or len(cad_snapshots) > 500000:
            raise ValueError("CAD 对象映射格式无效")
        for key, snapshot in cad_snapshots.items():
            if not isinstance(key, str) or len(key) > 100 or not isinstance(snapshot, dict) or set(snapshot) != {"original", "redacted", "kind"}:
                raise ValueError("CAD 对象映射格式无效")
            if any(not isinstance(value, str) or len(value) > 1_000_000 for value in snapshot.values()) or snapshot["kind"] not in {"TEXT", "MTEXT", "ATTRIB", "ATTDEF", "DIMENSION"}:
                raise ValueError("CAD 对象映射内容无效")
        result = cls(
            source_file=source_file,
            created_at=str(data.get("created_at") or datetime.now(timezone.utc).isoformat()),
            tool_version=str(data.get("tool_version") or TOOL_VERSION),
            items=parse_items("items"),
            exclusions=parse_items("exclusions"),
            regions=parse_regions("regions"),
            region_exclusions=parse_regions("region_exclusions"),
            pdf_layout=parse_pdf_layout(),
            source_digest=str(data.get("source_digest") or "") or None,
            source_binary_digest=str(data.get("source_binary_digest") or "") or None,
            redaction_mode=str(data.get("redaction_mode") or "placeholder"),
            locked_types=locked_types,
            review_revision=review_revision,
            column_rules=normalize_column_rules(data.get("column_rules")),
            cad_entity_snapshots={key: dict(value) for key, value in cad_snapshots.items()},
        )
        configure_output_policy(result, data.get("output_policy"))
        return result
