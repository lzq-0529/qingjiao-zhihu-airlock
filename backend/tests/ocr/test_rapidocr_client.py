"""RapidOCR adapter: numpy boxes must not be truth-tested."""
import unittest
from types import SimpleNamespace

import numpy as np

from app.ocr.engines.rapidocr_client import (
    _assemble_page,
    _layout_lines,
    _line_chars,
    _merge_seal_cleaned_rows,
    _rows_in_reading_order,
    _spread,
    _unit_boxes,
)


def _row(text, x0, y0, x1, height=24):
    return (text, [float(x0), float(y0), float(x1), float(y0 + height)], None)


class RapidOcrAdapterTest(unittest.TestCase):
    def test_numpy_boxes_are_iterable_not_truth_tested(self):
        result = SimpleNamespace(
            txts=("甲方张三",),
            boxes=np.array([[[1.0, 2.0], [40.0, 2.0], [40.0, 20.0], [1.0, 20.0]]]),
            word_results=(
                (
                    ("甲", 1.0, [[1, 2], [10, 2], [10, 20], [1, 20]]),
                    ("方", 1.0, [[10, 2], [20, 2], [20, 20], [10, 20]]),
                    ("张", 1.0, [[20, 2], [30, 2], [30, 20], [20, 20]]),
                    ("三", 1.0, [[30, 2], [40, 2], [40, 20], [30, 20]]),
                ),
            ),
        )
        rows = _rows_in_reading_order(result)
        self.assertEqual(len(rows), 1)
        text, box, units = rows[0]
        self.assertEqual(text, "甲方张三")
        self.assertEqual(box, [1.0, 2.0, 40.0, 20.0])
        self.assertEqual(len(_unit_boxes(units)), 4)

    def test_word_units_are_split_into_character_boxes(self):
        text = "Tel: 010-88886666"
        units = (
            ("Tel:", 0.99, [[100, 10], [128, 10], [128, 24], [100, 24]]),
            ("010-88886666", 0.99, [[134, 10], [220, 10], [220, 24], [134, 24]]),
        )
        chars = _line_chars(text, [100.0, 10.0, 220.0, 24.0], units, 0)
        self.assertEqual("".join(entry["c"] for entry in chars), text)
        phone = [entry["bbox"] for entry in chars[5:]]
        self.assertAlmostEqual(phone[0][0], 134.0)
        self.assertAlmostEqual(phone[-1][2], 220.0)
        space = chars[4]["bbox"]
        self.assertTrue(128.0 <= space[0] < space[2] <= 134.0)

    def test_spread_gives_digits_less_width_than_chinese(self):
        boxes = _spread([0.0, 0.0, 31.0, 10.0], "电话12")
        widths = [box[2] - box[0] for box in boxes]
        self.assertAlmostEqual(sum(widths), 31.0)
        self.assertGreater(widths[0], widths[2] * 1.5)

    def test_boxes_on_one_visual_line_read_left_to_right(self):
        result = SimpleNamespace(
            txts=("电话：138", "姓名：张三", "第二行"),
            boxes=[
                [[200, 11], [300, 11], [300, 31], [200, 31]],
                [[10, 9], [110, 9], [110, 29], [10, 29]],
                [[10, 50], [80, 50], [80, 70], [10, 70]],
            ],
            word_results=None,
        )
        self.assertEqual([row[0] for row in _rows_in_reading_order(result)], ["姓名：张三", "电话：138", "第二行"])

    def test_letterhead_columns_read_column_by_column_before_body(self):
        rows = [
            _row("某某律师事务所", 50, 40, 450),
            _row("地址：昆明市盘龙区", 50, 80, 450),
            _row("电话：0871-6666", 50, 120, 400),
            _row("XX LAW FIRM", 600, 40, 1000),
            _row("Kunming, Yunnan", 600, 80, 1000),
            _row("Tel: 0871-6666", 600, 120, 950),
            _row("Fax: 0871-7777", 600, 160, 950),
            _row("关于张三与李四合同纠纷一案的法律意见书正文第一段", 50, 240, 1000),
            _row("正文第二段继续", 50, 280, 600),
        ]
        page = _assemble_page(_layout_lines(rows))
        self.assertEqual(
            page["text"].split("\n"),
            [
                "某某律师事务所", "地址：昆明市盘龙区", "电话：0871-6666",
                "XX LAW FIRM", "Kunming, Yunnan", "Tel: 0871-6666", "Fax: 0871-7777",
                "关于张三与李四合同纠纷一案的法律意见书正文第一段", "正文第二段继续",
            ],
        )

    def test_label_column_stays_on_its_row(self):
        rows = [
            _row("姓名", 50, 40, 110),
            _row("张三", 300, 40, 360),
            _row("电话", 50, 80, 110),
            _row("13800001111", 300, 80, 520),
            _row("住址", 50, 120, 110),
            _row("北京市海淀区中关村大街1号", 300, 120, 900),
        ]
        page = _assemble_page(_layout_lines(rows))
        self.assertEqual(page["text"], "姓名\t张三\n电话\t13800001111\n住址\t北京市海淀区中关村大街1号")
        self.assertEqual(len(page["chars"]), len(page["text"]))
        for entry in page["chars"]:
            self.assertEqual(entry["bbox"] is None, entry["c"] in "\t\n")

    def test_tall_seal_fragment_does_not_chain_lines(self):
        rows = [
            _row("甲方（聘请方）：昆明市某某管理局", 50, 100, 700),
            _row("乙方（受聘方）：某某律师事务所", 50, 140, 650),
            _row("昆", 800, 90, 860, height=80),
        ]
        lines = _assemble_page(_layout_lines(rows))["text"].split("\n")
        self.assertEqual(lines, ["甲方（聘请方）：昆明市某某管理局\t昆", "乙方（受聘方）：某某律师事务所"])

    def test_wide_labels_with_colons_are_not_columns(self):
        rows = [
            _row("聘请方（甲方）：", 50, 100, 400),
            _row("国家电网公司北京电力医院", 600, 100, 1100),
            _row("受聘方（乙方）：", 50, 140, 400),
            _row("北京海润天睿律师事务所", 600, 140, 1050),
        ]
        self.assertEqual(
            _assemble_page(_layout_lines(rows))["text"],
            "聘请方（甲方）：\t国家电网公司北京电力医院\n受聘方（乙方）：\t北京海润天睿律师事务所",
        )

    def test_close_boxes_join_without_tab(self):
        rows = [_row("甲方：", 50, 40, 110), _row("张三", 115, 40, 155), _row("Tel", 300, 40, 340), _row("010", 350, 40, 390)]
        page = _assemble_page(_layout_lines(rows))
        self.assertEqual(page["text"], "甲方：张三\tTel 010")
        self.assertEqual(len(page["chars"]), len(page["text"]))

    def test_empty_result_is_safe(self):
        self.assertEqual(_rows_in_reading_order(None), [])
        self.assertEqual(
            _rows_in_reading_order(SimpleNamespace(txts=None, boxes=None, word_results=None)),
            [],
        )

    def test_wide_gap_in_fill_in_date_uses_space_instead_of_tab(self):
        rows = [
            _row("签署日期：2026年", 50, 40, 210),
            _row("10月", 280, 40, 325),
            _row("19日", 390, 40, 440),
        ]
        page = _assemble_page(_layout_lines(rows))
        self.assertEqual(page["text"], "签署日期：2026年 10月 19日")
        self.assertEqual(len(page["chars"]), len(page["text"]))

    def test_straddle_seal_vertical_crop_never_deletes_horizontal_body_lines(self):
        raw_rows = [
            _row("明市人民政府关于印发通知》（昆政发", 244, 758, 1395, height=34),
            _row("（2016）11号）、《实施意见》（暂", 257, 818, 1395, height=36),
            _row("行）（昆政办（2016）34号）等法规，最终", 243, 882, 1395, height=34),
            _row("确定乙方作为法律援助", 241, 943, 1395, height=34),
        ]
        fake_img = np.full((1200, 1653, 3), 255, dtype=np.uint8)

        def fake_engine(_crop, **_kwargs):
            return SimpleNamespace(
                txts=("发暂终助",),
                boxes=[[[0.0, 331.0], [52.0, 331.0], [52.0, 551.0], [0.0, 551.0]]],
                word_results=None,
            )

        merged = _merge_seal_cleaned_rows(
            fake_engine,
            fake_img,
            [(1358, 412, 1653, 964)],
            raw_rows,
        )
        self.assertEqual([r[0] for r in merged], [r[0] for r in raw_rows])


if __name__ == "__main__":
    unittest.main()
