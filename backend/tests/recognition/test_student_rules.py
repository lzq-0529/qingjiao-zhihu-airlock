import unittest

from app.recognition.rules.student_rules import repair_ocr


class StudentOcrRulesTest(unittest.TestCase):
    def test_company_suffix_on_the_next_line_is_kept(self):
        text = "甲方为北京示例有限\n公司。"
        out = repair_ocr(text, [(3, 9, "ORGANIZATION", 0.8)])
        self.assertEqual(text[out[0][0] : out[0][1]], "北京示例有限\n公司")

    def test_a_name_split_by_a_newline_is_one_person(self):
        text = "但韩 \n 昕并未实际收到该笔款。"
        out = repair_ocr(text, [(1, 2, "PERSON", 0.7)])
        self.assertEqual(text[out[0][0] : out[0][1]], "韩 \n 昕")

    def test_two_complete_names_on_separate_lines_stay_apart(self):
        text = "签字：李四\n王五负责验收。"
        out = repair_ocr(text, [(3, 5, "PERSON", 0.9), (6, 8, "PERSON", 0.9)])
        self.assertEqual([text[s:e] for s, e, *_ in out], ["李四", "王五"])

    def test_markdown_stars_are_not_part_of_the_span(self):
        text = "**北京示范财富中心**"
        out = repair_ocr(text, [(0, len(text), "ORGANIZATION", 0.8)])
        self.assertEqual(text[out[0][0] : out[0][1]], "北京示范财富中心")

    def test_a_pinyin_city_is_not_an_organisation(self):
        text = "信头 CHONGQING 分公司备查"
        out = repair_ocr(text, [(3, 12, "ORGANIZATION", 0.6), (13, 16, "ORGANIZATION", 0.9)])
        self.assertEqual([text[s:e] for s, e, *_ in out], ["分公司"])
