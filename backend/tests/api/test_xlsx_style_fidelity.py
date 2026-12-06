"""Regression tests for faithful Excel original style preservation and stale view refresh."""
from __future__ import annotations

import json
import os
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.formats.xlsx.xlsx_io import WORKBOOK_STYLE_VERSION, extract_xlsx_workbook, workbook_to_preview_html


def _build_styled_xlsx() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
            '<Override PartName="/xl/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>'
            "</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="简单" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
            '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme" Target="theme/theme1.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/theme/theme1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office Theme">'
            "<a:themeElements><a:clrScheme name=\"Office\">"
            '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1>'
            '<a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
            '<a:dk2><a:srgbClr val="1F497D"/></a:dk2>'
            '<a:lt2><a:srgbClr val="EEECE1"/></a:lt2>'
            '<a:accent1><a:srgbClr val="4F81BD"/></a:accent1>'
            '<a:accent2><a:srgbClr val="C0504D"/></a:accent2>'
            '<a:accent3><a:srgbClr val="9BBB59"/></a:accent3>'
            '<a:accent4><a:srgbClr val="8064A2"/></a:accent4>'
            '<a:accent5><a:srgbClr val="4BACC6"/></a:accent5>'
            '<a:accent6><a:srgbClr val="F79646"/></a:accent6>'
            '<a:hlink><a:srgbClr val="0000FF"/></a:hlink>'
            '<a:folHlink><a:srgbClr val="800080"/></a:folHlink>'
            "</a:clrScheme></a:themeElements></a:theme>",
        )
        # Fonts:
        # 0: default theme=1 (dk1 = #000000), Arial 11
        # 1: red rgb=FFFF0000, Courier New 12, bold val=0 (must NOT be bold), underline, strike
        # 2: white theme=0 (lt1 = #FFFFFF) on dark fill
        # 3: custom indexed color index=8 -> #123456
        zf.writestr(
            "xl/styles.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<fonts count="4">'
            '<font><sz val="11"/><color theme="1"/><name val="Arial"/></font>'
            '<font><b val="0"/><i val="false"/><u/><strike/><sz val="12"/><color rgb="FFFF0000"/><name val="Courier New"/></font>'
            '<font><b/><sz val="11"/><color theme="0"/><name val="Calibri"/></font>'
            '<font><sz val="11"/><color indexed="8"/><name val="SimSun"/></font>'
            "</fonts>"
            '<fills count="3">'
            '<fill><patternFill patternType="none"/></fill>'
            '<fill><patternFill patternType="gray125"/></fill>'
            '<fill><patternFill patternType="solid"><bgColor rgb="FF1F4E79"/></patternFill></fill>'
            "</fills>"
            '<borders count="2">'
            "<border><left/><right/><top/><bottom/></border>"
            '<border><bottom style="medium"><color rgb="FF333333"/></bottom></border>'
            "</borders>"
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="4">'
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
            '<xf numFmtId="0" fontId="1" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>'
            '<xf numFmtId="0" fontId="2" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
            '<xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1"/>'
            "</cellXfs>"
            "<colors><indexedColors>"
            + "".join(
                f'<rgbColor rgb="FF{("123456" if i == 8 else "000000")}"/>'
                for i in range(10)
            )
            + "</indexedColors></colors>"
            "</styleSheet>",
        )
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="4" uniqueCount="4">'
            "<si><t>Theme black text</t></si>"
            "<si><t>Red non-bold underlined</t></si>"
            "<si><t>White on dark navy</t></si>"
            "<si>"
            '<r><rPr><color rgb="FF008000"/><b/><rFont val="Georgia"/></rPr><t>Green bold </t></r>'
            '<r><rPr><color rgb="FF0000FF"/><u/></rPr><t>Blue underline</t></r>'
            "</si>"
            "</sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<cols><col min="3" max="3" width="20" style="3"/></cols>'
            "<sheetData>"
            '<row r="1">'
            '<c r="A1" t="s" s="0"><v>0</v></c>'
            '<c r="B1" t="s" s="1"><v>1</v></c>'
            '<c r="C1" t="s"><v>0</v></c>'
            "</row>"
            '<row r="2" s="2" customFormat="1">'
            '<c r="A2" t="s"><v>2</v></c>'
            '<c r="B2" t="s" s="0"><v>3</v></c>'
            "</row>"
            "</sheetData>"
            "</worksheet>",
        )
    return buf.getvalue()


