from __future__ import annotations

import functools
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from ...domain.field_registry import (
    BUILTIN_HINTS,
    DEFAULT_PERSONAL_ENTITY_TYPES,
    DISPLAY_LABELS,
    EXTRA_ENTITY_LABELS,
    FIELD_GROUPS,
    MERGED_ENTITY_TYPES,
    REGION_SUBTYPES,
    REGION_TYPE_OPTIONS,
    RETIRED_ENTITY_TYPES,
    SELECTABLE_ENTITY_TYPES,
    TYPE_GROUPS,
)

# Patterns adapted from any-rule (MIT):
# https://github.com/any86/any-rule
# https://any-rule.vercel.app/
# Validation anchors (^/$) were removed so they can scan documents.

from ...core.config import is_global_region

ANY_RULE_SOURCE = {
    "name": "any-rule regex collection" if is_global_region() else "正则大全",
    "url": "https://any-rule.vercel.app/",
    "repo": "https://github.com/any86/any-rule",
}

# Only precision-oriented variants remain user-selectable.  The original
# any-rule catalog is still compiled for attribution and compatibility, but
# broad recognizers (bare domains, arbitrary digit strings, generic names,
# usernames, paths, hashes, and similar patterns) cannot be activated.
HIGH_CONFIDENCE_RULE_IDS = frozenset(
    {
        "uscc-strict",
        "email-std",
        "email-cn",
        "date-strict",
        "date-zh-year-month",
        "date-zh-month-day",
        "time-24",
    }
)


def _entry(
    rule_id: str,
    title: str,
    entity_type: str,
    pattern: str,
    *,
    examples: tuple[str, ...] = (),
    broad: bool = False,
    keywords: str = "",
    flags: int = 0,
    source: str = "any-rule",
    confidence: float | None = None,
) -> dict[str, object]:
    return {
        "id": rule_id,
        "title": title,
        "entity_type": entity_type,
        "pattern": pattern,
        "examples": examples,
        "broad": broad,
        "keywords": keywords,
        "flags": flags,
        "source": source,
        "confidence": 0.55 if confidence is None and broad else (0.8 if confidence is None else confidence),
    }


