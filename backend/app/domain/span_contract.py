"""Canonical offsets are Python Unicode code points, half-open [start, end)."""
from .models import RedactionMap

def validate_map(text: str, redaction_map: RedactionMap):
    cursor = 0
    for item in sorted(redaction_map.items, key=lambda x: (x.start, x.end)):
        if item.start < cursor or item.end <= item.start or item.end > len(text):
            raise ValueError('字段位置重叠或超出原文，请重新选择字段后再导出。')
        if text[item.start:item.end] != item.original_text:
            raise ValueError('字段与当前原文不一致，请重新识别，避免误替换。')
        if not item.redacted_text or not item.redacted_text.strip():
            raise ValueError('替换值不能为空；无需脱敏时请使用“不脱敏”。')
        cursor = item.end
    return [(item.start, item.end, item.redacted_text) for item in redaction_map.items]
