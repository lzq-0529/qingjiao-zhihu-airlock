from __future__ import annotations

import json
import re
from bisect import bisect_left
from collections import defaultdict, deque
from dataclasses import replace
from pathlib import Path

from .rules.any_rules import EXTRA_ENTITY_LABELS
from ..domain.field_registry import (
    DEFAULT_ENTITY_TYPES,
    DISPLAY_LABELS,
    KNOWN_ENTITY_TYPES,
    merge_entity_type,
)
from ..domain.lexicon import TOKEN_LABELS, get_lexicon
from ..domain.models import EntityItem, RedactionMap
from .rules.rules import iter_rule_matches

def _load_entity_filters() -> dict:
    path = Path(__file__).with_name("entity_filters.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


_ENTITY_FILTERS = _load_entity_filters()

CONTRACT_REVIEW_PROFILE = "contract_review"
CONTRACT_REVIEW_PRESERVED_TYPES = {"MONEY", "DATE", "CASE_NUMBER"}
CONTRACT_REVIEW_PUBLIC_ORG_KEYWORDS = tuple(
    _ENTITY_FILTERS.get("contract_review", {}).get("public_org_keywords", ())
)

_CONTRACT_FIELD_TYPES: dict[str, str] = dict(
    _ENTITY_FILTERS.get("contract_field_types", {})
)

_FIELD_INDEX_PREFIX = r"(?:(?<!\d)\d+[.．、]|[（(]?(?:(?<!\d)\d+|[一二三四五六七八九十]+)[）)])"

_CONTRACT_FIELD_KEYS_ALT = "|".join(
    [
        *(
            re.escape(k)
            for k in sorted(_CONTRACT_FIELD_TYPES.keys(), key=len, reverse=True)
        ),
        r"住\s*所\s*地",
        r"住\s*所",
        r"住\s*址",
        r"地\s*址",
    ]
)

_CONTRACT_FIELD_PATTERN = re.compile(
    rf"(?:{_FIELD_INDEX_PREFIX}[ \t]*)?({_CONTRACT_FIELD_KEYS_ALT})[ \t]*[：:][ \t]*",
    re.MULTILINE,
)

_FIELD_VALUE_STOP_PATTERN = re.compile(
    rf"[ \t\r\n]+(?:{_FIELD_INDEX_PREFIX}[ \t]*)?"
    r"(?:注册资本|经营范围|主营业务|主要股东|股东|关联关系|是否与上市公司存在关联关系|"
    r"最近三年|类似交易情况|履约能力分析|合同金额|付款方式|合同履行期限|履行期限|生效条件|"
    r"违约责任|争议解决|税务编号|成立时间|成立日期|合同标的)"
    r"[：:]"
)

_INLINE_FIELD_BOUNDARY_PATTERN = re.compile(
    rf"(?:{_CONTRACT_FIELD_KEYS_ALT})[ \t]*[：:]"
)

_SHORT_FIELD_TYPES = {
    "BANK_ACCOUNT",
    "EMAIL",
    "ID_CARD",
    "IP",
    "LICENSE_PLATE",
    "MAC",
    "MONEY",
    "ORGANIZATION",
    "PARTY",
    "PERSON",
    "PHONE",
    "POSTAL_CODE",
    "SOCIAL_CREDIT_CODE",
    "TAX_ID",
    "URL",
}

# A labelled identifier field keeps only the part in that identifier's own format, so
# 邮箱：liu@163.com（刘洋）does not swallow the name after it.
_FIELD_VALUE_FORMATS = {
    "EMAIL": re.compile(
        r"(?<![A-Za-z0-9._%+\-\u4e00-\u9fff])[A-Za-z0-9._%+\-\u4e00-\u9fff]{1,64}\s*(?:@|＠|\[at\]|\(at\)|（at）)\s*"
        r"[A-Za-z0-9\-\u4e00-\u9fff]{1,63}(?:\s*[.．]\s*[A-Za-z0-9\-\u4e00-\u9fff]{1,63})+"
    ),
    "PHONE": re.compile(
        r"[+＋(（]?\d[\d \-()（）*＊×]{5,30}\d(?:\s*(?:转|分机|ext\.?|-)\s*\d{1,6})?"
    ),
    "ID_CARD": re.compile(r"[\dXx*＊×](?:\s?[\dXx*＊×]){14,19}"),
    "BANK_ACCOUNT": re.compile(r"\d(?:[ \-]?\d){7,29}|\d{4}[*＊×xX]{3,}\d{4}"),
    "SOCIAL_CREDIT_CODE": re.compile(r"[0-9A-Za-z](?:\s?[0-9A-Za-z]){17}"),
}


def _field_value_matches(entity_type: str, value: str) -> bool:
    if entity_type == "PHONE":
        digits = re.sub(r"\D", "", re.split(r"转|分机|ext", value)[0])
        return 7 <= len(digits) <= 15 or "*" in value or "＊" in value or "×" in value
    if entity_type == "ID_CARD":
        from .rules.format_rules import _valid_date

        compact = re.sub(r"\s+", "", value)
        if "*" in compact or "＊" in compact or "×" in compact:
            return True
        if len(compact) == 18 and compact[:14].isdigit():
            return _valid_date(int(compact[6:10]), int(compact[10:12]), int(compact[12:14]))
        if len(compact) == 15 and compact.isdigit():
            return _valid_date(1900 + int(compact[6:8]), int(compact[8:10]), int(compact[10:12]))
    return True


_JUDGMENT_ADDRESS_PATTERN = re.compile(
    r"(?:住所\s*地|住址)[：:]\s*(?P<value>[^。；;，,]{4,160})"
)

_JUDGMENT_ADDRESS_NO_COLON_PATTERN = re.compile(
    r"(?:住所\s*地|住址)\s*"
    r"(?P<value>(?:中华人民共和国)?(?:北京市|天津市|上海市|重庆市|"
    r"[\u4e00-\u9fff]{2,12}(?:省|自治区|特别行政区)|[\u4e00-\u9fff]{2,12}市)"
    r"[^。；;，,]{2,160})"
)

_NARRATIVE_ADDRESS_PATTERN = re.compile(
    r"(?:生前住|现住|居住在|户籍地|通知地址为|地址为|座落在|坐落在|坐落于|位于)"
    r"\s*(?P<value>(?:中华人民共和国)?(?:北京市|天津市|上海市|重庆市|"
    r"[\u4e00-\u9fff]{2,12}(?:省|自治区|特别行政区)|[\u4e00-\u9fff]{2,12}市)"
    r"[^。；;，,]{2,180})"
)

_RESIDENCE_ADDRESS_PATTERN = re.compile(
    r"(?:^|[，,。；;\s])住(?!所|址)\s*"
    r"(?P<value>(?:中华人民共和国)?(?:北京市|天津市|上海\s*市|重庆市|"
    r"[\u4e00-\u9fff]{2,12}(?:省|自治区|特别行政区)|[\u4e00-\u9fff]{2,12}市)"
    r"[^。；;，,]{2,180})"
)

# Addresses without a trigger word (letterheads, contact blocks such as
# "北京朝阳区示范南路8号示范大厦12层服务电话：…"): an administrative prefix, a
# road and a door number are required before the span counts.
_ADDRESS_CHAIN_HEAD_PATTERN = re.compile(
    r"(?:(?:北京|上海|天津|重庆)市?|[\u4e00-\u9fff]{2,4}省|[\u4e00-\u9fff]{1,4}自治区|[\u4e00-\u9fff]{2,4}市)?"
    r"(?:[\u4e00-\u9fff]{2,4}(?:区|县|旗|市))?"
    r"(?<=[省区市县旗京海津庆])"
    r"[\u4e00-\u9fffA-Za-z0-9]{1,12}?(?:路|大街|街|大道|巷|弄|胡同|道)"
    r"(?:[一二三四五六七八九十\d]+段)?(?:[甲乙丙丁戊己庚辛壬癸特副])?\d+(?:-\d+)?(?:号|弄|院)"
)
_ADDRESS_CHAIN_TAIL_PATTERN = re.compile(
    # The lookahead covers every alternative. A 13-digit run is not a door number,
    # and rejecting it here keeps a wall of digits from backtracking the lazy prefix.
    r"(?!\d{13})(?:"
    r"(?:附|之)\d{1,12}号"
    r"|(?:(?!的)[\u4e00-\u9fffA-Za-z0-9·\-/、]){0,16}?"
    r"(?:(?:\d{1,12}(?:[/、\-]\d{1,12}){0,6}[A-Za-z]?|[A-Za-z]\d{0,12}|[一二三四五六七八九十]+)(?:号楼|号院|栋|幢|座|楼|层|室|单元|房|户)"
    r"|大厦|中心|广场|大楼|公寓|写字楼|园区|小区|花园|国际)"
    r"|(?<!\d)\d{1,12}号"
    r")"
)
_ADDRESS_CHAIN_LEADING_WORDS = re.compile(
    r"^(?:位于|坐落于|坐落在|座落在|设在|现住|住所地|住所|住址|注册地址|办公地址|通讯地址|地址|住|在|于|系)[:：]?"
    # A lazy admin prefix can also start inside a trigger word: 所地北京市 / 落在芜湖市.
    r"|^[所地址落在于住位设系]{1,3}(?=北京|上海|天津|重庆|[\u4e00-\u9fff]{2,3}[省市区县])"
)
_ADDRESS_UNIT_TAIL_PATTERN = re.compile(
    r"(?:[A-Za-z0-9\-－#/、]|[一二三四五六七八九十百零〇]){0,16}(?:号楼|号院|号|栋|幢|座|楼|层|室|单元|房|户)"
)
# A place before 中心 names a branch (上海财富中心); only a bare function word
# does not (风控中心, 财富中心).
_GENERIC_DEPARTMENT_PATTERN = re.compile(r"[\u4e00-\u9fff]{1,4}(?:部|处|科|办公室|队|团|组)|[\u4e00-\u9fff]{1,2}中心")
_ORG_SUFFIX_IN_DEPARTMENT_PATTERN = re.compile(r"公司|集团|银行|医院|大学|学院|法院|检察院|事务所|研究院|委员会|协会")
_SPECIFIC_ADDRESS_PATTERN = re.compile(
    r"路|街|大道|巷|弄|胡同|号|栋|幢|座|楼|层|室|单元|大厦|中心|广场|园区|小区|花园|公寓|村|组"
)

_ADDRESS_STRONG_END_PATTERN = re.compile(
    r"(?:户|室|号楼|栋|单元|层|楼|号|房|房产|小区|街道|街|路|巷|村|镇|区)$"
)

_JUDGMENT_PERSON_FIELD_PATTERN = re.compile(
    r"(?:法定代表人|负责人|代表人)[：:]?\s*"
    r"(?P<value>[\u4e00-\u9fff·]{2,4}(?:[（(][A-Za-z][）)])?)(?=[，,。；;\s])"
)

_LITIGANT_PERSON_DECLARATION_PATTERN = re.compile(
    r"(?:原告|被告|上诉人|被上诉人|第三人|申请人|被申请人|再审申请人|"
    r"申请执行人|被执行人|自诉人|被告人)[：:]?\s*"
    r"(?P<value>[\u4e00-\u9fff·]{0,3}某{1,2}[\u4e00-\u9fff·]?)"
    r"(?=\s*[，,]\s*(?:男|女|汉族|满族|回族|藏族|蒙古族|"
    r"[\u4e00-\u9fff]{2,12}族|[\u4e00-\u9fff]{2,12}国籍))"
)

_BANK_ACCOUNT_CONTEXT_PATTERN = re.compile(
    r"(?:银行账户|银行账号|资金监管账户|监管账户|账号)"
    r"[（(]?(?:账号)?[：:]?[ \t]*"
    r"(?P<value>(?:\d[ -]?){8,}|\d{4}[*＊×xX]{3,}\d{4})"
)
_SOCIAL_CREDIT_CONTEXT_PATTERN = re.compile(
    r"(?:统一社会信用代码|社会信用代码|信用代码)"
    r"[：:]?[ \t]*"
    r"(?P<values>[0-9A-Za-z]{18}(?:[ \t]*[、,，][ \t]*[0-9A-Za-z]{18})*)"
    r"(?![0-9A-Za-z])"
)

_ORG_BRANCH_SUFFIX = r"(?:中心支公司|分公司|支公司|营业分公司|营业部|分行|支行)"
_ORG_BRANCH_LOOKAHEAD_PATTERN = re.compile(
    rf"(?:[（(][\u4e00-\u9fff]{{1,20}}{_ORG_BRANCH_SUFFIX}[）)]|"
    rf"[\u4e00-\u9fff]{{0,20}}{_ORG_BRANCH_SUFFIX})"
)
_INCOMPLETE_ORG_TAIL_PATTERN = re.compile(
    r"(?:中心支公|股份有限公|集团有限公|有限责任公|有限公|分公|支公)$"
)

_ORG_LEGAL_SUFFIX = (
    r"(?:律师事务所(?:[（(][\u4e00-\u9fff]{1,20}[）)])?特殊普通合伙|"
    r"有限责任公司|股份有限公司|集团有限公司|有限公司|合伙企业|有限合伙|"
    r"企业管理中心|管理中心|事务所|仲裁委员会|委员会|税务局|管理局|"
    r"设计院|检察院|研究院|协会|基金会|大学|医院)"
)
_ORG_NAME_PATTERN = re.compile(
    r"(?<![\u4e00-\u9fffA-Za-z0-9])"
    r"(?P<value>[\u4e00-\u9fffA-Za-z0-9（）()]{2,40}"
    rf"{_ORG_LEGAL_SUFFIX}"
    rf"(?:[\u4e00-\u9fff]{{0,20}}{_ORG_BRANCH_SUFFIX})?"
    r"(?:[（(]有限合伙[）)])?)"
)
_ORG_NARRATIVE_STOPS = (
    "担任对方当事人（即",
    "担任对方当事人(即",
    "担任对方当事人即",
    "对方当事人（即",
    "对方当事人(即",
    "律师拟代理",
    "拟代理",
    "委托诉讼代理人",
    "诉讼代理人",
    "鉴于自己团队已在",
    "自己团队已在",
    "团队已在",
    "已在",
    "以及",
    "摊开的是",
    "先拐去",
    "拐去",
    "坐在",
    "赶到",
    "落款机构是",
    "开户名却要写成",
    "开户名写成",
    "会场横幅印着",
    "横幅印着",
    "讨厌把",
    "一边改",
    "项目法人是",
    "语音信箱提示去",
    "提示去",
    "步行去",
    "机构栏像",
    "认购由",
    "（即",
    "(即",
)
_ORG_LEGAL_FORM_LOOKAHEAD_PATTERN = re.compile(
    r"(?:[（(][^）)\n]{1,20}[）)])?(?:特殊普通合伙|普通合伙)"
)

_COMPOUND_SURNAMES = frozenset(
    {
        "欧阳", "司马", "上官", "诸葛", "夏侯", "东方", "皇甫", "尉迟",
        "公孙", "慕容", "长孙", "宇文", "司徒", "令狐", "轩辕", "端木",
        "百里", "东郭", "南宫", "呼延", "独孤", "西门", "仲孙", "钟离",
        "太史", "申屠", "淳于", "单于", "公冶", "宗政", "濮阳", "赫连",
    }
)
_PERSON_FOLLOW_PATTERN = re.compile(
    r"^(?:[\s，,。；;：:！？!?、）)\]】]|"
    r"先|在|把|将|向|与|给|从|为|是|说|称|问|答|夹杂|抬头|坐|站|走|"
    r"拿|写|改|发|收|打|开|回|转|喝|负责|提交|登录|表示|认为|使用)"
)
_REGION_PREFIXES = tuple(
    sorted(
        {
            "北京", "上海", "天津", "重庆", "河北", "河南", "云南", "辽宁",
            "黑龙江", "湖南", "安徽", "山东", "新疆", "江苏", "浙江", "江西",
            "湖北", "广西", "甘肃", "山西", "内蒙古", "陕西", "吉林", "福建",
            "贵州", "广东", "青海", "西藏", "四川", "宁夏", "海南", "香港",
            "澳门", "台湾",
        },
        key=len,
        reverse=True,
    )
)
_SHORT_ORG_TERMS = (
    "证券", "银行", "集团", "公司", "大学", "学院", "医院", "中心",
    "研究院", "事务所", "法院", "基金", "科技", "建设", "数据",
)

_NER_MODEL_SOURCES = frozenset({"modelscope-raner", "gliner2.5-multi", "ernie-ner"})
# Sequence-labelling NER models whose PERSON/ORGANIZATION/LOCATION output the RaNER-era
# rules below were written for (compound surnames, region prefixes, jurisdictions).
_SEQUENCE_NER_SOURCES = frozenset({"modelscope-raner", "ernie-ner", "ernie-raw"})

_WRAPPED_PREFIX_ORG_NAME_PATTERN = re.compile(
    r"(?<![\u4e00-\u9fffA-Za-z0-9])"
    r"(?P<value>[\u4e00-\u9fff]{2,12}\s*\n\s*[\u4e00-\u9fff]{2,50}?"
    r"(?:有限责任公司|股份有限公司|集团有限公司|有限公司))"
)

# Every name word carries a capital or a digit (ficonTEC, 3M, (Singapore)); only short
# connectors may be lowercase, so English prose before the name is not swallowed. A word
# may end in a full stop only as an abbreviation (Co., Bros., U.S.), not at a sentence end.
_EN_ORG_WORD = (
    r"(?:(?:[A-Z]\.){2,}"
    r"|[A-Z][A-Za-z]{0,3}\."
    r"|(?=[A-Za-z0-9&'.()/\-]{0,40}[A-Z0-9])(?![0-9]{2,4}[-/][0-9]{1,2}[-/])[A-Za-z0-9&'()/\-]{1,40}(?:\.[A-Za-z0-9&'()/\-]{1,20}){0,3}"
    r"|&)"
)
_EN_ORG_NAME_PATTERN = re.compile(
    r"(?<![A-Za-z0-9/\-])"
    r"(?P<value>" + _EN_ORG_WORD +
    r"(?:(?:\s+|\s*,\s+)(?:" + _EN_ORG_WORD + r"|of|and|the|for|de|du|des|der|und|et|y)){0,12}?"
    r"(?:\s+|\s*,\s*|(?<=\.))"
    r"(?:(?i:PTE\.?\s*LTD\.?|CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|LLC|GMBH|"
    r"S\.p\.A\.?|S\.A\.|PLC|CORP\.?|CORPORATION)|A/S|AS))"
    r"(?![A-Za-z0-9])"
)

# Letterhead and signature-block names: ORION TRUST, ACME LAW FIRM, Nimbus Group.
# Name words need a separator between them so backtracking stays linear; only an
# all-caps suffix may be glued on by OCR (ORIONTRUST), never CamelCase (WaitGroup).
_EN_BRAND_ORG_PATTERN = re.compile(
    r"(?<![A-Za-z0-9&])"
    r"(?P<value>(?P<name>(?:[A-Z][A-Za-z0-9&'\-]*\.?|&)"
    r"(?:(?:[ \t]+|[ \t]*,[ \t]*)(?:[A-Z][A-Za-z0-9&'\-]*\.?|&)){0,6}?)"
    r"(?:(?:[ \t]+|[ \t]*,[ \t]*)"
    r"(?:Law[ \t]+Firm|Law[ \t]+Offices?|Trust|Group(?:[ \t]+Company)?|Company|Bank|Partners"
    r"|LAWN?[ \t]*FIRM|LAW[ \t]+OFFICES?|LLP|TRUST|GROUP(?:[ \t]+COMPANY)?|COMPANY|BANK|PARTNERS)"
    r"|(?<=[A-Z&])(?:LAWN?[ \t]*FIRM|TRUST|GROUP|COMPANY|BANK|PARTNERS))"
    r"(?:[ \t]*,[ \t]*LLP|[ \t]+LLP)?)"
    r"(?![A-Za-z0-9])"
)
_EN_BRAND_ORG_GENERIC_WORDS = frozenset(
    {
        "&", "a", "an", "any", "each", "its", "our", "said", "such", "that", "the", "their", "this", "your",
        "central", "commercial", "designated", "domestic", "foreign", "independent", "international",
        "investment", "leading", "local", "national", "other", "preferred", "qualified", "relevant",
    }
)

_EN_ORG_ALIAS_DECLARATION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?P<full>[A-Za-z][A-Za-z0-9&.'()/,\-\s]{2,120}?"
    r"(?:(?i:PTE\.?\s*LTD\.?|CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|LLC|GMBH|"
    r"S\.p\.A\.?|S\.A\.|A/S|AS|PLC|CORP\.?|CORPORATION)))"
    r"[（(]\s*(?:以\s*下\s*简称为|以\s*下\s*简称|以\s*下\s*称为|以\s*下\s*称|以\s*下\s*合称|下称|简称|合称)\s*"
    r"[“\"']?(?P<alias>[^”\"'）)]{2,30})[”\"']?\s*[）)]"
)

_ORG_ALIAS_DECLARATION_PATTERN = re.compile(
    r"(?P<full>[^。；;，,、：:]{2,45}?"
    r"(?:律师事务所(?:[（(][\u4e00-\u9fff]{1,20}[）)])?特殊普通合伙|"
    r"有限责任公\s*司|股份有限公\s*司|集团有限公\s*司|有限公\s*司|合伙企业|有限合伙|"
    r"银行|分行|支行|公\s*司|集团|中心|基金|事务所|法院|仲裁委员会|委员会|"
    r"税务局|管理局|设计院|检察院|研究院|协会|基金会|大学|医院)"
    rf"(?:[\u4e00-\u9fff]{{0,20}}{_ORG_BRANCH_SUFFIX})?)"
    r"[（(]\s*(?:以\s*下\s*简称为|以\s*下\s*简称|以\s*下\s*称为|以\s*下\s*称|以\s*下\s*合称|下称|简称|合称)\s*"
    r"[“\"']?(?P<alias>[^”\"'）)]{2,30})[”\"']?\s*[）)]"
)

_SECURITY_SHORT_NAME_PATTERN = re.compile(
    r"(?:证券简称|股票简称|债券简称)[：:]\s*(?P<alias>[*＊\u4e00-\u9fffA-Za-z0-9]{2,20})"
)

_ORG_PAREN_ACRONYM_ALIAS_PATTERN = re.compile(
    r"(?P<full>[\u4e00-\u9fff]{2,80}?"
    r"(?:协会|基金会|委员会|公司|集团|中心|基金|事务所|法院|检察院|"
    r"税务局|管理局|设计院|研究院|大学|医院))"
    r"[（(]\s*(?P<alias>[A-Z][A-Z0-9]{1,12})\s*[）)]"
)

_TRANSLATED_ORG_ALIAS_DECLARATION_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])"
    r"(?P<en_full>[A-Za-z][A-Za-z0-9&.'()/,\-\s]{2,120}?"
    r"(?:(?i:PTE\.?\s*LTD\.?|CO\.?,?\s*LTD\.?|LTD\.?|LIMITED|INC\.?|LLC|GMBH|"
    r"S\.p\.A\.?|S\.A\.|A/S|AS|PLC|CORP\.?|CORPORATION)))"
    r"\s*[（(]\s*中\s*文\s*名称[“\"']"
    r"(?P<cn_full>[^”\"']{2,100}?(?:有限责任公司|股份有限公司|私人\s*有限公司|有限公司|公司))"
    r"[”\"']\s*[，,]\s*(?:以\s*下\s*简称为|以\s*下\s*简称|简称)[“\"']"
    r"(?P<alias>[^”\"']{2,30})[”\"']\s*[）)]"
)

