"""Exported Office files must not keep originals outside the visible text."""
import io
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from docx import Document

from app.formats.docx.docx_io import export_redacted_docx, extract_docx_redaction_text
from app.domain.models import EntityItem, RedactionMap
from app.formats.office.office_scrub import audit_office_package, scrub_office_package

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

DOCUMENT = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="{W}"
  xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
  xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"
  xmlns:w16se="http://schemas.microsoft.com/office/word/2015/wordml/symex"
  xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
  mc:Ignorable="w14 w16se">
<w:body>
<w:p w14:paraId="1A2B3C4D"><w:r><w:t>甲方张三，电话13800138000。</w:t></w:r></w:p>
<w:p><w:del w:id="1" w:author="李编辑" w:date="2026-01-01T00:00:00Z"><w:r><w:delText>原住址：杭州市西湖区文三路100号</w:delText></w:r></w:del>
<w:ins w:id="2" w:author="李编辑" w:date="2026-01-01T00:00:00Z"><w:r><w:t>新增条款</w:t></w:r></w:ins></w:p>
<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText xml:space="preserve"> HYPERLINK "mailto:zhangsan@example.com" </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>联系我们</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
<w:p><w:r><w:drawing><wp:inline><wp:docPr id="1" name="图片 1" descr="张三身份证正面"/></wp:inline></w:drawing></w:r></w:p>
<w:sectPr/>
</w:body>
</w:document>"""

CORE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>张三的合同</dc:title><dc:creator>王律师</dc:creator><cp:lastModifiedBy>李编辑</cp:lastModifiedBy>
</cp:coreProperties>"""

APP = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
<Company>某某律师事务所</Company><Manager>王主任</Manager></Properties>"""

PEOPLE = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">
<w15:person w15:author="李编辑"><w15:presenceInfo w15:providerId="AD" w15:userId="lbj@corp.cn"/></w15:person>
</w15:people>"""


def _docx(path: Path) -> None:
    Document().save(path)
    with zipfile.ZipFile(path) as source:
        parts = {name: source.read(name) for name in source.namelist()}
    parts["word/document.xml"] = DOCUMENT.encode()
    parts["docProps/core.xml"] = CORE.encode()
    parts["docProps/app.xml"] = APP.encode()
    parts["word/people.xml"] = PEOPLE.encode()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for name, data in parts.items():
            target.writestr(name, data)


def _item(text: str, original: str, token: str, kind: str) -> EntityItem:
    start = text.index(original)
    return EntityItem(
        id=token, original_text=original, redacted_text=token, entity_type=kind,
        source="regex", confidence=1.0, start=start, end=start + len(original),
    )


def _package_text(path: Path | io.BytesIO) -> str:
    with zipfile.ZipFile(path) as archive:
        return "\n".join(
            archive.read(name).decode("utf-8", "ignore")
            for name in archive.namelist()
            if name.endswith((".xml", ".rels"))
        )


class OfficeScrubTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.source = Path(self.tmp.name) / "in.docx"
        self.output = Path(self.tmp.name) / "out.docx"
        _docx(self.source)
        text = extract_docx_redaction_text(self.source)
        self.map = RedactionMap(
            source_file="in.docx",
            items=[
                _item(text, "张三", "【姓名1】", "PERSON"),
                _item(text, "13800138000", "【电话1】", "PHONE"),
            ],
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_export_leaves_no_original_or_editor_in_any_part(self) -> None:
        export_redacted_docx(self.source, self.output, self.map)
        package = _package_text(self.output)
        for leaked in ("张三", "13800138000", "zhangsan@example.com", "文三路", "李编辑", "王律师",
                       "某某律师事务所", "王主任", "lbj@corp.cn"):
            self.assertNotIn(leaked, package)
        self.assertIn("新增条款", extract_docx_redaction_text(self.output))
        self.assertIn("【姓名1】身份证正面", package)
        self.assertIn("mailto:【邮箱】", package)

    def test_namespace_prefixes_survive_for_word(self) -> None:
        export_redacted_docx(self.source, self.output, self.map)
        with zipfile.ZipFile(self.output) as archive:
            document = archive.read("word/document.xml").decode()
        self.assertIn('mc:Ignorable="w14 w16se"', document)
        self.assertRegex(document, r'xmlns:w14="[^"]+"')
        self.assertRegex(document, r'xmlns:w16se="[^"]+"')
        self.assertIn("w14:paraId", document)
        self.assertIn("<wp:docPr", document)
        self.assertNotRegex(document, r"xmlns:ns\d")
        Document(self.output)

    def test_audit_reports_residual_outside_scrubbed_parts(self) -> None:
        export_redacted_docx(self.source, self.output, self.map)
        self.assertEqual(audit_office_package(self.output, self.map)["residual"], [])

        with zipfile.ZipFile(self.output) as source:
            parts = {name: source.read(name) for name in source.namelist()}
        parts["word/embeddings/note.xml"] = "<n>张三</n>".encode()
        parts["word/media/image1.png"] = b"png"
        leaked = Path(self.tmp.name) / "leaked.docx"
        with zipfile.ZipFile(leaked, "w") as target:
            for name, data in parts.items():
                target.writestr(name, data)
        report = audit_office_package(leaked, self.map)
        self.assertEqual(report["inventory"]["media"], 1)
        self.assertEqual(report["inventory"]["embedded"], 1)

    def test_scrub_is_idempotent(self) -> None:
        export_redacted_docx(self.source, self.output, self.map)
        first = self.output.read_bytes()
        counts = scrub_office_package(self.output, self.map)
        self.assertEqual(counts["revisions"], 0)
        self.assertEqual(counts["values"], 0)
        self.assertEqual(
            re.sub(rb"\s", b"", _package_text(self.output).encode()),
            re.sub(rb"\s", b"", _package_text_from_bytes(first).encode()),
        )

    def test_audit_multi_pattern_counts_match_non_overlapping_string_counts(self) -> None:
        path = Path(self.tmp.name) / "counts.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", f'<w:document xmlns:w="{W}"><w:p><w:r><w:t>aaaaa</w:t></w:r></w:p></w:document>')
        mapping = RedactionMap(
            source_file="counts.docx",
            items=[
                EntityItem("1", "aa", "{{字段_0001}}", "CUSTOM", "test", 1.0, 0, 2),
                EntityItem("2", "aaa", "{{字段_0002}}", "CUSTOM", "test", 1.0, 0, 3),
            ],
        )
        counts = {item["text"]: item["count"] for item in audit_office_package(path, mapping)["residual"]}
        self.assertEqual(counts, {"aaa": 1, "aa": 2})