CATALOG: tuple[dict[str, object], ...] = (
    _entry("imei", "手机机身码(IMEI)", "IMEI", r"(?<!\d)\d{15,17}(?!\d)", examples=("123456789012345",), broad=True, keywords="imei 机身码"),
    _entry(
        "url-with-port",
        "必须带端口号的网址(或ip)",
        "URL",
        r"(?<![\w.-])(?:(?:ht|f)tps?://)?[\w-]+(?:\.[\w-]+)+:\d{1,5}(?:/[A-Za-z0-9._~%!$&()*+=:@/?#-]*)?",
        examples=("https://www.qq.com:8080/path?q=1", "127.0.0.1:5050"),
    ),
    _entry(
        "url",
        "网址(URL)",
        "URL",
        r"(?<![A-Za-z0-9.-])(?:(?:(?:ht|f)tps?)://)?(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[a-z]{2,6}/?",
        examples=("www.qq.com", "https://vuejs.org/v2/api/"),
        broad=True,
        keywords="url 网址 链接 http https",
        flags=re.I,
    ),
    _entry(
        "uscc-strict",
        "统一社会信用代码",
        "SOCIAL_CREDIT_CODE",
        r"(?<![0-9A-HJ-NPQRTUWXY])[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}(?![0-9A-HJ-NPQRTUWXY])",
        examples=("91230184MA1BUFLT44",),
        keywords="信用代码 18位",
        flags=re.I,
    ),
    _entry(
        "uscc-loose",
        "统一社会信用代码(宽松 15/18/20 位)",
        "SOCIAL_CREDIT_CODE",
        r"(?<![0-9A-Za-z])(?:[0-9A-Za-z]{15}|[0-9A-Za-z]{18}|[0-9A-Za-z]{20})(?![0-9A-Za-z])",
        examples=("91110108772551611J",),
        broad=True,
        keywords="信用代码 宽松",
    ),
    _entry("thunder", "迅雷链接", "OTHER", r"thunderx?://[a-zA-Z\d]+=", examples=("thunder://QUEsICdtYWduZXQ6P3h0PXVybjpidGloOg==",), keywords="迅雷 thunder"),
    _entry("ed2k", "ed2k链接", "OTHER", r"ed2k://\|file\|.+?\|/", examples=("ed2k://|file|demo.mp4|2501554832|C0B93E0879C6071C|/",), keywords="ed2k"),
    _entry("magnet", "磁力链接", "OTHER", r"magnet:\?xt=urn:btih:[0-9a-fA-F]{40,}\S*", examples=("magnet:?xt=urn:btih:40A89A6F4FB1498A98087109D012A9A851FBE0FC",), keywords="磁力 magnet"),
    _entry(
        "subnet-mask",
        "子网掩码",
        "OTHER",
        r"(?:254|252|248|240|224|192|128)\.0\.0\.0|255\.(?:254|252|248|240|224|192|128|0)\.0\.0|255\.255\.(?:254|252|248|240|224|192|128|0)\.0|255\.255\.255\.(?:255|254|252|248|240|224|192|128|0)",
        examples=("255.255.255.0",),
        keywords="子网掩码 mask",
    ),
    _entry("linux-hidden", 'linux"隐藏文件"路径', "OTHER", r"(?<![\w./-])/(?:[^/\s]+/)*\.[^/\s]*", examples=("/root/.gitignore",), broad=True, keywords="linux 隐藏 路径"),
    _entry("linux-dir", "linux文件夹路径", "OTHER", r"(?<![\w./-])/(?:[^/\s]+/)+", examples=("/usr/ad/dd/",), broad=True, keywords="linux 文件夹 路径"),
    _entry("linux-file", "linux文件路径", "OTHER", r"(?<![\w./-])/(?:[^/\s]+/)+[^/\s]+", examples=("/root/b.ts",), broad=True, keywords="linux 文件 路径"),
    _entry("win-dir", 'window"文件夹"路径', "OTHER", r"[a-zA-Z]:\\(?:\w+\\)*\w*", examples=("C:\\Users\\Administrator\\Desktop",), keywords="windows 文件夹 路径"),
    _entry("win-file", 'window下"文件"路径', "OTHER", r"[a-zA-Z]:\\(?:\w+\\)*\w+\.\w+", examples=("C:\\Users\\Administrator\\Desktop\\qq.link",), keywords="windows 文件 路径"),
    _entry("stock-a", "股票代码(A股)", "OTHER", r"(?:s[hz]|S[HZ])(?:000\d{3}|002\d{3}|300\d{3}|600\d{3}|60\d{4})", examples=("sz000858", "SH600600"), keywords="股票 证券"),
    _entry("html-comment", "html注释", "OTHER", r"<!--[\s\S]*?-->", examples=("<!--demo-->",), keywords="html 注释"),
    _entry("md5", "md5格式(32位)", "OTHER", r"(?<![0-9a-fA-F])[a-fA-F0-9]{32}(?![0-9a-fA-F])", examples=("21fe181c5bfc16306a6828c1f7b762e8",), broad=True, keywords="md5 hash"),
    _entry("uuid", "GUID/UUID", "OTHER", r"(?i)(?<![0-9a-f])[a-f\d]{8}-(?:[a-f\d]{4}-){3}[a-f\d]{12}(?![0-9a-f])", examples=("e155518c-ca1b-443c-9be9-fe90fdab7345",), keywords="guid uuid"),
    _entry("version", "版本号 X.Y.Z", "OTHER", r"(?<!\d)\d+(?:\.\d+){2}(?!\d)", examples=("16.3.10",), broad=True, keywords="版本 version"),
    _entry("video-url", "视频链接地址", "URL", r"https?://(?:[^\s/]+/)+[^\s/]+\.(?:swf|avi|flv|mpg|rm|mov|wav|asf|3gp|mkv|rmvb|mp4)", examples=("http://www.abc.com/video/wc.avi",), keywords="视频 video mp4", flags=re.I),
    _entry("image-url", "图片链接地址", "URL", r"https?://(?:[^\s/]+/)+[^\s/]+\.(?:gif|png|jpg|jpeg|webp|svg|psd|bmp|tif)", examples=("https://www.abc.com/logo.png",), keywords="图片 image png jpg", flags=re.I),
    _entry("time-24", "24小时制时间（HH:mm:ss）", "TIME", r"(?<!\d)(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?!\d)", examples=("23:34:55",), keywords="时间 24小时"),
    _entry("time-12", "12小时制时间（hh:mm:ss）", "TIME", r"(?<!\d)(?:1[0-2]|0?[1-9]):[0-5]\d:[0-5]\d(?!\d)", examples=("11:34:55",), broad=True, keywords="时间 12小时"),
    _entry("base64-data", "base64格式", "OTHER", r"data:(?:[a-z]+/[a-z0-9-+.]+(?:;[a-z-]+=[a-z0-9-]+)?)?(?:;base64)?,[a-z0-9!$&',()*+;=\-._~:@/?%\s]+", examples=("data:image/gif;base64,xxxx==",), broad=True, keywords="base64", flags=re.I),
    _entry("money-signed", "数字/货币金额（负数、千分位）", "MONEY", r"-?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?", examples=("12,345,678.90",), keywords="金额 千分位"),
    _entry("bank-card", "银行卡号（10到30位）", "BANK_ACCOUNT", r"(?<!\d)[1-9]\d{9,29}(?!\d)", examples=("6222026006705354217",), broad=True, keywords="银行卡 卡号"),
    _entry("cn-name", "中文姓名", "PERSON", r"(?:[\u4e00-\u9fa5·]{2,4})", examples=("葛二蛋", "凯文·杜兰特"), broad=True, keywords="中文名 姓名"),
    _entry("en-name", "英文姓名", "PERSON", r"(?<![A-Za-z])[A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3}(?![A-Za-z])", examples=("Kevin Wayne Durant",), broad=True, keywords="英文名 name"),
    _entry(
        "plate-new-energy",
        "车牌号(新能源)",
        "LICENSE_PLATE",
        r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-HJ-NP-Z](?:[DF](?![IO])[A-Za-z0-9](?![IO])\d{4}|\d{5}[DF])",
        examples=("京AD92035", "甘G23459F"),
        keywords="车牌 新能源",
    ),
    _entry(
        "plate-normal",
        "车牌号(非新能源)",
        "LICENSE_PLATE",
        r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4}[A-HJ-NP-Z0-9挂学警港澳]",
        examples=("京A00599", "黑D23908"),
        keywords="车牌",
    ),
    _entry(
        "plate-all",
        "车牌号(新能源+非新能源)",
        "LICENSE_PLATE",
        r"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,5}[A-HJ-NP-Z0-9挂学警港澳]",
        examples=("京A12345D", "京A00599"),
        keywords="车牌 综合",
    ),
    _entry(
        "mobile-strict",
        "手机号(中国,严谨)",
        "PHONE",
        r"(?:(?:\+|00)86)?1(?:3\d|4[5-79]|5[0-35-9]|6[5-7]|7[0-8]|8\d|9[01256789])\d{8}",
        examples=("+8617888829981", "19119255642"),
        keywords="手机 严谨 86",
    ),
    _entry(
        "mobile-loose",
        "手机号(中国,宽松)",
        "PHONE",
        r"(?:(?:\+|00)86)?1[3-9]\d{9}",
        examples=("008618311006933",),
        keywords="手机 宽松 86",
    ),
    _entry(
        "mobile-loosest",
        "手机号(中国,最宽松)",
        "PHONE",
        r"(?:(?:\+|00)86)?1\d{10}",
        examples=("19119255642",),
        broad=True,
        keywords="手机 最宽松",
    ),
    _entry(
        "date-loose",
        "日期(宽松)",
        "DATE",
        r"(?<!\d)\d{1,4}([-/.])(?:1[0-2]|0?[1-9])\1(?:0?[1-9]|[12]\d|30|31)(?!\d)",
        examples=("1990-12-12", "2020/1/1"),
        broad=True,
        keywords="日期 宽松",
    ),
    _entry(
        "date-strict",
        "日期(严谨,支持闰年)",
        "DATE",
        r"(?<!\d)(?:(?:(?:[1-9]\d{3})-(?:(?:0[13578]|1[02])-(?:0[1-9]|[12]\d|3[01])|(?:0[469]|11)-(?:0[1-9]|[12]\d|30)|02-(?:0[1-9]|1\d|2[0-8])))|(?:(?:(?:\d{2}(?:0[48]|[2468][048]|[13579][26]))|(?:(?:0[48]|[2468][048]|[3579][26])00))-02-29))(?!\d)",
        examples=("1990-12-12", "2000-02-29"),
        keywords="日期 闰年",
    ),
    _entry(
        "cn-province",
        "中国省",
        "LOCATION",
        r"浙江|上海|北京|天津|重庆|黑龙江|吉林|辽宁|内蒙古|河北|新疆|甘肃|青海|陕西|宁夏|河南|山东|山西|安徽|湖北|湖南|江苏|四川|贵州|云南|广西|西藏|江西|广东|福建|台湾|海南|香港|澳门",
        examples=("浙江", "台湾"),
        broad=True,
        keywords="省份 省市",
    ),
    _entry(
        "datetime-moment",
        "可解析时间 YYYYMMDD HH:mm:ss",
        "DATE",
        r"(?<!\d)\d{4}([/:\-\s])(?:1[0-2]|0?[1-9])\1(?:0?[1-9]|[12]\d|30|31) (?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?!\d)",
        examples=("2020-01-01 00:00:00", "2020/01/01 23:59:59"),
        keywords="日期时间 datetime",
    ),
    _entry(
        "email-std",
        "email(邮箱)",
        "EMAIL",
        r'(?:(?<![^<>()[\]\\,;:\s@"])[^<>()[\]\\.,;:\s@"]+(?:\.[^<>()[\]\\.,;:\s@"]+)*|".+")@(?:\[\d{1,3}(?:\.\d{1,3}){3}\]|(?:[a-zA-Z\-0-9]+\.)+[a-zA-Z]{2,})',
        examples=("90203918@qq.com",),
        keywords="邮箱 email",
    ),
    _entry(
        "tel-landline",
        "座机电话(国内)",
        "PHONE",
        r"(?<!\d)(?:(?:\d{3}-)?\d{8}|(?:\d{4}-)?\d{7,8})(?:-\d+)?(?!\d)",
        examples=("0936-4211235", "010-12345678-1234"),
        broad=True,
        keywords="座机 固话 tel",
    ),
    _entry("id-15", "身份证号(1代,15位)", "ID_CARD", r"(?<!\d)[1-9]\d{7}(?:0\d|10|11|12)(?:0[1-9]|[12]\d|30|31)\d{3}(?!\d)", examples=("123456991010193",), keywords="身份证 15"),
    _entry("id-18", "身份证号(2代,18位)", "ID_CARD", r"(?<!\d)[1-9]\d{5}(?:18|19|20)\d{2}(?:0[1-9]|10|11|12)(?:0[1-9]|[12]\d|30|31)\d{3}[\dXx](?!\d)", examples=("12345619991205131x",), keywords="身份证 18"),
    _entry(
        "id-15-18",
        "身份证号(1/2代)",
        "ID_CARD",
        r"(?<!\d)\d{6}(?:(?:(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|30|31)\d{3}[\dXx])|(?:\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|30|31)\d{3}))(?!\d)",
        examples=("622223199912051311", "123456991010193"),
        keywords="身份证 15 18",
    ),
    _entry(
        "passport",
        "护照（含港澳）",
        "ID_CARD",
        r"(?<![A-Za-z0-9])(?:[EeKkGgDdSsPpHh]\d{8}|(?:[Ee][a-fA-F]|[DdSsPp][Ee]|[Kk][Jj]|[Mm][Aa]|1[45])\d{7})(?![A-Za-z0-9])",
        examples=("s28233515", "MA1234567"),
        keywords="护照 港澳",
    ),
    _entry("account-legal", "帐号(字母开头5-16位)", "ACCOUNT", r"(?<![A-Za-z0-9_])[a-zA-Z]\w{4,15}(?![A-Za-z0-9_])", examples=("justin1989",), broad=True, keywords="账号 用户名"),
    _entry("html-tag", "html标签", "OTHER", r"<(\w+)[^>]*>", examples=('<div id="app">', "<br>"), broad=True, keywords="html 标签"),
    _entry("qq", "QQ号", "QQ", r"(?<!\d)[1-9]\d{4,10}(?!\d)", examples=("903013545",), broad=True, keywords="qq 号"),
    _entry("ipv4-port", "ip-v4[:端口]", "IP", r"(?<!\d)(?:(?:\d|[1-9]\d|1\d\d|2[0-4]\d|25[0-5])\.){3}(?:\d|[1-9]\d|1\d\d|2[0-4]\d|25[0-5])(?::(?:[0-9]|[1-9]\d{1,3}|[1-5]\d{4}|6[0-4]\d{3}|65[0-4]\d{2}|655[0-2]\d|6553[0-5]))?(?!\d)", examples=("172.16.0.0:8080",), keywords="ipv4 端口"),
    _entry(
        "ipv6-port",
        "ip-v6[:端口]",
        "IP",
        r"(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}|\[(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}\](?::\d{1,5})?",
        examples=("2031:0000:130f:0000:0000:09c0:876a:130b",),
        keywords="ipv6",
        flags=re.I,
    ),
    _entry("hex-color", "16进制颜色", "OTHER", r"#(?:[a-fA-F0-9]{8}|[a-fA-F0-9]{6}|[a-fA-F0-9]{4}|[a-fA-F0-9]{3})\b", examples=("#fe9de8", "#f00"), broad=True, keywords="颜色 hex color"),
    _entry("wechat", "微信号", "WECHAT", r"(?<![A-Za-z0-9_-])[a-zA-Z][-_a-zA-Z0-9]{5,19}(?![A-Za-z0-9_-])", examples=("github666",), broad=True, keywords="微信 wx wechat"),
    _entry("postal-cn", "邮政编码(中国)", "POSTAL_CODE", r"(?<!\d)(?:0[1-7]|1[0-356]|2[0-7]|3[0-6]|4[0-7]|5[1-7]|6[1-7]|7[0-5]|8[013-6])\d{4}(?!\d)", examples=("734500", "100101"), keywords="邮编 邮政"),
    _entry("java-package", "java包名", "OTHER", r"(?<![A-Za-z0-9._])[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*){2,}(?![A-Za-z0-9._])", examples=("com.bbb.name",), keywords="java package"),
    _entry("mac-addr", "mac地址", "MAC", r"(?:[a-f0-9]{2}[:\-]){5}[a-f0-9]{2}", examples=("38:f9:d3:4b:f5:51", "00-0C-29-CA-E4-66"), keywords="mac 网卡", flags=re.I),
    _entry("id-hk", "香港身份证", "ID_CARD", r"(?<![A-Za-z0-9])[a-zA-Z]\d{6}\([\dA]\)", examples=("K034169(1)",), keywords="香港 身份证"),
    _entry("id-mo", "澳门身份证", "ID_CARD", r"(?<!\d)[157]\d{6}\(\d\)", examples=("5686611(1)",), keywords="澳门 身份证"),
    _entry("id-tw", "台湾身份证", "ID_CARD", r"(?<![A-Za-z0-9])[A-Za-z]\d{9}(?![A-Za-z0-9])", examples=("U193683453",), keywords="台湾 身份证"),
    _entry("email-cn", "email(支持中文邮箱)", "EMAIL", r"(?<![A-Za-z0-9\u4e00-\u9fa5])[A-Za-z0-9\u4e00-\u9fa5]+@[a-zA-Z0-9_-]+(?:\.[a-zA-Z0-9_-]+)+", examples=("啦啦啦@126.com",), keywords="中文邮箱"),
    _entry("domain", "域名(不含协议)", "URL", r"(?<![A-Za-z0-9.-])(?:[0-9a-zA-Z-]{1,63}\.)+[a-zA-Z]{2,}(?![A-Za-z0-9.-])", examples=("baidu.com", "api.baidu.com"), broad=True, keywords="域名 domain"),
    _entry("military-id", "军官/士兵证", "ID_CARD", r"[\u4E00-\u9FA5]字第[0-9a-zA-Z]{4,8}号?", examples=("军字第2001988号",), keywords="军官证 士兵证"),
    _entry("hukou", "户口簿", "ID_CARD", r"(?<!\d)(?:\d{15}|\d{17}[\dXx])(?!\d)", examples=("441421999707223115",), broad=True, keywords="户口 户籍"),
    _entry("train-no", "火车车次", "OTHER", r"(?<![A-Za-z0-9])[GCDZTSPKXLY1-9]\d{1,4}(?!\d)", examples=("G1868", "D102"), broad=True, keywords="火车 高铁 车次"),
    _entry(
        "date-zh-year-month",
        "中文年月（可无日）",
        "DATE",
        r"(?<!\d)\d{4}年\d{1,2}月(?!\d)",
        examples=("2026年5月",),
        keywords="年月 中文日期",
        source="builtin-extra",
        confidence=0.8,
    ),
    _entry(
        "date-zh-month-day",
        "中文月日",
        "DATE",
        r"(?<!\d)\d{1,2}月\d{1,2}日",
        examples=("5月1日",),
        keywords="月日 中文日期",
        source="builtin-extra",
        confidence=0.8,
    ),
    _entry("exam-score", "考卷分数(0-150,可.5)", "OTHER", r"^(?:150|(?:\d|[1-9]\d|1[0-4]\d)(?:\.5)?)$", examples=("100.5", "150"), broad=True, keywords="分数 考卷"),
    _entry("zh-chars", "中文/汉字", "OTHER", r"^[\u4e00-\u9fff]+$", examples=("正则",), broad=True, keywords="汉字 中文"),
    _entry("decimal-sci", "小数(支持科学计数)", "OTHER", r"^[+-]?(?:\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|\.\d+(?:[eE][+-]?\d+)?)$", examples=("0.09", "4E+4"), broad=True, keywords="小数 科学计数"),
    _entry("digits-only", "只包含数字", "OTHER", r"^\d+$", examples=("12345678",), broad=True, keywords="数字"),
    _entry("zh-punct", "中文汉字和中文标点", "OTHER", r"^[\u4e00-\u9fa5\u3002\uff1f\uff01\uff0c\u3001\uff1b\uff1a\u201c\u201d\u2018\u2019\uff08\uff09\u300a\u300b\u3008\u3009\u3010\u3011\u300e\u300f\u300c\u300d\ufe43\ufe44\u3014\u3015\u2026\u2014\uff5e\ufe4f\uffe5]+$", examples=("你好。",), broad=True, keywords="中文 标点"),
    _entry("alnum", "数字和字母组成", "OTHER", r"^[A-Za-z0-9]+$", examples=("haha233hi",), broad=True, keywords="字母 数字"),
    _entry("letters", "英文字母", "OTHER", r"^[a-zA-Z]+$", examples=("Russel",), broad=True, keywords="字母"),
    _entry("letters-lower", "小写英文字母", "OTHER", r"^[a-z]+$", examples=("russel",), broad=True, keywords="小写"),
    _entry("letters-upper", "大写英文字母", "OTHER", r"^[A-Z]+$", examples=("ABC",), broad=True, keywords="大写"),
    _entry("password-strong", "密码强度(大小写数字特殊字符)", "OTHER", r"^(?=\S{6,})(?=\S*\d)(?=\S*[A-Z])(?=\S*[a-z])(?=\S*[!@#$%^&*? ])\S+$", examples=("Kd@curry666",), broad=True, keywords="密码"),
    _entry("username", "用户名(4-16位字母数字_-)", "ACCOUNT", r"(?<![A-Za-z0-9_-])[\w-]{4,16}(?![A-Za-z0-9_-])", examples=("xiaohua_qq",), broad=True, keywords="用户名"),
    _entry("zh-and-digits", "中文和数字", "OTHER", r"^[\u4e00-\u9fff\d]+$", examples=("你好6啊",), broad=True, keywords="中文 数字"),
    _entry("no-letters", "不能包含字母", "OTHER", r"^[^A-Za-z]+$", examples=("你好6啊",), broad=True, keywords="不含字母"),
    _entry("repeat-chars", "连续重复的字符", "OTHER", r"(.)\1{2,}", examples=("我我我",), broad=True, keywords="重复"),
    _entry("alnum-mixed", "同时含数字和英文字母", "OTHER", r"^(?=.*[a-zA-Z])(?=.*\d).+$", examples=("a对1",), broad=True, keywords="字母 数字 混合"),
    _entry("password-3of4", "密码(大小写/数字/符号任3项)", "OTHER", r"^(?![a-zA-Z]+$)(?![A-Z0-9]+$)(?![A-Z\W_!@#$%^&*`~()\-+=]+$)(?![a-z0-9]+$)(?![a-z\W_!@#$%^&*`~()\-+=]+$)(?![0-9\W_!@#$%^&*`~()\-+=]+$)[a-zA-Z0-9\W_!@#$%^&*`~()\-+=]+", examples=("a1@",), broad=True, keywords="密码"),
    _entry("ascii-special", "ASCII特殊字符", "OTHER", r"[\x21-\x2F\x3A-\x40\x5B-\x60\x7B-\x7E]+", examples=("[", "^"), broad=True, keywords="特殊字符"),
    _entry("int-positive", "正整数", "OTHER", r"(?<!\d)\+?[1-9]\d*(?!\d)", examples=("1231",), broad=True, keywords="正整数"),
    _entry("int-negative", "负整数", "OTHER", r"(?<!\d)-\d+(?!\d)", examples=("-1231",), broad=True, keywords="负整数"),
    _entry("int-any", "整数", "OTHER", r"(?<!\d)(?:0|-?[1-9]\d*)(?!\d)", examples=("-1231", "0"), broad=True, keywords="整数"),
    _entry("float", "浮点数", "OTHER", r"(?<!\d)(?:-?[1-9]\d*\.\d+|-?0\.\d*[1-9]\d*|0\.0+)(?!\d)", examples=("1.23", "-1.01"), broad=True, keywords="浮点数"),
    _entry("float-strict", "浮点数(严格)", "OTHER", r"(?<!\d)(?:-?[1-9]\d*\.\d+|-?0\.\d*[1-9])(?!\d)", examples=("1.23",), broad=True, keywords="浮点数"),
)


