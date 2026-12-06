from __future__ import annotations

import base64
import io
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from openpyxl import Workbook, load_workbook

from app.domain.models import RedactionMap
from app.formats.xlsx.xlsx_io import redact_xlsx_result, _build_xlsx_text_layout, _plan_column_rules, highlight_xlsx
from app.domain.column_rules import normalize_column_rules
from app.domain.redaction_mode import rendered_items
from tests.formats.test_redaction_modes import _docx, _xlsx, _pptx, _docx_text, _xlsx_text, _pptx_text, PHONE, TEXT


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv("SZZZ_LEXICON_ISOLATE", "1")
    monkeypatch.setenv("SZZZ_NER_DISABLED", "1")


def rule(header="手机号", **extra):
    return {"id": "r1", "action": "redact", "entity_type": "PHONE", "header": {"match": "literal", "pattern": header}, **extra}


def test_scoped_columns_before_ner_preserve_headers_formulas_and_unmatched_cells(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "客户"
    sheet.append(["手机号", "名称", "白名单", "计算"])
    sheet.append(["NOT_A_PHONE", "项目经理", PHONE, "=SUM(1,2)"])
    sheet.append(["13800138001", "张三", "13800138002", "=SUM(2,3)"])
    other = workbook.create_sheet("其他")
    other.append(["手机号"])
    other.append(["UNCHANGED"])
    source, target = tmp_path / "source.xlsx", tmp_path / "output.xlsx"
    workbook.save(source)
    rules = [rule(sheets=["客户"], start_row=2, end_row=2), rule("白名单", id="whitelist", action="skip", sheets=["客户"]), rule("计算", id="formula", sheets=["客户"])]
    seen = []
    import app.formats.xlsx.xlsx_io as module
    original_detect = module.detect_entities
    def record(text, **kwargs):
        seen.append(text)
        return original_detect(text, **kwargs)
    with patch.object(module, "detect_entities", side_effect=record):
        result = redact_xlsx_result(source, target, entity_types=["PHONE"], column_rules=rules)
    exported = load_workbook(target, data_only=False)
    assert exported["客户"]["A1"].value == "手机号"
    assert exported["客户"]["A2"].value.startswith("{{电话_")
    assert exported["客户"]["C2"].value == PHONE
    assert exported["客户"]["C3"].value == "13800138002"
    assert exported["客户"]["D2"].value == "=SUM(1,2)"
    assert exported["其他"]["A2"].value == "UNCHANGED"
    assert "NOT_A_PHONE" not in seen and PHONE not in seen and "白名单" not in seen
    assert any(item.source == "column_rule" and item.original_text == "NOT_A_PHONE" for item in result.redaction_map.items)
    assert result.redaction_map.column_rules == normalize_column_rules(rules)
    assert RedactionMap.from_dict(result.redaction_map.to_dict()).column_rules == result.redaction_map.column_rules


def test_first_matching_rule_wins_and_no_match_keeps_old_pipeline(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["手机号"])
    sheet.append([PHONE])
    source, legacy, unmatched, skipped = [tmp_path / filename for filename in ("source.xlsx", "legacy.xlsx", "unmatched.xlsx", "skipped.xlsx")]
    workbook.save(source)
    first = redact_xlsx_result(source, legacy, entity_types=["PHONE"])
    second = redact_xlsx_result(source, unmatched, entity_types=["PHONE"], column_rules=[rule("不存在")])
    assert second.redacted_text == first.redacted_text
    result = redact_xlsx_result(source, skipped, entity_types=["PHONE"], column_rules=[rule(action="skip"), rule(id="second")])
    assert result.redacted_text == result.source_text
    assert load_workbook(skipped).active["A2"].value == PHONE


@pytest.mark.parametrize("mode,expected", [("partial", "138****8000"), ("blank", ""), ("keep", PHONE), ("full", "***********")])
def test_shared_resolver_parity_across_txt_docx_xlsx_pptx_and_pdf(mode, expected, tmp_path):
    from app.services.engine import redact_text_payload, redact_docx_payload, redact_xlsx_payload, pptx_payload, redact_pdf_payload
    policy = {"types": {"PHONE": {"mode": mode, **({"keep_start": 3, "keep_end": 4} if mode == "partial" else {})}}, "redact_names": True}
    common = {"entity_types": ["PHONE"], "output_policy": policy}
    results = [redact_text_payload({**common, "text": TEXT})]
    for filename, data, call, read in (("张三.docx", _docx(), redact_docx_payload, _docx_text), ("张三.xlsx", _xlsx(), redact_xlsx_payload, _xlsx_text), ("张三.pptx", _pptx(), lambda p: pptx_payload(p, "redact"), _pptx_text)):
        result = call({**common, "filename": filename, "file_base64": base64.b64encode(data).decode()})
        assert "张三" not in result["filename"]
        visible = read(result["file_base64"])
        if expected:
            assert expected in visible
        if mode != "keep":
            assert PHONE not in visible
        results.append(result)
    fitz = pytest.importorskip("fitz")
    document = fitz.open()
    document.new_page().insert_text((72, 72), f"Phone {PHONE}")
    pdf_data = document.tobytes()
    document.close()
    result = redact_pdf_payload({**common, "filename": "张三.pdf", "min_chars_per_page": 0, "file_base64": base64.b64encode(pdf_data).decode()})
    assert not result["redacted_preview_pdf_error"], result["redacted_preview_pdf_error"]
    pdf = fitz.open(stream=base64.b64decode(result["file_base64"]), filetype="pdf")
    visible = "".join(page.get_text() for page in pdf)
    pdf.close()
    if expected:
        assert expected in visible
    if mode != "keep":
        assert PHONE not in visible
    results.append(result)
    for result in results:
        mapping = result["redaction_map"]
        assert mapping["output_policy"] == policy or mapping["output_policy"]["types"]["PHONE"]["mode"] == mode
        assert mapping["items"][0]["redacted_text"].startswith("{{")
        assert mapping["items"][0]["rendered_text"] == expected
        assert result["restorable"] == (mode == "keep")


def test_20000_cells_column_plan_and_write_highlight_are_bounded(tmp_path):
    """Real OOXML round trip; covers cells, replacements, writer and both highlights."""
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["手机号", "名称", "无需脱敏", "备注"])
    for index in range(5000):
        sheet.append([f"138{index:08d}", f"用户{index}", "保留", f"记录{index}"])
    source, target = tmp_path / "20k.xlsx", tmp_path / "redacted.xlsx"
    workbook.save(source)
    started = time.perf_counter()
    result = redact_xlsx_result(source, target, entity_types=[], column_rules=[rule()], output_policy={"types": {"PHONE": {"mode": "partial", "keep_start": 3, "keep_end": 4}}})
    written = time.perf_counter() - started
    assert len(result.redaction_map.items) == 5000
    highlight_xlsx(source, tmp_path / "original.xlsx", result.redaction_map.items, side="original")
    highlight_xlsx(target, tmp_path / "highlight.xlsx", rendered_items(result.redaction_map.items, "placeholder"), side="redacted")
    total = time.perf_counter() - started
    # Very generous budget detects a return to entity×cell scans on ordinary CI.
    assert written < 20 and total < 40, (written, total)
    assert load_workbook(target).active["A5001"].value == "138****4999"