class PresentationAndWorkbookScrubTest(unittest.TestCase):
    PARTS = {
        "ppt/commentAuthors.xml": '<p:cmAuthorLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
        '<p:cmAuthor id="0" name="李编辑" initials="LBJ" lastIdx="1" clrIdx="0"/></p:cmAuthorLst>',
        "ppt/slideMasters/slideMaster1.xml": '<p:sldMaster xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:t>张三律所 13800138000</a:t></p:sldMaster>',
        "xl/comments1.xml": '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<authors><author>李编辑</author></authors><commentList><comment ref="A1" authorId="0">'
        '<text><r><t>找张三确认</t></r></text></comment></commentList></comments>',
        "xl/persons/person.xml": '<personList xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
        '<person displayName="李编辑" id="{1}" userId="lbj@corp.cn" providerId="AD"/></personList>',
        "xl/pivotCache/pivotCacheRecords1.xml": '<pivotCacheRecords xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<r><s v="张三"/><n v="3"/></r></pivotCacheRecords>',
        "ppt/slides/_rels/slide1.xml.rels": '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId9" Type="http://x/hyperlink" Target="mailto:zhangsan@example.com" TargetMode="External"/>'
        "</Relationships>",
    }

    def test_side_parts_are_cleaned(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pack.zip"
            with zipfile.ZipFile(path, "w") as archive:
                for name, xml in self.PARTS.items():
                    archive.writestr(name, xml)
            redaction_map = RedactionMap(
                source_file="x",
                items=[EntityItem("1", "张三", "【姓名1】", "PERSON", "model", 1.0, 0, 2)],
            )
            scrub_office_package(path, redaction_map)
            package = _package_text(path)
        for leaked in ("张三", "李编辑", "LBJ", "lbj@corp.cn", "13800138000", "zhangsan@example.com"):
            self.assertNotIn(leaked, package)
        self.assertIn("【姓名1】律所", package)
        self.assertIn('v="【姓名1】"', package)

    def test_xlsx_sheet_name_is_redacted_audited_and_restored(self) -> None:
        from app.formats.xlsx.xlsx_io import (
            extract_xlsx_redaction_text,
            extract_xlsx_text,
            extract_xlsx_workbook,
            redact_xlsx,
            restore_xlsx,
        )
        from tests.formats.test_text_redaction import _write_minimal_xlsx

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source = tmp_path / "sheet_probe.xlsx"
            _write_minimal_xlsx(source, [["联系人电话", "13800138000"]])
            with zipfile.ZipFile(source) as zf:
                parts = {name: zf.read(name) for name in zf.namelist()}
            parts["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(
                b'name="Sheet1"', 'name="客户_13999990005"'.encode("utf-8")
            )
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as zf:
                for name, data in parts.items():
                    zf.writestr(name, data)

            for mode in ("placeholder", "asterisk", "black_box"):
                out_path = tmp_path / f"out_{mode}.xlsx"
                rmap = redact_xlsx(source, out_path, redaction_mode=mode)
                originals = {item.original_text for item in rmap.items}
                self.assertIn("13999990005", originals)
                self.assertIn("13800138000", originals)
                self.assertEqual(audit_office_package(out_path, rmap)["residual"], [])
                with zipfile.ZipFile(out_path) as zf:
                    for member in zf.namelist():
                        raw = zf.read(member)
                        for enc in ("utf-8", "utf-16le", "gbk"):
                            self.assertNotIn("13999990005".encode(enc), raw)
                            self.assertNotIn("13800138000".encode(enc), raw)
                if mode == "placeholder":
                    restored = tmp_path / "restored.xlsx"
                    restore_xlsx(out_path, restored, rmap)
                    self.assertEqual(extract_xlsx_text(source), extract_xlsx_text(restored))
                    self.assertEqual(
                        extract_xlsx_redaction_text(source),
                        extract_xlsx_redaction_text(restored),
                    )
                    self.assertEqual(
                        extract_xlsx_workbook(restored)["sheets"][0]["name"],
                        "客户_13999990005",
                    )


def _package_text_from_bytes(data: bytes) -> str:
    with io.BytesIO(data) as stream:
        return _package_text(stream)


if __name__ == "__main__":
    unittest.main()
