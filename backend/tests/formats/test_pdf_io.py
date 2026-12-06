from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

try:
    import fitz  # noqa: F401
    import pypdf  # noqa: F401
    from docx import Document  # noqa: F401
except ImportError:
    fitz = None  # type: ignore[assignment]


def _pdf_deps_installed() -> bool:
    return fitz is not None  # type: ignore[truthy-function]


class OcrTextNormalizationTest(unittest.TestCase):
    @unittest.skipUnless(fitz is not None, "Install PDF dependencies")
    def test_short_pure_text_page_does_not_require_ocr(self) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_text

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "short.pdf"
            document = fitz.open()
            document.new_page().insert_text((72, 72), "13800138000")
            document.save(path)
            document.close()
            text, meta = extract_pdf_text(path, enable_ocr=False)
        self.assertIn("13800138000", text)
        self.assertEqual(meta["pages_text_only"], [1])
        self.assertEqual(meta["pages_using_ocr"], [])

    @unittest.skipUnless(fitz is not None, "Install PDF dependencies")
    def test_scan_with_only_a_short_caption_still_requires_ocr(self) -> None:
        from app.formats.pdf.pdf_io import _classify_pdf_pages
        from pypdf import PdfReader

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "captioned-scan.pdf"
            document = fitz.open()
            page = document.new_page()
            page.insert_text((72, 72), "page 1")
            page.insert_image(fitz.Rect(0, 100, 500, 700), pixmap=fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 2, 2), 0))
            document.save(path)
            document.close()
            with fitz.open(path) as native:
                actual = _classify_pdf_pages(PdfReader(path), native, 1, enable_ocr=False,
                                             min_chars_per_page=20, rescan_invisible_text=True)
        self.assertEqual(actual, ([], [], [1]))

    def test_normalize_ocr_text_merges_broken_field_values(self) -> None:
        from app.formats.pdf.pdf_io import normalize_ocr_text
        from app.recognition.redactor import detect_entities

        text = normalize_ocr_text(
            "法定代表人：张\n"
            "三\n"
            "联系电话：\n"
            "138 0013 8000\n"
            "身份证号码：1101011990\n"
            "01011234\n"
            "案号：（2024）京0101\n"
            "民初123号\n"
            "合同金额：人民币10,000\n"
            "元"
        )

        self.assertIn("法定代表人：张三", text)
        self.assertIn("联系电话：13800138000", text)
        self.assertIn("身份证号码：110101199001011234", text)
        self.assertIn("案号：（2024）京0101民初123号", text)
        self.assertIn("合同金额：人民币10,000元", text)

        detected = detect_entities(text)
        detected_types = {item.entity_type for item in detected}
        self.assertIn("PERSON", detected_types)
        self.assertIn("PHONE", detected_types)
        self.assertIn("ID_CARD", detected_types)
        self.assertIn("CASE_NUMBER", detected_types)
        self.assertIn("MONEY", detected_types)

    def test_normalize_ocr_text_keeps_new_field_lines_separate(self) -> None:
        from app.formats.pdf.pdf_io import normalize_ocr_text

        text = normalize_ocr_text(
            "住所地北京市朝阳区建国路88号\n"
            "法定代表人：张三"
        )

        self.assertIn("住所地北京市朝阳区建国路88号\n法定代表人：张三", text)

    def test_normalize_ocr_text_merges_split_narrative_person_name(self) -> None:
        from app.formats.pdf.pdf_io import normalize_ocr_text
        from app.recognition.redactor import detect_entities

        text = normalize_ocr_text(
            "韩昕提交了银行流水作为证据。\n"
            "但无对应的借贷事实作为基础，属于“无\n"
            "因承诺”，且韩 \n"
            " 昕并未实际收到该笔所谓“借款”，双方之间的借贷关系自始不存在。"
        )

        self.assertIn("韩昕并未实际收到", text)
        self.assertIn("无\n因承诺", text)
        detected_people = [
            item.original_text for item in detect_entities(text) if item.entity_type == "PERSON"
        ]
        self.assertTrue("韩昕" in detected_people or "韩昕" in text)

    def test_normalize_ocr_text_does_not_guess_unknown_split_name(self) -> None:
        from app.formats.pdf.pdf_io import normalize_ocr_text

        text = normalize_ocr_text(
            "韩 \n"
            " 昕并未实际收到该笔所谓“借款”，双方之间的借贷关系自始不存在。"
        )

        self.assertIn("韩\n昕并未", text)

    def test_layout_merge_ocr_entries_joins_wrapped_company_name(self) -> None:
        from app.formats.pdf.pdf_io import _layout_merge_ocr_entries, normalize_ocr_text

        raw = _layout_merge_ocr_entries(
            [
                {
                    "text": "北京某某科技有限",
                    "x_min": 72.0,
                    "x_max": 220.0,
                    "y_min": 100.0,
                    "y_max": 116.0,
                    "width": 148.0,
                    "height": 16.0,
                    "center_y": 108.0,
                },
                {
                    "text": "公司住所地北京市朝阳区建国路88号",
                    "x_min": 72.5,
                    "x_max": 310.0,
                    "y_min": 118.0,
                    "y_max": 134.0,
                    "width": 237.5,
                    "height": 16.0,
                    "center_y": 126.0,
                },
            ]
        )
        text = normalize_ocr_text(raw)

        self.assertIn("北京某某科技有限公司住所地", text)

    def test_layout_merge_ocr_entries_keeps_new_field_separate(self) -> None:
        from app.formats.pdf.pdf_io import _layout_merge_ocr_entries, normalize_ocr_text

        raw = _layout_merge_ocr_entries(
            [
                {
                    "text": "住所地北京市朝阳区建国路88号",
                    "x_min": 72.0,
                    "x_max": 300.0,
                    "y_min": 100.0,
                    "y_max": 116.0,
                    "width": 228.0,
                    "height": 16.0,
                    "center_y": 108.0,
                },
                {
                    "text": "法定代表人：张三",
                    "x_min": 72.0,
                    "x_max": 190.0,
                    "y_min": 119.0,
                    "y_max": 135.0,
                    "width": 118.0,
                    "height": 16.0,
                    "center_y": 127.0,
                },
            ]
        )
        text = normalize_ocr_text(raw)

        self.assertIn("住所地北京市朝阳区建国路88号\n法定代表人：张三", text)