_MULTI_ORG_ALIAS_DECLARATION_PATTERN = re.compile(
    r"(?P<fulls>[^\s。；;，,：:、\r\n]{2,60}?"
    r"(?:有限责任公司|股份有限公司|集团有限公司|有限公司)"
    r"(?:、[^\s。；;，,：:、\r\n]{2,60}?(?:有限责任公司|股份有限公司|集团有限公司|有限公司))+)"
    r"\s*[（(]\s*(?:以\s*下\s*简称为|以\s*下\s*简称|简称)"
    r"(?P<aliases>[^）)\r\n]{2,160})[）)]"
)

_WEAK_ALIAS_SUFFIXES = (
    "有限责任公司",
    "股份有限公司",
    "集团有限公司",
    "有限公司",
    "合伙企业",
    "有限合伙",
    "公司",
    "集团",
    "股份",
    "投资",
    "控股",
    "转债",
    "银行",
    "律所",
    "法院",
    "中心",
    "基金",
    "企业",
    "分行",
    "支行",
)

_ALIAS_VARIANT_SUFFIXES = (
    "公司",
    "集团",
    "企业",
    "投资",
    "控股",
    "股份",
)

_GENERIC_ALIASES: set[str] = set()
_NON_ENTITY_ORG_TERMS: set[str] = set()
_NON_ENTITY_PERSON_TERMS: set[str] = set()
_NON_ENTITY_LOCATION_TERMS: set[str] = set()

_SOURCE_PRIORITY = {
    "blacklist": 135,
    "format-rule": 122,
    "structured-rule": 120,
    "table-header": 130,
    "manual": 120,
    "custom-example": 121,
    "custom-gliner": 60,
    "lawyer-license": 119,
    "policy-number": 118,
    "validated-url": 117,
    "validated-mac": 117,
    "validated-ip": 117,
    "validated-license-plate": 117,
    "validated-postal-code": 117,
    "structured-project": 115,
    "legal-regulation": 114,
    "other-number": 112,
    "file-name": 108,
    "job-title": 106,
    "honorific": 106,
    "clock-time": 104,
    "contract-field": 110,
    "empty-field-hint": 105,
    "regex": 100,
    "credit-code-context": 99,
    "bank-account-context": 98,
    "org-alias-declaration": 95,
    "org-alias": 92,
    "litigant-person-declaration": 90,
    "judgment-person-field": 88,
    "judgment-address": 88,
    "narrative-address": 88,
    "residence-address": 88,
    "address-chain": 88,
    "english-org-regex": 84,
    "org-regex": 82,
    "org-alias-variant": 78,
    "org-weak-alias": 75,
    "org-brand": 74,
    "modelscope-raner": 30,
    "ernie-ner": 30,
    "ernie-raw": 30,
    "repeat-consistency": 30,
}

