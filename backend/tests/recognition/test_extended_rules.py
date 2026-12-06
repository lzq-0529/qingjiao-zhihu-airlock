import unittest

from app.domain.models import EntityItem
from app.recognition.ner.pipeline import _split_text
from app.recognition.redactor import (
    detect_entities,
    merge_contract_field_entities,
    redact_text as _redact_text,
    redact_text_with_items,
)
from app.domain.restorer import restore_text
from app.recognition.redactor import KNOWN_ENTITY_TYPES

ORGANIZATION_ENTITY_TYPES = {"ORGANIZATION", "ORGANIZATION_ABBR"}


def redact_text(text, **kwargs):
    kwargs.setdefault("entity_types", list(KNOWN_ENTITY_TYPES))
    return _redact_text(text, **kwargs)


def assert_reversible_tokens(test_case, items):
    originals_by_token = {}
    tokens_by_original = {}
    for item in items:
        originals_by_token.setdefault(item.redacted_text, set()).add(item.original_text)
        tokens_by_original.setdefault(item.original_text, set()).add(item.redacted_text)
    test_case.assertTrue(items)
    test_case.assertTrue(
        all(len(originals) == 1 for originals in originals_by_token.values()),
        originals_by_token,
    )
    test_case.assertTrue(
        all(len(tokens) == 1 for tokens in tokens_by_original.values()),
        tokens_by_original,
    )


