"""Canonical single source of truth for built-in redaction field types.

Adding or updating a built-in field type only requires editing `FIELD_REGISTRY`
in this module. All backend consumers (`redactor`, `any_rules`, `lexicon`,
`models`, `highlight_palette`, `redaction_config`) and frontend catalog payloads
derive their labels, groups, defaults, retired/merged rules, and highlight colors
from here.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FieldDefinition:
    code: str
    label: str
    group: str = "extension"
    token_label: str = ""
    ui_label: str = ""
    hint: str = ""
    extension: bool = False
    default_personal: bool = False
    default_core: bool = False
    retired: bool = False
    merged_into: str = ""
    selectable: bool = True
    palette: tuple[str, str] = ("E9EDF2", "596675")

    @property
    def resolved_token_label(self) -> str:
        return self.token_label or self.label

    @property
    def resolved_ui_label(self) -> str:
        return self.ui_label or self.label


FIELD_GROUPS: dict[str, str] = {
    "number": "号码类敏感信息",
    "proper_noun": "专有名词",
    "geo_time": "地理与时间信息",
    "custom": "自定义类型",
    "extension": "扩展类型",
}


FIELD_REGISTRY: tuple[FieldDefinition, ...] = (
    FieldDefinition(
        code="PERSON",
        label="人名",
        group="proper_noun",
        default_personal=True,
        default_core=True,
        hint="人名主要靠增强识别；扩展可加中文/英文姓名正则",
        palette=("FFF3BF", "8D6B00"),
    ),
    FieldDefinition(
        code="ORGANIZATION",
        label="组织机构全称",
        token_label="机构",
        group="proper_noun",
        default_personal=True,
        default_core=True,
        hint="组织机构全称主要靠增强识别和机构后缀规则",
        palette=("DDEBFF", "1D4ED8"),
    ),
    FieldDefinition(
        code="ORGANIZATION_ABBR",
        label="组织机构简称",
        token_label="机构简称",
        group="proper_noun",
        default_personal=True,
        hint="识别文内“以下简称/下称”等明确声明的机构简称",
        palette=("E0E7FF", "4338CA"),
    ),
    FieldDefinition(
        code="PROJECT_NAME",
        label="项目名称",
        group="proper_noun",
        default_personal=True,
        hint="优先识别“项目名称/工程名称/标段名称”等结构化字段",
        palette=("D5F3FC", "0369A1"),
    ),
    FieldDefinition(
        code="HONORIFIC",
        label="称谓",
        group="proper_noun",
        retired=True,
        merged_into="JOB_TITLE",
        selectable=False,
        hint="识别姓名后的先生/女士等称谓及明确称谓字段",
        palette=("FFF1F3", "9F1239"),
    ),
    FieldDefinition(
        code="JOB_TITLE",
        label="职位",
        group="proper_noun",
        hint="识别明确职务字段、担任的常见职位，以及姓名后的先生/女士等称谓",
        palette=("FAE8FF", "86198F"),
    ),
    FieldDefinition(
        code="FILE_NAME",
        label="文件名称",
        group="proper_noun",
        hint="识别常见 Office、PDF、压缩包、邮件和媒体文件名称",
        palette=("ECFCCB", "3F6212"),
    ),
    FieldDefinition(
        code="LEGAL_REGULATION",
        label="法律法规",
        group="proper_noun",
        hint="保守识别常见法律及权威机关发布的法规名称",
        palette=("FDE6D8", "9A3412"),
    ),
    FieldDefinition(
        code="POLICY_DOCUMENT",
        label="政策文件",
        group="proper_noun",
        hint="识别「关于……的通知/意见」等规范性文件和交易所规则的名称，需第八版识别模型",
        palette=("FEF3C7", "92400E"),
    ),
    FieldDefinition(
        code="LOCATION",
        label="地址",
        group="geo_time",
        default_personal=True,
        hint="识别结构化地址和模型判断的具体地址，建议人工复核",
        palette=("CCFBF1", "0F766E"),
    ),
    FieldDefinition(
        code="PHONE",
        label="电话",
        ui_label="电话号码",
        token_label="电话",
        group="number",
        default_personal=True,
        default_core=True,
        hint="手机号（含 +86 / 0086、空格分隔、打码）、座机和分机、港澳台及国际号码、400 / 800 服务热线",
        palette=("D1FAE5", "047857"),
    ),
    FieldDefinition(
        code="EMAIL",
        label="邮箱",
        group="number",
        default_personal=True,
        default_core=True,
        hint="常见邮箱、中文域名邮箱，以及 @ 两侧有空格、写成 [at]、全角或被换行切开的邮箱",
        palette=("FFDDD2", "C2410C"),
    ),
    FieldDefinition(
        code="ID_CARD",
        label="身份证号",
        group="number",
        default_personal=True,
        default_core=True,
        hint="15 / 18 位身份证（容许空格分组）、部分打码的身份证",
        palette=("FFE0EC", "BE185D"),
    ),
    FieldDefinition(
        code="BANK_ACCOUNT",
        label="银行账号",
        group="number",
        default_personal=True,
        hint="银行卡号按校验位识别；对公账户需要「账号 / 开户账号 / 收款账户」等标签",
        palette=("DCF7F7", "0E7490"),
    ),
    FieldDefinition(
        code="SOCIAL_CREDIT_CODE",
        label="统一社会信用代码",
        group="number",
        default_personal=True,
        hint="18 位统一社会信用代码，容许空格分组",
        palette=("FFEDD5", "B45309"),
    ),
    FieldDefinition(
        code="LAWYER_LICENSE_NUMBER",
        label="律师执业证编号",
        group="number",
        default_personal=True,
        hint="校验 17 位律师执业证编号结构，不含律所许可证",
        palette=("FCE7F3", "9D174D"),
    ),
    FieldDefinition(
        code="POLICY_DOCUMENT_NUMBER",
        label="政策文件编号",
        group="number",
        hint="机关代字 + 年份 + 序号的发文字号（〔〕［］（）括号都可），以及「证监会令第182号」这类部令",
        palette=("EADFF7", "5B21B6"),
    ),
    FieldDefinition(
        code="OTHER_NUMBER",
        label="其他编号",
        group="number",
        default_personal=True,
        hint="公告编号、合同 / 项目 / 招标 / 批次编号、评估审计报告编号、不动产权证号；内部案件编号需有标签或括号内并列出现",
        palette=("E0F2FE", "075985"),
    ),
    FieldDefinition(
        code="TAX_ID",
        label="税务编号",
        group="number",
        retired=True,
        selectable=False,
        hint="暂无内置正则，可从扩展里选相近证件规则",
        palette=("FFE5D9", "965844"),
    ),
    FieldDefinition(
        code="CASE_NUMBER",
        label="案号",
        group="number",
        default_personal=True,
        hint="法院案号（含〔〕括号和旧式「字第」）、仲裁案号",
        palette=("F3E8FF", "7E22CE"),
    ),
    FieldDefinition(
        code="STOCK_CODE",
        label="证券代码",
        group="number",
        default_personal=True,
        default_core=True,
        hint="A 股（带 .SH / .SZ / .BJ 或「股票代码」标签，按交易所代码段校验）、港股（.HK 或「H 股代码」）、债券和转债代码",
        palette=("DBEAFE", "1E40AF"),
    ),
    FieldDefinition(
        code="MONEY",
        label="金额",
        group="number",
        hint="人民币和外币金额、大写金额（含大小写对照）、区间、单价和负数；百分比、吨位等不是金额",
        palette=("FEF08A", "854D0E"),
    ),
    FieldDefinition(
        code="DATE",
        label="日期",
        group="geo_time",
        hint="年月日（容许空格和换行，如 2025 年10 月11 日）、年月、月日、中文数字、英文日期、紧凑日期（需语境）和日期时间；单独年份和「第三季度」不算",
        palette=("EDE9FE", "6D28D9"),
    ),
    FieldDefinition(
        code="TIME",
        label="时间",
        group="geo_time",
        hint="HH:mm、HH:mm:ss、中文时刻（下午三点、10点30分）及时间区间；需有时间语境，比分和时长不算",
        palette=("DFF9F2", "15803D"),
    ),
    FieldDefinition(
        code="IP",
        label="IP",
        group="extension",
        hint="仅识别有 IP/主机/内外网等语境且通过地址校验的 IPv4/IPv6",
        palette=("E5E7FF", "3730A3"),
    ),
    FieldDefinition(
        code="LICENSE_PLATE",
        label="车牌",
        group="extension",
        extension=True,
        default_personal=True,
        hint="普通车牌需「车牌 / 号牌」语境；新能源车牌结构独特，直接识别",
        palette=("DCFCE7", "166534"),
    ),
    FieldDefinition(
        code="WECHAT",
        label="微信号",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="勾选微信号正则后生效",
        palette=("DFF6E4", "14532D"),
    ),
    FieldDefinition(
        code="POSTAL_CODE",
        label="邮编",
        group="geo_time",
        extension=True,
        default_personal=True,
        hint="仅在邮编/邮政编码等明确语境下识别合法中国邮编格式",
        palette=("F5EBE0", "78350F"),
    ),
    FieldDefinition(
        code="QQ",
        label="QQ号",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="勾选 QQ 号正则后生效",
        palette=("E5F0FF", "1D3557"),
    ),
    FieldDefinition(
        code="MAC",
        label="MAC地址",
        group="extension",
        extension=True,
        hint="识别六组十六进制字节且分隔符一致的 MAC 地址",
        palette=("E1F0FB", "1E3A8A"),
    ),
    FieldDefinition(
        code="URL",
        label="网址",
        group="extension",
        extension=True,
        hint="带 http(s):// 或 www. 的网址（含被换行切开的）；不识别裸域名",
        palette=("F0E6FF", "581C87"),
    ),
    FieldDefinition(
        code="IMEI",
        label="IMEI",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="勾选 IMEI 正则后生效",
        palette=("E8EAF6", "312E81"),
    ),
    FieldDefinition(
        code="ACCOUNT",
        label="账号",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="勾选账号/用户名正则后生效",
        palette=("DDF4F1", "115E59"),
    ),
    FieldDefinition(
        code="OTHER",
        label="其他",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="火车车次、UUID、路径等，误伤风险较高",
        palette=("E9E9EC", "52525B"),
    ),
    FieldDefinition(
        code="EMPTY_FIELD",
        label="待填字段",
        group="internal",
        selectable=False,
    ),
)

FIELD_BY_CODE: dict[str, FieldDefinition] = {spec.code: spec for spec in FIELD_REGISTRY}

DISPLAY_LABELS: dict[str, str] = {spec.code: spec.label for spec in FIELD_REGISTRY}

UI_LABELS: dict[str, str] = {spec.code: spec.resolved_ui_label for spec in FIELD_REGISTRY}

TOKEN_LABELS: dict[str, str] = {
    spec.code: spec.resolved_token_label
    for spec in FIELD_REGISTRY
    if spec.code != "EMPTY_FIELD"
}

EXTRA_ENTITY_LABELS: dict[str, str] = {
    spec.code: spec.label for spec in FIELD_REGISTRY if spec.extension
}

RETIRED_ENTITY_TYPES: frozenset[str] = frozenset(
    spec.code for spec in FIELD_REGISTRY if spec.retired
)

MERGED_ENTITY_TYPES: dict[str, str] = {
    spec.code: spec.merged_into for spec in FIELD_REGISTRY if spec.merged_into
}

TYPE_GROUPS: dict[str, str] = {
    spec.code: spec.group
    for spec in FIELD_REGISTRY
    if spec.group in ("number", "proper_noun", "geo_time")
}

BUILTIN_HINTS: dict[str, str] = {
    spec.code: spec.hint for spec in FIELD_REGISTRY if spec.hint
}

DEFAULT_ENTITY_TYPES: tuple[str, ...] = tuple(
    spec.code for spec in FIELD_REGISTRY if spec.default_core
)

DEFAULT_PERSONAL_ENTITY_TYPES: list[str] = [
    spec.code for spec in FIELD_REGISTRY if spec.default_personal
]

SELECTABLE_ENTITY_TYPES: tuple[str, ...] = tuple(
    spec.code for spec in FIELD_REGISTRY if spec.selectable and not spec.retired
)

KNOWN_ENTITY_TYPES: frozenset[str] = frozenset(DISPLAY_LABELS) - {"EMPTY_FIELD"}

HIGHLIGHT_PALETTE: dict[str, tuple[str, str]] = {
    "SEAL": ("FEE2E2", "B91C1C"),
    "SIGNATURE": ("FEE2E2", "B91C1C"),
    **{
        spec.code: spec.palette
        for spec in FIELD_REGISTRY
        if spec.code != "EMPTY_FIELD"
    },
}

REGION_SUBTYPES: dict[str, tuple[dict[str, str], ...]] = {
    "SEAL": (
        {"id": "SEAL.circle", "label": "圆形公章", "example": "单位公章、专用章（红章及黑白扫描章）"},
        {"id": "SEAL.oval", "label": "椭圆印章", "example": "合同专用章、发票专用章、财务章"},
        {"id": "SEAL.square", "label": "方形印章", "example": "法定代表人章、个人名章（篆体印）"},
        {"id": "SEAL.edge", "label": "骑缝章", "example": "跨页边缘防伪骑缝章"},
    ),
    "SIGNATURE": (
        {"id": "SIGNATURE.cursive", "label": "签署区手写签字", "example": "法定代表人、授权代表、当事人连笔签字"},
        {"id": "SIGNATURE.blue_ink", "label": "蓝黑墨水签名", "example": "证书、审批单、合同手写签批"},
    ),
    "QRCODE": (
        {"id": "QRCODE.invoice", "label": "发票与票据二维码", "example": "电子发票左上角查验码（含税号、金额、日期）"},
        {"id": "QRCODE.contract", "label": "合同与公证查验码", "example": "电子签章、公证书、检测报告扫码验真二维码"},
    ),
    "LOGO": (
        {"id": "LOGO.header", "label": "跨页页眉 / 页脚徽标", "example": "多页合同、报告、标书中重复出现的企业商标与抬头图标"},
        {"id": "LOGO.corner", "label": "页面四角独立商标", "example": "封面、函件顶部角落的企业 Logo（也可框选 1 处查找全篇相似图形）"},
    ),
}

REGION_TYPE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Logo/图形", "Logo / 图形"),
    ("印章/签章", "印章 / 签章"),
    ("圆形公章", "圆形公章"),
    ("椭圆章", "椭圆章"),
    ("手写签名", "手写签名"),
    ("二维码", "二维码 / 条码"),
    ("人工框选", "人工框选区域"),
)

OFFICIAL_SEAL_LABELS: frozenset[str] = frozenset({"圆形公章", "椭圆印章", "椭圆章", "方形印章"})
ALL_SEAL_LABELS: frozenset[str] = OFFICIAL_SEAL_LABELS | {"骑缝章", "印章", "印章/签章"}
LEGACY_TOKEN_LABELS: frozenset[str] = frozenset()


def merge_entity_type(entity_type: str) -> str:
    return MERGED_ENTITY_TYPES.get(entity_type, entity_type)


# Region pack switch: when SZZZ_REGION=global, swap built-in field labels, hints,
# token prefixes ({{NAME_0001}}, {{ORG_0001}}, ...) and overseas default types.
from ..core.config import is_global_region as _is_global_region

if _is_global_region():
    from .field_registry_global import (  # noqa: F401, F811
        BUILTIN_HINTS,
        DEFAULT_ENTITY_TYPES,
        DEFAULT_PERSONAL_ENTITY_TYPES,
        DISPLAY_LABELS,
        EXTRA_ENTITY_LABELS,
        FIELD_BY_CODE,
        FIELD_GROUPS,
        FIELD_REGISTRY,
        HIGHLIGHT_PALETTE,
        KNOWN_ENTITY_TYPES,
        LEGACY_TOKEN_LABELS,
        MERGED_ENTITY_TYPES,
        REGION_SUBTYPES,
        REGION_TYPE_OPTIONS,
        RETIRED_ENTITY_TYPES,
        SELECTABLE_ENTITY_TYPES,
        TOKEN_LABELS,
        TYPE_GROUPS,
        UI_LABELS,
    )
