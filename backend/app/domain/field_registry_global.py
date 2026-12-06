"""Canonical single source of truth for built-in redaction field types (Global edition).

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
    "number": "Numbers & IDs",
    "proper_noun": "Proper Nouns",
    "geo_time": "Places & Times",
    "custom": "Custom Types",
    "extension": "Extensions",
}


FIELD_REGISTRY: tuple[FieldDefinition, ...] = (
    FieldDefinition(
        code="PERSON",
        label="Name",
        token_label="NAME",
        group="proper_noun",
        default_personal=True,
        default_core=True,
        hint="Names are found mainly by enhanced detection; extensions can add Chinese or English name patterns",
        palette=("FFF3BF", "8D6B00"),
    ),
    FieldDefinition(
        code="ORGANIZATION",
        label="Organization",
        token_label="ORG",
        group="proper_noun",
        default_personal=True,
        default_core=True,
        hint="Full organization names are found mainly by enhanced detection and organization suffix rules",
        palette=("DDEBFF", "1D4ED8"),
    ),
    FieldDefinition(
        code="ORGANIZATION_ABBR",
        label="Organization (short)",
        token_label="ORG_ABBR",
        group="proper_noun",
        default_personal=True,
        hint='Short organization names the document explicitly defines (e.g. "hereinafter referred to as")',
        palette=("E0E7FF", "4338CA"),
    ),
    FieldDefinition(
        code="PROJECT_NAME",
        label="Project name",
        token_label="PROJECT",
        group="proper_noun",
        default_personal=True,
        hint="Mainly structured fields such as project name, works name or lot name",
        palette=("D5F3FC", "0369A1"),
    ),
    FieldDefinition(
        code="HONORIFIC",
        label="Title",
        token_label="TITLE",
        group="proper_noun",
        retired=True,
        merged_into="JOB_TITLE",
        selectable=False,
        hint="Titles after a name (Mr., Ms., etc.) and explicit title fields",
        palette=("FFF1F3", "9F1239"),
    ),
    FieldDefinition(
        code="JOB_TITLE",
        label="Job title",
        token_label="JOB_TITLE",
        group="proper_noun",
        hint="Explicit position fields, common job titles held by a person, and titles after a name (Mr., Ms., etc.)",
        palette=("FAE8FF", "86198F"),
    ),
    FieldDefinition(
        code="FILE_NAME",
        label="File name",
        token_label="FILE_NAME",
        group="proper_noun",
        hint="Common Office, PDF, archive, email and media file names",
        palette=("ECFCCB", "3F6212"),
    ),
    FieldDefinition(
        code="LEGAL_REGULATION",
        label="Law or regulation",
        token_label="LAW",
        group="proper_noun",
        hint="Conservatively finds common laws and regulations issued by official authorities",
        palette=("FDE6D8", "9A3412"),
    ),
    FieldDefinition(
        code="POLICY_DOCUMENT",
        label="Policy document",
        token_label="POLICY_DOC",
        group="proper_noun",
        hint="Names of normative documents such as notices and opinions, and exchange rules; requires detection model v8",
        palette=("FEF3C7", "92400E"),
    ),
    FieldDefinition(
        code="LOCATION",
        label="Address",
        token_label="ADDRESS",
        group="geo_time",
        default_personal=True,
        hint="Structured addresses and specific addresses found by the model; manual review recommended",
        palette=("CCFBF1", "0F766E"),
    ),
    FieldDefinition(
        code="PHONE",
        label="Phone",
        token_label="PHONE",
        group="number",
        default_personal=True,
        default_core=True,
        hint="Mobile numbers (including +86 / 0086, spaced or masked), landlines and extensions, Hong Kong, Macau, Taiwan and international numbers (including US and UK national formats), 400 / 800 service lines",
        palette=("D1FAE5", "047857"),
    ),
    FieldDefinition(
        code="EMAIL",
        label="Email",
        token_label="EMAIL",
        group="number",
        default_personal=True,
        default_core=True,
        hint="Common email addresses, Chinese-domain addresses, and addresses with spaces around @, written as [at], in full-width characters or split across lines",
        palette=("FFDDD2", "C2410C"),
    ),
    FieldDefinition(
        code="ID_CARD",
        label="Chinese ID number",
        token_label="ID_NUMBER",
        group="number",
        default_personal=True,
        default_core=True,
        hint="15- or 18-digit Chinese resident ID numbers (spaces allowed) and partially masked ID numbers",
        palette=("FFE0EC", "BE185D"),
    ),
    FieldDefinition(
        code="INTL_ID",
        label="International ID",
        token_label="INTL_ID",
        group="number",
        default_personal=True,
        hint="US SSN / ITIN / Medicare number, UK NINO / NHS number, passport MRZ, and personal ID numbers from the EU, Switzerland, Canada, Australia, India and Singapore; numbers with a check digit are found directly, ones easily confused with other numbers need a label",
        palette=("FCE4EC", "9C4466"),
    ),
    FieldDefinition(
        code="BANK_ACCOUNT",
        label="Bank account",
        token_label="BANK_ACCOUNT",
        group="number",
        default_personal=True,
        hint="Card numbers are checked by check digit; IBANs by country length and mod 97; SWIFT / BIC, UK sort codes, US ABA routing numbers and business accounts need a label",
        palette=("DCF7F7", "0E7490"),
    ),
    FieldDefinition(
        code="SOCIAL_CREDIT_CODE",
        label="Unified social credit code",
        token_label="USCC",
        group="number",
        default_personal=True,
        hint="18-character unified social credit code, spaces allowed",
        palette=("FFEDD5", "B45309"),
    ),
    FieldDefinition(
        code="INTL_ORG_ID",
        label="International company ID",
        token_label="INTL_ORG_ID",
        group="number",
        default_personal=True,
        hint="EU and UK VAT numbers, US EIN, UK company number, Swiss UID, LEI and D-U-N-S number",
        palette=("FFEBD6", "9A5A22"),
    ),
    FieldDefinition(
        code="LAWYER_LICENSE_NUMBER",
        label="Lawyer license number",
        token_label="LAWYER_LICENSE",
        group="number",
        default_personal=True,
        hint="Checks the structure of 17-digit lawyer license numbers; law firm licenses aren't included",
        palette=("FCE7F3", "9D174D"),
    ),
    FieldDefinition(
        code="POLICY_DOCUMENT_NUMBER",
        label="Policy document number",
        token_label="POLICY_DOC_NO",
        group="number",
        hint='Document numbers made of an agency code, year and sequence number (any bracket style), and ministerial orders such as "CSRC Order No. 182"',
        palette=("EADFF7", "5B21B6"),
    ),
    FieldDefinition(
        code="OTHER_NUMBER",
        label="Other number",
        token_label="OTHER_NUMBER",
        group="number",
        default_personal=True,
        hint="Announcement numbers, contract / project / tender / batch numbers, appraisal and audit report numbers, real estate certificate numbers, VINs; internal case numbers need a label or must appear side by side in brackets",
        palette=("E0F2FE", "075985"),
    ),
    FieldDefinition(
        code="TAX_ID",
        label="Tax ID",
        token_label="TAX_ID",
        group="number",
        retired=True,
        selectable=False,
        hint="No built-in pattern yet; pick a similar ID rule from the extensions",
        palette=("FFE5D9", "965844"),
    ),
    FieldDefinition(
        code="CASE_NUMBER",
        label="Case number",
        token_label="CASE_NUMBER",
        group="number",
        default_personal=True,
        hint="Chinese court case numbers (including 〔〕 brackets and the older numbering style) and arbitration case numbers",
        palette=("F3E8FF", "7E22CE"),
    ),
    FieldDefinition(
        code="STOCK_CODE",
        label="Stock code",
        token_label="STOCK_CODE",
        group="number",
        default_personal=True,
        default_core=True,
        hint="A-shares (with .SH / .SZ / .BJ or a stock code label, checked against exchange code ranges), Hong Kong shares (.HK or an H-share code label), bond and convertible bond codes",
        palette=("DBEAFE", "1E40AF"),
    ),
    FieldDefinition(
        code="MONEY",
        label="Amount",
        token_label="AMOUNT",
        group="number",
        hint="RMB and foreign currency amounts (including European style €1.234,56), amounts in Chinese capital numerals (with numeric equivalents), ranges, unit prices and negative amounts; percentages, tonnage and similar values aren't amounts",
        palette=("FEF08A", "854D0E"),
    ),
    FieldDefinition(
        code="DATE",
        label="Date",
        token_label="DATE",
        group="geo_time",
        hint='Full dates (spaces and line breaks allowed), year and month, month and day, Chinese numerals, English dates, European 31.12.2026, compact dates (need context) and date-times; a bare year or "Q3" doesn\'t count',
        palette=("EDE9FE", "6D28D9"),
    ),
    FieldDefinition(
        code="TIME",
        label="Time",
        token_label="TIME",
        group="geo_time",
        hint="HH:mm, HH:mm:ss, Chinese clock times and time ranges; needs time context, scores and durations don't count",
        palette=("DFF9F2", "15803D"),
    ),
    FieldDefinition(
        code="IP",
        label="IP",
        token_label="IP",
        group="extension",
        hint="Only IPv4 / IPv6 addresses with IP, host or network context that pass address validation",
        palette=("E5E7FF", "3730A3"),
    ),
    FieldDefinition(
        code="LICENSE_PLATE",
        label="License plate",
        token_label="PLATE",
        group="extension",
        extension=True,
        default_personal=True,
        hint="Standard plates need a plate context; new-energy plates have a distinctive format and are found directly",
        palette=("DCFCE7", "166534"),
    ),
    FieldDefinition(
        code="WECHAT",
        label="WeChat ID",
        token_label="WECHAT",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="Active once the WeChat ID pattern is selected",
        palette=("DFF6E4", "14532D"),
    ),
    FieldDefinition(
        code="POSTAL_CODE",
        label="Postal code",
        token_label="POSTCODE",
        group="geo_time",
        extension=True,
        default_personal=True,
        hint="Chinese postal codes need a postal code context; UK and Canadian postcodes are found by format; US ZIP codes need a state abbreviation or ZIP label",
        palette=("F5EBE0", "78350F"),
    ),
    FieldDefinition(
        code="QQ",
        label="QQ number",
        token_label="QQ",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="Active once the QQ number pattern is selected",
        palette=("E5F0FF", "1D3557"),
    ),
    FieldDefinition(
        code="MAC",
        label="MAC address",
        token_label="MAC",
        group="extension",
        extension=True,
        hint="MAC addresses with six hexadecimal bytes and consistent separators",
        palette=("E1F0FB", "1E3A8A"),
    ),
    FieldDefinition(
        code="URL",
        label="URL",
        token_label="URL",
        group="extension",
        extension=True,
        hint="URLs starting with http(s):// or www. (including ones split across lines); bare domains aren't matched",
        palette=("F0E6FF", "581C87"),
    ),
    FieldDefinition(
        code="IMEI",
        label="IMEI",
        token_label="IMEI",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="Active once the IMEI pattern is selected",
        palette=("E8EAF6", "312E81"),
    ),
    FieldDefinition(
        code="ACCOUNT",
        label="Account",
        token_label="ACCOUNT",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="Active once the account / username pattern is selected",
        palette=("DDF4F1", "115E59"),
    ),
    FieldDefinition(
        code="OTHER",
        label="Other",
        token_label="OTHER",
        group="extension",
        extension=True,
        retired=True,
        selectable=False,
        hint="Train numbers, UUIDs, paths and similar; higher risk of false matches",
        palette=("E9E9EC", "52525B"),
    ),
    FieldDefinition(
        code="EMPTY_FIELD",
        label="Blank field",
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

# Historical files can contain Chinese placeholders created before the global
# label migration. Recognize only known labels, without exposing them in the UI
# or generating new Chinese tokens.
LEGACY_TOKEN_LABELS: frozenset[str] = frozenset({
    "人名", "组织机构全称", "机构", "组织机构简称", "机构简称", "项目名称",
    "称谓", "职位", "文件名称", "法律法规", "政策文件", "地址", "电话",
    "邮箱", "身份证号", "银行账号", "统一社会信用代码", "律师执业证编号",
    "政策文件编号", "其他编号", "税务编号", "案号", "证券代码", "金额",
    "日期", "时间", "车牌", "微信号", "邮编", "QQ号", "MAC地址", "网址",
    "账号", "其他", "待填字段",
})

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
        {"id": "SEAL.circle", "label": "Round official seal", "example": "Company seals & special stamps (red or black-and-white scans)"},
        {"id": "SEAL.oval", "label": "Oval seal", "example": "Contract seals, invoice stamps & finance seals"},
        {"id": "SEAL.square", "label": "Square chop", "example": "Legal-representative & personal name chops"},
        {"id": "SEAL.edge", "label": "Cross-page seal", "example": "Anti-tamper perforation seal across page edges"},
    ),
    "SIGNATURE": (
        {"id": "SIGNATURE.cursive", "label": "Signing-block handwritten signature", "example": "Cursive signatures of representatives & parties"},
        {"id": "SIGNATURE.blue_ink", "label": "Blue or black ink signature", "example": "Handwritten sign-offs on certificates, approvals & contracts"},
    ),
    "QRCODE": (
        {"id": "QRCODE.invoice", "label": "Invoice & receipt QR code", "example": "Verification QR code on electronic invoices"},
        {"id": "QRCODE.contract", "label": "Contract & notary verification QR code", "example": "E-signature, notary, and inspection report verification QR codes"},
    ),
    "LOGO": (
        {"id": "LOGO.header", "label": "Cross-page header / footer emblem", "example": "Repeating company logos and letterhead icons across multi-page documents"},
        {"id": "LOGO.corner", "label": "Corner standalone logo", "example": "Cover or top-corner company logo"},
    ),
}

REGION_TYPE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("Logo/图形", "Logo / graphic"),
    ("印章/签章", "Seal / stamp"),
    ("圆形公章", "Round official seal"),
    ("椭圆章", "Oval seal"),
    ("手写签名", "Handwritten signature"),
    ("二维码", "QR code / barcode"),
    ("人工框选", "Manual region"),
)

OFFICIAL_SEAL_LABELS: frozenset[str] = frozenset({"圆形公章", "椭圆印章", "椭圆章", "方形印章"})
ALL_SEAL_LABELS: frozenset[str] = OFFICIAL_SEAL_LABELS | {"骑缝章", "印章", "印章/签章"}


def merge_entity_type(entity_type: str) -> str:
    return MERGED_ENTITY_TYPES.get(entity_type, entity_type)
