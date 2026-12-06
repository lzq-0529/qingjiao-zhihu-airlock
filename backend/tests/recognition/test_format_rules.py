import os
import unittest
from unittest import mock

from app.recognition.rules.format_rules import detect_format_fields
from app.recognition.redactor import detect_entities


def found(text: str) -> set[tuple[str, str]]:
    return {(i.entity_type, i.original_text) for i in detect_format_fields(text)}


def final(text: str) -> set[tuple[str, str]]:
    return {(i.entity_type, i.original_text) for i in detect_entities(text)}


class FormatRulesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.env = mock.patch.dict(os.environ, {"SZZZ_NER_BACKEND": "raner"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()

    def test_email_at_the_end_of_an_english_sentence(self) -> None:
        self.assertIn(("EMAIL", "emily.carter@example.co.uk"), final("Email emily.carter@example.co.uk. Call later."))
        self.assertIn(("EMAIL", "ops@example.com"), final("Write to ops@example.com."))
        self.assertIn(("EMAIL", "li@example.com.cn"), final("邮箱 li@example.com.cn。"))

    def test_stock_codes(self) -> None:
        self.assertIn(("STOCK_CODE", "300224.SZ"), found("证券简称：正海磁材，300224.SZ"))
        self.assertIn(("STOCK_CODE", "00700.HK"), found("腾讯控股（00700.HK）"))
        self.assertIn(("STOCK_CODE", "600519"), found("股票代码：600519"))
        self.assertNotIn(("STOCK_CODE", "123456"), found("股票代码：123456"))

    def test_internal_numbers_need_a_cue(self) -> None:
        self.assertIn(("OTHER_NUMBER", "3M20231267"), found("代理过其对手方（3M20231267、3Z20240091）"))
        self.assertIn(("OTHER_NUMBER", "A2023015"), found("卷宗号：A2023015"))
        self.assertIn(("OTHER_NUMBER", "F2026BJ0021"), found("诉讼案件专项法律服务/F2026BJ0021"))
        self.assertIn(("OTHER_NUMBER", "JBM2026HZ0002"), found("建设工程施工合同纠纷/JBM2026HZ0002"))
        self.assertEqual(found("显卡型号RTX4090，符合ISO27001标准，3M公司生产。"), set())

    def test_money_keeps_prefix_suffix_and_range(self) -> None:
        self.assertIn(("MONEY", "港币100万元"), final("价款港币100万元。"))
        self.assertIn(("MONEY", "HK$5,000"), final("价款HK$5,000。"))
        self.assertIn(("MONEY", "500元/小时"), final("律师费500元/小时。"))
        self.assertIn(("MONEY", "-12,345.00元"), final("损失-12,345.00元。"))
        self.assertIn(("MONEY", "120万-150万元"), final("报价120万-150万元。"))
        self.assertIn(("MONEY", "2000万"), final("估值约2000万。"))
        self.assertNotIn("MONEY", {t for t, _ in final("共有2000万名用户，增长10%。")})

    def test_phones(self) -> None:
        self.assertIn(("PHONE", "0086-13812345678"), final("电话0086-13812345678。"))
        self.assertIn(("PHONE", "（010）12345678"), final("电话（010）12345678。"))
        self.assertIn(("PHONE", "010-12345678-8001"), final("电话010-12345678-8001。"))
        self.assertIn(("PHONE", "+852 2345 6789"), final("电话+852 2345 6789。"))
        self.assertNotIn("PHONE", {t for t, _ in final("订单数量13812345678件。")})

    def test_dates_and_times(self) -> None:
        self.assertIn(("DATE", "2026年5月1号"), final("于2026年5月1号签约。"))
        self.assertIn(("DATE", "May 1, 2026"), final("Signed on May 1, 2026."))
        self.assertIn(("DATE", "2026-05-01T10:30:00+08:00"), final("日志 2026-05-01T10:30:00+08:00 写入"))
        self.assertIn(("TIME", "下午三点"), final("于下午三点到达。"))
        self.assertIn(("TIME", "10点30分"), final("于10点30分到达现场。"))
        for text in ("提出三点建议。", "我们在一点上达成共识。", "每年3月1日前提交。", "每月5日前支付"):
            self.assertEqual({t for t, _ in final(text)} & {"DATE", "TIME"}, set(), text)

    def test_bank_card_by_checksum_not_id_card(self) -> None:
        self.assertIn(("BANK_ACCOUNT", "6222021234567890128"), found("卡号6222021234567890128"))
        self.assertNotIn("BANK_ACCOUNT", {t for t, _ in found("身份证号110101199003071237")})

    def test_case_and_property_numbers(self) -> None:
        self.assertIn(("CASE_NUMBER", "京劳人仲字〔2023〕第123号"), final("京劳人仲字〔2023〕第123号"))
        self.assertIn(("CASE_NUMBER", "〔2023〕京0105民初12345号"), final("〔2023〕京0105民初12345号"))
        self.assertIn(("OTHER_NUMBER", "京（2023）朝阳区不动产权第0012345号"), final("不动产权证号：京（2023）朝阳区不动产权第0012345号"))
        self.assertIn(("POLICY_DOCUMENT_NUMBER", "证监会令第182号"), final("证监会令第182号"))

    def test_wrapped_and_paired_forms(self) -> None:
        self.assertIn(("DATE", "2025 年10 月11 日"), final("董事会\n2025 年10 月11 日\n"))
        self.assertIn(("MONEY", "人民\n币15,000 万元"), final("申请额度不超过人民\n币15,000 万元（含等值外币）"))
        self.assertIn(("MONEY", "51.66元/股"), final("发行价格为51.66元/股"))
        self.assertIn(("MONEY", "人民币肆佰捌拾陆万元整（¥4,860,000.00）"), final("中标金额：人民币肆佰捌拾陆万元整（¥4,860,000.00）"))
        self.assertIn(("TIME", "上午9时30分至12时15分"), final("会议时间：上午9时30分至12时15分"))
        self.assertIn(("DATE", "5月12日"), final("同年5月12日将其抓获。"))
        self.assertIn(("TIME", "三点"), final("冼总放心，三点开始。"))

    def test_more_number_families(self) -> None:
        self.assertIn(("POLICY_DOCUMENT_NUMBER", "财税（2011）100号"), final("《通知》（财税（2011）100号）"))
        self.assertIn(("POLICY_DOCUMENT_NUMBER", "国办发〔2025〕1号"), final("本通知依据国办发〔2025〕1号执行"))
        self.assertIn(("OTHER_NUMBER", "容诚阅字[2025]214Z0005号"), final("出具了“容诚阅字[2025]214Z0005号”《审阅报告》"))
        self.assertIn(("OTHER_NUMBER", "2025-051号"), final("公告编号：2025-051号"))
        self.assertIn(("STOCK_CODE", "03996"), final("H 股代码：03996"))
        self.assertIn(("STOCK_CODE", "127072"), final("债券代码：127072"))
        self.assertIn(("URL", "www.cnstock.com"), final("中国证券网，网址www.cnstock.com；"))
        self.assertNotIn("MONEY", {t for t, _ in final("2艘30.6万吨超大型原油运输船")})

    def test_money_field_drops_prose_and_notes(self) -> None:
        self.assertIn(("MONEY", "3-4亿美元"), final("3、合同金额：本次标的合同金额合计约3-4亿美元。"))
        self.assertIn(("MONEY", "109,453,514.97 元"), final("3、涉案金额：109,453,514.97 元及执行费等相关费用（根据前次执行裁定书确定）。"))

    def test_labelled_field_takes_only_its_own_format(self) -> None:
        items = final("邮箱：liu_yang2023@163.com（刘洋），电话：010-85191234转8001")
        self.assertIn(("EMAIL", "liu_yang2023@163.com"), items)
        self.assertIn(("PHONE", "010-85191234转8001"), items)
        self.assertFalse(any("刘洋" in value for kind, value in items if kind == "EMAIL"))

    def test_holdout4_forms(self) -> None:
        self.assertIn(("MONEY", "11.77萬億元"), final("本集團金融投資11.77萬億元，較上年末增加"))
        self.assertIn(("MONEY", "245.34億元"), final("較上年末增加245.34億元"))
        self.assertIn(("MONEY", "三千元"), final("承诺日均营业额不低于三千元。"))
        self.assertIn(("DATE", "2025 年11 月"), final("附件2: 2025 年11 月份被担保人主要财务数据表"))
        self.assertIn(("OTHER_NUMBER", "HNZB-2025-0417"), final("项目招标文件编号为HNZB-2025-0417，招标地点"))
        self.assertIn(("OTHER_NUMBER", "BD-2024-036"), final("入库编号：BD-2024-036。"))
        self.assertIn(("MONEY", "人民币119,040,600.00"), final("合同类型及金额：日常经营销售合同，合同总金额为人民币119,040,600.00\n"))
        for text in ("2025年9月30日/2025年1月-9月(未经审计)", "2025年6月30日/2025年1月—6月"):
            dates = {v for t, v in final(text) if t == "DATE"}
            self.assertFalse(any(v.endswith("1月") for v in dates), (text, dates))
        self.assertIn(("DATE", "2024 年9 月"), final("截至2024 年9 月底，总资产3,016.52 万元"))
        self.assertIn(("MONEY", "50,000 万元人民币"), final("2、合同价款：50,000 万元人民币（含税）\n3、交付时间"))
        self.assertIn(
            ("MONEY", "大写金额壹亿贰仟伍佰陆拾玖万玖仟柒佰零叁元贰角柒分\n（￥小写金额125,699,703.27元）"),
            final("暂定含税合同总价人民币：大写金额壹亿贰仟伍佰陆拾玖万玖仟柒佰零叁元贰角柒分\n（￥小写金额125,699,703.27元）\n"),
        )
        for text in ("一元复始，万象更新", "三元组和二元结构", "单元楼", "数千元的损耗", "第十元素"):
            self.assertNotIn("MONEY", {t for t, _ in final(text)}, text)

    def test_unitless_and_bare_money_with_dimension_exclusions(self) -> None:
        # 1. Standard accounting decimal format (comma-grouped + .dd)
        self.assertIn(("MONEY", "1,234,567.89"), final("本期结算为 1,234,567.89，已核对。"))
        # 2. Financial slot / label / verb cues without currency symbol or unit
        self.assertIn(("MONEY", "50000"), final("合同金额：50000"))
        self.assertIn(("MONEY", "35800.50"), final("本单合计：35800.50"))
        self.assertIn(("MONEY", "120,000"), final("甲方向乙方先行垫付 120,000，余款验收后结清。"))
        self.assertIn(("MONEY", "55,000.00"), final("金融服务\n55,000.00（存款额度）\n150,000.00（授信额度）"))
        # 3. Multi-column financial statement rows
        statement = "总资产\n14,984.02\n15,648.52\n利润总额\n-2,128.21\n-404.95"
        found_money = {v for t, v in final(statement) if t == "MONEY"}
        self.assertEqual(found_money, {"14,984.02", "15,648.52", "-2,128.21", "-404.95"})
        # 4. Non-currency dimensions (area, weight, shares, percentages) must NOT be misclassified as MONEY
        for non_money in (
            "总建筑面积36,978.93 平方米，容积率2.06",
            "采购氧化锌矿，数量为不超过5,960吨",
            "参与战略配售的数量为1,935,733股，占总股本414,694,422股的0.47%",
        ):
            self.assertNotIn("MONEY", {t for t, _ in final(non_money)}, non_money)

    def test_electronic_invoice_amounts_and_invoice_number_with_or_without_backticks(self) -> None:
        from app.formats.pdf.pdf_io import _clean_extracted_markdown

        raw_invoice = (
            "`电子发票（增值税专用发票）发票号码：`26112000004365704416`开票日期：`2026年10月15日> "
            "`购名称：`盘古云链（天津）数字科技有限公司`销名称：`北京智讯天成技术有限公司"
            "`买售方方信统一社会信用代码/纳税人识别号：91120118MA075T8C98"
            "信统一社会信用代码/纳税人识别号：91110108663709352R息息"
            "项目名称规格型号单位数量单价金额税率/征收率税额"
            "`*生产生活服务*技术咨询培训费人1 7075.47 7075.47 6%424.53服务`"
            "合计¥`7075.47`¥`424.53`价税合计（大写）`柒仟伍佰圆整`（小写）¥`7500.00`备注``开票人：`张莲英"
        )
        cleaned = _clean_extracted_markdown(raw_invoice)
        self.assertNotIn("`", cleaned)
        items = final(cleaned)
        for expected_money in ("7075.47", "424.53", "¥7075.47", "¥424.53", "柒仟伍佰圆整", "¥7500.00"):
            self.assertIn(("MONEY", expected_money), items, expected_money)
        self.assertIn(("OTHER_NUMBER", "26112000004365704416"), items)
        self.assertIn(("DATE", "2026年10月15日"), items)
        self.assertNotIn(("ORGANIZATION", "方信"), items)


if __name__ == "__main__":
    unittest.main()