_RANER_TRUSTED_ENTITY_TYPES = {"PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "LOCATION"}
_RANER_TRUSTED_CONFIDENCE = 0.5
_RANER_TRUSTED_PRIORITY = 85
_REPEAT_CONSISTENCY_SOURCES = {
    "modelscope-raner",
    "ernie-ner",
    "ernie-raw",
    "gliner2.5-multi",
    "custom-gliner",
    "contract-field",
    "judgment-person-field",
    "table-header",
    "manual",
}
_REPEAT_CONSISTENCY_TYPES = {"PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "LOCATION", "PROJECT_NAME"}
# From this length a second exact occurrence is the same entity whatever surrounds it.
_REPEAT_DISTINCTIVE_LENGTH = {"PERSON": 3, "ORGANIZATION": 4, "ORGANIZATION_ABBR": 3, "LOCATION": 4, "PROJECT_NAME": 4}
# An identifier repeats from any source, except where it is only part of a longer token.
_REPEAT_IDENTIFIER_TYPES = {"PHONE", "EMAIL", "ID_CARD", "BANK_ACCOUNT"}
_IDENTIFIER_GLUE = re.compile(r"[A-Za-z0-9._%+\-@]")

_WEAK_ALIAS_CONTEXT_PATTERN = re.compile(
    r"认为|主张|提交|签订|履行|支付|承担|起诉|上诉|抗辩|委托|申请|出具|"
    r"盖章|确认|请求|辩称|诉称|答辩|约定|通知|发函|付款|收款|保证|担保"
)

_REDACTION_PLACEHOLDER_PATTERN = re.compile(
    r"^\{\{[^{}\r\n\d][^{}\r\n]{0,63}_\d{4,}\}\}$"
)
_LEGACY_REDACTION_PLACEHOLDER_PATTERN = re.compile(
    r"^【(?P<label>[^【】\r\n\d][^【】\r\n]{0,63}?)(?P<number>\d+)】$"
)


_GENERIC_ALIASES = set(_ENTITY_FILTERS.get("organization", {}).get("generic_aliases", []))
_NON_ENTITY_ORG_TERMS = set(_ENTITY_FILTERS.get("organization", {}).get("non_entity_terms", []))
_NON_ENTITY_PERSON_TERMS = set(_ENTITY_FILTERS.get("person", {}).get("non_entity_terms", []))
_NON_ENTITY_LOCATION_TERMS = set(_ENTITY_FILTERS.get("location", {}).get("non_entity_terms", []))


def detect_entities(text: str, entity_types: object | None = None) -> list[EntityItem]:
    from .rules.structured_rules import detect_structured
    from .rules.legal_fields import detect_legal_fields
    from .rules.high_confidence_fields import detect_high_confidence_fields
    from .rules.format_rules import detect_format_fields
    from ..core.config import is_global_region
    from ..domain.redaction_config import detect_custom_entities

    candidates: list[EntityItem] = detect_structured(text)
    candidates.extend(detect_legal_fields(text))
    candidates.extend(detect_high_confidence_fields(text))
    candidates.extend(detect_format_fields(text))
    if is_global_region():
        from .rules.intl_rules import detect_intl_fields

        candidates.extend(detect_intl_fields(text))
    candidates.extend(detect_custom_entities(text, entity_types))

    for rule, match in iter_rule_matches(text):
        candidates.append(
            EntityItem(
                id="",
                original_text=match.group(0),
                redacted_text="",
                entity_type=rule.entity_type,
                source="regex",
                confidence=rule.confidence,
                start=match.start(),
                end=match.end(),
                rule_id=rule.rule_id,
            )
        )

    if ":" in text or "：" in text:
        for match in _JUDGMENT_ADDRESS_PATTERN.finditer(text):
            value = match.group("value").strip()
            if not value:
                continue
            start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
            value, start = _strip_leading_address_preposition(value, start)
            end = start + len(value)
            candidates.append(
                EntityItem(
                    id="",
                    original_text=value,
                    redacted_text="",
                    entity_type="LOCATION",
                    source="judgment-address",
                    confidence=0.9,
                    start=start,
                    end=end,
                )
            )

    for match in _JUDGMENT_ADDRESS_NO_COLON_PATTERN.finditer(text):
        value = match.group("value").strip()
        if not value:
            continue
        start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
        value, start = _strip_leading_address_preposition(value, start)
        end = start + len(value)
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="LOCATION",
                source="judgment-address",
                confidence=0.85,
                start=start,
                end=end,
            )
        )

    for match in _NARRATIVE_ADDRESS_PATTERN.finditer(text):
        value = match.group("value").strip()
        value = _trim_narrative_address_value(value)
        if not _is_strong_narrative_address(value):
            continue
        start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
        value, start = _strip_leading_address_preposition(value, start)
        end = start + len(value)
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="LOCATION",
                source="narrative-address",
                confidence=0.93,
                start=start,
                end=end,
            )
        )

    for match in _RESIDENCE_ADDRESS_PATTERN.finditer(text):
        value = match.group("value").strip()
        value = _trim_narrative_address_value(value)
        if not _is_strong_narrative_address(value):
            continue
        start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
        end = start + len(value)
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="LOCATION",
                source="residence-address",
                confidence=0.93,
                start=start,
                end=end,
            )
        )

    # Trigger-word addresses above carry the better boundaries; the chain only
    # fills addresses they did not see, and never a public office footer.
    triggered = [(item.start, item.end) for item in candidates if item.entity_type == "LOCATION"]
    for start, end in _iter_address_chains(text):
        if any(start < t_end and t_start < end for t_start, t_end in triggered):
            continue
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        if _is_public_footer_contact("地址", text[line_start : len(text) if line_end < 0 else line_end]):
            continue
        candidates.append(
            EntityItem(
                id="",
                original_text=text[start:end],
                redacted_text="",
                entity_type="LOCATION",
                source="address-chain",
                confidence=0.9,
                start=start,
                end=end,
            )
        )

    for match in _JUDGMENT_PERSON_FIELD_PATTERN.finditer(text):
        value = match.group("value").strip()
        if not value:
            continue
        if value.startswith("为"):
            continue
        start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
        end = start + len(value)
        if value.endswith("女"):
            madam_suffix = re.match(r"\s*士", text[end:])
            if madam_suffix:
                end += madam_suffix.end()
                value = text[start:end]
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="PERSON",
                source="judgment-person-field",
                confidence=0.9,
                start=start,
                end=end,
            )
        )

    candidates.extend(_detect_declared_person_occurrences(text))

    if any("0" <= c <= "9" for c in text):
        for match in _BANK_ACCOUNT_CONTEXT_PATTERN.finditer(text):
            value = match.group("value").strip()
            if not value:
                continue
            start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
            end = start + len(value)
            candidates.append(
                EntityItem(
                    id="",
                    original_text=value,
                    redacted_text="",
                    entity_type="BANK_ACCOUNT",
                    source="bank-account-context",
                    confidence=0.95,
                    start=start,
                    end=end,
                )
            )

        for match in _SOCIAL_CREDIT_CONTEXT_PATTERN.finditer(text):
            values = match.group("values")
            for value_match in re.finditer(r"[0-9A-Za-z]{18}", values):
                value = value_match.group(0)
                start = match.start("values") + value_match.start()
                candidates.append(
                    EntityItem(
                        id="",
                        original_text=value,
                        redacted_text="",
                        entity_type="SOCIAL_CREDIT_CODE",
                        source="credit-code-context",
                        confidence=0.95,
                        start=start,
                        end=start + len(value),
                    )
                )

    if any("A" <= c <= "Z" or "a" <= c <= "z" for c in text):
        legal_suffix_spans = [match.span("value") for match in _EN_ORG_NAME_PATTERN.finditer(text)]
        brand_matches = [
            match
            for match in _EN_BRAND_ORG_PATTERN.finditer(text)
            if not all(word.lower() in _EN_BRAND_ORG_GENERIC_WORDS for word in re.split(r"[ \t,]+", match.group("name")))
            and not any(match.start() < end and start < match.end() for start, end in legal_suffix_spans)
        ]
        for match in [*_EN_ORG_NAME_PATTERN.finditer(text), *brand_matches]:
            value = match.group("value").strip()
            if not value:
                continue
            start = match.start("value") + (len(match.group("value")) - len(match.group("value").lstrip()))
            end = start + len(value)
            candidates.append(
                EntityItem(
                    id="",
                    original_text=value,
                    redacted_text=re.sub(r"\s+", " ", value).strip(),
                    entity_type="ORGANIZATION",
                    source="english-org-regex",
                    confidence=0.9,
                    start=start,
                    end=end,
                )
            )

    for match in _ORG_NAME_PATTERN.finditer(text):
        value, start, end = _trim_org_full_span(
            text, match.start("value"), match.end("value")
        )
        if not value or _looks_like_org_alias_declaration_tail(value) or _is_noise_org_name(value):
            continue
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="org-regex",
                confidence=0.88,
                start=start,
                end=end,
            )
        )

    for match in _WRAPPED_PREFIX_ORG_NAME_PATTERN.finditer(text):
        value, start, end = _trim_org_full_span(
            text, match.start("value"), match.end("value")
        )
        if _is_bad_wrapped_org_candidate(text, match.start("value"), match.end("value")):
            continue
        if not value or _looks_like_org_alias_declaration_tail(value) or _is_noise_org_name(value):
            continue
        candidates.append(
            EntityItem(
                id="",
                original_text=value,
                redacted_text="",
                entity_type="ORGANIZATION",
                source="org-regex",
                confidence=0.86,
                start=start,
                end=end,
            )
        )

    base = finalize_entities(candidates, text=text, entity_types=entity_types, pure_model=False)
    try:
        from ..zhihu.mcp_server import merge_crossborder_entities

        merged = merge_crossborder_entities(text, base)
        if len(merged) != len(base) or any(a is not b for a, b in zip(merged, base)):
            return finalize_entities(
                merged,
                text=text,
                merge_contract_fields=False,
                entity_types=entity_types,
                pure_model=False,
            )
    except Exception:
        pass
    return base


def detect_empty_field_hints(text: str) -> list[EntityItem]:
    """Return template fields whose value area is empty.

    These hints are meant for review UI only. They are intentionally kept out of
    the redaction map so they do not change replacement/export behavior.
    """
    hints: list[EntityItem] = []

    for line, line_offset in _iter_lines(text):
        matches = list(_CONTRACT_FIELD_PATTERN.finditer(line))
        if not matches:
            continue

        for index, match in enumerate(matches):
            field_name = re.sub(r"\s+", "", match.group(1))
            value_start_in_line = match.end()
            value_end_in_line = (
                matches[index + 1].start() if index + 1 < len(matches) else len(line)
            )
            value = line[value_start_in_line:value_end_in_line].strip()
            if value:
                continue

            start = line_offset + value_start_in_line
            hints.append(
                EntityItem(
                    id=f"EMPTY_FIELD_{len(hints) + 1:04d}",
                    original_text="",
                    redacted_text="",
                    entity_type="EMPTY_FIELD",
                    source="empty-field-hint",
                    confidence=1.0,
                    start=start,
                    end=start,
                    field_name=field_name,
                )
            )

    return hints


def normalize_entity_types(raw: object | None) -> tuple[str, ...] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        values = [part.strip() for part in raw.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple, set)):
        values = [str(item).strip() for item in raw if str(item).strip()]
    else:
        return None
    # Merged types (e.g. HONORIFIC -> JOB_TITLE) are resolved via field_registry.
    values = [merge_entity_type(item) for item in values]
    from ..domain.redaction_config import custom_type_codes

    from .rules.field_subtypes import is_subtype_token

    allowed_types = KNOWN_ENTITY_TYPES | custom_type_codes()
    normalized = [item for item in values if item in allowed_types or is_subtype_token(item)]
    # Before ORGANIZATION_ABBR existed, selecting ORGANIZATION also covered
    # declared aliases. Preserve that leak-safe behavior for older clients and
    # persisted browser settings. New clients may select only the abbreviation
    # type when they intentionally want aliases without full names.
    if "ORGANIZATION" in normalized and "ORGANIZATION_ABBR" not in normalized:
        normalized.append("ORGANIZATION_ABBR")
    return tuple(dict.fromkeys(normalized))


_PURE_MODEL_SOURCE = "ernie-raw"
# In the pure-model mode these come from the model alone; rules still find numbers.
_MODEL_ENTITY_TYPES = frozenset({"PERSON", "ORGANIZATION", "ORGANIZATION_ABBR", "LOCATION"})


def _pure_model_mode(
    items: list[EntityItem] | None = None,
    *,
    pure_model: bool | None = None,
) -> bool:
    if pure_model is False:
        return False
    from .ner.ernie_ner import model_dir
    from .ner.pipeline import configured_ner_backend
    from .ner.span_ner import is_span_checkpoint

    backend = configured_ner_backend()
    if backend == "ernie-raw":
        return True
    # Span checkpoints own their types in either mode: the rule layer on top of
    # them cut gold-test F1 from 0.91 to 0.76.
    if backend == "ernie" and is_span_checkpoint(model_dir()):
        return bool(pure_model) or any(item.source == _PURE_MODEL_SOURCE for item in (items or ()))
    return False


def _model_entity_types() -> frozenset[str]:
    """Types the pure model owns: name/title/document types, while MONEY stays fused with rules."""
    from .ner.ernie_ner import configured_types

    return (_MODEL_ENTITY_TYPES | frozenset(configured_types())) - {"MONEY"}


def finalize_entities(
    items: list[EntityItem],
    text: str | None = None,
    *,
    merge_contract_fields: bool = True,
    profile: str | None = None,
    entity_types: object | None = None,
    pure_model: bool | None = None,
) -> list[EntityItem]:
    from ..domain.redaction_config import detect_blacklist_entities, filter_whitelisted

    if text:
        existing_blacklist = {
            (item.entity_type, item.start, item.end)
            for item in items
            if item.source == "blacklist"
        }
        items = list(items) + [
            item
            for item in detect_blacklist_entities(text)
            if (item.entity_type, item.start, item.end) not in existing_blacklist
        ]
    pure = _pure_model_mode(items, pure_model=pure_model)
    model_types = _model_entity_types() if pure else _MODEL_ENTITY_TYPES
    model_items = [
        item for item in items if item.source == _PURE_MODEL_SOURCE and item.entity_type in model_types
    ] if pure else []
    if pure:
        items = [
            item
            for item in items
            if not (item.source == _PURE_MODEL_SOURCE and item.entity_type in model_types)
            and (item.entity_type not in model_types or item.source == "blacklist")
        ]
    if text:
        if merge_contract_fields:
            items = merge_contract_field_entities(text, items)
        items.extend(_detect_organization_aliases(text))
        items = _drop_regex_orgs_superseded_by_model(items)
        items = _split_model_spans_at_cell_breaks(items, text)
        items = _merge_model_location_fragments(items, text)
        items = [
            item
            if item.source in ("table-header", "blacklist")
            else _normalize_entity_item(item, text)
            for item in items
        ]
        items = _strip_markup_from_spans(items, text)
        items = _split_doubled_spans(items)
        items = _complete_org_brand_mentions(text, items)
    items = [item for item in items if item.source == "blacklist" or not _is_noise_entity(item, text)]
    if pure:
        items = [
            item
            for item in items
            if item.entity_type not in model_types or item.source == "blacklist"
        ] + model_items
    if profile == CONTRACT_REVIEW_PROFILE:
        items = _apply_contract_review_profile(items)

    items = filter_whitelisted(items)
    allowed = normalize_entity_types(entity_types)
    if allowed is not None:
        items = [item for item in items if item.entity_type in set(allowed) or item.source == "blacklist"]
    if text:
        items = _complete_repeated_model_entities(text, items)
    return _dedupe_and_number(_with_subtypes(items, allowed), text=text)