_active_extra_ids: ContextVar[tuple[str, ...]] = ContextVar("extra_rule_ids", default=())


@dataclass(frozen=True)
class ExtraRule:
    id: str
    title: str
    entity_type: str
    pattern: re.Pattern[str]
    confidence: float
    broad: bool
    examples: tuple[str, ...]
    keywords: str
    source: str
    pattern_text: str


def _compile_catalog() -> dict[str, ExtraRule]:
    compiled: dict[str, ExtraRule] = {}
    for item in CATALOG:
        try:
            compiled[str(item["id"])] = ExtraRule(
                id=str(item["id"]),
                title=str(item["title"]),
                entity_type=str(item["entity_type"]),
                pattern=re.compile(str(item["pattern"]), int(item["flags"])),
                confidence=float(item["confidence"]),
                broad=bool(item["broad"]),
                examples=tuple(str(example) for example in item["examples"]),
                keywords=str(item["keywords"]),
                source=str(item["source"]),
                pattern_text=str(item["pattern"]),
            )
        except re.error:
            continue
    return compiled


COMPILED_RULES = _compile_catalog()


def normalize_extra_rule_ids(raw: object | None) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        values = [part.strip() for part in raw.split(",") if part.strip()]
    elif isinstance(raw, (list, tuple, set)):
        values = [str(item).strip() for item in raw if str(item).strip()]
    else:
        return ()
    return tuple(
        item
        for item in values
        if item in COMPILED_RULES and item in HIGH_CONFIDENCE_RULE_IDS
    )


