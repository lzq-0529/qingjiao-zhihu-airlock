import unittest

from app.recognition.rules.any_rules import catalog_payload
from app.recognition.redactor import detect_entities, redact_text
from app.domain.restorer import restore_text


EXTRA_TYPES = {"IP", "LICENSE_PLATE", "MAC", "URL"}


def found(text: str) -> set[tuple[str, str]]:
    return {
        (item.entity_type, item.original_text)
        for item in detect_entities(text, entity_types=sorted(EXTRA_TYPES))
    }


class HighConfidenceExtraFieldsTest(unittest.TestCase):
    def test_detects_validated_extra_fields_without_optional_rules(self):
        text = (
            "IP地址：192.168.10.24；IPv6地址：2001:db8:85a3::8a2e:370:7334；"
            "车牌：京A00599；新能源车牌粤BD12345；"
            "MAC地址：38:f9:d3:4b:f5:51；"
            "网址：https://vault.example.cn:9443/case/a?download=1。"
        )
        self.assertEqual(
            found(text),
            {
                ("IP", "192.168.10.24"),
                ("IP", "2001:db8:85a3::8a2e:370:7334"),
                ("LICENSE_PLATE", "京A00599"),
                ("LICENSE_PLATE", "粤BD12345"),
                ("MAC", "38:f9:d3:4b:f5:51"),
                ("URL", "https://vault.example.cn:9443/case/a?download=1"),
            },
        )

    def test_rejects_ambiguous_or_malformed_values(self):
        text = (
            "构建版本1.2.3.4，坏地址999.10.10.10；"
            "编号京A00599X，合同编号京A00599，伪车牌沪I12345；"
            "七段地址38:f9:d3:4b:f5:51:22，混合分隔符00-0C:29-CA-E4-66；"
            "裸域名example.cn、文件合同.docx、FTP地址ftp://files.example.cn/a均不处理。"
        )
        self.assertEqual(found(text), set())

    def test_postal_code_requires_explicit_context(self):
        text = "邮政编码：100101；备用邮编200030；工单编号100101；普通数字200030。"
        items = [
            item.original_text
            for item in detect_entities(text, entity_types=["POSTAL_CODE"])
        ]
        self.assertEqual(items, ["100101", "200030"])

    def test_ip_requires_explicit_technical_context(self):
        text = (
            "版本1.2.3.4不应识别；"
            "目标主机为10.18.42.17，10.18.42.18是服务器IP。"
        )
        self.assertEqual(
            found(text),
            {
                ("IP", "10.18.42.17"),
                ("IP", "10.18.42.18"),
            },
        )

    def test_redaction_and_restore_are_exact(self):
        text = (
            "主机IP：172.21.8.190；车牌沪D32017；"
            "网卡00-1B-44-11-3A-B7；链接https://files.example.org/a?id=7。"
        )
        redacted, mapping = redact_text(text, entity_types=sorted(EXTRA_TYPES))
        for value in (
            "172.21.8.190",
            "沪D32017",
            "00-1B-44-11-3A-B7",
            "https://files.example.org/a?id=7",
        ):
            self.assertNotIn(value, redacted)
        self.assertEqual(restore_text(redacted, mapping), text)

    def test_only_the_four_validated_extra_types_are_exposed(self):
        types = catalog_payload()["types"]
        exposed = {
            item["id"]
            for item in types
            if item["group"] == "extension"
        }
        self.assertEqual(exposed, EXTRA_TYPES)


if __name__ == "__main__":
    unittest.main()