def _with_subtypes(items: list[EntityItem], allowed: tuple[str, ...] | None) -> list[EntityItem]:
    """Name each item's subtype and drop the subtypes the user switched off."""
    from .rules.field_subtypes import classify, excluded_subtypes

    excluded = excluded_subtypes(allowed)
    named = [(item, classify(item.entity_type, item.original_text, item.subtype)) for item in items]
    # A shorter reading inside a switched-off span (500元 in 500元/小时) goes with it.
    dropped = [
        (item.entity_type, item.start, item.end)
        for item, subtype in named
        if subtype in excluded and item.source != "blacklist"
    ]
    kept: list[EntityItem] = []
    for item, subtype in named:
        if item.source != "blacklist" and (
            subtype in excluded
            or any(
                kind == item.entity_type and start <= item.start and item.end <= end
                for kind, start, end in dropped
            )
        ):
            continue
        kept.append(replace(item, subtype=subtype) if subtype != item.subtype else item)
    return kept


# OCR of a scan arrives as Markdown: LaTeX around underlined names, HTML around
# table cells. A span carrying that markup can never be found on the page again.
_MARKUP_STRUCTURE = re.compile(r"\\[A-Za-z]+|[{}]|</?[A-Za-z][^<>]*>")
_MARKUP_EDGE = r"(?:\s|\$|\\[A-Za-z]+|[{}]|</?[A-Za-z][^<>]*>|[*`~])"
_MARKUP_LEAD = re.compile(f"^{_MARKUP_EDGE}+")
_MARKUP_TRAIL = re.compile(f"{_MARKUP_EDGE}+$")


def _strip_markup_from_spans(items: list[EntityItem], text: str) -> list[EntityItem]:
    kept: list[EntityItem] = []
    for item in items:
        value = item.original_text
        if _is_redaction_placeholder_value(value):
            continue
        if not _MARKUP_STRUCTURE.search(value):
            # Bold headings arrive as **北京财富中心**; the asterisks are not on the page.
            lead = len(value) - len(value.lstrip("*`"))
            trail = len(value) - len(value.rstrip("*`"))
            if lead or trail:
                start, end = item.start + lead, item.end - trail
                if end <= start:
                    continue
                item = replace(item, original_text=text[start:end], start=start, end=end)
            kept.append(item)
            continue
        lead = _MARKUP_LEAD.match(value)
        start = item.start + (lead.end() if lead else 0)
        trail = _MARKUP_TRAIL.search(value, lead.end() if lead else 0)
        end = item.end - (len(trail.group(0)) if trail else 0)
        if end <= start:
            continue
        trimmed = text[start:end]
        # Markup left in the middle means the span is layout, not a field.
        if _MARKUP_STRUCTURE.search(trimmed):
            continue
        kept.append(replace(item, original_text=trimmed, start=start, end=end))
    return kept


def _split_doubled_spans(items: list[EntityItem]) -> list[EntityItem]:
    """A model span over two adjacent copies of one value (signature line + seal text) is two fields."""
    split: list[EntityItem] = []
    for item in items:
        value = item.original_text
        half = len(value) // 2
        if len(value) % 2 == 0 and half >= 4 and value[:half] == value[half:]:
            split.append(replace(item, original_text=value[:half], end=item.start + half))
            split.append(replace(item, id="", original_text=value[half:], start=item.start + half))
        else:
            split.append(item)
    return split


_ORG_BRAND_PATTERN = re.compile(
    r"(?P<brand>[\u4e00-\u9fff]{2,4}?)"
    r"(?:律师事务所|会计师事务所|税务师事务所|股份有限公司|有限责任公司|集团有限公司|有限公司)"
)


def _org_brand(full: str) -> str | None:
    compact = re.sub(r"[（(][\u4e00-\u9fff]{1,8}[）)]", "", _canonical_org_key(full))
    for prefix in _REGION_PREFIXES:
        if compact.startswith(prefix):
            compact = compact[len(prefix) :].lstrip("省市")
            break
    match = _ORG_BRAND_PATTERN.fullmatch(compact)
    if not match:
        return None
    brand = match.group("brand")
    if brand in _GENERIC_ALIASES or brand in _NON_ENTITY_ORG_TERMS:
        return None
    return brand


def _complete_org_brand_mentions(text: str, items: list[EntityItem]) -> list[EntityItem]:
    """A letterhead or logo carries only the firm's trade name (大成DENTONS) while the
    body names it in full (北京大成（昆明）律师事务所). Mask the bare trade name where it
    stands apart from other Chinese characters, so a word inside a sentence is left alone."""
    brands: dict[str, str] = {}
    for item in items:
        if item.entity_type == "ORGANIZATION":
            brand = _org_brand(item.original_text)
            if brand:
                brands.setdefault(brand, item.original_text)
    if not brands:
        return items
    taken = [(item.start, item.end) for item in items]
    additions: list[EntityItem] = []
    for brand, full in brands.items():
        for match in re.finditer(re.escape(brand), text):
            start, end = match.span()
            if re.match(r"[\u4e00-\u9fff]", text[start - 1 : start]) or re.match(r"[\u4e00-\u9fff]", text[end : end + 1]):
                continue
            if any(s < end and start < e for s, e in taken):
                continue
            additions.append(_make_org_alias_item(text, start, end, full, source="org-brand", confidence=0.9))
            taken.append((start, end))
    return items + additions


def _complete_repeated_model_entities(
    text: str, items: list[EntityItem]
) -> list[EntityItem]:
    """Make repeated model findings deterministic without crossing word contexts."""
    groups: dict[tuple[str, str], list[EntityItem]] = defaultdict(list)
    for item in items:
        value = item.original_text
        compact = re.sub(r"\s+", "", value)
        identifier = item.entity_type in _REPEAT_IDENTIFIER_TYPES
        if (
            (
                not identifier
                and (
                    item.source not in _REPEAT_CONSISTENCY_SOURCES
                    or item.entity_type not in _REPEAT_CONSISTENCY_TYPES
                )
            )
            or (identifier and len(compact) < 6)
            or value != value.strip()
            or len(set(compact)) < 2
            or text[item.start : item.end] != value
        ):
            continue
        groups[(item.entity_type, value)].append(item)

    if not groups:
        return items

    occurrences = _repeat_occurrences(text, [value for _entity_type, value in groups])
    additions: list[EntityItem] = []
    existing = {
        (item.entity_type, item.start, item.end)
        for item in items
    }
    for (entity_type, value), detected in groups.items():
        contexts = {
            _entity_neighbor_context(text, item.start, item.end)
            for item in detected
        }
        identifier = entity_type in _REPEAT_IDENTIFIER_TYPES
        repeated_evidence = identifier or (
            len(re.sub(r"\s+", "", value)) >= _REPEAT_DISTINCTIVE_LENGTH[entity_type]
            or len({(item.start, item.end) for item in detected}) >= 2
        )
        labelled = any(_is_field_value(text, item.start, item.end) for item in detected)
        prototype = max(detected, key=lambda item: item.confidence)
        for start, end in occurrences.get(value, ()):
            key = (entity_type, start, end)
            if (
                key in existing
                or (identifier and _glued_to_token(text, start, end))
                or (
                    not repeated_evidence
                    and _entity_neighbor_context(text, start, end) not in contexts
                    # A labelled value (联系人：张三) repeated as a whole cell or line is the same field.
                    and not (labelled and _fills_line(text, start, end))
                )
            ):
                continue
            additions.append(
                replace(
                    prototype,
                    id="",
                    source="repeat-consistency",
                    start=start,
                    end=end,
                    confirmed=False,
                )
            )
            existing.add(key)
    return items + additions


def _repeat_occurrences(text: str, values: list[str]) -> dict[str, list[tuple[int, int]]]:
    """Find non-overlapping occurrences for every value with one pass over the text.

    The result is exactly the same occurrence sequence as repeatedly calling
    ``text.find(value, cursor)`` and advancing ``cursor`` to the end, but avoids
    rescanning a large workbook once for every distinct entity.
    """
    words = list(dict.fromkeys(value for value in values if value))
    if not words or not text:
        return {}
    transitions: list[dict[str, int]] = [{}]
    failures = [0]
    outputs: list[list[int]] = [[]]
    for word_index, word in enumerate(words):
        state = 0
        for char in word:
            next_state = transitions[state].get(char)
            if next_state is None:
                next_state = len(transitions)
                transitions[state][char] = next_state
                transitions.append({})
                failures.append(0)
                outputs.append([])
            state = next_state
        outputs[state].append(word_index)

    queue: deque[int] = deque(transitions[0].values())
    while queue:
        state = queue.popleft()
        for char, next_state in transitions[state].items():
            queue.append(next_state)
            fallback = failures[state]
            while fallback and char not in transitions[fallback]:
                fallback = failures[fallback]
            failures[next_state] = transitions[fallback].get(char, 0)
            outputs[next_state].extend(outputs[failures[next_state]])

    found: dict[str, list[tuple[int, int]]] = defaultdict(list)
    last_end = [0] * len(words)
    state = 0
    for end, char in enumerate(text, start=1):
        while state and char not in transitions[state]:
            state = failures[state]
        state = transitions[state].get(char, 0)
        for word_index in outputs[state]:
            start = end - len(words[word_index])
            if start >= last_end[word_index]:
                found[words[word_index]].append((start, end))
                last_end[word_index] = end
    return dict(found)


def _line_bounds(text: str, start: int, end: int) -> tuple[str, str]:
    line_start = max(text.rfind("\n", 0, start), text.rfind("\t", 0, start)) + 1
    line_ends = [i for i in (text.find("\n", end), text.find("\t", end)) if i >= 0]
    return text[line_start:start], text[end : min(line_ends) if line_ends else len(text)]


def _fills_line(text: str, start: int, end: int) -> bool:
    before, after = _line_bounds(text, start, end)
    return not before.strip() and not after.strip()


def _is_field_value(text: str, start: int, end: int) -> bool:
    before, after = _line_bounds(text, start, end)
    return not after.strip() and (not before.strip() or bool(re.search(r"[:：]\s*$", before)))


def _glued_to_token(text: str, start: int, end: int) -> bool:
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    return bool(_IDENTIFIER_GLUE.fullmatch(before) or _IDENTIFIER_GLUE.fullmatch(after))


def _entity_neighbor_context(text: str, start: int, end: int) -> tuple[str, str]:
    return (
        _neighbor_character_kind(text[start - 1] if start > 0 else ""),
        _neighbor_character_kind(text[end] if end < len(text) else ""),
    )


def _neighbor_character_kind(character: str) -> str:
    if not character or character.isspace():
        return "boundary"
    if "\u3400" <= character <= "\u9fff":
        return "han"
    if character.isdigit():
        return "digit"
    if character.isascii() and character.isalpha():
        return "latin"
    return f"punct:{character}"


def _apply_contract_review_profile(items: list[EntityItem]) -> list[EntityItem]:
    return [item for item in items if _should_keep_in_contract_review_profile(item)]


def _should_keep_in_contract_review_profile(item: EntityItem) -> bool:
    if item.source == "blacklist":
        return True
    if item.entity_type in CONTRACT_REVIEW_PRESERVED_TYPES:
        return False
    if item.entity_type == "ORGANIZATION":
        compact = re.sub(r"\s+", "", item.original_text)
        if any(keyword in compact for keyword in CONTRACT_REVIEW_PUBLIC_ORG_KEYWORDS):
            return False
    return True


