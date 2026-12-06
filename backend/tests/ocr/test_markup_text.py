import unittest

from app.ocr.markup_text import html_markup_to_text


class HtmlMarkupToTextTest(unittest.TestCase):
    def test_table_becomes_tab_separated_rows(self) -> None:
        markdown = (
            "## 联系人\n"
            '<div style="text-align: center;"><html><body><table border="1">'
            "<tr><th>姓名</th><th>电话</th><th>地址</th></tr>"
            "<tr><td>张三</td><td>138 0013<br/>8000</td><td>杭州 &amp; 宁波</td></tr>"
            '<tr><td colspan="2">合计</td><td>2</td></tr>'
            "</table></body></html></div>\n"
            "正文继续"
        )
        self.assertEqual(
            html_markup_to_text(markdown),
            "## 联系人\n\n姓名\t电话\t地址\n张三\t138 0013 8000\t杭州 & 宁波\n合计\t\t2\n\n正文继续",
        )

    def test_layout_tags_dropped_but_angle_text_kept(self) -> None:
        self.assertEqual(
            html_markup_to_text('<div align="center"><img src="a.jpg"/></div>编号<2024>第3号，a<b'),
            "编号<2024>第3号，a<b",
        )

    def test_plain_markdown_untouched(self) -> None:
        text = "甲方：张三 &amp; 李四"
        self.assertIs(html_markup_to_text(text), text)
        self.assertEqual(html_markup_to_text("甲方：张三 &amp; 李四<br>乙方"), "甲方：张三 &amp; 李四\n乙方")


if __name__ == "__main__":
    unittest.main()
