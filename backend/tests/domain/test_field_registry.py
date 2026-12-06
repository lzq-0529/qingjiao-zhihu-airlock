import unittest

from app.domain.field_registry import (
    BUILTIN_HINTS,
    DEFAULT_ENTITY_TYPES,
    DEFAULT_PERSONAL_ENTITY_TYPES,
    DISPLAY_LABELS,
    EXTRA_ENTITY_LABELS,
    FIELD_GROUPS,
    FIELD_REGISTRY,
    HIGHLIGHT_PALETTE,
    KNOWN_ENTITY_TYPES,
    MERGED_ENTITY_TYPES,
    RETIRED_ENTITY_TYPES,
    SELECTABLE_ENTITY_TYPES,
    TOKEN_LABELS,
    UI_LABELS,
    merge_entity_type,
)
from app.domain.highlight_palette import highlight_accent, highlight_fill
from app.domain.lexicon import TOKEN_LABELS as LEXICON_TOKEN_LABELS
from app.domain.models import _MERGED_ENTITY_TYPES as MODELS_MERGED_TYPES
from app.recognition.redactor import (
    DEFAULT_ENTITY_TYPES as REDACTOR_DEFAULTS,
    DISPLAY_LABELS as REDACTOR_LABELS,
    KNOWN_ENTITY_TYPES as REDACTOR_KNOWN,
)
from app.recognition.rules.any_rules import catalog_payload


class FieldRegistryTest(unittest.TestCase):
    def test_single_source_of_truth_consistency(self):
        self.assertEqual(DISPLAY_LABELS, REDACTOR_LABELS)
        self.assertEqual(DEFAULT_ENTITY_TYPES, REDACTOR_DEFAULTS)
        self.assertEqual(KNOWN_ENTITY_TYPES, REDACTOR_KNOWN)
        self.assertEqual(TOKEN_LABELS, LEXICON_TOKEN_LABELS)
        self.assertEqual(MERGED_ENTITY_TYPES, MODELS_MERGED_TYPES)

    def test_every_selectable_type_has_label_group_and_palette(self):
        for code in SELECTABLE_ENTITY_TYPES:
            with self.subTest(code=code):
                self.assertTrue(DISPLAY_LABELS.get(code))
                self.assertTrue(UI_LABELS.get(code))
                self.assertTrue(TOKEN_LABELS.get(code))
                self.assertIn(code, HIGHLIGHT_PALETTE)
                self.assertTrue(highlight_fill(code))
                self.assertTrue(highlight_accent(code))

    def test_catalog_payload_exposes_unified_metadata(self):
        payload = catalog_payload()
        self.assertEqual(payload["groups"], FIELD_GROUPS)
        self.assertEqual(payload["default_entity_types"], DEFAULT_PERSONAL_ENTITY_TYPES)
        self.assertEqual(set(payload["retired_entity_types"]), set(RETIRED_ENTITY_TYPES))
        self.assertEqual(payload["merged_entity_types"], MERGED_ENTITY_TYPES)
        catalog_ids = [item["id"] for item in payload["types"]]
        self.assertEqual(tuple(catalog_ids), SELECTABLE_ENTITY_TYPES)
        for item in payload["types"]:
            self.assertEqual(
                item["default_enabled"],
                item["id"] in DEFAULT_PERSONAL_ENTITY_TYPES,
            )

    def test_merge_entity_type_folds_retired_types(self):
        self.assertEqual(merge_entity_type("HONORIFIC"), "JOB_TITLE")
        self.assertEqual(merge_entity_type("PERSON"), "PERSON")
        self.assertEqual(len(FIELD_REGISTRY), len(DISPLAY_LABELS))

    def test_numeric_boundary_prevents_blacklist_from_slicing_decimals(self):
        from app.domain.redaction_config import (
            BlacklistSpec,
            _blacklist,
            detect_blacklist_entities,
            has_valid_numeric_boundary,
        )

        text = "总投资 5 亿，首期 0.5 亿，二期 1.5 亿，三期 15 亿，尾款 5 亿。"
        self.assertFalse(has_valid_numeric_boundary(text, text.index("0.5 亿") + 2, text.index("0.5 亿") + 5))
        self.assertFalse(has_valid_numeric_boundary(text, text.index("15 亿") + 1, text.index("15 亿") + 4))
        self.assertTrue(has_valid_numeric_boundary(text, text.index("5 亿"), text.index("5 亿") + 3))

        token = _blacklist.set(
            (
                BlacklistSpec(
                    id="bl-1",
                    value="5 亿",
                    normalized_value="5 亿",
                    entity_type="MONEY",
                ),
            )
        )
        try:
            items = detect_blacklist_entities(text)
            self.assertEqual([(item.start, item.end, item.original_text) for item in items], [
                (4, 7, "5 亿"),
                (37, 40, "5 亿"),
            ])
        finally:
            _blacklist.reset(token)

    def test_docx_region_media_redaction_and_restoration(self):
        import io
        import tempfile
        import zipfile
        from pathlib import Path
        from PIL import Image
        from app.domain.models import RedactionMap, RegionItem
        from app.formats.docx.docx_io import export_redacted_docx, restore_docx

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src_docx = tmp_dir / "logo_doc.docx"
            red_docx = tmp_dir / "logo_doc_redacted.docx"
            res_docx = tmp_dir / "logo_doc_restored.docx"

            img_buf = io.BytesIO()
            Image.new("RGB", (120, 48), color=(220, 38, 38)).save(img_buf, format="PNG")
            orig_png = img_buf.getvalue()

            with zipfile.ZipFile(src_docx, "w") as zf:
                zf.writestr(
                    "[Content_Types].xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                    '<Default Extension="xml" ContentType="application/xml"/>'
                    '<Default Extension="png" ContentType="image/png"/>'
                    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
                    '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
                    "</Types>",
                )
                zf.writestr(
                    "word/document.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>正文内容</w:t></w:r></w:p></w:body></w:document>",
                )
                zf.writestr(
                    "word/header1.xml",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<w:p><w:r><w:drawing><a:blip xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r:embed="rId1"/></w:drawing></w:r></w:p>'
                    "</w:hdr>",
                )
                zf.writestr(
                    "word/_rels/header1.xml.rels",
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="media/logo.png"/>'
                    "</Relationships>",
                )
                zf.writestr("word/media/logo.png", orig_png)

            rmap = RedactionMap(
                source_file="logo_doc.docx",
                items=[],
                regions=[
                    RegionItem(
                        id="LOGO_0001",
                        page=1,
                        bbox=(0.05, 0.03, 0.30, 0.10),
                        entity_type="SEAL",
                        source="manual-region",
                        confidence=1.0,
                        confirmed=True,
                        recognized_text="Logo/图形",
                        coordinate_space="normalized",
                    )
                ],
                redaction_mode="placeholder",
            )
            export_redacted_docx(src_docx, red_docx, rmap)
            with zipfile.ZipFile(red_docx, "r") as zred:
                redacted_png = zred.read("word/media/logo.png")
                self.assertNotEqual(redacted_png, orig_png)

            restore_docx(red_docx, res_docx, rmap)
            with zipfile.ZipFile(res_docx, "r") as zres:
                restored_png = zres.read("word/media/logo.png")
                self.assertEqual(restored_png, orig_png)


if __name__ == "__main__":
    unittest.main()