def merge_contract_field_entities(
    text: str, items: list[EntityItem]
) -> list[EntityItem]:
    """将合同/协议中"住所/地址/开户行/签约地点"等格式化字段的整行值
    合并为单一实体，避免 NER 切片碎片化或正则漏识。

    扫到 `字段名：值` 这类整行结构，把冒号后的整行（去首尾空白）
    作为一个实体，并移除该区间内的所有其他识别项。
    """
    field_windows: list[tuple[int, int, str, str]] = []

    lines = _iter_lines(text)
    for line_index, line_match in enumerate(lines):
        line, line_offset = line_match
        if "：" not in line and ":" not in line:
            continue
        matches = list(_CONTRACT_FIELD_PATTERN.finditer(line))
        if not matches:
            continue

        for index, m in enumerate(matches):
            field_name = re.sub(r"\s+", "", m.group(1))
            if _is_public_footer_contact(field_name, line):
                continue
            value_start_in_line = m.end()
            value_end_in_line = (
                matches[index + 1].start() if index + 1 < len(matches) else len(line)
            )
            entity_type = _CONTRACT_FIELD_TYPES.get(field_name, "LOCATION")
            value_start = line_offset + value_start_in_line
            value_end = line_offset + value_end_in_line
            if index + 1 == len(matches) and entity_type not in _SHORT_FIELD_TYPES:
                value_end = _extend_field_value_end(lines, line_index, value_end)
            if index + 1 == len(matches) and entity_type == "MONEY":
                value_end = _extend_money_field_value_end(lines, line_index, value_end)

            value_text = text[value_start:value_end].rstrip()
            if _is_public_footer_contact(field_name, value_text):
                continue
            stop = _FIELD_VALUE_STOP_PATTERN.search(value_text)
            if stop:
                value_text = value_text[: stop.start()].rstrip()
            inline_stop = _INLINE_FIELD_BOUNDARY_PATTERN.search(value_text)
            if inline_stop:
                value_text = value_text[: inline_stop.start()].rstrip()
            if entity_type == "MONEY":
                value_text = re.split(r"[；;。]", value_text, maxsplit=1)[0].rstrip()
                money_stop = re.search(r"，(?=(?:其中|设计费|集成施工费|设备及辅材费|暂列))", value_text)
                if money_stop:
                    value_text = value_text[: money_stop.start()].rstrip()
                if not _looks_like_money_field_value(value_text):
                    continue
                if _money_value_count(value_text) > 1:
                    continue
                # Prose before the amount is not part of it (合同金额：本次标的合同金额合计约3-4亿美元),
                # an attached currency word is (含税总金额为 | 人民币（大写）壹拾壹亿……).
                from .rules.format_rules import first_money_span

                amount = first_money_span(value_text)
                if (
                    amount is not None
                    and amount[0] > 0
                    and not re.fullmatch(r"[【\[（(《<“\"'\s]+", value_text[: amount[0]])
                    and re.match(r"[\d¥￥$€£\-]|人\s*民\s*币|RMB|CNY|USD|HKD|HK\$|US\$|港币|港元|美元|欧元", value_text[amount[0] :])
                    and not re.search(r"人民币|大写|小写|[¥￥$]|RMB|CNY|USD|美元|港币|欧元", value_text[: amount[0]])
                ):
                    value_start += amount[0]
                    value_text = value_text[amount[0] :]
                    amount = (0, amount[1] - amount[0])
                # Bracketed notes stay with the amount (（最终以竣工结算数额为准）); prose that
                # carries on after it does not (109,453,514.97 元及执行费等相关费用).
                if amount is not None and re.match(
                    r"[ \t]*(?:及|等|和|，|,|；|;|[（(](?:不?含(?:增值)?税|税前|税后)[）)])", value_text[amount[1] :]
                ):
                    value_text = value_text[: amount[1]]
            elif entity_type in _SHORT_FIELD_TYPES:
                value_text = re.split(r"[，,；;。]", value_text, maxsplit=1)[0].rstrip()
                value_format = _FIELD_VALUE_FORMATS.get(entity_type)
                wrapped_value = value_text.strip().strip("【】[]（）()<>“”\"' ")
                if value_format is not None and not (
                    value_format.fullmatch(wrapped_value) and _field_value_matches(entity_type, wrapped_value)
                ):
                    found = next(
                        (m for m in value_format.finditer(value_text) if _field_value_matches(entity_type, m.group(0))),
                        None,
                    )
                    if found is None:
                        continue
                    value_start += found.start()
                    value_text = found.group(0)
            elif entity_type == "LOCATION":
                value_text = re.split(
                    r"[，,](?=\s*(?:合同|总价|含税|不含税|金额|价款|标的|对价|法定代表人|代表人|负责人|联系人|电话|手机|邮编|邮箱|传真|开户|账号|账户|统一社会信用代码|信用代码|税号|注册资本|成立|经营范围))",
                    value_text,
                    maxsplit=1,
                )[0].rstrip("，,。；;")
            if entity_type == "PARTY":
                value_text = _strip_party_alias_note(value_text)
                entity_type = _infer_party_entity_type(value_text)
            value_text = _trim_wrapped_field_value(value_text)
            if not value_text:
                continue
            if entity_type in {"IP", "LICENSE_PLATE", "MAC", "POSTAL_CODE", "URL"}:
                from .rules.high_confidence_fields import valid_high_confidence_value

                if not valid_high_confidence_value(entity_type, value_text):
                    continue
            if _is_redaction_placeholder_value(value_text):
                continue

            leading = len(value_text) - len(value_text.lstrip())
            actual_start = value_start + leading
            actual_end = actual_start + len(value_text.strip())
            actual_start, actual_end = _preserve_outer_value_brackets(
                text, actual_start, actual_end
            )
            if actual_end <= actual_start:
                continue

            if _CONTRACT_FIELD_TYPES.get(field_name) == "PARTY":
                actual_start, actual_end = _trim_party_role_note(
                    text, actual_start, actual_end
                )
                if actual_end <= actual_start:
                    continue

            field_windows.append((actual_start, actual_end, entity_type, field_name))

    if not field_windows:
        return items

    def _in_any_window(start: int, end: int) -> bool:
        for ws, we, _, _ in field_windows:
            if start < we and end > ws:
                return True
        return False

    filtered = [
        item for item in items if item.source == "blacklist" or not _in_any_window(item.start, item.end)
    ]

    additions: list[EntityItem] = []
    for vs, ve, etype, _ in field_windows:
        additions.append(
            EntityItem(
                id="",
                original_text=text[vs:ve],
                redacted_text="",
                entity_type=etype,
                source="contract-field",
                confidence=1.0,
                start=vs,
                end=ve,
            )
        )

    return filtered + additions


def _strip_party_alias_note(value_text: str) -> str:
    return re.split(
        r"\s*[（(]\s*(?:下文称|以\s*下\s*简称为|以\s*下\s*简称|以\s*下\s*称为|以\s*下\s*称|下称|简称)",
        value_text,
        maxsplit=1,
    )[0].rstrip()


def _trim_party_role_note(text: str, start: int, end: int) -> tuple[int, int]:
    value = text[start:end]
    role_match = re.search(
        r"\s*[（(](?:联合体)?(?:牵头方|成员方|成员|代表方)[）)]\s*$",
        value,
    )
    if not role_match:
        return start, end
    return start, start + role_match.start()


def _infer_party_entity_type(value_text: str) -> str:
    comparable = _strip_outer_value_brackets(value_text).strip()
    if _ORG_NAME_PATTERN.search(comparable):
        return "ORGANIZATION"
    if re.fullmatch(r"[\u4e00-\u9fff·]{2,4}", comparable):
        return "PERSON"
    return "ORGANIZATION"


def _trim_wrapped_field_value(value_text: str) -> str:
    stripped = value_text.lstrip()
    leading = len(value_text) - len(stripped)
    if not stripped:
        return ""

    pairs = {"【": "】", "（": "）", "(": ")"}
    close_char = pairs.get(stripped[0])
    if not close_char:
        return value_text

    close_index = stripped.find(close_char, 1)
    if close_index <= 0:
        return value_text
    return value_text[leading : leading + close_index + 1]


def _strip_outer_value_brackets(value_text: str) -> str:
    stripped = value_text.strip()
    pairs = {"【": "】", "（": "）", "(": ")"}
    close_char = pairs.get(stripped[:1])
    if close_char and stripped.endswith(close_char) and len(stripped) >= 2:
        return stripped[1:-1]
    return stripped


def _preserve_outer_value_brackets(text: str, start: int, end: int) -> tuple[int, int]:
    if end - start < 2:
        return start, end
    pairs = {"（": "）", "(": ")"}
    if text[start] in pairs and text[end - 1] == pairs[text[start]]:
        return start + 1, end - 1
    return start, end


def _is_redaction_placeholder_value(value_text: str) -> bool:
    value = value_text.strip()
    if _REDACTION_PLACEHOLDER_PATTERN.fullmatch(value):
        return True
    matched = _LEGACY_REDACTION_PLACEHOLDER_PATTERN.fullmatch(value)
    if not matched:
        return False
    from ..domain.field_registry import LEGACY_TOKEN_LABELS

    labels = set(TOKEN_LABELS.values()) | set(DISPLAY_LABELS.values()) | set(LEGACY_TOKEN_LABELS)
    try:
        from ..domain.redaction_config import active_custom_types

        labels.update(spec.name for spec in active_custom_types())
    except Exception:
        pass
    return matched.group("label") in labels


def _looks_like_org_alias_declaration_tail(value: str) -> bool:
    return bool(re.search(r"(?:下文称|以\s*下\s*简称|以\s*下\s*称|以\s*下\s*合称|下称|简称|合称)", value))


def _is_public_footer_contact(field_name: str, value_text: str) -> bool:
    if field_name != "地址":
        return False
    return all(keyword in value_text for keyword in ("邮编", "总机", "举报电话"))