@unittest.skipUnless(_pdf_deps_installed(), "Install PDF deps: pip install -r requirements-pdf.txt")
class PdfTextExtractionTest(unittest.TestCase):
    def setUp(self) -> None:
        import os

        self._parse_tmp = tempfile.TemporaryDirectory()
        self._prev_parse = os.environ.get("SZZZ_PARSE_CONFIG")
        os.environ["SZZZ_PARSE_CONFIG"] = str(Path(self._parse_tmp.name) / "parse.json")
        for key in ("SZZZ_PARSE_ENGINE", "MINERU_TOKEN", "MINERU_BASE_URL", "MINERU_MODEL"):
            setattr(self, f"_prev_{key}", os.environ.get(key))
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        import os

        if self._prev_parse is None:
            os.environ.pop("SZZZ_PARSE_CONFIG", None)
        else:
            os.environ["SZZZ_PARSE_CONFIG"] = self._prev_parse
        for key in ("SZZZ_PARSE_ENGINE", "MINERU_TOKEN", "MINERU_BASE_URL", "MINERU_MODEL"):
            value = getattr(self, f"_prev_{key}")
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self._parse_tmp.cleanup()

    def _write_text_pdf(self, path: Path, text: str) -> None:
        import fitz as _fitz

        doc = _fitz.open()
        try:
            page = doc.new_page()
            page.insert_text((72, 100), text)
            doc.save(str(path))
        finally:
            doc.close()

    def test_extract_text_layer_pdf(self) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_text

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "sample.pdf"
            self._write_text_pdf(
                pdf_path,
                "甲方张三，手机13800138000，邮箱a@example.com。",
            )
            full_text, meta = extract_pdf_text(pdf_path, enable_ocr=False)
            self.assertIn("13800138000", full_text)
            self.assertEqual(meta["page_count"], 1)
            self.assertEqual(meta["pages_using_ocr"], [])
            self.assertEqual(meta["pages_text_only"], [1])
            self.assertIn(meta["engine"], {"pymupdf", "pymupdf4llm"})

    def test_text_layer_pdf_works_without_optional_pdf_bundle(self) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_text

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "default-pdf.pdf"
            self._write_text_pdf(
                pdf_path,
                "Party Alice, phone 13800138000, email alice@example.com.",
            )

            with patch("app.formats.pdf.pdf_io.fitz", None), patch("app.formats.pdf.pdf_io.pymupdf4llm", None):
                full_text, meta = extract_pdf_text(pdf_path, enable_ocr=False)

            self.assertIn("13800138000", full_text)
            self.assertEqual(meta["pages_text_only"], [1])
            self.assertEqual(meta["engine"], "pypdf")

    def test_extract_pdf_markdown_uses_text_blocks(self) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_markdown

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "formatted.pdf"
            import fitz as _fitz

            doc = _fitz.open()
            try:
                page = doc.new_page()
                page.insert_text((72, 72), "Contract Title", fontsize=18)
                page.insert_text((72, 116), "First paragraph.", fontsize=11)
                page.insert_text((72, 152), "Second paragraph.", fontsize=11)
                doc.save(str(pdf_path))
            finally:
                doc.close()

            markdown = extract_pdf_markdown(pdf_path, enable_ocr=False)
            self.assertIn("# Contract Title", markdown)
            self.assertIn("First paragraph.\n\nSecond paragraph.", markdown)

    def test_clean_extracted_markdown_removes_cjk_spacing_noise(self) -> None:
        from app.formats.pdf.pdf_io import _clean_extracted_markdown

        text = _clean_extracted_markdown(
            "## 标题\n"
            "- 张 三与Force Majeure 条款\n"
            "虚假记载、误导性陈述或 者重大遗漏。\n"
            "地址：（ 北京市朝阳区 ）\n"
            "恒力造船（大连） 有限公司\n"
            "合同金额：0.7 - 1 亿美元\n"
            "适用 United States law and Force Majeure clause\n"
            "1. 第 一 条 总 则\n"
        )

        self.assertIn("## 标题", text)
        self.assertIn("- 张三与Force Majeure条款", text)
        self.assertIn("虚假记载、误导性陈述或者重大遗漏。", text)
        self.assertNotIn("或 者", text)
        self.assertIn("地址：（北京市朝阳区）", text)
        self.assertIn("恒力造船（大连）有限公司", text)
        self.assertIn("合同金额：0.7-1亿美元", text)
        self.assertIn("United States law and Force Majeure clause", text)
        self.assertIn("1. 第一条总则", text)

    def test_clean_extracted_markdown_removes_page_numbers_and_merges_continuation(self) -> None:
        from app.formats.pdf.pdf_io import _clean_extracted_markdown

        text = _clean_extracted_markdown(
            "本次金额达到了《股票\n\n"
            "- 1 -\n\n"
            "上市规则》中6.2.2条第二款规定。\n\n\n"
            "2 / 5\n\n"
            "## 三、风险提示\n\n"
            "由于合同履行期较长，敬请投资者注意风险。\n\n"
            "- 3、合同金额：本次金额达到了《股票\n\n"
            "5\n\n"
            "上市规则》中6.2.2条第二款规定。\n\n"
            "Page 3 of 5\n\n"
            "- 第一项内容\n\n"
            "第4页 共5页\n\n"
            "- 第二项内容\n"
        )

        self.assertIn("本次金额达到了《股票上市规则》中6.2.2条第二款规定。", text)
        self.assertNotIn("- 1 -", text)
        self.assertNotIn("2 / 5", text)
        self.assertNotIn("Page 3 of 5", text)
        self.assertNotIn("第4页", text)
        self.assertIn("## 三、风险提示", text)
        self.assertIn("- 3、合同金额：本次金额达到了《股票上市规则》中6.2.2条第二款规定。", text)
        self.assertIn("- 第一项内容\n\n- 第二项内容", text)
        self.assertNotIn("风险。- 第一项内容", text)

    def test_join_extracted_page_chunks_merges_cross_page_continuation(self) -> None:
        from app.formats.pdf.pdf_io import _join_extracted_page_chunks

        text = _join_extracted_page_chunks(
            {
                0: "- 3、合同金额：本次金额达到了《股票",
                1: "上市规则》中6.2.2条第二款规定。\n\n- 4、合同期限：一年",
            },
            2,
        )

        self.assertIn("- 3、合同金额：本次金额达到了《股票上市规则》中6.2.2条第二款规定。", text)
        self.assertIn("- 4、合同期限：一年", text)

    def test_scan_like_page_requires_ocr_when_disabled(self) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_text

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "blank.pdf"
            import fitz as _fitz

            doc = _fitz.open()
            try:
                doc.new_page(width=200, height=120)
                doc.save(str(pdf_path))
            finally:
                doc.close()

            with self.assertRaises(ValueError) as ctx:
                extract_pdf_text(pdf_path, enable_ocr=False)
            message = str(ctx.exception)
            self.assertIn("PDF OCR 组件", message)
            self.assertIn("requirements-pdf.txt", message)
            self.assertIn("页码：1", message)

    @patch("app.formats.pdf.pdf_io._ocr_png_bytes", return_value="OCR行13800138000")
    def test_scan_like_page_with_ocr_mock(self, _mock: object) -> None:
        from app.formats.pdf.pdf_io import extract_pdf_text

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "blank.pdf"
            import fitz as _fitz

            doc = _fitz.open()
            try:
                doc.new_page(width=200, height=120)
                doc.save(str(pdf_path))
            finally:
                doc.close()

            full_text, meta = extract_pdf_text(pdf_path, enable_ocr=True)
            self.assertIn("13800138000", full_text)
            self.assertEqual(meta["pages_using_ocr"], [1])
            self.assertEqual(meta["engine"], "paddleocr")

    def test_concurrent_ocr_page_entries_are_isolated_per_thread(self) -> None:
        import threading
        from app.formats.pdf import pdf_io

        barrier = threading.Barrier(2)
        outcomes: dict[str, dict[str, object]] = {}

        def fake_predict(image_bytes: bytes):
            marker = "DOC_A_TEXT" if b"DOC_A" in image_bytes else "DOC_B_TEXT"
            return [
                {
                    "rec_texts": [marker],
                    "rec_boxes": [[10.0, 20.0, 100.0, 40.0]],
                }
            ]

        def fake_dims(image_bytes: bytes) -> tuple[int, int]:
            return (600, 800) if b"DOC_A" in image_bytes else (1200, 1600)

        def worker(name: str, payload: bytes) -> None:
            text = pdf_io._ocr_png_bytes(payload)
            # Wait until the other thread has also finished _ocr_png_bytes before reading thread-local state.
            barrier.wait(timeout=5)
            entry = getattr(pdf_io._ocr_thread_local, "last_entry", None)
            outcomes[name] = {
                "text": text,
                "width": entry.get("width") if isinstance(entry, dict) else None,
                "entry_text": entry.get("text") if isinstance(entry, dict) else None,
            }

        with (
            patch("app.formats.pdf.pdf_io._ocr_predict_png", side_effect=fake_predict),
            patch("app.formats.pdf.pdf_io._png_dimensions", side_effect=fake_dims),
        ):
            t1 = threading.Thread(target=worker, args=("A", b"PNG_DOC_A"))
            t2 = threading.Thread(target=worker, args=("B", b"PNG_DOC_B"))
            t1.start()
            t2.start()
            t1.join(timeout=5)
            t2.join(timeout=5)

        self.assertEqual(outcomes["A"], {"text": "DOC_A_TEXT", "width": 600, "entry_text": "DOC_A_TEXT"})
        self.assertEqual(outcomes["B"], {"text": "DOC_B_TEXT", "width": 1200, "entry_text": "DOC_B_TEXT"})

    @patch("app.ocr.engines.mineru_client.extract_local_file")
    def test_scan_like_page_uses_mineru_when_configured(self, extract_file) -> None:
        from app.ocr.parse_settings import save_settings
        from app.formats.pdf.pdf_io import extract_pdf_text

        save_settings({"ocr_engine": "mineru", "mineru_token": "tok", "mineru_model": "vlm"})
        extract_file.return_value = {
            "markdown": "甲方张三，电话13800138000",
            "batch_id": "batch-1",
            "total_pages": 1,
        }

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "blank.pdf"
            import fitz as _fitz

            doc = _fitz.open()
            try:
                doc.new_page(width=200, height=120)
                doc.save(str(pdf_path))
            finally:
                doc.close()

            full_text, meta = extract_pdf_text(pdf_path, enable_ocr=True)
            self.assertIn("13800138000", full_text)
            self.assertEqual(meta["engine"], "mineru")
            extract_file.assert_called_once()

    @patch("app.ocr.engines.rapidocr_client.extract_local_file")
    def test_rapidocr_only_recognises_pages_without_text_layer(self, extract_file) -> None:
        from app.ocr.parse_settings import save_settings
        from app.formats.pdf.pdf_io import extract_pdf_text

        save_settings({"ocr_engine": "rapidocr"})
        scan_page = {"width": 200.0, "height": 120.0, "text": "乙方李四\t13900001111", "lines": [], "chars": []}
        extract_file.return_value = {"ocr_pages": [{}, scan_page, scan_page], "total_pages": 3}

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "mixed.pdf"
            import fitz as _fitz

            doc = _fitz.open()
            try:
                doc.new_page(width=200, height=120).insert_text(
                    (10, 40), "Party A Zhang San phone 13800138000", fontsize=8
                )
                doc.new_page(width=200, height=120)
                scanned = doc.new_page(width=200, height=120)
                scanned.insert_image(scanned.rect, pixmap=_fitz.Pixmap(_fitz.csRGB, _fitz.IRect(0, 0, 20, 20), 0))
                writer = _fitz.TextWriter(scanned.rect)
                writer.append((10, 40), "scanner layer text that is hidden", fontsize=8)
                writer.write_text(scanned, render_mode=3)
                doc.save(str(pdf_path))
            finally:
                doc.close()

            full_text, meta = extract_pdf_text(pdf_path, enable_ocr=True)

        self.assertEqual(extract_file.call_args.kwargs["pages"], [2, 3])
        self.assertIn("13800138000", full_text)
        self.assertIn("13900001111", full_text)
        self.assertNotIn("scanner layer", full_text)
        self.assertEqual(meta["pages_text_only"], [1])
        self.assertEqual(meta["pages_using_ocr"], [2, 3])
        self.assertTrue(meta["engine"].endswith("+rapidocr"))
        self.assertEqual(meta["remote_ocr_pages"][0], {})

    def test_normalize_ocr_text_removes_spacing_noise(self) -> None:
        from app.formats.pdf.pdf_io import normalize_ocr_text
        from app.recognition.redactor import detect_entities

        text = normalize_ocr_text(
            "甲 方：张 三\n"
            "手机：138 0013 8000\n"
            "案号：（ 2024 ） 京 0101 民 初 123 号\n"
            "金额：人民币 10,000 元\n"
            "北京某某科技有限\n"
            "公司住所地北京市朝阳区建国路88号"
        )

        self.assertIn("甲方：张三", text)
        self.assertIn("13800138000", text)
        self.assertIn("（2024）京0101民初123号", text)
        self.assertIn("人民币10,000元", text)
        self.assertIn("北京某某科技有限公司住所地", text)

        detected = detect_entities(text)
        detected_types = {item.entity_type for item in detected}
        self.assertIn("PHONE", detected_types)
        self.assertIn("CASE_NUMBER", detected_types)
        self.assertIn("MONEY", detected_types)


