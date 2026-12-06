import base64
from unittest.mock import patch

import pytest

from app.services.engine import redact_text_payload, redact_pdf_payload


@pytest.mark.parametrize("value", [1, -1, 1.5, "true", "false", "", [], {}, ["x"], float("inf")])
def test_invalid_ner_flags_are_rejected_before_loading_a_model(value):
    with patch("app.services.engine._detect_model_items") as inference:
        with pytest.raises(ValueError, match="enable_raner.*布尔"):
            redact_text_payload({"text": "电话13800138000", "enable_raner": value})
        inference.assert_not_called()


@pytest.mark.parametrize("value", [1, "false", [], {}])
def test_invalid_ocr_flags_are_rejected_before_parsing_a_pdf(value):
    with patch("app.services.engine.extract_pdf_text") as extract:
        with pytest.raises(ValueError, match="enable_ocr.*布尔"):
            redact_pdf_payload({"filename": "input.pdf", "file_base64": base64.b64encode(b"fake").decode(),
                                "enable_ocr": value})
        extract.assert_not_called()