def _is_strong_narrative_address(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    if not compact:
        return False
    if not _ADDRESS_STRONG_END_PATTERN.search(compact):
        return False
    return bool(re.search(r"(?:区|县|市|街|路|巷|小区|号|楼|栋|室|户)", compact))


_ADDRESS_CHAIN_CUES = ("省", "市", "区", "县", "镇", "乡", "村", "街", "路", "道", "巷", "弄", "号", "室", "楼", "栋", "座", "园", "区")


def _iter_address_chains(text: str) -> list[tuple[int, int]]:
    if len(text) < 6 or not any(c in text for c in ("省", "市", "区", "县", "路", "街", "道", "巷", "号", "镇", "乡", "村")):
        return []
    spans: list[tuple[int, int]] = []
    for match in _ADDRESS_CHAIN_HEAD_PATTERN.finditer(text):
        start, end = match.start(), match.end()
        leading = _ADDRESS_CHAIN_LEADING_WORDS.match(text[start:end])
        if leading:
            start += leading.end()
        while True:
            tail = _ADDRESS_CHAIN_TAIL_PATTERN.match(text, end)
            if not tail or tail.end() == end or "\n" in tail.group(0):
                break
            end = tail.end()
        spans.append((start, end))
    return spans


def _is_specific_address(compact: str) -> bool:
    return len(compact) >= 6 and bool(_SPECIFIC_ADDRESS_PATTERN.search(compact))


def _merge_model_location_fragments(items: list[EntityItem], text: str) -> list[EntityItem]:
    """NER models split one address into 北京 / 朝阳区 / 示范南路8号 / 示范大厦 and
    leave the floor behind. Join adjacent fragments and absorb building, floor and
    room tails so the whole address is one span."""

    def is_model_location(item: EntityItem) -> bool:
        return item.entity_type == "LOCATION" and item.source in _NER_MODEL_SOURCES

    fragments = sorted((item for item in items if is_model_location(item)), key=lambda item: item.start)
    if not fragments:
        return items
    merged: list[EntityItem] = []
    for item in fragments:
        if merged:
            last = merged[-1]
            gap = text[last.end : item.start]
            if len(gap) <= 2 and all(char in "·-－ 　" for char in gap):
                merged[-1] = replace(
                    last,
                    original_text=text[last.start : item.end],
                    end=item.end,
                    confidence=max(last.confidence, item.confidence),
                )
                continue
        merged.append(item)
    for index, item in enumerate(merged):
        end = item.end
        while True:
            tail = _ADDRESS_UNIT_TAIL_PATTERN.match(text, end)
            if not tail or tail.end() == end:
                break
            end = tail.end()
        if end != item.end:
            merged[index] = replace(item, original_text=text[item.start : end], end=end)
    return [item for item in items if not is_model_location(item)] + merged


def _strip_leading_address_preposition(value: str, start: int) -> tuple[str, int]:
    if value.startswith("在") and re.match(
        r"(?:北京市|天津市|上海市|重庆市|"
        r"[\u4e00-\u9fff]{2,12}(?:省|自治区|特别行政区)|[\u4e00-\u9fff]{2,12}市)",
        value[1:],
    ):
        return value[1:], start + 1
    return value, start


def _trim_narrative_address_value(value: str) -> str:
    stop = re.search(r"的(?:四宗土地|房产|房屋|不动产|土地|住宅|部分)|土地面积", value)
    if stop:
        value = value[: stop.start()]
    return value.rstrip()


_ADDRESS_CONTINUATION_STOP_PATTERN = re.compile(
    r"^(?:第[一二三四五六七八九十百千万\d]+[条章节款项篇部分]|(?:[一二三四五六七八九十]+|\d+)[.．、\s]|[（(](?:[一二三四五六七八九十]+|\d+)[）)]|#+|\s*[【\[])"
    r"|(?:甲方|乙方|丙方|双方|各方|本合同|本协议|权利|义务|应当|有权|承担|支付|违约)"
)
_ADDRESS_CONTINUATION_HINT_PATTERN = re.compile(
    r"(?:号|楼|室|园|大厦|中心|广场|路|街|大道|道|巷|弄|区|县|镇|乡|村|单元|层|栋|幢|座|公寓|写字楼|小区|花园|\d+)"
)


def _extend_field_value_end(
    lines: list[tuple[str, int]], line_index: int, current_end: int
) -> int:
    """Allow wrapped address-like field values to continue onto short next lines."""
    current_line, current_offset = lines[line_index]
    current_fragment = current_line[: current_end - current_offset].rstrip()
    if current_fragment.endswith(("。", "；", ";")):
        return current_end

    end = current_end
    continuation_count = 0
    for next_line, next_offset in lines[line_index + 1 :]:
        stripped = next_line.strip()
        if not stripped:
            break
        if _FIELD_VALUE_STOP_PATTERN.match("\n" + stripped):
            break
        if _CONTRACT_FIELD_PATTERN.search(next_line):
            break
        if _ADDRESS_CONTINUATION_STOP_PATTERN.search(stripped):
            break
        if not _ADDRESS_CONTINUATION_HINT_PATTERN.search(stripped):
            break
        if continuation_count >= 2:
            break
        end = next_offset + len(next_line)
        continuation_count += 1
    return end


def _extend_money_field_value_end(
    lines: list[tuple[str, int]], line_index: int, current_end: int
) -> int:
    current_line = lines[line_index][0]
    value_fragment = current_line[: current_end - lines[line_index][1]]
    if _looks_like_unfinished_money_line(value_fragment):
        end = current_end
        for next_line, next_offset in lines[line_index + 1 : line_index + 3]:
            stripped = next_line.strip()
            if not stripped:
                break
            if _CONTRACT_FIELD_PATTERN.search(next_line):
                break
            end = next_offset + len(next_line)
            value_fragment += next_line
            if re.search(r"[。；;]", next_line):
                break
        return end

    if _looks_like_unfinished_upper_money(value_fragment):
        end = current_end
        for next_line, next_offset in lines[line_index + 1 : line_index + 4]:
            stripped = next_line.strip()
            if not stripped:
                break
            if _CONTRACT_FIELD_PATTERN.search(next_line):
                break
            end = next_offset + len(next_line)
            value_fragment += next_line
            if _looks_like_finished_upper_money(value_fragment):
                break
        return end

    if value_fragment.count("（") <= value_fragment.count("）") and value_fragment.count("(") <= value_fragment.count(")"):
        return current_end

    end = current_end
    for next_line, next_offset in lines[line_index + 1 : line_index + 3]:
        stripped = next_line.strip()
        if not stripped:
            break
        if _CONTRACT_FIELD_PATTERN.search(next_line):
            break
        end = next_offset + len(next_line)
        value_fragment += next_line
        if value_fragment.count("（") <= value_fragment.count("）") and value_fragment.count("(") <= value_fragment.count(")"):
            break
    return end


def _looks_like_unfinished_money_line(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    if not compact:
        return False
    return compact.endswith(("总金", "合同金", "付款金", "支付金", "价款金"))


def _money_value_count(value: str) -> int:
    spans = [
        match.span()
        for rule, match in iter_rule_matches(value)
        if rule.entity_type == "MONEY"
    ]
    spans.sort(key=lambda span: (span[0], -(span[1] - span[0])))
    selected: list[tuple[int, int]] = []
    for start, end in spans:
        if any(start >= selected_start and end <= selected_end for selected_start, selected_end in selected):
            continue
        selected.append((start, end))
    count = 0
    index = 0
    while index < len(selected):
        count += 1
        while index + 1 < len(selected):
            between = re.sub(r"\s+", "", value[selected[index][1] : selected[index + 1][0]])
            if between not in {"至", "-", "－", "—"}:
                break
            index += 1
        index += 1
    return count


def _looks_like_unfinished_upper_money(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    return "人民币（大写）" in compact and not _looks_like_finished_upper_money(value)


def _looks_like_finished_upper_money(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    return bool(
        re.search(
            r"[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+[元圆](?:[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+角)?(?:[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+分)?(?:整|正)?",
            compact,
        )
    )


def _looks_like_money_field_value(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    if not compact:
        return False
    if compact.startswith(("由于", "因", "鉴于")) and not re.search(r"\d|[零壹贰叁肆伍陆柒捌玖拾佰仟]", compact):
        return False
    return bool(
        re.search(
            r"(?:人民币|RMB|USD|VND|US\$|[¥￥$]|\d|[零壹贰叁肆伍陆柒捌玖拾佰仟].*(?:元|圆|角|分|万|亿))",
            compact,
        )
    )


def _detect_organization_aliases(text: str) -> list[EntityItem]:
    has_paren = "（" in text or "(" in text
    has_short_cue = "称" in text
    if not has_paren and not has_short_cue:
        return []
    alias_to_full: dict[str, str] = {}
    weak_to_full_candidates: dict[str, set[str]] = defaultdict(set)
    variant_to_full_candidates: dict[str, set[str]] = defaultdict(set)
    declarations: list[tuple[str, str, int, int, int, int]] = []
    direct_items: list[EntityItem] = []

    alias_matches = (
        [*_ORG_ALIAS_DECLARATION_PATTERN.finditer(text), *_EN_ORG_ALIAS_DECLARATION_PATTERN.finditer(text)]
        if (has_paren and has_short_cue)
        else []
    )

    for match in alias_matches:
        full, full_start, full_end = _trim_org_full_span(
            text, match.start("full"), match.end("full")
        )
        alias_text = match.group("alias").strip()
        alias = _normalize_alias_text(alias_text)
        if not _is_valid_org_alias(full, alias):
            continue

        declarations.append(
            (
                full,
                alias,
                full_start,
                full_end,
                match.start("alias"),
                match.end("alias"),
            )
        )
        alias_to_full[alias] = full

        weak_alias = _derive_weak_alias(alias)
        if weak_alias:
            weak_to_full_candidates[weak_alias].add(full)
            for variant in _derive_alias_variants(weak_alias):
                if variant != alias:
                    variant_to_full_candidates[variant].add(full)

    if has_paren:
        for match in _ORG_PAREN_ACRONYM_ALIAS_PATTERN.finditer(text):
            full, full_start, full_end = _trim_org_full_span(
                text, match.start("full"), match.end("full")
            )
            alias = match.group("alias").strip()
            if not _is_valid_org_alias(full, alias):
                continue
            declarations.append(
                (
                    full,
                    alias,
                    full_start,
                    full_end,
                    match.start("alias"),
                    match.end("alias"),
                )
            )
            alias_to_full[alias] = full

    if has_paren and "名称" in text and has_short_cue:
        for match in _TRANSLATED_ORG_ALIAS_DECLARATION_PATTERN.finditer(text):
            en_full, en_start, en_end = _trim_org_full_span(
                text, match.start("en_full"), match.end("en_full")
            )
            cn_full, cn_start, cn_end = _trim_org_full_span(
                text, match.start("cn_full"), match.end("cn_full")
            )
            alias = _normalize_alias_text(match.group("alias").strip())
            if not _is_valid_org_alias(en_full, alias):
                continue
            for start, end, entity_type in (
                (en_start, en_end, "ORGANIZATION"),
                (cn_start, cn_end, "ORGANIZATION"),
                (match.start("alias"), match.end("alias"), "ORGANIZATION_ABBR"),
            ):
                direct_items.append(
                    _make_org_alias_item(
                        text,
                        start,
                        end,
                        en_full,
                        source="org-alias-declaration",
                        confidence=0.98,
                        entity_type=entity_type,
                    )
                )
            alias_to_full[alias] = en_full

    if has_paren and "简称" in text and "、" in text:
        for match in _MULTI_ORG_ALIAS_DECLARATION_PATTERN.finditer(text):
            fulls = _extract_full_orgs_from_text(text, match.start("fulls"), match.end("fulls"))
            aliases = [
                _normalize_alias_text(alias)
                for alias in re.findall(r"[“\"']([^”\"']{2,30})[”\"']", match.group("aliases"))
            ]
            aliases = [alias for alias in aliases if alias not in _GENERIC_ALIASES]
            if len(fulls) < 2 or len(aliases) < 2:
                continue
            for (full, full_start, full_end), alias in zip(fulls, aliases):
                if not _is_valid_org_alias(full, alias):
                    continue
                declarations.append(
                    (
                        full,
                        alias,
                        full_start,
                        full_end,
                        match.start("aliases") + match.group("aliases").find(alias),
                        match.start("aliases") + match.group("aliases").find(alias) + len(alias),
                    )
                )
                alias_to_full[alias] = full

    if has_short_cue:
        alias_to_full.update(_detect_security_short_name_aliases(text))

    if not declarations and not alias_to_full and not direct_items:
        return []

    weak_to_full = {
        alias: next(iter(fulls))
        for alias, fulls in weak_to_full_candidates.items()
        if len(fulls) == 1 and alias not in alias_to_full
    }
    variant_to_full = {
        alias: next(iter(fulls))
        for alias, fulls in variant_to_full_candidates.items()
        if len(fulls) == 1 and alias not in alias_to_full and alias not in weak_to_full
    }

    items: list[EntityItem] = direct_items
    for full, alias, full_start, full_end, alias_start, alias_end in declarations:
        items.append(
            _make_org_alias_item(
                text,
                full_start,
                full_end,
                full,
                source="org-alias-declaration",
                confidence=0.98,
                entity_type="ORGANIZATION",
            )
        )
        items.append(
            _make_org_alias_item(
                text,
                alias_start,
                alias_end,
                full,
                source="org-alias",
                confidence=0.95,
                entity_type="ORGANIZATION_ABBR",
            )
        )

    for alias, full in alias_to_full.items():
        items.extend(
            _iter_alias_occurrence_items(
                text,
                alias,
                full,
                source="org-alias",
                confidence=0.9,
                require_context=False,
            )
        )

    for alias, full in weak_to_full.items():
        items.extend(
            _iter_alias_occurrence_items(
                text,
                alias,
                full,
                source="org-weak-alias",
                confidence=0.75,
                require_context=True,
            )
        )

    for alias, full in variant_to_full.items():
        items.extend(
            _iter_alias_occurrence_items(
                text,
                alias,
                full,
                source="org-alias-variant",
                confidence=0.78,
                require_context=True,
            )
        )

    return items


def _detect_security_short_name_aliases(text: str) -> dict[str, str]:
    # Fast guard: skip scanning the entire document for _ORG_NAME_PATTERN when
    # there are no security short-name declarations ("证券简称"/"股票简称"/"债券简称").
    sec_matches = list(_SECURITY_SHORT_NAME_PATTERN.finditer(text))
    if not sec_matches:
        return {}
    full_names = []
    for match in _ORG_NAME_PATTERN.finditer(text):
        full, _, _ = _trim_org_full_span(text, match.start("value"), match.end("value"))
        if _is_noise_org_name(full):
            continue
        full_names.append(full)

    aliases: dict[str, str] = {}
    for match in sec_matches:
        alias = re.sub(r"\s+", "", match.group("alias"))
        comparable_alias = re.sub(r"^[*＊]?(?:ST|st)", "", alias)
        weak_alias = _derive_weak_alias(comparable_alias) or comparable_alias
        if alias in _GENERIC_ALIASES or alias in _NON_ENTITY_ORG_TERMS or not comparable_alias:
            continue
        matched_fulls = [
            full
            for full in full_names
            if (
                comparable_alias in _canonical_org_key(full)
                or weak_alias in _canonical_org_key(full)
            )
            and comparable_alias != _canonical_org_key(full)
        ]
        unique_fulls = list(dict.fromkeys(matched_fulls))
        if len(unique_fulls) == 1:
            aliases[alias] = unique_fulls[0]
            continue
        nearby_full = _find_nearby_security_full_name(text, match.end(), comparable_alias, weak_alias)
        if nearby_full:
            aliases[alias] = nearby_full
    return aliases


def _find_nearby_security_full_name(
    text: str, start: int, comparable_alias: str, weak_alias: str
) -> str | None:
    nearby_text = text[start : min(len(text), start + 120)]
    for match in _ORG_NAME_PATTERN.finditer(nearby_text):
        full, _, _ = _trim_org_full_span(
            nearby_text, match.start("value"), match.end("value")
        )
        full_key = _canonical_org_key(full)
        if comparable_alias in full_key or weak_alias in full_key:
            return full
    return None


def _extract_full_orgs_from_text(text: str, start: int, end: int) -> list[tuple[str, int, int]]:
    segment = text[start:end]
    results: list[tuple[str, int, int]] = []
    for match in _ORG_NAME_PATTERN.finditer(segment):
        full, full_start, full_end = _trim_org_full_span(
            text, start + match.start("value"), start + match.end("value")
        )
        if not full or _is_noise_org_name(full):
            continue
        results.append((full, full_start, full_end))
    return results


def _detect_declared_person_occurrences(text: str) -> list[EntityItem]:
    declared_names: dict[str, tuple[int, int]] = {}
    for match in _LITIGANT_PERSON_DECLARATION_PATTERN.finditer(text):
        value = match.group("value").strip()
        if not _is_valid_declared_person_name(value):
            continue
        declared_names.setdefault(value, (match.start("value"), match.end("value")))

    items: list[EntityItem] = []
    for name in declared_names:
        for match in re.finditer(re.escape(name), text):
            if _is_inside_longer_masked_person_name(text, match.start(), match.end()):
                continue
            items.append(
                EntityItem(
                    id="",
                    original_text=name,
                    redacted_text="",
                    entity_type="PERSON",
                    source="litigant-person-declaration",
                    confidence=0.86,
                    start=match.start(),
                    end=match.end(),
                )
            )
    return items


def _is_valid_declared_person_name(value: str) -> bool:
    if len(value) < 2 or len(value) > 5:
        return False
    if value in {"某某", "某甲", "某乙", "某丙", "某丁"}:
        return False
    return "某" in value


def _is_inside_longer_masked_person_name(text: str, start: int, end: int) -> bool:
    after = text[end : min(len(text), end + 12)].lstrip()
    return after.startswith("某")


def _clip_org_narrative_prefix(text: str, start: int, end: int) -> tuple[str, int, int]:
    value = text[start:end]
    cut = start
    for stop in _ORG_NARRATIVE_STOPS:
        index = value.rfind(stop)
        if index < 0:
            continue
        next_start = start + index + len(stop)
        if next_start < end - 4:
            cut = max(cut, next_start)
    for offset, char in enumerate(value):
        if char in "，。；;、：:":
            next_start = start + offset + 1
            if next_start < end - 4:
                cut = max(cut, next_start)
    if cut <= start:
        return value, start, end
    return text[cut:end], cut, end


def _trim_org_full_span(text: str, start: int, end: int) -> tuple[str, int, int]:
    value = text[start:end]
    if not value.strip():
        # 全空白跨度会让下面的首尾空白裁剪把 start 推到 end 之后。
        return value, start, end
    if value.count("（") > value.count("）") and text[end : end + 1] == "）":
        end += 1
        value = text[start:end]
    if value.count("(") > value.count(")") and text[end : end + 1] == ")":
        end += 1
        value = text[start:end]
    leading = len(value) - len(value.lstrip())
    trailing = len(value.rstrip())
    start += leading
    end = start + trailing - leading
    value = text[start:end]
    quote_index = value.rfind("《")
    if quote_index >= 0:
        start += quote_index + 1
        value = text[start:end]
    enum_match = re.match(r"^(?:\d+[.、]?|[（(]\d+[）)]|[一二三四五六七八九十]+[.、])\s*", value)
    if enum_match:
        start += enum_match.end()
        value = text[start:end]
    for prefix in ("原告", "被告", "第三人", "上诉人", "被上诉人", "甲方", "乙方", "丙方", "丁方"):
        if value.startswith(prefix) and len(value) > len(prefix) + 4:
            start += len(prefix)
            value = text[start:end]
            break
    for prefix in ("（中文名称“", "中文名称“", "文名称“"):
        if value.startswith(prefix) and len(value) > len(prefix) + 4:
            start += len(prefix)
            value = text[start:end]
            break
    for prefix in (
        "公司于近日收到全资子公司",
        "公司近日收到全资子公司",
        "公司收到全资子公司",
        "于近日收到全资子公司",
        "近日收到全资子公司",
        "收到全资子公司",
        "公司及子公司与同一交易对手",
        "公司与同一交易对手",
        "公司新加坡全资子公司",
        "公司境外全资子公司",
        "公司全资子公司",
        "公司控股子公司",
        "公司下属公司",
        "公司子公司",
        "全资子公司",
        "控股子公司",
        "下属公司",
        "子公司",
        "合作方",
        "各方系",
        "均系",
        "系",
        "拟与",
        "联合",
        "及",
        "与",
    ):
        if value.startswith(prefix) and len(value) > len(prefix) + 4 and not value.startswith("联合国"):
            start += len(prefix)
            value = text[start:end]
            break
    # The suffix regex has no left boundary and swallows the clause before a committee
    # (本项目建议由评审委员会, 报告提及世遗委员会). A lone 由 is only cut at the start:
    # 自由贸易试验区管理委员会.
    for marker in ("建议由", "应当由", "应由", "须经", "提交", "提及", "符合", "根据", "按照", "依据"):
        cut = value.rfind(marker) + len(marker)
        if cut >= len(marker) and len(value) - cut > 3:
            start += cut
            value = text[start:end]
            break
    if value.startswith("由") and len(value) > 4:
        start += 1
        value = text[start:end]
    dynamic_prefix = re.match(r"^获悉[^，,。；;]{2,30}与", value)
    if dynamic_prefix and len(value) > dynamic_prefix.end() + 4:
        start += dynamic_prefix.end()
        value = text[start:end]
    heading_match = re.match(r"^(?:基本情况|主要信息)\s+", value)
    if heading_match and len(value) > heading_match.end() + 4:
        start += heading_match.end()
        value = text[start:end]
    value, start, end = _clip_org_narrative_prefix(text, start, end)
    bracket_starts = [
        index for index in (value.find("【"), value.find("["), value.find("（"), value.find("("))
        if index > 0
    ]
    if bracket_starts:
        bracket_index = min(bracket_starts)
        leading = value[:bracket_index].strip()
        if leading in {
            "为",
            "系",
            "指",
            "是指",
            "即",
            "即为",
            "担保人为",
            "保证人为",
            "甲方为",
            "乙方为",
            "丙方为",
            "丁方为",
        }:
            start += bracket_index
            value = text[start:end]
    for suffix in ("有限责任公司", "股份有限公司", "集团有限公司", "有限公司"):
        if text[end : end + len(suffix)] == suffix:
            end += len(suffix)
            value = text[start:end]
            break
    value, start, end = _complete_truncated_org_suffix(text, start, end)
    return _absorb_org_branch_suffix(text, start, end)


def _complete_truncated_org_suffix(text: str, start: int, end: int) -> tuple[str, int, int]:
    value = text[start:end]
    if _INCOMPLETE_ORG_TAIL_PATTERN.search(value) and text[end : end + 1] == "司":
        end += 1
        value = text[start:end]
    return value, start, end


def _absorb_org_branch_suffix(text: str, start: int, end: int) -> tuple[str, int, int]:
    limit = len(text)
    if end >= limit:
        return text[start:end], start, end
    # Branch suffixes never span past sentence-ending punctuation and are short;
    # scanning only a bounded window avoids slicing millions of chars per org hit.
    window_end = min(limit, end + 64)
    cutoff = window_end
    for sep in ("。", "；", ";", "\n"):
        pos = text.find(sep, end, window_end)
        if pos >= 0 and pos < cutoff:
            cutoff = pos
    rest_slice = text[end:cutoff]
    if text[start:end].endswith("事务所"):
        legal_form = _ORG_LEGAL_FORM_LOOKAHEAD_PATTERN.match(rest_slice)
        if legal_form:
            end += legal_form.end()
            window_end = min(limit, end + 64)
            cutoff = window_end
            for sep in ("。", "；", ";", "\n"):
                pos = text.find(sep, end, window_end)
                if pos >= 0 and pos < cutoff:
                    cutoff = pos
            rest_slice = text[end:cutoff]
    match = _ORG_BRANCH_LOOKAHEAD_PATTERN.match(rest_slice)
    if match:
        end += match.end()
    return text[start:end], start, end


def _is_noise_entity(item: EntityItem, text: str | None = None) -> bool:
    value = item.original_text.strip()
    if item.end <= item.start or not re.search(r"\w", value):
        # 模型偶尔会把制表符/换行这类空白标成实体（表格类文档尤其明显）。
        return True
    compact = re.sub(r"\s+", "", value)
    if item.entity_type == "ORGANIZATION":
        if (
            compact in _NON_ENTITY_ORG_TERMS
            or compact in _GENERIC_ALIASES
            or compact in {"方信", "买售", "买售方", "购买方", "销售方", "购买方信息", "销售方信息"}
        ):
            return True
        # A bare internal department from a model (人事部, 风控中心) names no organization.
        if (
            item.source in _NER_MODEL_SOURCES
            and _GENERIC_DEPARTMENT_PATTERN.fullmatch(re.sub(r"^[^\u4e00-\u9fff]+", "", compact))
            and not _ORG_SUFFIX_IN_DEPARTMENT_PATTERN.search(compact)
        ):
            return True
        if compact.startswith("公司") and compact[2:] in {
            "股东会",
            "股东大会",
            "董事会",
            "监事会",
        }:
            return True
    if item.entity_type == "PERSON":
        if compact in _NON_ENTITY_PERSON_TERMS:
            return True
    if item.entity_type == "LOCATION":
        if compact in _NON_ENTITY_LOCATION_TERMS:
            return True
        if compact.endswith(("特别行政区", "自治区")) and len(compact) <= 8:
            return True
        # A bare place name from a model (北京, 香港, 重庆) is not an address to redact.
        if item.source in _NER_MODEL_SOURCES and not _is_specific_address(compact):
            return True
        if text and _is_law_jurisdiction_location(item, text):
            return True
    return False


def _is_law_jurisdiction_location(item: EntityItem, text: str) -> bool:
    if item.source not in _SEQUENCE_NER_SOURCES:
        return False
    line_start = text.rfind("\n", 0, item.start) + 1
    line_end = text.find("\n", item.end)
    if line_end < 0:
        line_end = len(text)
    line = text[line_start:line_end]
    compact_line = re.sub(r"\s+", "", line)
    compact_value = re.sub(r"\s+", "", item.original_text)
    # Conditional phrases collapse to "" when their condition fails; an empty
    # string is "in" every line and must not count as a match.
    return any(
        phrase and phrase in compact_line
        for phrase in (
            f"适用法律：{compact_value}",
            f"适用法律:{compact_value}",
            f"{compact_value}法律" if "适用法律" in compact_line else "",
            f"{compact_value}法律" if "法律管辖" in compact_line or "法律解释" in compact_line else "",
            f"受{compact_value}" if "法律管辖" in compact_line else "",
            f"根据{compact_value}法律注册成立",
            f"受{compact_value}法律管辖",
            f"不违反{compact_value}法律",
        )
    )


def _normalize_entity_item(item: EntityItem, text: str) -> EntityItem:
    if (
        item.entity_type == "ORGANIZATION"
        and item.source in _SEQUENCE_NER_SOURCES
        and _looks_like_compound_surname_person(item, text)
    ):
        return replace(item, entity_type="PERSON", redacted_text="")
    if item.entity_type == "MONEY":
        return _normalize_money_entity_item(item)
    if item.entity_type == "PERSON":
        return _normalize_person_entity_item(item, text)
    if item.entity_type != "ORGANIZATION":
        return item

    value, start, end = _trim_org_full_span(text, item.start, item.end)
    if item.source in _SEQUENCE_NER_SOURCES:
        value, start, end = _absorb_org_region_prefix(text, start, end)
    value, start, end = _preserve_wrapping_brackets_for_entity(text, start, end)
    redacted_text = item.redacted_text
    if item.source in {"contract-field", "org-regex", "english-org-regex", *_SEQUENCE_NER_SOURCES} and _is_redaction_placeholder_value(redacted_text):
        redacted_text = ""
    canonical = _canonical_org_key(value)
    if item.source in _SEQUENCE_NER_SOURCES:
        canonical = _canonical_short_org_key_from_full_name(value, text) or canonical
    if not redacted_text:
        redacted_text = canonical
    if start == item.start and end == item.end and redacted_text == item.redacted_text:
        return item
    return EntityItem(
        id=item.id,
        original_text=value,
        redacted_text=redacted_text,
        entity_type=item.entity_type,
        source=item.source,
        confidence=item.confidence,
        start=start,
        end=end,
        confirmed=item.confirmed,
        role=item.role,
        field_name=item.field_name,
        custom_type_id=item.custom_type_id,
        rule_id=item.rule_id,
    )


def _normalize_person_entity_item(item: EntityItem, text: str) -> EntityItem:
    if item.source not in _SEQUENCE_NER_SOURCES:
        return item
    value = item.original_text.strip()
    if not any(value.startswith(surname) for surname in _COMPOUND_SURNAMES):
        candidate = text[max(0, item.start - 1) : item.end]
        if (
            item.start > 0
            and len(candidate) in {3, 4}
            and re.fullmatch(r"[\u3400-\u9fff]{3,4}", candidate)
            and any(candidate.startswith(surname) for surname in _COMPOUND_SURNAMES)
            and _PERSON_FOLLOW_PATTERN.match(text[item.end :])
        ):
            redacted_text = item.redacted_text
            if _is_redaction_placeholder_value(redacted_text):
                redacted_text = ""
            return replace(
                item,
                original_text=candidate,
                redacted_text=redacted_text,
                start=item.start - 1,
            )
        return item
    if len(value) not in {2, 3} or not re.fullmatch(r"[\u3400-\u9fff]{2,3}", value):
        return item
    start = item.start
    for total_length in range(max(3, len(value) + 1), 5):
        end = start + total_length
        candidate = text[start:end]
        if len(candidate) != total_length or not re.fullmatch(r"[\u3400-\u9fff]+", candidate):
            continue
        if not _PERSON_FOLLOW_PATTERN.match(text[end:]):
            continue
        redacted_text = item.redacted_text
        if _is_redaction_placeholder_value(redacted_text):
            redacted_text = ""
        return replace(
            item,
            original_text=candidate,
            redacted_text=redacted_text,
            start=start,
            end=end,
        )
    return item


def _split_model_spans_at_cell_breaks(
    items: list[EntityItem], text: str
) -> list[EntityItem]:
    """制表符是表格的单元格分隔符，实体不可能跨越它。

    表格文档按 `单元格\\t单元格` 拼成整段文本喂给模型，模型有时会把相邻单元格连
    读成一个实体（`信恒尊享…\\t外贸信托`）。这样的跨度会让占位符横跨两个单元格，
    回写表格时无法定位。按制表符切开，各段仍分别脱敏，不会漏。
    """
    result: list[EntityItem] = []
    for item in items:
        if item.source not in _NER_MODEL_SOURCES or "\t" not in item.original_text:
            result.append(item)
            continue
        offset = item.start
        for segment in item.original_text.split("\t"):
            if segment.strip():
                result.append(
                    replace(
                        item,
                        original_text=segment,
                        redacted_text="",
                        start=offset,
                        end=offset + len(segment),
                    )
                )
            offset += len(segment) + 1
    return result


def _drop_regex_orgs_superseded_by_model(items: list[EntityItem]) -> list[EntityItem]:
    """机构正则用 `[汉字]{2,40}+法定后缀` 匹配，不知道机构名从哪里开始，无标点时
    会把前面的人名和叙述一起吞进来（`欧阳景珩复旦大学附属华山医院`），也会把用
    「和」并列的两家机构粘成一个。NER 模型在同一段文本上给的边界更细。

    模型的覆盖右端不短于正则跨度时，说明模型看到了同一个机构且切得更准，此时丢掉
    正则跨度。模型只覆盖了一部分时保留正则跨度，避免尾巴漏出去。
    """
    model_items = [item for item in items if item.source in _NER_MODEL_SOURCES]
    if not model_items:
        return items

    ordered_models = sorted(model_items, key=lambda value: value.start)
    model_starts = [item.start for item in ordered_models]
    maxima: list[list[int]] = [[item.end for item in ordered_models]]
    width = 1
    while width * 2 <= len(ordered_models):
        previous = maxima[-1]
        maxima.append([
            max(previous[index], previous[index + width])
            for index in range(len(previous) - width)
        ])
        width *= 2

    def max_end_between(start: int, end: int) -> int | None:
        left = bisect_left(model_starts, start)
        right = bisect_left(model_starts, end)
        length = right - left
        if length <= 0:
            return None
        level = length.bit_length() - 1
        span = 1 << level
        return max(maxima[level][left], maxima[level][right - span])

    result: list[EntityItem] = []
    for item in items:
        if item.entity_type == "ORGANIZATION" and item.source == "org-regex":
            covered_end = max_end_between(item.start, item.end)
            if covered_end is not None and covered_end >= item.end:
                continue
        result.append(item)
    return result


def _looks_like_compound_surname_person(item: EntityItem, text: str) -> bool:
    value = item.original_text.strip()
    if len(value) not in {3, 4} or not re.fullmatch(r"[\u3400-\u9fff]+", value):
        return False
    if not any(value.startswith(surname) for surname in _COMPOUND_SURNAMES):
        return False
    if value.endswith(_SHORT_ORG_TERMS):
        return False
    return bool(_PERSON_FOLLOW_PATTERN.match(text[item.end:]))


def _absorb_org_region_prefix(text: str, start: int, end: int) -> tuple[str, int, int]:
    for prefix in _REGION_PREFIXES:
        prefix_start = start - len(prefix)
        if prefix_start < 0 or text[prefix_start:start] != prefix:
            continue
        if prefix_start and text[prefix_start - 1] not in "\n\r\t ，,。；;：:！？!?、（([":
            continue
        return text[prefix_start:end], prefix_start, end
    return text[start:end], start, end


def _preserve_wrapping_brackets_for_entity(
    text: str, start: int, end: int
) -> tuple[str, int, int]:
    if end <= start:
        return "", start, end

    pairs = {"【": "】", "[": "]", "（": "）", "(": ")"}
    opener = text[start : start + 1]
    closer = pairs.get(opener)
    if closer:
        if text[end : end + 1] == closer:
            start += 1
        elif text[end - 1 : end] == closer:
            start += 1
            end -= 1

    return text[start:end], start, end


def _normalize_money_entity_item(item: EntityItem) -> EntityItem:
    redacted_text = item.redacted_text
    if item.source in {"contract-field", "regex"} and _is_redaction_placeholder_value(redacted_text):
        redacted_text = ""
    if not redacted_text:
        redacted_text = _canonical_money_key(item.original_text)
    if redacted_text == item.redacted_text:
        return item
    return EntityItem(
        id=item.id,
        original_text=item.original_text,
        redacted_text=redacted_text,
        entity_type=item.entity_type,
        source=item.source,
        confidence=item.confidence,
        start=item.start,
        end=item.end,
        confirmed=item.confirmed,
        role=item.role,
        field_name=item.field_name,
        custom_type_id=item.custom_type_id,
        rule_id=item.rule_id,
    )


def _canonical_money_key(value: str) -> str:
    compact = re.sub(r"\s+", "", value).strip()
    return re.sub(r"[（(](?:含税|不含税|税前|税后)[）)]$", "", compact)


def _canonical_short_org_key_from_full_name(value: str, text: str) -> str | None:
    compact = _canonical_org_key(value)
    if not re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9]{2,8}", compact):
        return None
    if compact in _GENERIC_ALIASES or compact in _NON_ENTITY_ORG_TERMS:
        return None

    full_names: list[str] = []
    for pattern in (_ORG_NAME_PATTERN, _WRAPPED_PREFIX_ORG_NAME_PATTERN):
        for match in pattern.finditer(text):
            if pattern is _WRAPPED_PREFIX_ORG_NAME_PATTERN and _is_bad_wrapped_org_candidate(text, match.start("value"), match.end("value")):
                continue
            full, _, _ = _trim_org_full_span(text, match.start("value"), match.end("value"))
            full_key = _canonical_org_key(full)
            if compact in full_key and compact != full_key and not _is_noise_org_name(full):
                full_names.append(full_key)

    unique_fulls = list(dict.fromkeys(full_names))
    if len(unique_fulls) == 1:
        return unique_fulls[0]
    return None


def _canonical_org_key(value: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", value):
        return re.sub(r"\s+", "", value).strip()
    return re.sub(r"\s+", " ", value).strip()


def _is_wrapped_org_after_short_name_field(text: str, start: int) -> bool:
    line_start = text.rfind("\n", 0, start) + 1
    before = text[line_start:start]
    return bool(re.search(r"(?:证券简称|股票简称|债券简称)[：:]\s*$", before))


def _is_bad_wrapped_org_candidate(text: str, start: int, end: int) -> bool:
    if _is_wrapped_org_after_short_name_field(text, start):
        return True
    value = text[start:end]
    first_line = value.splitlines()[0] if "\n" in value else ""
    return bool(re.search(r"(?:有限责任公司|股份有限公司|集团有限公司|有限公司)$", first_line.strip()))


def _is_noise_org_name(value: str) -> bool:
    compact = re.sub(r"\s+", "", value)
    if compact in {"股份有限公司", "会计师事务所", "计师事务所", "律师事务所"}:
        return True
    if compact.endswith("会计师事务所") and compact.startswith(("经", "最终以经")):
        return True
    if value.startswith(("公司经", "最终以公司经", "同一交易对手")):
        return True
    # "不包括甲方委托事务所" / "托其他律师事务所": a generic firm reference, not a name.
    if compact.endswith("事务所") and any(
        word in compact for word in ("委托", "其他", "其它", "另行", "不包括", "以及", "或者")
    ):
        return True
    return False


def _is_valid_org_alias(full: str, alias: str) -> bool:
    if alias in _GENERIC_ALIASES:
        return False
    if len(alias) < 2 or len(full) <= len(alias):
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z0-9]", alias))


def _derive_weak_alias(alias: str) -> str | None:
    if alias in _GENERIC_ALIASES:
        return None
    for suffix in _WEAK_ALIAS_SUFFIXES:
        if alias.endswith(suffix):
            weak_alias = alias[: -len(suffix)].strip()
            if len(weak_alias) >= 2 and weak_alias not in _GENERIC_ALIASES:
                return weak_alias
    return None


def _derive_alias_variants(weak_alias: str) -> list[str]:
    if len(weak_alias) < 2 or weak_alias in _GENERIC_ALIASES:
        return []
    return [f"{weak_alias}{suffix}" for suffix in _ALIAS_VARIANT_SUFFIXES]


def _iter_alias_occurrence_items(
    text: str,
    alias: str,
    full: str,
    *,
    source: str,
    confidence: float,
    require_context: bool,
) -> list[EntityItem]:
    items: list[EntityItem] = []
    pattern = _alias_occurrence_pattern(alias)
    for match in pattern.finditer(text):
        if _is_inside_declared_alias(text, match.start(), match.end()):
            continue
        if _is_alias_inside_longer_org_full_name(text, match.start(), match.end()):
            continue
        if require_context and _is_inside_longer_org_name(text, match.start(), match.end()):
            continue
        if require_context and not _has_weak_alias_context(text, match.start(), match.end()):
            continue
        items.append(
            _make_org_alias_item(
                text,
                match.start(),
                match.end(),
                full,
                source=source,
                confidence=confidence,
            )
        )
    return items


def _alias_occurrence_pattern(alias: str) -> re.Pattern[str]:
    if re.fullmatch(r"[\u4e00-\u9fff]{2,12}", alias):
        return re.compile(r"\s*".join(re.escape(char) for char in alias))
    if re.search(r"\s", alias):
        parts = []
        for part in alias.split():
            if re.fullmatch(r"[\u4e00-\u9fff]{2,12}", part):
                parts.append(r"\s*".join(re.escape(char) for char in part))
            else:
                parts.append(re.escape(part))
        return re.compile(r"\s+".join(parts))
    return re.compile(re.escape(alias))


def _normalize_alias_text(alias: str) -> str:
    if re.search(r"[A-Za-z0-9]", alias):
        return re.sub(r"\s+", " ", alias).strip()
    return re.sub(r"\s+", "", alias)


def _has_weak_alias_context(text: str, start: int, end: int) -> bool:
    after = text[end : min(len(text), end + 12)].lstrip()
    before = text[max(0, start - 8) : start].rstrip()
    return bool(_WEAK_ALIAS_CONTEXT_PATTERN.match(after)) or before.endswith(
        ("向", "由", "与", "及", "和", "对", "给", "被")
    )


def _is_inside_longer_org_name(text: str, start: int, end: int) -> bool:
    after = text[end : min(len(text), end + 12)].lstrip()
    if after.startswith(("（", "(")):
        return True
    if after.startswith(_WEAK_ALIAS_SUFFIXES) or after.startswith(("项目", "股权", "股份")):
        return True
    if re.match(r"[\u4e00-\u9fff]{0,6}(?:项目|股权|地块)", after):
        return True
    if re.match(r"[\u4e00-\u9fff]", after) and not _WEAK_ALIAS_CONTEXT_PATTERN.match(after):
        return True
    before = text[max(0, start - 8) : start].rstrip()
    return before.endswith(("债券简称", "证券简称", "股票简称"))


def _is_alias_inside_longer_org_full_name(text: str, start: int, end: int) -> bool:
    after = text[end : min(len(text), end + 40)].lstrip(" \t")
    if after.startswith(("及", "与", "和", "、")):
        return False
    return bool(
        re.match(
            r"(?:[（(][^）)]{1,20}[）)])?"
            r"[\u4e00-\u9fff]{0,16}"
            r"(?:有限责任公司|股份有限公司|集团有限公司|有限公司|私人有限公司|"
            r"合伙企业|有限合伙|公司|集团|中心|基金|事务所|法院|委员会|管理局|研究院|大学|医院)",
            after,
        )
    )


def _is_inside_declared_alias(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 20) : start]
    after = text[end : min(len(text), end + 12)]
    return bool(re.search(r"(?:以\s*下\s*简称为|以\s*下\s*简称|以\s*下\s*称为|以\s*下\s*称|以\s*下\s*合称|下称|简称|合称)[“\"']?$", before)) and bool(
        re.match(r"[”\"']?[）)]", after)
    )


def _make_org_alias_item(
    text: str,
    start: int,
    end: int,
    canonical: str,
    *,
    source: str,
    confidence: float,
    entity_type: str = "ORGANIZATION_ABBR",
) -> EntityItem:
    return EntityItem(
        id="",
        original_text=text[start:end],
        redacted_text=_canonical_org_key(canonical),
        entity_type=entity_type,
        source=source,
        confidence=confidence,
        start=start,
        end=end,
    )


def redact_text(
    text: str,
    source_file: str | None = None,
    *,
    profile: str | None = None,
    entity_types: object | None = None,
) -> tuple[str, RedactionMap]:
    allowed = normalize_entity_types(entity_types if entity_types is not None else DEFAULT_ENTITY_TYPES)
    items = detect_entities(text, entity_types=allowed)
    if profile == CONTRACT_REVIEW_PROFILE:
        items = _apply_contract_review_profile(items)
    items = _dedupe_and_number(
        _with_subtypes(
            [item for item in items if item.entity_type in set(allowed or ()) or item.source == "blacklist"],
            allowed,
        ),
        text=text,
    )
    redacted = _replace_from_end(text, items)
    return redacted, RedactionMap(source_file=source_file, items=items)


def redact_text_with_items(
    text: str,
    items: list[EntityItem],
    source_file: str | None = None,
    *,
    merge_contract_fields: bool = True,
    profile: str | None = None,
    entity_types: object | None = None,
    pure_model: bool | None = None,
) -> tuple[str, RedactionMap]:
    finalized_items = finalize_entities(
        items,
        text=text,
        merge_contract_fields=merge_contract_fields,
        profile=profile,
        entity_types=entity_types,
        pure_model=pure_model,
    )
    redacted = _replace_from_end(text, finalized_items)
    return redacted, RedactionMap(source_file=source_file, items=finalized_items)


def _iter_lines(text: str) -> list[tuple[str, int]]:
    lines: list[tuple[str, int]] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        stripped = line.rstrip("\r\n")
        lines.append((stripped, offset))
        offset += len(line)
    return lines


def _dedupe_and_number(items: list[EntityItem], *, text: str | None = None) -> list[EntityItem]:
    from ..domain.lexicon import LocalLexicon, _TOKEN_PATTERN, isolate_lexicon, token_aliases

    placeholder_spans: list[tuple[int, int]] = []
    avoid_tokens: set[str] = set()
    if text:
        for match in _TOKEN_PATTERN.finditer(text):
            if _is_redaction_placeholder_value(match.group(0)):
                placeholder_spans.append(match.span())
            for alias in token_aliases(match.group(0)):
                avoid_tokens.add(alias)

    unique: dict[tuple[int, int], EntityItem] = {}
    for item in items:
        if _is_redaction_placeholder_value(item.original_text or ""):
            continue
        if (
            item.source not in ("manual", "blacklist")
            and placeholder_spans
            and any(item.start < pe and item.end > ps for ps, pe in placeholder_spans)
        ):
            continue
        key = (item.start, item.end)
        current = unique.get(key)
        if (
            current is None
            or _source_priority(item) > _source_priority(current)
            or (
                _source_priority(item) == _source_priority(current)
                and item.confidence > current.confidence
            )
            or (
                item.confidence == current.confidence
                and _source_priority(item) == _source_priority(current)
                and item.redacted_text
                and _is_redaction_placeholder_value(current.redacted_text)
                and not _is_redaction_placeholder_value(item.redacted_text)
            )
            or (
                item.confidence == current.confidence
                and _source_priority(item) == _source_priority(current)
                and item.redacted_text
                and not current.redacted_text
            )
        ):
            unique[key] = item

    sorted_items = sorted(
        unique.values(),
        key=lambda item: (
            item.start,
            -_source_priority(item),
            -(item.end - item.start),
            -item.confidence,
            item.entity_type,
        ),
    )

    filtered: list[EntityItem] = []
    for item in sorted_items:
        if filtered and item.start < filtered[-1].end:
            if _should_replace_overlapping_entity(filtered[-1], item):
                filtered[-1] = item
            continue
        filtered.append(item)

    numbered: list[EntityItem] = []
    original_to_token: dict[tuple[str, str], str] = {}

    lexicon = get_lexicon()
    if isolate_lexicon() and type(lexicon) is LocalLexicon:
        lexicon.clear()

    for item in filtered:
        token_type = (
            "ORGANIZATION"
            if item.entity_type in {"ORGANIZATION", "ORGANIZATION_ABBR"}
            else item.entity_type
        )
        # A placeholder must invert to exactly one original string. Semantic
        # aliases may describe the same organization, but sharing their token
        # makes AI-generated text impossible to restore without guessing.
        clean_original = re.sub(r"[\u00ad\u200b\u200c\u200e\u200f\u202a-\u202e\u2060-\u206f\ufeff]+", "", item.original_text or "") or item.original_text
        original_key = (token_type, clean_original)
        token = original_to_token.get(original_key)
        if token is None:
            from ..domain.redaction_config import custom_type_label

            token = lexicon.assign(
                token_type,
                clean_original,
                label=custom_type_label(item.entity_type) or (item.field_name if item.entity_type.startswith("CUSTOM_") else None),
                avoid_tokens=avoid_tokens or None,
                persist=False,
            )
            original_to_token[original_key] = token

        numbered.append(
            EntityItem(
                id=f"{item.entity_type}_{len(numbered) + 1:04d}",
                original_text=item.original_text,
                redacted_text=token,
                entity_type=item.entity_type,
                source=item.source,
                confidence=item.confidence,
                start=item.start,
                end=item.end,
                confirmed=item.confirmed,
                role=item.role,
                field_name=item.field_name,
                custom_type_id=item.custom_type_id,
                rule_id=item.rule_id,
                subtype=item.subtype,
            )
        )

    lexicon.remember_items(numbered)
    return numbered


def _should_replace_overlapping_entity(current: EntityItem, incoming: EntityItem) -> bool:
    if current.source == "blacklist" and incoming.source != "blacklist":
        return False
    if incoming.source == "blacklist" and current.source != "blacklist":
        return True
    if current.entity_type == "PERSON" and incoming.entity_type == "ORGANIZATION":
        return False
    current_len = current.end - current.start
    incoming_len = incoming.end - incoming.start
    incoming_contains = incoming.start <= current.start and current.end <= incoming.end
    if (
        incoming.entity_type in {"ORGANIZATION", "ORGANIZATION_ABBR"}
        and incoming_contains
        and incoming_len > current_len
    ):
        return True
    # Book-title laws wrap agency names: keep 《昆明市人民政府办公厅…实施意见》.
    if (
        incoming.entity_type in {"LEGAL_REGULATION", "POLICY_DOCUMENT", "FILE_NAME", "PROJECT_NAME", "MONEY"}
        and incoming_contains
        and incoming_len > current_len
    ):
        return True
    return False


def _source_priority(item: EntityItem) -> int:
    if (
        item.source in _SEQUENCE_NER_SOURCES
        and item.entity_type in _RANER_TRUSTED_ENTITY_TYPES
        and item.confidence >= _RANER_TRUSTED_CONFIDENCE
    ):
        return _RANER_TRUSTED_PRIORITY
    return _SOURCE_PRIORITY.get(item.source, 50)


def _replace_from_end(text: str, items: list[EntityItem]) -> str:
    ordered = sorted(items, key=lambda value: (value.start, value.end))
    if not ordered:
        return text
    if any(current.start < previous.end for previous, current in zip(ordered, ordered[1:])):
        result = text
        for item in reversed(ordered):
            result = result[: item.start] + item.redacted_text + result[item.end :]
        return result
    parts: list[str] = []
    cursor = 0
    for item in ordered:
        parts.append(text[cursor:item.start])
        parts.append(item.redacted_text)
        cursor = item.end
    parts.append(text[cursor:])
    return "".join(parts)