class ExtendedRegexRulesTest(unittest.TestCase):
    def test_landline_phone(self):
        text = "联系电话010-12345678，传真021-87654321。"
        items = {item.original_text for item in detect_entities(text)}
        self.assertIn("010-12345678", items)
        self.assertIn("021-87654321", items)

    def test_masked_mobile_phone(self):
        text = "手机号：135××××0978。"
        items = {item.original_text for item in detect_entities(text)}
        self.assertIn("135××××0978", items)

    def test_money_with_rmb_prefix(self):
        text = "合同金额RMB 1,500,000.00元，定金USD 500."
        types = [item.entity_type for item in detect_entities(text)]
        self.assertIn("MONEY", types)

    def test_money_with_yuan_symbol(self):
        text = "押金¥3,000元，违约金$500。"
        items = {item.original_text for item in detect_entities(text)}
        has_yen = any("¥" in token for token in items)
        has_dollar = any("$" in token for token in items)
        self.assertTrue(has_yen)
        self.assertTrue(has_dollar)

    def test_money_with_chinese_uppercase(self):
        text = "合同金额：人民币壹佰万元整。"
        items = {item.original_text for item in detect_entities(text)}
        self.assertTrue(
            any("壹佰万元" in token for token in items),
            f"未识别大写汉字金额，实际识别项：{items}",
        )

    def test_money_with_foreign_currency_suffix(self):
        text = "合同金额约为2.2 亿美元，注册资本20,050,000.00 欧元。"
        items = {item.original_text for item in detect_entities(text)}
        self.assertIn("2.2 亿美元", items)
        self.assertIn("20,050,000.00 欧元", items)

    def test_money_with_four_decimal_places_and_vnd_prefix(self):
        text = "合同总金额 5,760.7728 万美元，另有VND1,028,000,000,000。"
        redacted, redaction_map = redact_text(text)
        originals = [item.original_text for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertIn("5,760.7728 万美元", originals)
        self.assertIn("VND1,028,000,000,000", originals)
        self.assertNotIn("5,760.", redacted)

    def test_money_with_wrapped_unit_linebreak(self):
        text = "合同总金额为人民币 23,120.00 万\n元。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(money_items[0].original_text, "人民币 23,120.00 万\n元")
        self.assertIn("合同总金额为{{金额_0001}}。", redacted)

    def test_money_variants_get_exactly_reversible_tokens(self):
        text = "合同金额：人民币 23,120.00 万元（含税）\n合同总金额为人民币 23,120.00 万\n元（含税）。"
        existing = detect_entities(text)
        redacted, redaction_map = redact_text_with_items(text, existing)
        money_items = [
            item
            for item in redaction_map.items
            if item.entity_type == "MONEY" and "23,120.00" in item.original_text
        ]
        assert_reversible_tokens(self, money_items)
        self.assertNotIn("23,120.00", redacted)
        self.assertEqual(restore_text(redacted, redaction_map), text)

    def test_contract_field_upper_money_extends_to_next_line(self):
        text = "合同金额：含税总金额为人民币（大写）壹拾壹亿贰仟伍佰捌拾伍万贰\n仟肆佰陆拾壹元伍角（¥1125852461.50 元），其中设计费另计。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertTrue(any("壹拾壹亿" in item.original_text and "元伍角" in item.original_text for item in money_items))
        self.assertIn("合同金额：含税总金额为{{金额_0001}}，其中设计费另计。", redacted)
        self.assertNotIn("伍角", redacted)

    def test_upper_money_with_rmb_big_marker_spans_linebreak(self):
        text = "设备及辅材费含税总金额为人民币（大写）壹拾亿壹仟\n柒佰肆拾陆万叁仟壹佰捌拾柒元整（¥1017463187.00 元）。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertIn("壹拾亿壹仟\n柒佰肆拾陆万叁仟壹佰捌拾柒元整", money_items[0].original_text)
        self.assertNotIn("壹拾亿", redacted)
        self.assertNotIn("1017463187.00", redacted)

    def test_upper_money_with_spaced_rmb_big_marker(self):
        text = "集成施工费含税总 金 额 为 人 民 币 （ 大 写 ） 捌 仟 壹 佰 伍 拾 玖 万 壹 仟 伍 佰 陆 拾 捌 元 伍 角\n（¥81591568.50 元）。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertNotIn("捌 仟", redacted)
        self.assertNotIn("81591568.50", redacted)

    def test_money_range_with_dash_and_foreign_currency(self):
        text = "合同金额合计约4-6亿美元，另一合同金额合计约1.4-2亿美元。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual([item.original_text for item in money_items], ["4-6亿美元", "1.4-2亿美元"])
        self.assertIn("合同金额合计约{{金额_0001}}", redacted)
        self.assertIn("另一合同金额合计约{{金额_0002}}", redacted)

    def test_money_with_trailing_renminbi_suffix(self):
        text = "注册资本：100,000 万元人民币"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(money_items[0].original_text, "100,000 万元人民币")
        self.assertEqual(redacted, "注册资本：{{金额_0001}}")

    def test_money_with_wan_renminbi_suffix(self):
        text = "注册资本：168,360 万人民币"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(money_items[0].original_text, "168,360 万人民币")
        self.assertEqual(redacted, "注册资本：{{金额_0001}}")

    def test_money_unit_header_is_not_money(self):
        text = "销售金额（万元） 占年度营业收入比例（%）"
        items = detect_entities(text)
        self.assertNotIn("MONEY", {item.entity_type for item in items})

    def test_descriptive_contract_amount_field_is_not_money(self):
        text = "合同金额为框架金额：由于本项目合同金额为框架金额，具体对公司未来财务数据的影响以实际审计结果为准。"
        redacted, redaction_map = redact_text(text)
        self.assertEqual(redacted, text)
        self.assertNotIn("MONEY", {item.entity_type for item in redaction_map.items})

    def test_money_with_wrapped_amount_after_currency_prefix(self):
        text = "则甲方于 2026 年 5 月 31 日前向乙方指定的顾\n问账户支付人民币【600 万】"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(money_items[0].original_text, "人民币【600 万】")
        self.assertIn("支付{{金额_0001}}", redacted)

    def test_money_field_with_comma_range_is_not_split(self):
        text = "合同金额：人民币 9,500 万元至 10,500 万元（最终以竣工结算数额为准）"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(
            money_items[0].original_text,
            "人民币 9,500 万元至 10,500 万元（最终以竣工结算数额为准）",
        )
        self.assertIn("合同金额：{{金额_0001}}", redacted)
        self.assertNotIn("{{金额_0001}},500", redacted)

    def test_wrapped_money_field_continues_until_closing_parenthesis(self):
        text = "合同金额：人民币 9,500 万元至 10,500 万元（最终以竣工结算数额为\n准）\n合同履行期限：约17个月"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertIn("准）", money_items[0].original_text)
        self.assertIn("合同金额：{{金额_0001}}\n合同履行期限", redacted)
        self.assertNotIn("准）", redacted)

    def test_money_range_with_shared_yi_unit_is_single_entity(self):
        text = "合同三金额为人民币 1.1 亿至 1.3 亿元（最终以竣工结算数额为准）。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertEqual(len(money_items), 1)
        self.assertEqual(money_items[0].original_text, "人民币 1.1 亿至 1.3 亿元")
        self.assertIn("合同三金额为{{金额_0001}}", redacted)
        self.assertNotIn("{{金额_0001}} 亿", redacted)

    def test_bracketed_numeric_money_with_suffix_is_single_entity(self):
        text = "合同金额￥：本框架合同上限金额为人民币：不含税【194616000】元，增值税税额【11676960】元。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertGreaterEqual(len(money_items), 2)
        self.assertIn("【194616000】元", [item.original_text for item in money_items])
        self.assertIn("不含税{{金额_0001}}", redacted)
        self.assertNotIn("【{{金额_", redacted)

    def test_bracketed_uppercase_money_is_single_entity(self):
        text = "不含税【194616000】元（大写：【壹亿玖仟肆佰陆拾壹万陆仟元整】），增值税税额【11676960】（大写：【壹仟壹佰陆拾柒万陆仟玖佰陆拾元整】）。"
        redacted, redaction_map = redact_text(text)
        money_items = [item for item in redaction_map.items if item.entity_type == "MONEY"]
        originals = [item.original_text for item in money_items]
        self.assertIn("【壹亿玖仟肆佰陆拾壹万陆仟元整】", originals)
        self.assertIn("【11676960】", originals)
        self.assertIn("【壹仟壹佰陆拾柒万陆仟玖佰陆拾元整】", originals)
        self.assertNotIn("【{{金额_", redacted)

    def test_date_with_dot_separator(self):
        text = "签署日期2026.05.01，备案日期2026/05/02。"
        items = {item.original_text for item in detect_entities(text)}
        self.assertIn("2026.05.01", items)
        self.assertIn("2026/05/02", items)

    def test_ip_address(self):
        text = "服务器IP 192.168.1.100，备用10.0.0.1."
        items = {(item.entity_type, item.original_text) for item in detect_entities(text)}
        self.assertIn(("IP", "192.168.1.100"), items)
        self.assertIn(("IP", "10.0.0.1"), items)

    def test_ip_label_in_redaction(self):
        text = "服务器IP 192.168.1.100。"
        redacted, _ = redact_text(text)
        self.assertIn("{{IP_0001}}", redacted)

    def test_org_regex_does_not_swallow_narrative_before_company(self):
        text = (
            "6. 修杉杉律师拟代理北京二商健力食品科技有限公司（北京健力生物退出咨询及公司解散纠纷诉讼），"
            "鉴于自己团队已在北京二商集团有限责任公司与二商健力借款合同纠纷案、"
            "以及二商健力公司治理僵局纠纷案中担任对方当事人（即北京二商集团有限责任公司）的代理人。"
        )
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("北京二商健力食品科技有限公司", orgs)
        self.assertIn("北京二商集团有限责任公司", orgs)
        self.assertTrue(
            all(
                "律师拟代理" not in name
                and "鉴于自己团队" not in name
                and "担任对方当事人" not in name
                for name in orgs
            )
        )
        self.assertIn("修杉杉律师拟代理", redacted)
        self.assertIn("鉴于自己团队已在", redacted)
        self.assertIn("的代理人", redacted)

    def test_bracketed_organization_preserves_outer_brackets(self):
        text = "甲方为【北京星河科技有限公司】，乙方为[上海云海技术有限公司]，担保人为（深圳南山投资有限公司）。"

        redacted, redaction_map = redact_text(text)

        self.assertIn("甲方为【{{机构_0001}}】", redacted)
        self.assertIn("乙方为[{{机构_0002}}]", redacted)
        self.assertIn("担保人为（{{机构_0003}}）", redacted)
        self.assertEqual(
            [item.original_text for item in redaction_map.items],
            [
                "北京星河科技有限公司",
                "上海云海技术有限公司",
                "深圳南山投资有限公司",
            ],
        )
        self.assertEqual(restore_text(redacted, redaction_map), text)


class ContractFieldMergeTest(unittest.TestCase):
    def test_address_line_merged_to_single_entity(self):
        text = "甲方信息\n住所：北京市朝阳区建国路88号3号楼5层\n联系方式：010-12345678"
        items = detect_entities(text)
        addresses = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(addresses), 1)
        self.assertEqual(addresses[0].original_text, "北京市朝阳区建国路88号3号楼5层")
        self.assertEqual(addresses[0].source, "contract-field")

    def test_bank_account_line_merged_as_organization(self):
        text = "开户行：中国工商银行北京分行营业部"
        items = detect_entities(text)
        orgs = [item for item in items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(len(orgs), 1)
        self.assertEqual(orgs[0].original_text, "中国工商银行北京分行营业部")

    def test_bank_account_field_merged(self):
        text = "银行账号：6222 0202 0000 0001 8301"
        items = detect_entities(text)
        accounts = [item for item in items if item.entity_type == "BANK_ACCOUNT"]
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].original_text, "6222 0202 0000 0001 8301")

    def test_masked_bank_account_context(self):
        text = "资金监管账户（账号1777****4213）应汇入保证金。"
        items = detect_entities(text)
        accounts = [item for item in items if item.entity_type == "BANK_ACCOUNT"]
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].original_text, "1777****4213")

    def test_contact_fields_merged(self):
        text = "联系人：张三\n联系电话：13800138000\n电子邮箱：foo@example.com"
        items = detect_entities(text)
        types = {item.entity_type for item in items}
        self.assertIn("PERSON", types)
        self.assertIn("PHONE", types)
        self.assertIn("EMAIL", types)

    def test_wrapped_contract_field_values(self):
        text = (
            "甲方：【人瑞人才科技集团有限公司】\n"
            "乙方：【江龙】（下文称“乙方”）\n"
            "法定代表人：（张建国）\n"
            "地址：【中国辽宁省大连市高新园区东方圣克拉二期 34 号楼 904 室】\n"
            "身份证号码：【42210111111111111】\n"
            "合同金额：【600 万】"
        )
        redacted, redaction_map = redact_text(text)
        self.assertIn("甲方：【{{机构_0001}}】", redacted)
        self.assertIn("乙方：{{人名_0001}}（下文称“乙方”）", redacted)
        self.assertIn("法定代表人：（{{人名_0002}}）", redacted)
        self.assertIn("地址：{{地址_0001}}", redacted)
        self.assertIn("身份证号码：{{身份证号_0001}}", redacted)
        self.assertIn("合同金额：{{金额_0001}}", redacted)
        self.assertEqual(redaction_map.statistics["ORGANIZATION"], 1)
        self.assertEqual(redaction_map.statistics["PERSON"], 2)
        self.assertEqual(redaction_map.statistics["LOCATION"], 1)
        self.assertEqual(redaction_map.statistics["ID_CARD"], 1)
        self.assertEqual(redaction_map.statistics["MONEY"], 1)

    def test_existing_redaction_placeholders_are_not_reprocessed(self):
        text = (
            "甲方：【机构1】\n地址：【地址2】\n法定代表人：【人名3】\n"
            "联系人：{{人名_0004}}"
        )
        items = detect_entities(text)
        self.assertEqual(items, [])

    def test_short_contact_field_does_not_consume_following_sentence(self):
        text = "联系人：李四，电话13800138000，金额人民币12,000.50元。"
        items = detect_entities(text)
        types = {item.entity_type for item in items}
        self.assertIn("PERSON", types)
        self.assertIn("PHONE", types)
        self.assertIn("MONEY", types)

    def test_inline_legal_representative_after_sentence(self):
        text = "被告：深圳示例投资有限公司。法定代表人：姚某某。委托诉讼代理人：赵某。"
        items = detect_entities(text)
        people = [item.original_text for item in items if item.entity_type == "PERSON"]
        self.assertIn("姚某某", people)

    def test_judgment_legal_representative_without_colon(self):
        text = "被告北京市通信管理局，住所地北京市西城区马连道路4号。法定代表人苏少林，局长。"
        items = detect_entities(text)
        people = [item.original_text for item in items if item.entity_type == "PERSON"]
        self.assertIn("苏少林", people)

    def test_person_field_does_not_capture_explanatory_for_company(self):
        text = "负责本项目的南京大学生物智能材料工程研究中心课题组负责人为公司原独立董事胡一桥女士。"
        items = detect_entities(text)
        people = [item.original_text for item in items if item.entity_type == "PERSON"]
        self.assertNotIn("为公", people)

    def test_person_field_trims_wrapped_madam_suffix(self):
        text = "课题组负责人胡一桥女\n士为公司原独立董事。"
        redacted, redaction_map = redact_text(text)
        people = [item.original_text for item in redaction_map.items if item.entity_type == "PERSON"]
        self.assertIn("胡一桥女\n士", people)
        self.assertNotIn("{{人名_0001}}女", redacted)


        self.assertEqual(restore_text(redacted, redaction_map), text)

    def test_litigant_masked_person_names_apply_to_later_mentions(self):
        text = "原告：张某某，男，汉族。被告：陈某，女，汉族。张某某请求陈某还款。"
        redacted, redaction_map = redact_text(text)
        people = [item.original_text for item in redaction_map.items if item.entity_type == "PERSON"]
        self.assertGreaterEqual(people.count("张某某"), 2)
        self.assertGreaterEqual(people.count("陈某"), 2)
        self.assertNotIn("张某某请求", redacted)
        self.assertNotIn("陈某还款", redacted)

    def test_declared_masked_person_before_company_word_is_still_person(self):
        text = "被告：邵某庆，男，汉族。同日免去邵某庆公司总经理职务。"
        redacted, redaction_map = redact_text(text)
        people = [item.original_text for item in redaction_map.items if item.entity_type == "PERSON"]
        self.assertGreaterEqual(people.count("邵某庆"), 2)
        self.assertNotIn("邵某庆公司总经理", redacted)

    def test_declared_masked_person_after_org_name_is_still_person(self):
        text = "原告：张某某，男，汉族。《鞍山市达菲科技有限公司张某某的任职记录》。"
        redacted, redaction_map = redact_text(text)
        people = [item.original_text for item in redaction_map.items if item.entity_type == "PERSON"]
        self.assertGreaterEqual(people.count("张某某"), 2)
        self.assertNotIn("张某某的任职记录", redacted)

    def test_representative_with_latin_initial_parenthesis(self):
        text = "第三人某某公司，代表人杰某（J），该公司董事。"
        items = detect_entities(text)
        people = [item.original_text for item in items if item.entity_type == "PERSON"]
        self.assertIn("杰某（J）", people)

    def test_judgment_address_without_colon(self):
        text = "被告北京市通信管理局，住所地北京市西城区马连道路4号。"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "北京市西城区马连道路4号")

    def test_judgment_address_keeps_leading_preposition_outside_token(self):
        text = "因中某公司住所地在北京市房山区，故房山区人民法院对本案有管辖权。"
        redacted, redaction_map = redact_text(text)
        locations = [item for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "北京市房山区")
        self.assertIn("住所地在{{地址_0001}}", redacted)

    def test_address_field_ending_with_period_does_not_consume_next_line(self):
        text = "原告：某某公司。住所地：中华人民共和国上海市普陀区。\n美达菲公司名下位于广东省深圳市宝安区××街道的四宗土地面积约为335708平方米。"
        redacted, redaction_map = redact_text(text)
        locations = [item for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 2)
        self.assertEqual(locations[0].original_text, "中华人民共和国上海市普陀区")
        self.assertEqual(locations[1].original_text, "广东省深圳市宝安区××街道")
        self.assertIn("住所地：{{地址_0001}}。\n美达菲公司名下位于{{地址_0002}}", redacted)

    def test_litigant_residence_address_is_merged(self):
        text = (
            "被告：曾翠萍，女，1958年5月12日出生，香港特别行政\n"
            "区居民，住上海市青浦区嘉松中路6888弄1号9号楼102室。\n"
            "被告：黄玉春，男，1966年4月18日出生，汉族，住上海\n"
            "市青浦区嘉松中路6888弄1号9号楼102室。"
        )
        redacted, redaction_map = redact_text(text)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertIn("上海市青浦区嘉松中路6888弄1号9号楼102室", locations)
        self.assertIn("上海\n市青浦区嘉松中路6888弄1号9号楼102室", locations)
        self.assertIn("住{{地址_0001}}", redacted)
        self.assertIn("住{{地址_0002}}", redacted)
        self.assertNotIn("{{地址_0001}}青浦区", redacted)

    def test_raner_hong_kong_resident_location_is_rejected(self):
        text = "被告：曾翠萍，女，1958年5月12日出生，香港特别行政\n区居民，住上海市青浦区嘉松中路6888弄1号9号楼102室。"
        hk_start = text.index("香港")
        sh_start = text.index("上海市")
        bad_items = [
            EntityItem(
                id="",
                original_text="香港",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=hk_start,
                end=hk_start + len("香港"),
            ),
            EntityItem(
                id="",
                original_text="上海市",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=sh_start,
                end=sh_start + len("上海市"),
            ),
        ]
        redacted, redaction_map = redact_text_with_items(text, detect_entities(text) + bad_items)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertNotIn("香港", locations)
        self.assertIn("上海市青浦区嘉松中路6888弄1号9号楼102室", locations)
        self.assertIn("香港特别行政\n区居民，住{{地址_0001}}", redacted)

    def test_wrapped_judgment_address_with_colon(self):
        text = "上诉人：广州示例公司。住所\n地：广东省广州市天河区思蕴路5号自编A2栋2楼01单元。\n法定代表人：丁某。"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(
            locations[0].original_text,
            "广东省广州市天河区思蕴路5号自编A2栋2楼01单元",
        )

    def test_judgment_jurisdiction_phrase_is_not_address(self):
        text = "协商不成，应提交原告住所地有管辖权的人民法院诉讼解决。"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 0)

    def test_narrative_addresses_are_merged(self):
        text = (
            "被继承人：李文英，男，一九一五年七月十六日出\n"
            "生，生前住芜湖市新芜区华兴街范罗山小区4号楼301\n"
            "户。\n"
            "继承人：高惠琴，女，一九三六年十一月二十九日\n"
            "出生，现住芜湖市新芜区华兴街范罗山小区4号楼301\n"
            "户，系被继承人的妻子。\n"
            "查被继承人李文英于二0〇四年三月二日因病在\n"
            "芜湖市死亡。\n"
            "根据遗嘱人意愿，座落在芜湖市华兴街29号中房小区4\n"
            "楼302室的房产中属于死者李文英的部分，应由其妻子\n"
            "高惠琴继承。"
        )
        redacted, redaction_map = redact_text(text)
        location_items = [
            item for item in redaction_map.items if item.entity_type == "LOCATION"
        ]
        self.assertEqual(len(location_items), 3)
        self.assertIn("生前住{{地址_0001}}。", redacted)
        self.assertIn("出生，现住{{地址_0001}}，系被继承人的妻子。", redacted)
        self.assertIn("座落在{{地址_0002}}的房产中", redacted)
        self.assertIn("因病在\n芜湖市死亡", redacted)
        self.assertNotIn("{{地址_0001}}{{地址_", redacted)

    def test_notice_address_with_address_is_merged(self):
        text = "第8.04条，通知。关于某2公司的通知地址为北京市朝阳区。"
        redacted, redaction_map = redact_text(text)
        locations = [item for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "北京市朝阳区")
        self.assertIn("通知地址为{{地址_0001}}。", redacted)

    def test_located_land_address_is_trimmed_before_land_description(self):
        text = "美达菲公司名下位于广东省深圳市宝安区××街道的四宗土地面积约为335708平方米。"
        redacted, redaction_map = redact_text(text)
        locations = [item for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "广东省深圳市宝安区××街道")
        self.assertIn("位于{{地址_0001}}的四宗土地", redacted)

    def test_inline_registered_address_field(self):
        text = "公司名称：示例公司 注册地址：江西省南昌市高新区天祥北大道1717号 注册资本：160000万元"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "江西省南昌市高新区天祥北大道1717号")

    def test_numbered_inline_registered_address_field(self):
        text = "6、注册地址：上海市徐汇区虹漕路 29 号 7、主营业务：工程咨询。"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "上海市徐汇区虹漕路 29 号")

    def test_parenthesized_numbered_registered_address_field(self):
        text = "（5）注册地址：广州市番禺区石壁街大洲村绿化路 3 号\n（6）是否与上市公司存在关联关系：否"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "广州市番禺区石壁街大洲村绿化路 3 号")

    def test_wrapped_registered_address_field(self):
        text = "（三）注册地址：韶关市新丰县马头镇马头工业园鑫马大道\n1号旭能电厂办公楼一楼103\n（四）注册资本：1,000万元"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(
            locations[0].original_text,
            "韶关市新丰县马头镇马头工业园鑫马大道\n1号旭能电厂办公楼一楼103",
        )

    def test_spaced_case_number_from_pdf_text(self):
        text = "刑 事 判 决 书 （ 2020 ）沪 0107 刑初 1097 号 公诉机关上海市普陀区人民检察院。"
        items = detect_entities(text)
        case_numbers = [item for item in items if item.entity_type == "CASE_NUMBER"]
        self.assertEqual(len(case_numbers), 1)
        self.assertIn("1097 号", case_numbers[0].original_text)

    def test_case_number_with_outer_bookmark_brackets_is_single_entity(self):
        text = "上一篇【（2022）粤0305民初1234号】下一篇"
        redacted, redaction_map = redact_text(text)
        case_numbers = [item for item in redaction_map.items if item.entity_type == "CASE_NUMBER"]
        self.assertEqual(len(case_numbers), 1)
        self.assertEqual(case_numbers[0].original_text, "【（2022）粤0305民初1234号】")
        self.assertEqual(redacted, "上一篇{{案号_0001}}下一篇")

    def test_signing_location_line_merged(self):
        text = "签约地点：北京市海淀区中关村大街1号"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "北京市海淀区中关村大街1号")

    def test_registration_location_field_merged(self):
        text = "注册地：钦州市钦州港南港大道 77 号\n注册地点：新加坡"
        redacted, redaction_map = redact_text(text)
        locations = [item for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 2)
        self.assertIn("注册地：{{地址_0001}}", redacted)
        self.assertIn("注册地点：{{地址_0002}}", redacted)

    def test_public_footer_contact_is_not_address_entity(self):
        text = "地址：北京市东城区东交民巷27号 邮编：100745 总机：67550114 举报电话：67556131"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 0)

    def test_organization_aliases_use_reversible_tokens(self):
        text = "深圳澳鑫隆投资有限公司（以下简称“澳鑫隆公司”）提交证据。澳鑫隆公司主张合同有效。"
        redacted, redaction_map = redact_text(text)
        org_items = [item for item in redaction_map.items if item.entity_type in ORGANIZATION_ENTITY_TYPES]
        self.assertGreaterEqual(len(org_items), 3)
        assert_reversible_tokens(self, org_items)
        self.assertNotIn("深圳澳鑫隆投资有限公司", redacted)
        self.assertNotIn("澳鑫隆公司", redacted)

    def test_organization_alias_does_not_absorb_markdown_sections(self):
        text = (
            "## 目录\n\n声明与风险揭示\n\n## 产品策略\n\n"
            "本信托计划资金在预留必要的运营费用后全部用于认购由"
            "北京盈立方私募基金管理有限公司（以下简称“盈立方”）发行的产品。"
        )
        items = detect_entities(text)
        declarations = [
            item
            for item in items
            if item.source == "org-alias-declaration"
            and item.entity_type == "ORGANIZATION"
        ]
        self.assertEqual(
            [item.original_text for item in declarations],
            ["北京盈立方私募基金管理有限公司"],
        )

    def test_weak_organization_alias_from_declared_alias(self):
        text = "深圳澳鑫隆投资有限公司（以下简称“澳鑫隆公司”）提交证据。澳鑫隆认为合同有效。"
        redacted, redaction_map = redact_text(text)
        org_items = [item for item in redaction_map.items if item.entity_type in ORGANIZATION_ENTITY_TYPES]
        self.assertTrue(any(item.original_text == "澳鑫隆" for item in org_items))
        assert_reversible_tokens(self, org_items)
        self.assertNotIn("澳鑫隆认为", redacted)

    def test_conflicting_weak_organization_alias_is_ignored(self):
        text = (
            "深圳澳鑫隆投资有限公司（以下简称“澳鑫隆公司”）提交证据。"
            "澳鑫隆控股有限公司（以下简称“澳鑫隆集团”）提交证据。"
            "澳鑫隆认为合同有效。"
        )
        redacted, redaction_map = redact_text(text)
        weak_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.original_text == "澳鑫隆"
        ]
        self.assertEqual(len(weak_items), 0)
        self.assertIn("澳鑫隆认为", redacted)

    def test_same_root_alias_variant(self):
        text = "深圳澳鑫隆投资有限公司（以下简称“澳鑫隆投资”）提交证据。澳鑫隆公司主张合同有效。"
        redacted, redaction_map = redact_text(text)
        variant_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source == "org-alias-variant"
        ]
        self.assertEqual(len(variant_items), 1)
        self.assertEqual(variant_items[0].original_text, "澳鑫隆公司")
        assert_reversible_tokens(
            self,
            [item for item in redaction_map.items if item.entity_type in ORGANIZATION_ENTITY_TYPES],
        )
        self.assertNotIn("澳鑫隆公司主张", redacted)

    def test_two_char_root_alias_variant(self):
        text = "中信投资有限公司（以下简称“中信投资”）提交证据。中信公司主张合同有效。"
        redacted, redaction_map = redact_text(text)
        variant_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source == "org-alias-variant"
        ]
        self.assertEqual(len(variant_items), 1)
        self.assertEqual(variant_items[0].original_text, "中信公司")
        self.assertNotIn("中信公司主张", redacted)

    def test_conflicting_same_root_alias_variant_is_ignored(self):
        text = (
            "中信投资有限公司（以下简称“中信投资”）提交证据。"
            "中信控股有限公司（以下简称“中信控股”）提交证据。"
            "中信公司主张合同有效。"
        )
        redacted, redaction_map = redact_text(text)
        variant_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source == "org-alias-variant"
        ]
        self.assertEqual(len(variant_items), 0)
        self.assertIn("中信公司主张", redacted)

    def test_generic_organization_alias_is_ignored(self):
        text = "深圳示例科技有限公司（以下简称“公司”）提交证据。公司认为合同有效。"
        redacted, redaction_map = redact_text(text)
        org_items = [item for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(len(org_items), 1)
        self.assertEqual(org_items[0].original_text, "深圳示例科技有限公司")
        self.assertIn("公司认为", redacted)

    def test_raner_generic_governance_terms_are_rejected(self):
        text = "根据《公司法》和《公司章程》，公司股东会对股东会审议的议案行使表决权。"
        bad_items = []
        for token in ("公司法", "公司章程", "公司股东会", "股东会"):
            start = text.index(token)
            bad_items.append(
                EntityItem(
                    id="",
                    original_text=token,
                    redacted_text="",
                    entity_type="ORGANIZATION",
                    source="modelscope-raner",
                    confidence=0.99,
                    start=start,
                    end=start + len(token),
                )
            )
        redacted, redaction_map = redact_text_with_items(text, bad_items)
        self.assertEqual(redaction_map.items, [])
        self.assertEqual(redacted, text)

    def test_high_confidence_raner_gets_trusted_priority(self):
        text = "中信控股提交证据。"
        start = text.index("中信控股")
        weak_alias_item = EntityItem(
            id="",
            original_text="中信控股",
            redacted_text="中信控股有限公司",
            entity_type="ORGANIZATION",
            source="org-weak-alias",
            confidence=0.75,
            start=start,
            end=start + len("中信控股"),
        )
        raner_item = EntityItem(
            id="",
            original_text="中信控股",
            redacted_text="",
            entity_type="ORGANIZATION",
            source="modelscope-raner",
            confidence=0.6,
            start=start,
            end=start + len("中信控股"),
        )
        _, redaction_map = redact_text_with_items(text, [weak_alias_item, raner_item])
        self.assertEqual(redaction_map.items[0].source, "modelscope-raner")

    def test_low_confidence_raner_remains_candidate_priority(self):
        text = "中信控股提交证据。"
        start = text.index("中信控股")
        weak_alias_item = EntityItem(
            id="",
            original_text="中信控股",
            redacted_text="中信控股有限公司",
            entity_type="ORGANIZATION",
            source="org-weak-alias",
            confidence=0.75,
            start=start,
            end=start + len("中信控股"),
        )
        raner_item = EntityItem(
            id="",
            original_text="中信控股",
            redacted_text="",
            entity_type="ORGANIZATION",
            source="modelscope-raner",
            confidence=0.4,
            start=start,
            end=start + len("中信控股"),
        )
        _, redaction_map = redact_text_with_items(text, [weak_alias_item, raner_item])
        self.assertEqual(redaction_map.items[0].source, "org-weak-alias")

    def test_raner_split_prefers_paragraph_boundaries(self):
        text = "第一段张三在北京示例科技有限公司。\n\n第二段李四在上海示例科技有限公司。"
        chunks = _split_text(text, max_chunk_size=30)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0][0], "第一段张三在北京示例科技有限公司。\n\n")
        self.assertEqual(chunks[0][1], 0)
        self.assertEqual(chunks[1][0], "第二段李四在上海示例科技有限公司。")
        self.assertEqual(chunks[1][1], text.index("第二段"))

    def test_field_person_overrides_raner_organization_same_span(self):
        text = "甲方：陈淼波\n乙方：宋京青\n丙方：刘颖权"
        bad_start = text.index("刘颖权")
        bad_items = [
            EntityItem(
                id="",
                original_text="刘颖权",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=bad_start,
                end=bad_start + len("刘颖权"),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, bad_items)
        people = [item.original_text for item in redaction_map.items if item.entity_type == "PERSON"]
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(people, ["陈淼波", "宋京青", "刘颖权"])
        self.assertNotIn("刘颖权", orgs)
        self.assertIn("丙方：{{人名_0003}}", redacted)

    def test_raner_organization_with_intro_prefix_is_trimmed(self):
        text = "各方系上海灵长软件科技有限公司(以下简称“公司”)的创始股东。"
        start = text.index("各方系")
        original = "各方系上海灵长软件科技有限公司"
        bad_items = [
            EntityItem(
                id="",
                original_text=original,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len(original),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, bad_items)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("上海灵长软件科技有限公司", orgs)
        self.assertNotIn(original, orgs)
        self.assertIn("各方系{{机构_0001}}", redacted)

    def test_contract_role_alias_is_ignored(self):
        text = "中国移动通信集团江苏有限公司扬州分公司（以下简称“发包人”）发出通知。发包人要求付款。"
        redacted, redaction_map = redact_text(text)
        org_items = [item for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(len(org_items), 1)
        self.assertEqual(org_items[0].original_text, "中国移动通信集团江苏有限公司扬州分公司")
        self.assertIn("发包人要求付款", redacted)

    def test_keeps_province_branch_with_parent_company(self):
        text = "中国平安财产保险股份有限公司湖北分公司负责承保，地址在武汉。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("中国平安财产保险股份有限公司湖北分公司", orgs)
        self.assertNotIn("中国平安财产保险股份有限公司", orgs)
        self.assertNotIn("湖北分公司", redacted)
        self.assertNotIn("湖北分公", redacted)

    def test_raner_short_org_absorbs_following_branch(self):
        text = "中国平安财产保险股份有限公司湖北分公司承保。"
        parent = "中国平安财产保险股份有限公司"
        start = text.index(parent)
        items = [
            EntityItem(
                id="",
                original_text=parent,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len(parent),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, items)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(orgs, ["中国平安财产保险股份有限公司湖北分公司"])
        self.assertIn("{{机构_0001}}承保", redacted)
        self.assertNotIn("湖北分公司", redacted)

    def test_raner_truncated_branch_recovers_missing_si(self):
        text = "中国平安财产保险股份有限公司湖北分公司承保。"
        truncated = "中国平安财产保险股份有限公司湖北分公"
        start = text.index(truncated)
        items = [
            EntityItem(
                id="",
                original_text=truncated,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len(truncated),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, items)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(orgs, ["中国平安财产保险股份有限公司湖北分公司"])
        self.assertNotIn("湖北分公", redacted)
        self.assertIn("{{机构_0001}}承保", redacted)

    def test_org_branch_does_not_cross_sentence_into_province_name(self):
        text = "上海灵长软件科技有限公司。湖北省人民政府印发通知。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("上海灵长软件科技有限公司", orgs)
        self.assertNotIn("上海灵长软件科技有限公司湖北省人民政府", orgs)
        self.assertIn("湖北省人民政府", redacted)

    def test_weak_alias_does_not_match_inside_longer_org_name(self):
        text = "广联航空工业股份有限公司（以下简称“航空工业公司”）签订合同。广联航空工业股份有限公司公告。"
        redacted, redaction_map = redact_text(text)
        weak_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source == "org-weak-alias"
        ]
        self.assertEqual(len(weak_items), 0)

    def test_weak_alias_does_not_match_parenthesized_full_name(self):
        text = "元碳（新丰）能源有限公司（以下简称“元碳公司”）签订合同。"
        redacted, redaction_map = redact_text(text)
        weak_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source == "org-weak-alias"
        ]
        self.assertEqual(len(weak_items), 0)
        self.assertNotIn("元碳（新丰）能源有限公司", redacted)

    def test_org_regex_keeps_closing_parenthesis_for_limited_partnership(self):
        text = "原告：某某（上海）股权投资基金中心（有限合伙）。住所地：中华人民共和国上海市普陀区。"
        redacted, redaction_map = redact_text(text)
        org_items = [item for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(len(org_items), 1)
        self.assertEqual(org_items[0].original_text, "某某（上海）股权投资基金中心（有限合伙）")
        self.assertIn("原告：{{机构_0001}}。住所地", redacted)
        self.assertNotIn("{{机构_0001}}）", redacted)

    def test_masked_generic_weak_alias_is_ignored(self):
        text = "某某投资有限公司（以下简称“某某投资”）提交证据。某某公司主张合同有效。"
        redacted, redaction_map = redact_text(text)
        weak_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.source in {"org-weak-alias", "org-alias-variant"}
        ]
        self.assertEqual(len(weak_items), 0)
        self.assertIn("某某公司主张", redacted)

    def test_equity_transfer_contract_parties_and_addresses(self):
        text = (
            "海口市同合科技有限公司股权转让约定\n"
            "甲方：人瑞人才科技集团有限公司（下文称“甲方”）\n"
            "住址：中国(四川)自由贸易试验区成都高新区天府大道中段688号3栋6层601-603号\n"
            "法定代表人：张建国    \n"
            "乙方：江龙（下文称“乙方”）\n"
            "住址：中国辽宁省大连市高新园区东方圣克拉二期34号楼904室\n"
            "身份证号码： 42210119111111111\n"
            "丙方：萍乡市瑞享企业管理中心（有限合伙）（下文称“丙方”）\n"
            "住址：江西省萍乡市安源区城郊管委会长兴馆长兴南路4-5号三楼\n"
            "执行事务合伙人：马婧"
        )
        redacted, redaction_map = redact_text(text)
        self.assertNotIn("安源区城郊管委会长兴馆长兴南路4-5号三楼", redacted)
        self.assertNotIn("执行事务合伙人：马婧", redacted)
        self.assertIn("执行事务合伙人：{{人名_0003}}", redacted)
        counts = redaction_map.statistics
        self.assertEqual(counts["ORGANIZATION"], 3)
        self.assertEqual(counts["LOCATION"], 3)
        self.assertEqual(counts["PERSON"], 3)
        self.assertEqual(counts["ID_CARD"], 1)

    def test_org_regex_trims_book_title_prefix(self):
        text = "公司于昨日披露了《南京万德斯环保科技股份有限公司关于重大合同的公告》。"
        items = detect_entities(text)
        orgs = [item.original_text for item in items if item.entity_type == "ORGANIZATION"]
        self.assertIn("南京万德斯环保科技股份有限公司", orgs)
        self.assertNotIn("公司于昨日披露了《南京万德斯环保科技股份有限公司", orgs)

    def test_org_regex_trims_subsidiary_prefix_and_table_number(self):
        text = "公司全资子公司芜湖万德斯环保科技有限公司签订合同。\n1 上海众业达电器有限公司 施耐德"
        items = detect_entities(text)
        orgs = [item.original_text for item in items if item.entity_type == "ORGANIZATION"]
        self.assertIn("芜湖万德斯环保科技有限公司", orgs)
        self.assertIn("上海众业达电器有限公司", orgs)
        self.assertNotIn("公司全资子公司芜湖万德斯环保科技有限公司", orgs)
        self.assertNotIn("1 上海众业达电器有限公司", orgs)

    def test_org_regex_trims_same_counterparty_prefix(self):
        text = "公司及子公司与同一交易对手施耐德电气（中国）有限公司签署协议。"
        items = detect_entities(text)
        orgs = [item.original_text for item in items if item.entity_type == "ORGANIZATION"]
        self.assertIn("施耐德电气（中国）有限公司", orgs)
        self.assertNotIn("公司及子公司与同一交易对手施耐德电气（中国）有限公司", orgs)

    def test_org_alias_accepts_collective_alias_declaration(self):
        text = "施耐德电气（中国）有限公司及其关联公司（以下合称“施\n耐德”）签署协议。公司向施耐德采购。"
        redacted, redaction_map = redact_text(text)
        person_items = [
            item
            for item in redaction_map.items
            if item.entity_type == "PERSON" and item.original_text.replace("\n", "") == "施耐德"
        ]
        schneider_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.original_text.replace("\n", "") == "施耐德"
        ]
        self.assertEqual(len(person_items), 0)
        self.assertEqual(len(schneider_items), 2)
        assert_reversible_tokens(
            self,
            [item for item in redaction_map.items if item.entity_type in ORGANIZATION_ENTITY_TYPES],
        )
        self.assertNotIn("施\n耐德", redacted)
        self.assertNotIn("公司向施耐德采购", redacted)

    def test_english_company_name_is_redacted_as_full_span(self):
        text = (
            "公司与 GRANDWAY INTERNATIONAL TRADE PTE.LTD. 及 Saipem Offshore Construction S.p.A. 签订合同。"
            "Saipem Offshore Construction\nS.p.A.继续履行。"
        )
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("GRANDWAY INTERNATIONAL TRADE PTE.LTD.", orgs)
        self.assertIn("Saipem Offshore Construction S.p.A.", orgs)
        saipem_items = [
            item
            for item in redaction_map.items
            if item.original_text.replace("\n", " ") == "Saipem Offshore Construction S.p.A."
        ]
        assert_reversible_tokens(self, saipem_items)
        self.assertNotIn("ATIONAL TRADE PTE.LTD.", redacted)
        self.assertNotIn("GRANDWAY INTERNATIONAL TRADE PTE.LTD.", redacted)
        self.assertNotIn("Saipem Offshore Construction S.p.A.", redacted)

    def test_english_company_name_in_english_prose_stops_at_lowercase_words(self):
        text = "Emily Carter signed the Data Processing Agreement with Northwind Analytics Ltd. and Acme Holdings Inc."
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("Northwind Analytics Ltd.", orgs)
        self.assertIn("Acme Holdings Inc.", orgs)
        self.assertIn("signed the Data Processing Agreement with", redacted)
        _, redaction_map = redact_text("Acme Holdings as the buyer moved to TEXAS. Nordic Shipping AS is the seller.")
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("Nordic Shipping AS", orgs)
        self.assertFalse(any(" as" in org or "TEXAS" in org for org in orgs), orgs)

    def test_english_company_alias_declaration_uses_reversible_tokens(self):
        text = "全资子公司 ficonTEC\nService GmbH（以下简称“ficonTEC”）签约。ficonTEC 继续履行。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "ficonTEC" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("ficonTEC", redacted)

    def test_security_short_name_uses_reversible_token(self):
        text = "证券简称：纳睿雷达\n广东纳睿雷达科技股份有限公司\n广东纳睿雷达科技股份有限公司董事会"
        existing = detect_entities(text)
        redacted, redaction_map = redact_text_with_items(text, existing)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and ("纳睿雷达" in item.original_text)
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("纳睿雷达", redacted)

    def test_st_security_short_name_uses_reversible_token(self):
        text = "证券简称：*ST松发\n广东松发陶瓷股份有限公司\n广东松发陶瓷股份有限公司董事会"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and ("松发" in item.original_text)
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("*ST松发", redacted)

    def test_security_short_name_with_weak_core_stays_reversible(self):
        text = "证券简称：新奥股份\n新奥天然气股份有限公司\n子公司新奥环球贸易有限公司签约。新奥天然气股份有限公司董事会"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.original_text in {"新奥股份", "新奥天然气股份有限公司"}
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("新奥股份", redacted)

    def test_bond_short_name_with_convertible_suffix_uses_company_token(self):
        text = "证券简称：广联航空\n债券简称：广联转债\n广联航空工业股份有限公司"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "广联" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("广联转债", redacted)

    def test_wrapped_alias_marker_uses_reversible_tokens(self):
        text = "中建三局第一建设工程有限责任公\n司（以\n下简称“中建三局”）承担。中建三局继续。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "中建三局" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("中建三局", redacted)

    def test_declared_alias_occurrence_allows_pdf_linebreak(self):
        text = "恒力造船（大连）\n有限公司（以下简称“恒力造船”）签约。船东与恒力\n造船约定。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "恒力" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("恒力\n造船", redacted)

    def test_declared_mixed_alias_preserves_spaces_and_allows_linebreak(self):
        text = "Energy Transfer LNG Export, LLC（以下简称“ET LNG 出口公司”）签约。向 ET LNG 出口公司采购。与 ET LNG 出口\n公司终止。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "ET" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("ET LNG 出口", redacted)

    def test_parenthetical_acronym_uses_reversible_token(self):
        text = "争议解决方式：伦敦海事仲裁员协会（LMAA）伦敦仲裁。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and item.original_text in {"伦敦海事仲裁员协会", "LMAA"}
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("LMAA", redacted)

    def test_translated_org_name_and_alias_use_reversible_tokens(self):
        text = (
            "ENN LNG (Singapore) Pte Ltd（中文名称“新奥液化天然气（新加坡）私人\n"
            "有限公司”，以下简称“新奥新加坡公司”）签约。新奥新加坡公司继续履行。"
        )
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and ("ENN LNG" in item.original_text or "新奥" in item.original_text)
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("ENN LNG", redacted)
        self.assertNotIn("新奥新加坡公司", redacted)

    def test_short_raner_org_reuses_unique_full_name_token(self):
        text = "项目名称：中国移动（宁夏中卫）数据中心\n发包人：中国移动通信集团有限公司宁夏分公司"
        existing = detect_entities(text)
        start = text.index("中国移动")
        existing.append(
            EntityItem(
                id="",
                original_text="中国移动",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len("中国移动"),
            )
        )
        redacted, redaction_map = redact_text_with_items(text, existing)
        tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "中国移动" in item.original_text
        }
        self.assertEqual(len(tokens), 1)
        self.assertNotIn("中国移动", redacted)

    def test_party_role_note_is_preserved_outside_org_entity(self):
        text = "承包人：中建三局第一建设工程有限责任公司（联合体牵头方）\n中建三局第一建设工程有限责任公司签约。"
        redacted, redaction_map = redact_text(text)
        tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and item.original_text == "中建三局第一建设工程有限责任公司"
        }
        self.assertEqual(len(tokens), 1)
        self.assertIn("承包人：{{机构_0001}}（联合体牵头方）", redacted)

    def test_alias_does_not_redact_inside_longer_company_name(self):
        text = "香江系统工程有限公司（以下简称“香江系统”）签约。\n香江系统工程有限公司（联合体成员方）继续履行。"
        redacted, redaction_map = redact_text(text)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type in ORGANIZATION_ENTITY_TYPES and "香江系统" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("{{机构_0001}}工程有限公司", redacted)
        self.assertNotIn("香江系统工程有限公司", redacted)

    def test_company_subsidiary_prefix_is_trimmed_from_org_name(self):
        text = "公司子公司香江系统工程有限公司参与投标。香江系统工程有限公司中标。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("香江系统工程有限公司", orgs)
        self.assertNotIn("公司子公司香江系统工程有限公司", orgs)
        self.assertNotIn("香江系统工程有限公司", redacted)

    def test_narrative_prefix_before_subsidiary_org_is_trimmed(self):
        text = "公司于近日收到全资子公司广联航空（自贡）有限公司（以下简称“自贡广联”）的通知。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("广联航空（自贡）有限公司", orgs)
        self.assertNotIn("于近日收到全资子公司广联航空（自贡）有限公司", orgs)
        self.assertIn("公司于近日收到全资子公司{{机构_0001}}", redacted)

    def test_informed_party_prefix_before_counterparty_org_is_trimmed(self):
        text = "获悉自贡广联与中国航空工业集团有限公司（以下简称“航空工业集团”）下属某单位签署合同。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("中国航空工业集团有限公司", orgs)
        self.assertNotIn("获悉自贡广联与中国航空工业集团有限公司", orgs)
        self.assertIn("获悉自贡广联与{{机构_0001}}", redacted)

    def test_multi_org_alias_declaration_pairs_full_names_and_aliases(self):
        text = (
            "公司子公司香江系统工程有限公司、上海启斯云计算有限公司（以下简称“香江系统”、“上海启斯”、“子公司”）签约。"
            "香江系\n统和上海启斯继续履行。"
        )
        redacted, redaction_map = redact_text(text)
        xiangjiang_tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and "香江系" in item.original_text
        }
        qisi_tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and "上海启斯" in item.original_text
        }
        self.assertEqual(len(xiangjiang_tokens), 1)
        self.assertEqual(len(qisi_tokens), 1)
        self.assertNotIn("香江系\n统", redacted)
        self.assertNotIn("上海启斯", redacted)

    def test_institute_limited_company_keeps_full_company_suffix(self):
        text = "上海邮电设计咨询研究院有限公司（联合体成员方）继续履行。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("上海邮电设计咨询研究院有限公司", orgs)
        self.assertNotIn("{{机构_0001}}有限公司", redacted)

    def test_generic_accounting_firm_term_is_not_redacted(self):
        text = "最终以经会计师事务所审计的数据为准。"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(orgs, [])
        self.assertEqual(redacted, text)

    def test_wrapped_chinese_org_name_uses_reversible_tokens(self):
        text = "江苏海力风电设备科技股份有限公司公告。根据《江苏海力风电设备\n科技股份有限公司章程》审议。"
        wrapped = "江苏海力风电设备\n科技股份有限公司"
        existing = detect_entities(text)
        existing.append(
            EntityItem(
                id="",
                original_text=wrapped,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index(wrapped),
                end=text.index(wrapped) + len(wrapped),
            )
        )
        redacted, redaction_map = redact_text_with_items(text, existing)
        matching_items = [
            item
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and "江苏海力风电设备" in item.original_text
        ]
        assert_reversible_tokens(self, matching_items)
        self.assertNotIn("江苏海力风电设备", redacted)

    def test_contract_field_org_reuses_normalized_token_on_refinalize(self):
        text = "广东粤财金融租赁股份有限公司签约。\n甲方：广东粤财金融租赁股份有限公司\n乙方：广东纳睿雷达科技股份有限公司"
        existing = detect_entities(text)
        redacted, redaction_map = redact_text_with_items(text, existing)
        yuecai_tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and item.original_text == "广东粤财金融租赁股份有限公司"
        }
        narui_tokens = {
            item.redacted_text
            for item in redaction_map.items
            if item.entity_type == "ORGANIZATION" and item.original_text == "广东纳睿雷达科技股份有限公司"
        }
        self.assertEqual(len(yuecai_tokens), 1)
        self.assertEqual(len(narui_tokens), 1)
        self.assertNotIn("广东粤财金融租赁股份有限公司", redacted)
        self.assertNotIn("广东纳睿雷达科技股份有限公司", redacted)

    def test_generic_company_legal_form_is_not_redacted(self):
        text = "企业性质：股份有限公司（非上市、外商投资企业投资）"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertEqual(orgs, [])
        self.assertEqual(redacted, text)

    def test_project_descriptive_terms_are_not_organizations(self):
        text = "同一国内某深远海系列项目，正式启航深远海风电项目订单。"
        existing = [
            EntityItem(
                id="",
                original_text="深远海",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index("深远海"),
                end=text.index("深远海") + len("深远海"),
            ),
            EntityItem(
                id="",
                original_text="深远",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.rindex("深远"),
                end=text.rindex("深远") + len("深远"),
            ),
        ]
        redacted, redaction_map = redact_text_with_items(text, existing)
        self.assertEqual(redaction_map.items, [])
        self.assertEqual(redacted, text)

    def test_public_role_and_agency_terms_are_not_organizations(self):
        text = "联合体成员方参照国务院令执行，数据局及人民网等机构媒介同步处罚，价格与亨利中心挂钩。"
        existing = []
        for value in ("联合体", "国务院", "数据局", "人民网", "亨利中心"):
            start = text.index(value)
            existing.append(
                EntityItem(
                    id="",
                    original_text=value,
                    redacted_text="",
                    entity_type="ORGANIZATION",
                    source="modelscope-raner",
                    confidence=0.99,
                    start=start,
                    end=start + len(value),
                )
            )
        redacted, redaction_map = redact_text_with_items(text, existing)
        self.assertEqual(redacted, text)
        self.assertEqual(redaction_map.items, [])

    def test_sabine_pass_transliteration_is_not_person(self):
        text = "切尼尔做出萨宾帕斯（Sabine Pass）扩建项目最终投资决定。"
        start = text.index("萨宾帕斯")
        existing = [
            EntityItem(
                id="",
                original_text="萨宾帕斯",
                redacted_text="",
                entity_type="PERSON",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len("萨宾帕斯"),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, existing)
        self.assertEqual(redacted, text)
        self.assertEqual(redaction_map.items, [])

    def test_declared_alias_does_not_split_later_full_org_name(self):
        text = (
            "公司新加坡全资子公司利君控股（新加坡）私人有限公司（以下简称“利君控股”）签约。"
            "备查文件：全资子公司利君控股（新加坡）私人有限公司与买方签订的补充协议。"
        )
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("利君控股（新加坡）私人有限公司", orgs)
        self.assertNotIn("利君控股（新加坡）私人有限公司", redacted)
        self.assertNotIn("{{机构_0001}}（新加坡）私人有限公司", redacted)

    def test_tax_id_field_is_redacted(self):
        text = "公司名称：Saipem Offshore Construction S.p.A.\n税务编号：09509890969\n成立时间：2025 年 6 月 30 日"
        redacted, redaction_map = redact_text(text)
        tax_items = [item for item in redaction_map.items if item.entity_type == "TAX_ID"]
        self.assertEqual(len(tax_items), 1)
        self.assertEqual(tax_items[0].original_text, "09509890969")
        self.assertNotIn("09509890969", redacted)

    def test_raner_law_jurisdiction_location_is_ignored(self):
        text = (
            "9、适用法律：英格兰和威尔士法律。\n"
            "这是一家根据瑞士法律注册成立的公司。\n"
            "合同内容不违反德国法律。\n"
            "争议解决办法：本项目合同受英格兰和威尔士法律管辖并按照英格兰和威尔士法律解释。"
        )
        existing = [
            EntityItem(
                id="",
                original_text="英格兰",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index("英格兰"),
                end=text.index("英格兰") + len("英格兰"),
            ),
            EntityItem(
                id="",
                original_text="威尔士",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index("威尔士"),
                end=text.index("威尔士") + len("威尔士"),
            ),
            EntityItem(
                id="",
                original_text="瑞士",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index("瑞士"),
                end=text.index("瑞士") + len("瑞士"),
            ),
            EntityItem(
                id="",
                original_text="德国",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.index("德国"),
                end=text.index("德国") + len("德国"),
            ),
            EntityItem(
                id="",
                original_text="英格兰",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.rindex("英格兰"),
                end=text.rindex("英格兰") + len("英格兰"),
            ),
            EntityItem(
                id="",
                original_text="威尔士",
                redacted_text="",
                entity_type="LOCATION",
                source="modelscope-raner",
                confidence=0.99,
                start=text.rindex("威尔士"),
                end=text.rindex("威尔士") + len("威尔士"),
            ),
        ]
        redacted, redaction_map = redact_text_with_items(text, existing)
        self.assertEqual(redaction_map.items, [])
        self.assertEqual(redacted, text)

    def test_spaced_residence_field_merges_full_address(self):
        text = "客户名称：空气化工产品（浙江）有限公司\n住 所：浙江省嘉兴市海盐县西塘桥街道场前路 88 号"
        redacted, redaction_map = redact_text(text)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertIn("浙江省嘉兴市海盐县西塘桥街道场前路 88 号", locations)
        self.assertNotIn("浙江省嘉兴市海盐县西塘桥街道场前路 88 号", redacted)
        self.assertNotIn("{{地址_0001}}{{地址_0002}}", redacted)

    def test_project_location_and_contract_location_fields_merge_full_address(self):
        text = (
            "项目地点：中国吉林省吉林市经济技术开发区九东路 150 号\n"
            "合同履行地点：江苏省张家港市江苏扬子江重装产业园沿江公路 2667 号。"
        )
        redacted, redaction_map = redact_text(text)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertIn("中国吉林省吉林市经济技术开发区九东路 150 号", locations)
        self.assertIn("江苏省张家港市江苏扬子江重装产业园沿江公路 2667 号", locations)
        self.assertFalse(any("合同履行期限" in value for value in locations))
        self.assertNotIn("经济技术开发区九东路 150 号", redacted)
        self.assertNotIn("江苏扬子江重装产业园沿江公路 2667 号", redacted)

    def test_customer_name_field_supports_english_as_company(self):
        text = "客户名称：NOV PROCESS & FLOW TECHNOLOGIES AS\n成立日期：2016.11.15"
        redacted, redaction_map = redact_text(text)
        orgs = [item.original_text for item in redaction_map.items if item.entity_type == "ORGANIZATION"]
        self.assertIn("NOV PROCESS & FLOW TECHNOLOGIES AS", orgs)
        self.assertNotIn("NOV PROCESS & FLOW TECHNOLOGIES AS", redacted)
        self.assertIn("成立日期", redacted)

    def test_long_field_name_priority(self):
        text = "住所地：上海市浦东新区张江路100号"
        items = detect_entities(text)
        locations = [item for item in items if item.entity_type == "LOCATION"]
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].original_text, "上海市浦东新区张江路100号")

    def test_inline_appeal_fields_without_separators_merge_addresses(self):
        text = (
            "民事上诉状\n"
            "上诉人（原审原告）：名称：杭州线传媒有限公司统一社会信用代码："
            "91330109MA2H3B6R1C住所地：杭州市上城区杭海路768号2号楼504室\n"
            "法定代表人：徐成远\n"
            "电话：13664409493\n"
            "被上诉人（原审被告）：名称：上海圣定链电子商务有限公司统一社会信用代码：\n"
            "91310115MA1K3GHB59住所地：中国（上海）自由贸易试验区富特西一路355号4层406室\n"
            "法定代表人：王鸿义"
        )
        redacted, redaction_map = redact_text(text)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertIn("杭州市上城区杭海路768号2号楼504室", locations)
        self.assertIn("中国（上海）自由贸易试验区富特西一路355号4层406室", locations)
        self.assertNotIn("杭州市上城区杭海路768号2号楼504室", redacted)
        self.assertNotIn("中国（上海）自由贸易试验区富特西一路355号4层406室", redacted)
        self.assertNotIn("住所地：{{地址_0001}}上城区", redacted)
        self.assertNotIn("自由贸易试验区富特西一路", redacted)

    def test_entities_inside_field_window_are_removed(self):
        text = "地址：北京市13800138000路"
        existing = [
            EntityItem(
                id="",
                original_text="13800138000",
                redacted_text="",
                entity_type="PHONE",
                source="regex",
                confidence=1.0,
                start=text.index("13800138000"),
                end=text.index("13800138000") + len("13800138000"),
            )
        ]
        merged = merge_contract_field_entities(text, existing)
        types = [item.entity_type for item in merged]
        self.assertIn("LOCATION", types)
        self.assertNotIn("PHONE", types)

    def test_non_field_lines_are_unaffected(self):
        text = "电话：13800138000\n邮箱：foo@bar.com"
        items = detect_entities(text)
        types = {item.entity_type for item in items}
        self.assertIn("PHONE", types)
        self.assertIn("EMAIL", types)

    def test_full_contract_redaction_and_restore(self):
        text = (
            "甲方：张三\n"
            "住所：北京市朝阳区建国路88号3号楼5层\n"
            "联系电话：010-12345678\n"
            "开户行：中国工商银行北京分行营业部\n"
            "签约地点：北京市海淀区中关村大街1号\n"
            "合同金额：人民币壹佰万元整\n"
        )
        redacted, redaction_map = redact_text(text)
        self.assertNotIn("北京市朝阳区建国路88号", redacted)
        self.assertNotIn("中国工商银行北京分行营业部", redacted)
        self.assertNotIn("中关村大街1号", redacted)
        self.assertNotIn("壹佰万元", redacted)
        self.assertIn("{{地址_0001}}", redacted)
        self.assertIn("{{机构_0001}}", redacted)


        restored = restore_text(redacted, redaction_map)
        self.assertEqual(text, restored)

    def test_fullwidth_numbered_field_stops_address_before_next_fields(self):
        text = (
            "1．客户名称：BAYER S.A.\n"
            "2. 客户注册地：巴西圣保罗州圣保罗市索科鲁区多明戈斯·若热街 1100 号\n"
            "3．关联关系：交易对方与公司不存在关联关系。\n"
            "4．履约能力分析：拜耳具有良好的信用。"
        )
        redacted, redaction_map = redact_text(text)
        locations = [item.original_text for item in redaction_map.items if item.entity_type == "LOCATION"]
        self.assertEqual(locations, ["巴西圣保罗州圣保罗市索科鲁区多明戈斯·若热街 1100 号"])
        self.assertIn("3．关联关系", redacted)
        self.assertIn("4．履约能力分析", redacted)

    def test_multi_amount_field_uses_individual_money_tokens(self):
        text = "3．合同金额：按照年度采购量预估前 3 年合同金额为 8 亿元，6 年合同总金\n额约为 16 亿元人民币。"
        redacted, redaction_map = redact_text(text)
        money_values = [item.original_text for item in redaction_map.items if item.entity_type == "MONEY"]
        self.assertIn("8 亿元", money_values)
        self.assertIn("16 亿元人民币", money_values)
        self.assertNotIn("按照年度采购量预估", money_values)
        self.assertIn("6 年合同总金\n额约为", redacted)
        self.assertNotIn("8 亿元", redacted)
        self.assertNotIn("16 亿元人民币", redacted)

    def test_public_stock_exchange_abbreviations_are_not_sensitive_orgs(self):
        text = "六、备查文件\n1．产品分销协议；\n2．深交所要求的其他文件。"
        start = text.index("深交所")
        existing = [
            EntityItem(
                id="",
                original_text="深交所",
                redacted_text="",
                entity_type="ORGANIZATION",
                source="modelscope-raner",
                confidence=0.99,
                start=start,
                end=start + len("深交所"),
            )
        ]
        redacted, redaction_map = redact_text_with_items(text, existing)
        self.assertEqual(redaction_map.items, [])
        self.assertEqual(redacted, text)


if __name__ == "__main__":
    unittest.main()
