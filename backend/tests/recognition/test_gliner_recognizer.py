import unittest

from app.recognition.ner.pipeline import GLiNER25Recognizer


class GLiNERParseTest(unittest.TestCase):
    def test_maps_schema_labels_to_product_types(self):
        rec = GLiNER25Recognizer.__new__(GLiNER25Recognizer)
        rec.threshold = 0.35
        rec.type_map = GLiNER25Recognizer.type_map
        text = "沈若兰在北京二商集团"
        items = rec._items_from_result(
            text,
            {
                "entities": {
                    "person": [{"text": "沈若兰", "start": 0, "end": 3, "confidence": 0.91}],
                    "organization": [{"text": "北京二商集团", "start": 4, "end": 10, "confidence": 0.88}],
                    "date": [{"text": "ignore", "start": 0, "end": 2, "confidence": 0.1}],
                }
            },
        )
        self.assertEqual([(item.entity_type, item.original_text) for item in items], [
            ("PERSON", "沈若兰"),
            ("ORGANIZATION", "北京二商集团"),
        ])
        self.assertTrue(all(item.source == "gliner2.5-multi" for item in items))