def active_extra_rule_ids() -> tuple[str, ...]:
    return _active_extra_ids.get()


@contextmanager
def extra_rules_enabled(raw: object | None):
    token = _active_extra_ids.set(normalize_extra_rule_ids(raw))
    try:
        yield
    finally:
        _active_extra_ids.reset(token)


def iter_extra_rule_matches(text: str, extra_ids: object | None = None):
    selected = normalize_extra_rule_ids(extra_ids) if extra_ids is not None else active_extra_rule_ids()
    if not selected or not text:
        return
    for rule_id in selected:
        extra = COMPILED_RULES.get(rule_id)
        if extra is None:
            continue
        for match in extra.pattern.finditer(text):
            if match.group(0):
                yield extra, match


@functools.lru_cache(maxsize=1)
def _cached_catalog_payload() -> dict[str, object]:
    from .field_subtypes import catalog_subtypes

    return {
        "source": ANY_RULE_SOURCE,
        "groups": dict(FIELD_GROUPS),
        "default_entity_types": list(DEFAULT_PERSONAL_ENTITY_TYPES),
        "retired_entity_types": sorted(RETIRED_ENTITY_TYPES),
        "merged_entity_types": dict(MERGED_ENTITY_TYPES),
        "region_subtypes": {k: [dict(item) for item in v] for k, v in REGION_SUBTYPES.items()},
        "region_type_options": [list(item) for item in REGION_TYPE_OPTIONS],
        "types": [
            {
                "id": type_id,
                "label": DISPLAY_LABELS.get(type_id) or EXTRA_ENTITY_LABELS.get(type_id, type_id),
                "hint": BUILTIN_HINTS.get(type_id, ""),
                "extension": type_id in EXTRA_ENTITY_LABELS,
                "group": TYPE_GROUPS.get(type_id, "extension"),
                "default_enabled": type_id in DEFAULT_PERSONAL_ENTITY_TYPES,
                "subtypes": catalog_subtypes(type_id),
            }
            for type_id in SELECTABLE_ENTITY_TYPES
        ],
        # The selectable extension rules (strict dates, 中文年月 / 月日, HH:mm:ss, the two e-mail
        # variants, strict credit codes) are built into the base rules now; subtypes replace them.
        "rules": [],
    }


def catalog_payload() -> dict[str, object]:
    return _cached_catalog_payload()