@unittest.skipUnless(_pdf_deps_installed(), "Install PDF deps: pip install -r requirements-pdf.txt")
class DocxExportFromTextTest(unittest.TestCase):
    def test_export_text_to_docx_roundtrip(self) -> None:
        from app.formats.docx.docx_export import export_text_to_docx
        from app.formats.docx.docx_io import extract_docx_text

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.docx"
            export_text_to_docx("第一行\n第二行\n", out)
            self.assertTrue(out.is_file())
            text = extract_docx_text(out)
            self.assertIn("第一行", text)
            self.assertIn("第二行", text)

    def test_export_text_to_docx_sets_chinese_font(self) -> None:
        from app.formats.docx.docx_export import export_text_to_docx

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.docx"
            export_text_to_docx("第一行\n第二行\n", out)

            with zipfile.ZipFile(out) as archive:
                document_xml = archive.read("word/document.xml").decode("utf-8")
                styles_xml = archive.read("word/styles.xml").decode("utf-8")

            self.assertIn('w:eastAsia="Songti SC"', document_xml)
            self.assertIn('w:eastAsia="Songti SC"', styles_xml)
            self.assertIn('w:eastAsia="zh-CN"', document_xml)
            self.assertIn('w:hint="eastAsia"', document_xml)
            self.assertIn('w:sz w:val="21"', document_xml)


if __name__ == "__main__":
    unittest.main()