class XlsxStyleFidelityTest(unittest.TestCase):
    def test_preserves_theme_colors_rich_runs_custom_indexed_and_row_col_inheritance(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "styled.xlsx"
            path.write_bytes(_build_styled_xlsx())
            wb = extract_xlsx_workbook(path)
        self.assertEqual(wb["styleVersion"], WORKBOOK_STYLE_VERSION)
        rows = wb["sheets"][0]["rows"]
        a1, b1, c1 = rows[0]["cells"]
        a2, b2, _c2 = rows[1]["cells"]

        # theme="1" must map to dk1 (#000000), never white
        self.assertEqual(a1["style"]["color"], "#000000")
        self.assertEqual(a1["style"]["fontFamily"], "Arial")

        # b val="0" must not be bold; underline, strike, and medium border preserved
        self.assertNotIn("bold", b1["style"])
        self.assertNotIn("italic", b1["style"])
        self.assertTrue(b1["style"]["underline"])
        self.assertTrue(b1["style"]["strike"])
        self.assertEqual(b1["style"]["color"], "#FF0000")
        self.assertEqual(b1["style"]["borders"]["bottom"], "2px solid #333333")

        # C1 has no explicit cell s, inherits col style 3 -> custom indexedColors[8] = #123456
        self.assertEqual(c1["style"]["color"], "#123456")
        self.assertEqual(c1["style"]["fontFamily"], "SimSun")

        # A2 inherits row s="2" customFormat="1" -> theme="0" white text on bgColor navy fill
        self.assertEqual(a2["style"]["color"], "#FFFFFF")
        self.assertEqual(a2["style"]["background"], "#1F4E79")
        self.assertTrue(a2["style"]["bold"])

        # B2 preserves rich-text runs with distinct run colors and fonts
        self.assertEqual(len(b2["runs"]), 2)
        self.assertEqual(b2["runs"][0]["text"], "Green bold ")
        self.assertEqual(b2["runs"][0]["style"]["color"], "#008000")
        self.assertTrue(b2["runs"][0]["style"]["bold"])
        self.assertEqual(b2["runs"][0]["style"]["fontFamily"], "Georgia")
        self.assertEqual(b2["runs"][1]["text"], "Blue underline")
        self.assertEqual(b2["runs"][1]["style"]["color"], "#0000FF")
        self.assertTrue(b2["runs"][1]["style"]["underline"])

        html = workbook_to_preview_html(wb)
        self.assertIn("#008000", html)
        self.assertIn("#0000FF", html)
        self.assertIn("2px solid #333333", html)

    def test_stale_cached_workbook_without_style_version_rebuilds_from_original(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            prev = {k: os.environ.get(k) for k in ("SZZZ_DATA_DIR", "SZZZ_ADMIN_USERNAME", "SZZZ_ADMIN_PASSWORD")}
            os.environ["SZZZ_DATA_DIR"] = str(root / "data")
            os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
            os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
            import app.core.db as db_mod
            from app.core.orm import Document
            from app.services import document_service as docs

            db_mod.engine = None
            db_mod.SessionLocal = None
            from app.api.web import create_app

            client = TestClient(create_app())
            try:
                client.post(
                    "/api/auth/register",
                    json={"email": "alice@example.com", "username": "alice", "password": "secret12", "display_name": "alice"},
                )
                up = client.post(
                    "/api/documents/upload",
                    files={"file": ("styled.xlsx", _build_styled_xlsx(), "application/octet-stream")},
                )
                self.assertEqual(up.status_code, 200, up.text)
                doc_id = up.json()["id"]

                # Simulate an old pre-fix view-workbook.json with wrong #FFFFFF text and no styleVersion
                with db_mod.SessionLocal() as session:
                    row = session.get(Document, doc_id)
                    view_path = docs._view_path(row, "workbook")
                stale = json.loads(view_path.read_bytes())
                stale.pop("styleVersion", None)
                stale["sheets"][0]["rows"][0]["cells"][0]["style"]["color"] = "#FFFFFF"
                view_path.write_text(json.dumps(stale, ensure_ascii=False), encoding="utf-8")

                reloaded = client.get(f"/api/documents/{doc_id}/sheets/0")
                self.assertEqual(reloaded.status_code, 200, reloaded.text)
                wb = reloaded.json()["sourceFile"]["workbook"]
                self.assertEqual(wb["styleVersion"], WORKBOOK_STYLE_VERSION)
                self.assertEqual(wb["sheets"][0]["rows"][0]["cells"][0]["style"]["color"], "#000000")
            finally:
                client.close()
                if db_mod.engine is not None:
                    db_mod.engine.dispose()
                for k, v in prev.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
