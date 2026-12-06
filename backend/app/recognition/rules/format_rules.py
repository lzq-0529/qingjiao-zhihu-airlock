"""Structured fields the base rules miss or cut short (docs/structured-fields-regex-design.md, phase 1).

Each detector is shape + validation + context. Spans are taken whole: currency prefixes,
unit-price suffixes, minus signs, telephone country codes and extensions belong to the value,
so the redactor's longest-span merge replaces the shorter pieces the base rules return.
Results carry the detector's subtype name in `subtype` (field_subtypes.classify maps it).
"""

from __future__ import annotations

import re
from datetime import date, datetime

from ...domain.models import EntityItem

SOURCE = "format-rule"
_HAN = r"\u4e00-\u9fff"
_NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"

# ---- telephone -------------------------------------------------------------------------
# A quantity word right after eleven digits makes them a count, not a phone number.
QUANTITY_AFTER = r"(?![件个元台套份次笔吨箱只张人位条项万])"
_MOBILE_PREFIXED = re.compile(
    rf"(?<![\d+])(?:(?:\+|00)86|86)[ \-]?1[3-9]\d(?:[ \-]?\d{{4}}){{2}}(?!\d){QUANTITY_AFTER}"
)
_EXTENSION = r"(?:[ \-]?(?:-|转|分机|ext\.?|x)[ ]?\d{1,6})"
_LANDLINE = re.compile(
    rf"(?<![\d（(])(?:[（(]0\d{{2,3}}[）)][ \-]?|0\d{{2,3}}[ \-])[1-9]\d{{6,7}}{_EXTENSION}?(?!\d)"
)
_INTERNATIONAL = re.compile(
    r"(?<![A-Za-z0-9+])\+(?!86)(?P<cc>\d{1,3})[ \-]?(?:\(\d{1,4}\)[ \-]?)?\d{1,4}(?:[ \-]?\d{2,4}){1,4}(?!\d)"
)

# ---- e-mail ------------------------------------------------------------------------------
_EMAIL_WRAPPED = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[ \t]*\r?\n[ \t]*[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
)

# ---- money -------------------------------------------------------------------------------
# PDF lines break inside 人民币 (不超过人民\n币15,000 万元).
_RMB = r"人[ \t]*(?:\r?\n[ \t]*)?民[ \t]*(?:\r?\n[ \t]*)?[币幣]"
_CURRENCY_PREFIX = (
    r"(?:U\.S\.[ \t]*\$|US[ \t]*\$|HK\$|NT\$|SG?\$|CA?\$|AU?\$|NZ\$|MX\$|R\$|"
    r"RMB|CNY|USD|HKD|EUR|GBP|JPY|SGD|AUD|CAD|CHF|NZD|SEK|NOK|DKK|INR|KRW|MXN|BRL|ZAR|AED|SAR|PLN|CZK|MOP|TWD|"
    rf"港[币幣]|港元|美元|欧元|歐元|英镑|英鎊|日元|澳门元|澳門元|新台[币幣]|{_RMB}|[¥￥$€£₹₩])"
)
# Hong Kong filings write 萬 / 億 (11.77萬億元).
_MAG = r"(?:万亿|萬億|亿|億|万|萬|千)"
# OCR wraps lines between 万 and 元 (人民币 23,120.00 万\n元).
_WRAP = r"[ \t]*(?:\r?\n[ \t]*)?"
# English magnitude suffixes: attached abbreviations ($1.5M, $50k, $100MM, $2B, $1.2bn, $50mn)
# or spaced unambiguous scale words ($8 million, €36 million, $100 MM, €100,5 Mio.).
# Spaced single-letter 'b'/'m' is intentionally disallowed so "$1.5M b." never swallows list item "b.".
_EN_MAG_WORD = r"(?i:thousand|million|billion|trillion)"
_EN_MAG = (
    rf"(?:(?:MM|bn|mn|Bn|Mn|BN|MN|[kKmMbBT])(?![A-Za-z0-9])"
    rf"|{_WRAP}(?:{_EN_MAG_WORD}|MM|bn|mn|Bn|Mn|BN|MN|Mio\.|Mrd\.)(?![A-Za-z]))"
)
_EN_ISO_TAIL = r"(?:[ \t]+(?:USD|EUR|GBP|CAD|AUD|NZD|CHF|JPY|HKD|SGD|CNY|RMB)(?![A-Za-z]))"
_EN_CURRENCY_WORD = (
    r"(?i:(?:U\.?S\.?[ \t]+|United[ \t]+States[ \t]+|Canadian[ \t]+|Australian[ \t]+|"
    r"Hong[ \t]+Kong[ \t]+|Singapore[ \t]+|New[ \t]+Zealand[ \t]+|Swiss[ \t]+|British[ \t]+|Japanese[ \t]+)?"
    r"(?:dollars?|euros?|pounds?[ \t]+sterling|francs?|yen|cents?))"
)
_MONEY_UNIT = rf"(?:{_MAG}{_WRAP})?(?:元|圆|美元|欧元|歐元|英镑|英鎊|日元|港元|港[币幣]|澳门元|澳門元)"
_PER_UNIT_ZH = r"[ \t]*(?:\r?\n[ \t]*)?(?:/|每)(?:小时|时|人|个|件|台|套|次|天|日|月|年|吨|平方米|平米|㎡|米|公斤|千克|份|页|字|股)"
_PER_UNIT_EN = (
    r"(?i:[ \t]*/[ \t]*(?:hr|hrs|hour|mo|mos|month|yr|yrs|year|annum|day|wk|week|qtr|quarter|"
    r"share|sh|unit|ton|tonne|kg|lb|lbs|sqft|sq\.?[ \t]*ft\.?|sf|m2|m²|acre|seat|user|license|"
    r"employee|person|page|word|item|piece|visit|session|mile|km)(?![A-Za-z])"
    r"|[ \t]+per[ \t]+(?:hour|month|year|annum|day|week|quarter|share|unit|ton|tonne|kilogram|"
    r"pound|square[ \t]+(?:foot|feet|meter|metre)|sq\.?[ \t]*ft\.?|acre|seat|user|license|"
    r"employee|person|head|page|item|piece|visit|transaction|call|diem)(?![A-Za-z]))"
)
_PER_UNIT = rf"(?:{_PER_UNIT_ZH}|{_PER_UNIT_EN})"
# A minus sign counts only where it cannot be a range dash (120万-150万元).
_NEG = r"(?:(?<![\d万萬亿億千元圆])-)?"
_RANGE_DASH = r"\s*(?:-|－|—|–|~|～|至|到)\s*"
_MONEY_RANGE = re.compile(
    rf"(?<![\d.,]){_CURRENCY_PREFIX}?[ ]?{_NUM}[ ]?{_MAG}?(?:元|圆)?{_RANGE_DASH}"
    rf"{_CURRENCY_PREFIX}?[ ]?{_NUM}[ ]?{_MONEY_UNIT}(?:[ ]?人民[币幣])?"
)
# English / international currency ranges: $120,000-$150,000, $100 - $250 million,
# $10 million to $20 million, USD 100,000 - 200,000, ¥1.2M-¥1.5M.
# With word connectors ("to"/"through"), require a right-side currency prefix or magnitude
# so prose like "pay $500 to 3 vendors" never swallows "to 3".
_MONEY_RANGE_EN = re.compile(
    rf"(?<![A-Za-z\d.,]){_NEG}{_CURRENCY_PREFIX}[ \t]?{_NUM}(?:{_EN_MAG})?{_EN_ISO_TAIL}?"
    rf"(?:"
    rf"[ \t]*(?:-|－|—|–|~|～)[ \t]*(?:{_CURRENCY_PREFIX}[ \t]?)?{_NUM}(?:{_EN_MAG})?{_EN_ISO_TAIL}?"
    rf"|[ \t]+(?i:to|through)[ \t]+(?:{_CURRENCY_PREFIX}[ \t]?{_NUM}(?:{_EN_MAG})?|{_NUM}{_EN_MAG}){_EN_ISO_TAIL}?"
    rf")(?:{_PER_UNIT})?(?!\d)"
)
_MONEY_PREFIXED = re.compile(
    rf"(?<![A-Za-z]){_NEG}{_CURRENCY_PREFIX}[ \t]?-?{_NUM}"
    rf"(?:{_EN_MAG}|{_WRAP}(?:{_MAG}(?:{_WRAP}(?:元|圆))?|元|圆))?"
    rf"{_EN_ISO_TAIL}?(?:{_PER_UNIT})?(?!\d)"
)
_MONEY_SUFFIXED = re.compile(
    rf"(?<![\d.,]){_NEG}{_NUM}{_WRAP}{_MONEY_UNIT}(?:[ ]?人民[币幣])?(?:{_PER_UNIT})?"
)
_MONEY_EN_WORD_SUFFIX = re.compile(
    rf"(?<![A-Za-z\d.,]){_NEG}{_NUM}(?:{_EN_MAG})?{_WRAP}{_EN_CURRENCY_WORD}(?![A-Za-z])(?:{_PER_UNIT})?"
)
# Written-out English legal/contract amounts, optionally paired with parenthetical figures:
# "Five Million United States Dollars ($5,000,000 USD)", "eighty million\ndollars ($80,000,000)".
# The first word must be a cardinal number (never a bare scale word like "thousand"/"million"),
# so vague phrases like "several thousand dollars" or "millions of dollars" never misfire.
_EN_CARDINAL_WORD = (
    r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
)
_EN_NUM_WORD = rf"(?:{_EN_CARDINAL_WORD}|hundred|thousand|million|billion|trillion)"
_EN_WRITTEN_CUR = (
    r"(?:(?:U\.?S\.?[ \t]+|United[ \t]+States[ \t]+|Canadian[ \t]+|Australian[ \t]+|"
    r"Hong[ \t]+Kong[ \t]+|Singapore[ \t]+|New[ \t]+Zealand[ \t]+|Swiss[ \t]+|British[ \t]+|Japanese[ \t]+)?"
    r"(?:dollars?|euros?|pounds?[ \t]+sterling|francs?|yen))"
)
_EN_WRITTEN_CENTS = rf"(?:[ \t]+and[ \t]+(?:\d{{1,2}}/100|{_EN_CARDINAL_WORD}(?:[ \t\-]+{_EN_CARDINAL_WORD}){{0,2}}[ \t]+cents?))"
_EN_PAIRED_PAREN = (
    rf"(?:{_WRAP}\([ \t]*(?:U\.?S\.?[ \t]*\$|US[ \t]*\$|HK\$|CA?\$|AU?\$|NZ\$|SG?\$|"
    rf"USD|EUR|GBP|CAD|AUD|CHF|JPY|[$€£¥])[ \t]*-?{_NUM}(?:{_EN_MAG})?{_EN_ISO_TAIL}?[ \t]*\))"
)
_MONEY_EN_WRITTEN = re.compile(
    rf"(?i:(?<![A-Za-z]){_EN_CARDINAL_WORD}"
    rf"(?:(?:[ \t\-]+(?:and[ \t]+)?|[ \t]*\r?\n[ \t]*){_EN_NUM_WORD}){{0,12}}"
    rf"(?:[ \t]+and[ \t]+\d{{1,2}}/100)?"
    rf"{_WRAP}{_EN_WRITTEN_CUR}"
    rf"(?:{_EN_WRITTEN_CENTS})?"
    rf"(?:[ \t]+only)?(?![A-Za-z]))"
    rf"(?:{_EN_PAIRED_PAREN})?"
)
# 30.6万吨 and 2000万名用户 are quantities.
_MONEY_BARE_WAN = re.compile(
    rf"(?<![\d.,]){_NUM}(?:万亿|萬億|亿|億|万|萬)(?![\d元圆美欧英日港澳人名户件台套辆股份次册字吨平千方米克斤头只亩座个张])(?!{_RANGE_DASH}\d)"
)
# Lower-case numerals need a magnitude (三千元, 五万元); 一元复始 and 二元结构 have none.
_MONEY_CN_LOWER = re.compile(
    r"(?<![〇零一二两三四五六七八九十百千万亿第单多几数])[一二两三四五六七八九十][〇零一二两三四五六七八九十百千万亿]*"
    r"(?<=[十百千万亿])(?:元|圆|块钱)(?![素宵旦首帅老代朝年])"
)
# 大写 amounts wrap lines: 拾亿陆仟捌佰贰拾陆万贰仟\n陆佰陆拾柒元壹角玖分.
_UPPER = (
    r"(?<![零壹贰叁肆伍陆柒捌玖拾佰仟万亿])[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]{2,}(?:[ \t]*\r?\n[ \t]*[零壹贰叁肆伍陆柒捌玖拾佰仟万亿]+)*[元圆]"
    r"(?:[零壹贰叁肆伍陆柒捌玖]角)?(?:[零壹贰叁肆伍陆柒捌玖]分)?[整正]?"
)
_MONEY_UPPER = re.compile(_UPPER)
# 大写 with its figures in brackets is one amount: 人民币肆仟……元整（¥48,763,200.00）.
_MONEY_UPPER_PAIR = re.compile(
    rf"(?:{_RMB}[ \t]*(?![:：]))?(?:[（(]?大写(?:金额)?[）)]?[:：]?[ \t]*)?{_UPPER}"
    rf"{_WRAP}[（(][ \t]*(?:小写(?:金额)?[:：]?)?[ \t]*[¥￥]?[ \t]*(?:小写(?:金额)?[:：]?)?[ \t]*{_NUM}[ \t]*(?:元)?[ \t]*[）)]"
)
_BANK_CARD = re.compile(r"(?<![\d\-])(?:62|4\d|5[1-5]|3[47])\d{2}(?:[ ]?\d{4}){2,3}(?:[ ]?\d{1,3})?(?![\d\-])")
_MONEY_CONTEXT = re.compile(
    r"金额|价款|价格|估值|融资|损失|收入|营收|标的|货款|费用|资金|投资|赔偿|罚款|注册资本|出资|支付|报价|成交|预算|"
    r"总价|单价|租金|工资|薪酬|奖金|贷款|借款|欠款|利润|净利|市值|对价|认购|募集"
)
# MSRA Recognizers-Text Chinese + English NumbersWithUnit: non-currency dimensions and non-money labels
# that disqualify a bare number from being interpreted as a monetary amount.
_NON_MONEY_UNIT_AFTER = re.compile(
    r"^[ \t]*(?:[%％‰‱]|(?:个)?百分点|倍|成|折|bp|BP|基点|"
    r"(?:[万萬亿億千百])?(?:股|份|手|张|只|支|吨|千克|公斤|克|毫克|斤|两|"
    r"平方米|平米|㎡|m2|m²|平方千米|平方公里|公顷|亩|米|厘米|毫米|千米|公里|立方米|立方|升|毫升|"
    r"GW|MW|kW|W|kWh|MWh|GWh|千瓦时|千瓦|兆瓦|吉瓦|千伏|伏|kV|V|Hz|赫兹|GB|MB|KB|TB|"
    r"人|人次|户|名|位|家|个|件|台|套|辆|艘|架|列|座|栋|幢|间|层|楼|室|号|处|项|条|款|目|节|章|篇|页|册|本|部|卷|"
    r"次|笔|批|批次|期|届|级|等|类|种|起|宗|案|例|年|岁|周岁|个月|月|周|星期|天|日|日历天|工作日|小时|时|分钟|分|秒|点|度|"
    r"(?i:(?:common[ \t]+|preferred[ \t]+|treasury[ \t]+)?shares?|stock|units?|options?|warrants?|bonds?|notes?|"
    r"percent|pct\.?|bps|basis[ \t]+points?|x|times|"
    r"sq\.?[ \t]*ft\.?|sqft|sf|square[ \t]+(?:feet|foot|meters?|metres?)|acres?|hectares?|"
    r"tons?|tonnes?|metric[ \t]+tons?|kg|kilograms?|lbs?|pounds?(?![ \t]+sterling)|ounces?|oz\.?|"
    r"miles?|km|kilometers?|meters?|metres?|feet|ft\.?|inches?|gallons?|barrels?|liters?|litres?|"
    r"employees?|staff|workers?|users?|customers?|clients?|members?|seats?|patients?|students?|stores?|locations?|properties|vehicles?|"
    r"(?:business[ \t]+|calendar[ \t]+)?days?|weeks?|months?|years?|quarters?|hours?|hrs?\.?|minutes?|mins?\.?|seconds?|secs?\.?|"
    r"pages?|copies|patents?|licenses?|contracts?|agreements?))"
    r"(?![A-Za-z]))"
)
_CURRENCY_UNIT_AFTER = re.compile(
    rf"^{_WRAP}(?:(?:{_MAG}{_WRAP})?(?:元|圆|美元|欧元|歐元|英镑|英鎊|日元|港元|港[币幣]|澳门元|澳門元)|{_EN_CURRENCY_WORD}(?![A-Za-z]))"
)
_NON_MONEY_LABEL_BEFORE = re.compile(
    r"(?:数量|件数|人数|户数|股数|股份(?:数量|总数|总额)?|总股本|无限售(?:条件股份)?|有限售(?:条件股份)?|高管锁定股|"
    r"持股(?:数量)?|配售(?:数量)?|发行(?:数量|股数)|面积|建筑面积|用地面积|容积率|绿化率|"
    r"比例|占比|税率|费率|利率|毛利率|净利率|收益率|资产负债率|增长(?:率)?|同比(?:增减)?|环比(?:增减)?|增减|"
    r"编号|代码|股票代码|证券代码|债券代码|公告编号|合同编号|电话|手机|传真|邮编|邮政编码|身份证|账号|卡号|信用代码|"
    r"(?i:(?<![A-Za-z])(?:(?:authorized|issued|outstanding|common|preferred|total)[ \t]+)?shares?|"
    r"number[ \t]+of|quantity|qty\.?|headcount|employees?|square[ \t]+feet|area|percentage|ratio|margin|yield|rate[ \t]+of|"
    r"section|sec\.?|article|art\.?|clause|paragraph|para\.?|exhibit|schedule|annex|appendix|item|note|chapter|part|table|figure|"
    r"rule|form|version|ver\.?|rev\.?|asc|fas|ias|ifrs|iso|page|line|suite|ste\.?|unit|floor|room|p\.?o\.?[ \t]*box|"
    r"zip(?:[ \t]+code)?|postal(?:[ \t]+code)?|tel(?:ephone)?|phone|fax|facsimile|ext\.?|"
    r"no\.?|number|id|code|account|acct\.?|routing|iban|ein|ssn|vat|duns|order|invoice|case|docket|patent|registration))"
    r"[ \t:：=#为是约不超过低于达]*$"
)
_MONEY_ACCOUNTING_DEC = re.compile(
    r"(?<![A-Za-z\d.,/_¥￥$€£\-])-?\d{1,3}(?:,\d{3})+\.\d{2}(?!\d|[.,]\d)"
)
_BARE_AMOUNT_NUM = re.compile(
    r"(?<![A-Za-z\d.,/_¥￥$€£\-])-?(?:\d{1,3}(?:,\d{3})+(?:\.\d{1,6})?|\d+\.\d{1,4}|[1-9]\d{2,11})(?!\d|[.,]\d)"
)
_MONEY_BARE_LEFT_CUE = re.compile(
    r"(?:(?:合同(?:总)?(?:金额|价款|总价|价格)|签约合同价|中标(?:总)?(?:金额|价)|涉案金额|标的(?:金额|额)|诉讼标的|执行标的|"
    r"出资(?:金额|额)|认缴(?:出资)?(?:金额|额)?|实缴(?:出资)?(?:金额|额)?|注册资本|实收资本|起售金额|认购金额|募集(?:资金)?(?:总额|金额|规模)?|"
    r"担保(?:总额|金额|余额|额度)|授信额度|存款额度|存款余额|贷款余额|借款(?:金额|本金)|贷款(?:金额|本金)|尚欠(?:本金|金额|货款|工程款)?|"
    r"应付(?:账款|金额|款项)|应收(?:账款|金额|款项)|预付(?:账款|款项)|其他应收款|其他应付款|"
    r"总资产|资产(?:总额|总计)|資產總額|负债(?:总额|合计)|流动负债(?:总额)?|银行贷款总额|净资产|股东权益(?:合计)?|所有者权益(?:合计)?|"
    r"营业(?:总)?收入|主营业务收入|营业(?:总)?成本|利润总额|净利润|归母净利润|现金流量净额|"
    r"不含税(?:金额|总价|价款)|含税(?:金额|总价|价款)|报销金额|付款金额|支付金额|收款金额|到账金额|"
    r"违约金|赔偿金|补偿金|保证金|押金|定金|诚意金|租金|月租|年租|服务费|咨询费|律师费|代理费|管理费|托管费|手续费|审计费|评估费|诉讼费|受理费|保全费|执行费|"
    r"税额|金额|价款|总价|单价|造价|报价|成交价|预算|本金|利息|罚息|罚款|余额|小计|合计|总计)"
    r"(?:[\r\n \t]*[（(][^）)\r\n]{1,15}[）)])?"
    r"[ \t]*(?:人民币|RMB|CNY)?[ \t]*(?:[为是:：=]|约|计|合计|共计|达|不超过|不低于|不少于|折合|[ \t\r\n]){1,4}"
    r"|(?i:(?<![A-Za-z])(?:purchase[ \t]+price|contract[ \t]+(?:price|value|amount)|"
    r"total[ \t]+(?:consideration|price|cost|amount|fees?|value|due|assets|liabilities|revenue|equity|debt)|"
    r"aggregate[ \t]+(?:purchase[ \t]+price|consideration|principal[ \t]+amount|amount|value)|"
    r"principal[ \t]+(?:amount|sum|balance)|base[ \t]+salary|annual[ \t]+salary|signing[ \t]+bonus|severance|"
    r"retainer|license[ \t]+fee|minimum[ \t]+royalty|royalty|monthly[ \t]+rent|annual[ \t]+rent|security[ \t]+deposit|"
    r"liquidated[ \t]+damages|credit[ \t]+limit|facility[ \t]+amount|loan[ \t]+amount|commitment[ \t]+amount|"
    r"net[ \t]+(?:income|revenue|sales|loss|profit|proceeds|worth)|gross[ \t]+(?:revenue|profit|proceeds)|"
    r"operating[ \t]+income|ebitda|subtotal|amount[ \t]+(?:due|payable|owed)|balance[ \t]+due|"
    r"settlement[ \t]+amount|invoice[ \t]+total|unit[ \t]+price|hourly[ \t]+rate)"
    r"(?:[ \t]*\([^)\r\n]{1,24}\))?[ \t]*(?:[:=]|[ \t]+(?:of|is|equals?))[ \t]*(?:approximately[ \t]+|up[ \t]+to[ \t]+)?))$"
)
_MONEY_VERB_LEFT_CUE = re.compile(
    r"(?:支付|垫付|偿还|归还|退还|返还|赔偿(?:原告|被告)?|补偿|罚没|追缴|给付|转账|汇款)"
    r"[ \t]*(?:人民币|RMB|CNY)?[ \t]*(?:约|计|合计|共计)?[ \t]*$"
)
_MONEY_BARE_RIGHT_CUE = re.compile(
    r"^[ \t]*[（(][ \t]*(?:存款额度|授信额度|存款余额|贷款余额|担保额度|含税|不含税|含增值税|不含增值税|税前|税后|大写|小写|暂定|预估|"
    r"(?i:in[ \t]+(?:thousands|millions|billions)[ \t]+of[ \t]+(?:dollars|euros|pounds)|(?:USD|EUR|GBP|CAD|AUD|CHF)[ \t]+only|net[ \t]+of[ \t]+tax|excl\.?[ \t]+VAT|incl\.?[ \t]+VAT))[ \t]*[）)]"
)
_TABLE_UNIT_HEADER = re.compile(
    r"单位[ \t]*[:：][ \t]*(?:人民币|美元|港元|港币)?[ \t]*(?:万亿|亿|千万|百万|万|千)?(?:元|美元|港元|港币)"
    r"|(?:合同金额|合同签订金额|已发生金额|出资金额|认缴出资额|实缴出资额|资产总计|資產總額|营业收入)"
    r"[\r\n \t]*[（(][ \t]*(?:单位[：:])?[ \t]*(?:人民币|亿元|万元|元|亿美元|万美元|美元|港元|港币)[ \t]*[）)]"
    r"|(?i:\([ \t]*(?:\$|€|£|USD|EUR|GBP|CAD|AUD|CHF)[ \t]+in[ \t]+(?:thousands|millions|billions)[ \t]*\)"
    r"|(?:amounts?|dollars?|euros?|pounds?)[ \t]+in[ \t]+(?:thousands|millions|billions)(?![A-Za-z]))"
)
_TABLE_MONEY_COL_HEADER = re.compile(
    r"(?:合同(?:总)?(?:金额|价款|总价|价格)|中标(?:总)?(?:金额|价)|涉案金额|标的(?:金额|额)|"
    r"出资(?:金额|额)|认缴(?:出资)?(?:金额|额)?|实缴(?:出资)?(?:金额|额)?|注册资本|实收资本|起售金额|认购金额|募集(?:资金)?(?:总额|金额|规模)?|"
    r"担保(?:总额|金额|余额|额度)|授信额度|存款额度|存款余额|贷款余额|借款(?:金额|本金)|贷款(?:金额|本金)|"
    r"应付(?:账款|金额|款项)|应收(?:账款|金额|款项)|预付(?:账款|款项)|其他应收款|其他应付款|"
    r"总资产|资产(?:总额|总计)|資產總額|负债(?:总额|合计)|流动负债(?:总额)?|银行贷款总额|净资产|股东权益(?:合计)?|所有者权益(?:合计)?|"
    r"营业(?:总)?收入|主营业务收入|营业(?:总)?成本|利润总额|净利润|归母净利润|现金流量净额|"
    r"不含税(?:金额|总价|价款)|含税(?:金额|总价|价款)|报销金额|付款金额|支付金额|收款金额|到账金额|"
    r"借方(?:金额|发生额)?|贷方(?:金额|发生额)?|本期发生额|上期发生额|期末余额|期初余额|账面(?:价值|原值|净值)|"
    r"违约金|赔偿金|补偿金|保证金|押金|定金|诚意金|租金|月租|年租|服务费|咨询费|律师费|代理费|管理费|托管费|手续费|审计费|评估费|税额|"
    r"金额|价款|总价|单价|造价|报价|成交价|预算|本金|利息|罚息|罚款|余额|薪资|工资|薪酬|月薪|年薪|奖金)"
    r"|[（(][ \t]*(?:单位[：:])?[ \t]*(?:人民币)?[ \t]*(?:亿元|万元|千元|元|亿美元|万美元|美元|港元|港币|\$|€|£|USD|EUR|GBP|CAD|AUD|CHF)[ \t]*[）)]"
    r"|(?i:^(?:amount|price|unitprice|total|subtotal|fee|fees|cost|costs|salary|basesalary|bonus|revenue|netincome|ebitda|"
    r"balance|payment|budget|valuation|credit|debit|tax|deposit|rent|principal|interest|damages|consideration|"
    r"purchaseprice|contractvalue|amountdue|balancedue|invoicetotal|usd|eur|gbp)$)"
)
_TABLE_NON_MONEY_COL_HEADER = re.compile(
    r"数量|件数|人数|户数|股数|股份|总股本|持股|配售|面积|容积率|绿化率|"
    r"比例|占比|税率|费率|利率|毛利率|净利率|收益率|负债率|增长|同比|环比|增减|"
    r"序号|编号|代码|电话|手机|传真|邮编|身份证|账号|卡号|信用代码|日期|时间|期限|天数|月数|年限|年龄|工龄|"
    r"(?i:^(?:qty|quantity|shares|count|units|area|sqft|rate|percent|%|ratio|margin|date|year|days|months|hours|no\.?|id|code|zip|phone|age|headcount)$)"
)
_CELL_BARE_AMOUNT = re.compile(
    r"^[ \t]*[¥￥$€£]?(?P<val>-?(?:\d{1,3}(?:,\d{3})+(?:\.\d{1,6})?|\d+\.\d{1,4}|[1-9]\d{1,11}))[ \t]*$"
)

# ---- dates -------------------------------------------------------------------------------
# PDF text puts spaces around 年月日 (2025 年10 月11 日), underlines in fill-in blanks, and wraps lines inside a date.
_GAP = r"[ \t_＿]*(?:\r?\n[ \t_＿]*)?"
_DATE_SPACED = re.compile(
    rf"(?<!\d)(?P<y>(?:19|20)\d{{2}}){_GAP}年{_GAP}(?P<m>\d{{1,2}}){_GAP}月"
    rf"(?:{_GAP}(?P<d>\d{{1,2}}){_GAP}[日号])?(?!\d)"
)
# 2025年1月-9月, 2025年1-9月 and 2025年9月末 are periods, not dates.
_PERIOD_AFTER = re.compile(rf"^{_RANGE_DASH}\d{{1,2}}{_GAP}月")
_DATE_HAO = re.compile(r"(?<!\d)(?P<y>(?:19|20)\d{2})年(?P<m>\d{1,2})月(?P<d>\d{1,2})[号日]")
_DATE_TWO_DIGIT_YEAR = re.compile(
    rf"(?<![\d年])(?P<y>\d{{2}}){_GAP}年{_GAP}(?P<m>\d{{1,2}}){_GAP}月{_GAP}(?P<d>\d{{1,2}}){_GAP}[日号]"
)
_DATE_COMPACT = re.compile(r"(?<![\dA-Za-z])(?P<y>(?:19|20)\d{2})(?P<m>0[1-9]|1[0-2])(?P<d>0[1-9]|[12]\d|3[01])(?![\dA-Za-z])")
_DATE_COMPACT_CONTEXT = re.compile(r"日期|时间|签订|签署|生效|出生|生日|截至|截止|于|自|至|期限|有效期|登记|成立|发证|批准")
_DATE_YEAR_MONTH = re.compile(r"(?<!\d)(?P<y>(?:19|20)\d{2})年(?P<m>\d{1,2})月(?![\d日号])")
_DATE_MONTH_DAY = re.compile(r"(?<![\d月])(?P<m>\d{1,2})月(?P<d>\d{1,2})[日号]")
_PERIODIC_BEFORE = re.compile(r"(?:每|逢|各)(?:年|月)?$")
# 年 right before a month-day belongs to a full date, unless it is a relative year (同年5月12日).
_RELATIVE_YEAR = ("同年", "当年", "次年", "去年", "今年", "本年", "翌年", "该年", "前年", "明年")
_MONTHS_EN = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?"
)
_MONTHS_EN_CASED = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
    r"JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER|"
    r"(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.?)"
)
_MONTH_MAP_EN = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_DATE_EN = re.compile(
    rf"(?<![A-Za-z])(?:{_MONTHS_EN}[ \t]+\d{{1,2}}(?:st|nd|rd|th)?,?[ \t]+(?:19|20)\d{{2}}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?[ \t]+{_MONTHS_EN},?[ \t]+(?:19|20)\d{{2}})(?![A-Za-z0-9])"
)
# Legal deed / contract ordinal dates: "27th day of November 2018", "20th day of December, 2007".
_DATE_EN_LEGAL = re.compile(
    rf"(?<![A-Za-z\d])(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[ \t]+day[ \t]+of[ \t]+(?P<m>{_MONTHS_EN}),?[ \t]+(?P<y>(?:19|20)\d{{2}})(?![A-Za-z0-9])",
    re.I,
)
# English Month + Year ("January 2020", "May 2026"); Title Case / ALL CAPS prevents lowercase modal "may".
_DATE_EN_YEAR_MONTH = re.compile(
    rf"(?<![A-Za-z]){_MONTHS_EN_CASED},?[ \t]+(?P<y>(?:19|20)\d{{2}})(?![A-Za-z0-9])"
)
_DATE_SLASH_DMY = re.compile(r"(?<![\d/])(?P<a>\d{1,2})/(?P<b>\d{1,2})/(?P<y>(?:19|20)\d{2})(?![\d/])")
_DATETIME_ISO = re.compile(
    r"(?<!\d)(?:19|20)\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])"
    r"(?:T|[ ])(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+\-](?:[01]\d|2[0-3]):?[0-5]\d)?(?!\d)"
)

# ---- clock times written in Chinese and English -----------------------------------------
_CN_NUM = "零〇一二两三四五六七八九十"
_DAYPART = r"(?:凌晨|清晨|早上|早晨|上午|中午|下午|傍晚|晚上|夜间|夜里)"
_CN_CLOCK = re.compile(
    rf"(?P<daypart>{_DAYPART})?(?P<hour>\d{{1,2}}|[{_CN_NUM}]{{1,3}})(?:点|时)"
    rf"(?P<rest>(?:\d{{1,2}}|[{_CN_NUM}]{{1,3}})分(?:(?:\d{{1,2}}|[{_CN_NUM}]{{1,3}})秒)?|半|整|一刻|三刻)?"
)
_CLOCK_CONTEXT = re.compile(r"时间|开庭|开会|会议|开始|截止|送达|签收|到达|出发|审理|庭审|集合|举行|召开|今天|明天|昨天|当天|次日|于")
_CLOCK_REJECT_AFTER = re.compile(r"^(?:建议|意见|要求|内容|原因|理由|做法|措施|共识|看法|考虑|说明|前提|前者|前述)")
# What follows a bare 三点 in chat makes it a time (三点开始, 五点前, 十点左右).
_CLOCK_ACCEPT_AFTER = re.compile(r"^(?:开始|开会|开庭|见面|见|到|前|以前|之前|左右|钟|集合|出发|结束|截止|准时|整)")
_EN_TZ = (
    r"(?:[ \t]+(?:EST|EDT|CST|CDT|MST|MDT|PST|PDT|UTC|GMT|CET|CEST|BST|IST|JST|HKT|SGT|ET|PT|CT|MT|"
    r"(?:Eastern|Pacific|Central|Mountain|Greenwich|Beijing)[ \t]+(?:(?:Standard|Daylight|Mean)[ \t]+)?[Tt]ime))?"
)
_EN_AMPM = r"(?:[ap]\.m\.|AM|PM|am|pm)(?![A-Za-z0-9])"
_EN_CLOCK_ONE = rf"(?:(?:1[0-2]|0?[1-9]):[0-5]\d(?::[0-5]\d)?[ \t]*{_EN_AMPM}|(?:1[0-2]|[1-9])[ \t]*{_EN_AMPM})"
_EN_CLOCK_RANGE = re.compile(
    rf"(?<![A-Za-z\d:]){_EN_CLOCK_ONE}{_EN_TZ}"
    rf"[ \t]*(?:-|－|—|–|~|(?i:to|through))[ \t]*"
    rf"{_EN_CLOCK_ONE}{_EN_TZ}"
)
_EN_CLOCK = re.compile(rf"(?<![A-Za-z\d:]){_EN_CLOCK_ONE}{_EN_TZ}")

# ---- case and document numbers -----------------------------------------------------------
_BR_OPEN, _BR_CLOSE = r"[（(〔［\[﹝]", r"[）)〕］\]﹞]"
_CASE_HEX_BRACKET = re.compile(
    rf"〔\s*\d{{4}}\s*〕\s*[{_HAN}]{{1,6}}\d{{0,4}}[{_HAN}]{{1,6}}\d{{1,8}}\s*号"
)
_ARBITRATION_CASE = re.compile(
    rf"(?<![{_HAN}])[{_HAN}]{{1,10}}仲(?:裁)?(?:案)?字\s*{_BR_OPEN}\s*\d{{4}}\s*{_BR_CLOSE}\s*第?\s*\d{{1,8}}\s*号"
)
_PROPERTY_CERT = re.compile(
    rf"[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼]\s*{_BR_OPEN}\s*\d{{4}}\s*{_BR_CLOSE}\s*"
    rf"[{_HAN}]{{0,12}}?不动产(?:权)?第\s*\d{{5,8}}\s*号"
)

# ---- securities codes --------------------------------------------------------------------
_STOCK_SUFFIX = re.compile(r"(?<![0-9A-Za-z])(?P<code>\d{6})\.(?P<ex>SH|SZ|BJ|SS)(?![A-Za-z])", re.I)
_STOCK_PREFIX = re.compile(r"(?<![0-9A-Za-z])(?P<ex>SH|SZ|BJ)\.?(?P<code>\d{6})(?!\d)", re.I)
_STOCK_HK = re.compile(r"(?<![0-9A-Za-z])(?:\d{4,5}\.HK|HK\.?\d{4,5})(?![A-Za-z0-9])", re.I)
_STOCK_LABELLED = re.compile(
    r"(?:证券代码|股票代码|A股代码|B股代码|代码|股份代码|公司代码)\s*[:：]?\s*(?P<code>\d{6})(?!\d)"
)
_STOCK_HK_LABELLED = re.compile(r"(?:H\s*股代码|港股代码|股份代[号號]|股票代[号號])\s*[:：]?\s*(?P<code>\d{4,5})(?!\d)")
_BOND_LABELLED = re.compile(r"(?:债券代码|转债代码|可转债代码|债券代號|基金代码)\s*[:：]?\s*(?P<code>\d{6})(?!\d)")

# ---- announcement, report and government document numbers ---------------------------------
_ANNOUNCEMENT_LABELLED = re.compile(
    r"(?:公\s*告\s*编\s*号|编\s*号)\s*[:：]\s*(?P<value>临?\s*\d{4}\s*[\-—–]?\s*临?\s*[\-—–]?\s*\d{1,4}\s*号?)(?![\dA-Za-z\-])"
)
_ANNOUNCEMENT_QUOTED = re.compile(r"[“\"](?P<value>临?\d{4}-\d{2,4})[”\"]号公告")
_REPORT_NUMBER = re.compile(
    rf"[{_HAN}]{{1,10}}(?:评报|评咨|评估|审计|审|验|鉴|估|阅|专|咨)字\s*{_BR_OPEN}\s*\d{{4}}\s*{_BR_CLOSE}\s*第?\s*[0-9A-Z]{{1,12}}{_GAP}号"
)
# Government document numbers: issuing code + 〔year〕 + serial + 号 (财税（2011）100号). Court case
# numbers put the year first and a court code after it, so they never match.
_DOC_NUMBER = re.compile(
    rf"(?<![{_HAN}])(?P<code>[{_HAN}]{{1,10}})\s*(?P<br>[〔［\[﹝]|[（(](?=\s*\d{{4}}\s*[）)]))\s*\d{{4}}\s*[〕］\]﹞）)]"
    rf"\s*第?\s*[1-9]\d{{0,6}}{_GAP}号"
)
# Prose before the issuing code: everything up to the last of these verbs goes, then any
# single-character connective at the start (本通知依据国办发〔2025〕1号 → 国办发〔2025〕1号).
_DOC_VERBS = re.compile(r"根据|依据|按照|参照|详见|获得|取得|收到|印发|执行|已经|通过|同意|批准|核准|下发|发布")
_DOC_LEADING = re.compile(r"^(?:已|经|见|以|于|的|和|及|与|并|由|按|依|据|即|系|为|在)+")

# ---- web addresses -----------------------------------------------------------------------
_URL_WWW = re.compile(
    r"(?<![A-Za-z0-9@./:])www\.[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?::\d{1,5})?(?:/[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?"
)
# A URL cut by a line break continues on the next line when that line starts with URL characters
# that cannot begin Chinese prose.
_URL_WRAPPED = re.compile(
    r"https?://[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]+\r?\n[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*[./][A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*"
)
_URL_TRAILING = ".,;:!?)]}'"

# ---- a second number after a landline (0571-87003331、87902574) --------------------------
_PHONE_FOLLOWERS = re.compile(r"(?<!\d)0\d{2,3}-\d{7,8}(?P<rest>(?:[、/]\s*[2-9]\d{6,7}(?!\d))+)")

# ---- internal file numbers (3M20231267, M2026HF0121, JBM2026HZ0002) ---------------------
_INTERNAL_NUMBER = re.compile(
    r"(?<![A-Za-z0-9])(?P<value>[A-Z0-9]{0,3}[A-Z][A-Z0-9]{0,2}(?P<year>(?:19|20)\d{2})[A-Z]{0,4}\d{3,6})(?![A-Za-z0-9])"
)
_INTERNAL_LABEL = re.compile(
    r"(?:编号|案号|卷宗号?|档案号?|本所|内部|项目号|案件号|文件号|流水号|登记号)\s*[:：]?\s*$"
    r"|(?:纠纷|案件|诉讼|仲裁|法律服务|顾问|一审|二审|再审|执行)\s*[/／：:]\s*$"
)
_LABELLED_NO_COLON = re.compile(
    r"(?:合同编号|协议编号|合同号|订单号|项目编号|招标编号|采购编号)\s*(?P<value>[A-Za-z0-9][A-Za-z0-9\-_/]{3,40})(?![A-Za-z0-9\-_/])"
)
# Any 编号 label with a lettered, dashed code (招标文件编号为HNZB-2025-0417, 入库编号：BD-2024-036).
_LABELLED_CODE = re.compile(
    r"编号\s*(?:为|是|[:：])\s*(?P<value>[A-Za-z]{1,8}(?:[\-_/][A-Za-z0-9]{1,12}){1,5})(?![A-Za-z0-9\-_/])"
)

# ---- cars ----------------------------------------------------------------------------------
_PLATE_PREFIX = "京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼"
_PLATE_NEW_ENERGY = re.compile(
    rf"(?<![{_PLATE_PREFIX}A-Z0-9])[{_PLATE_PREFIX}][A-HJ-NP-Z]·?(?:[DF][A-HJ-NP-Z0-9]\d{{4}}|\d{{5}}[DF])(?![A-Z0-9])"
)


_CURRENT_YEAR_MAX = datetime.now().year + 30


def _valid_date(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
    except ValueError:
        return False
    return 1900 <= y <= _CURRENT_YEAR_MAX


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _valid_id_card(digits: str) -> bool:
    """18-digit resident ID: valid birth date and ISO 7064 MOD 11-2 check character."""
    if len(digits) != 18 or not digits[:17].isdigit():
        return False
    if not _valid_date(int(digits[6:10]), int(digits[10:12]), int(digits[12:14])):
        return False
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    check = "10X98765432"[sum(int(d) * w for d, w in zip(digits[:17], weights)) % 11]
    return digits[17].upper() == check


def _valid_a_share(code: str, exchange: str | None = None) -> bool:
    ex = (exchange or "").upper().replace("SS", "SH")
    sh = code[:3] in {"600", "601", "603", "605", "688", "689", "900"}
    sz = code[:3] in {"000", "001", "002", "003", "004", "300", "301", "200"}
    bj = code[:2] in {"43", "83", "87", "88", "92"}
    if ex == "SH":
        return sh
    if ex == "SZ":
        return sz
    if ex == "BJ":
        return bj
    return sh or sz or bj


def _cn_hour(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    digits = {c: i for i, c in enumerate("零一二三四五六七八九")} | {"〇": 0, "两": 2}
    if value == "十":
        return 10
    if value.startswith("十"):
        return 10 + digits.get(value[1:], 0) if len(value) == 2 else None
    if value.endswith("十"):
        return digits.get(value[0], 0) * 10 if len(value) == 2 else None
    if "十" in value:
        a, b = value.split("十", 1)
        return digits.get(a, 0) * 10 + digits.get(b, 0)
    return digits.get(value) if len(value) == 1 else None


def _is_non_money_dimension(text: str, start: int, end: int) -> bool:
    before_char = text[start - 1] if start > 0 else ""
    if before_char and (before_char.isalnum() or before_char in "._/#@¥￥$€£第"):
        return True
    after_window = text[end : min(len(text), end + 16)]
    if _CURRENCY_UNIT_AFTER.match(after_window) or _NON_MONEY_UNIT_AFTER.match(after_window):
        return True
    before_window = text[max(0, start - 24) : start]
    if _NON_MONEY_LABEL_BEFORE.search(before_window):
        return True
    return False


def _detect_bare_money_spans(text: str) -> list[tuple[int, int]]:
    """MSRA Recognizers-Text inspired bare-amount grammar:
    1. Accounting decimal format (12,345.67) not bound to a non-currency dimension.
    2. Financial slot / label / verb / parenthetical-note triggered bare numbers.
    3. Multi-column financial statement rows and unit-declared table blocks.
    """
    found: dict[int, int] = {}

    def record(s: int, e: int) -> None:
        if e > s and (s not in found or e > found[s]):
            found[s] = e

    # 1. Standard accounting decimals (comma-grouped + .dd)
    for m in _MONEY_ACCOUNTING_DEC.finditer(text):
        s, e = m.span()
        if not _is_non_money_dimension(text, s, e):
            record(s, e)

    # 2. Financial cue triggered bare numbers (plus multi-column row continuation)
    has_table_unit = bool(_TABLE_UNIT_HEADER.search(text))
    for m in _BARE_AMOUNT_NUM.finditer(text):
        s, e = m.span()
        if _is_non_money_dimension(text, s, e):
            continue
        val = m.group(0)
        is_comma = "," in val
        is_dec = "." in val
        is_two_dec = bool(re.search(r"\.\d{2}$", val))
        # Bare 4-digit year check (1900..2099)
        if not is_comma and not is_dec and re.fullmatch(r"(?:19|20)\d{2}", val):
            before_immediate = text[max(0, s - 6) : s]
            if not re.search(r"[:：=][ \t]*$", before_immediate):
                continue

        before_ctx = text[max(0, s - 36) : s]
        wide_before_ctx = text[max(0, s - 120) : s]
        after_ctx = text[e : min(len(text), e + 20)]

        cued = (
            bool(_MONEY_BARE_LEFT_CUE.search(before_ctx))
            or bool(_MONEY_BARE_RIGHT_CUE.match(after_ctx))
            or bool(re.search(r"[¥￥$€£][ \t`]+$", before_ctx))
            or (
                (is_comma or is_dec or len(val.lstrip("-")) >= 4)
                and bool(_MONEY_VERB_LEFT_CUE.search(before_ctx))
            )
            or (
                is_two_dec
                and bool(
                    re.search(
                        r"单[ \t]*价|金[ \t]*额|税[ \t]*额|价税合计|不含税|含税|借方|贷方|期末余额|期初余额|本期发生额",
                        wide_before_ctx,
                    )
                )
            )
        )
        if not cued and has_table_unit and (is_comma or is_dec):
            # Inside a table that explicitly declares 单位：万元 / 合同金额（亿美元）
            cued = True

        if cued:
            record(s, e)
            # Propagate across adjacent period columns in the same financial row (e.g. 总资产 | 14,984.02 | 15,648.52)
            cursor = e
            for _ in range(3):
                gap_match = re.match(r"^[ \t`]*(?:\r?\n[ \t`]*|\t[ \t`]*|[ ]{1,4})", text[cursor : cursor + 12])
                if not gap_match:
                    break
                next_pos = cursor + gap_match.end()
                nm = _BARE_AMOUNT_NUM.match(text, next_pos)
                if not nm:
                    break
                ns, ne = nm.span()
                nval = nm.group(0)
                if _is_non_money_dimension(text, ns, ne):
                    break
                if not ("," in nval or "." in nval or (has_table_unit and len(nval.lstrip("-")) >= 4)):
                    break
                record(ns, ne)
                cursor = ne

    # 3. Propagate known 2-decimal / comma-grouped money figures across the same document
    known_money_figures: set[str] = set()
    for p in (_MONEY_PREFIXED, _MONEY_SUFFIXED):
        for m in p.finditer(text):
            for num_m in re.finditer(r"\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2}(?!\d)", m.group(0)):
                known_money_figures.add(num_m.group(0))
    for s, e in list(found.items()):
        frag = text[s:e].lstrip("-")
        if "," in frag or re.search(r"\.\d{2}$", frag):
            known_money_figures.add(frag)
    if known_money_figures:
        for m in _BARE_AMOUNT_NUM.finditer(text):
            s, e = m.span()
            if s in found or _is_non_money_dimension(text, s, e):
                continue
            if m.group(0).lstrip("-") in known_money_figures:
                record(s, e)

    return sorted(found.items())


_TABLE_ROW_RE = re.compile(r"(?:^|(?<=[\r\n]))[^\r\n\t]*(?:(?:\r?\n)?\t[^\r\n\t]*)+")
_TABLE_CELL_SEP_RE = re.compile(r"(?:\r?\n)?\t")


def detect_tabular_bare_money(
    flat_text: str,
    blocks: list[object],
    allowed: object | None = None,
) -> list[EntityItem]:
    """Detect bare monetary amounts in Excel / Word tables via:
    1. Cross-cell cue / accounting-format grammar on flat_text.
    2. Column-header inheritance (e.g. 金额 / 单价 / 总价 / 余额 column headers).
    """
    if not flat_text or not blocks:
        return []
    if allowed is not None and ("MONEY" not in allowed or "-MONEY.bare" in allowed):
        return []

    spans: dict[int, int] = dict(_detect_bare_money_spans(flat_text))

    # Column-header inheritance across tab-separated table rows (Excel uses \t, Word uses \n\t)
    money_cols: set[int] = set()
    last_row_end = 0
    for row_match in _TABLE_ROW_RE.finditer(flat_text):
        row_start, row_end = row_match.span()
        if last_row_end and "\n\n\n" in flat_text[last_row_end:row_start]:
            money_cols.clear()
        last_row_end = row_end
        row_str = row_match.group(0)

        cells: list[tuple[int, int, str]] = []
        cell_start = 0
        for sep in _TABLE_CELL_SEP_RE.finditer(row_str):
            cells.append((row_start + cell_start, row_start + sep.start(), row_str[cell_start : sep.start()]))
            cell_start = sep.end()
        cells.append((row_start + cell_start, row_end, row_str[cell_start:]))

        header_hits: set[int] = set()
        for col_idx, (_cs, _ce, cell_str) in enumerate(cells):
            compact = re.sub(r"\s+", "", cell_str)
            if (
                compact
                and len(compact) <= 24
                and not re.search(r"\d{3,}", compact)
                and _TABLE_MONEY_COL_HEADER.search(compact)
                and not _TABLE_NON_MONEY_COL_HEADER.search(compact)
            ):
                header_hits.add(col_idx)
        if header_hits:
            money_cols = header_hits
            continue

        if money_cols:
            for col_idx, (cs, _ce, cell_str) in enumerate(cells):
                if col_idx not in money_cols:
                    continue
                m = _CELL_BARE_AMOUNT.match(cell_str.strip("\r\n"))
                if not m:
                    continue
                val = m.group("val")
                digits = re.sub(r"\D", "", val)
                if "," in val or "." in val or len(digits) <= 10:
                    val_idx = cell_str.find(val)
                    if val_idx < 0:
                        continue
                    s = cs + val_idx
                    e = s + len(val)
                    if not _is_non_money_dimension(flat_text, s, e):
                        spans[s] = max(spans.get(s, 0), e)

    if not spans:
        return []

    items: list[EntityItem] = []
    for s, e in sorted(spans.items()):
        owner = next(
            (b for b in blocks if getattr(b, "start", 0) <= s and e <= getattr(b, "end", 0)),
            None,
        )
        if owner is None:
            continue
        items.append(
            EntityItem(
                id="",
                original_text=flat_text[s:e],
                redacted_text="",
                entity_type="MONEY",
                source=SOURCE,
                confidence=0.92,
                start=s,
                end=e,
                role=getattr(owner, "role", None),
                subtype="MONEY.bare",
            )
        )
    return items


def first_money_span(text: str) -> tuple[int, int] | None:
    """The leftmost amount in a field value, longest at that position (range > single)."""
    patterns = (
        _MONEY_UPPER_PAIR,
        _MONEY_EN_WRITTEN,
        _MONEY_RANGE,
        _MONEY_RANGE_EN,
        _MONEY_PREFIXED,
        _MONEY_SUFFIXED,
        _MONEY_EN_WORD_SUFFIX,
        _MONEY_UPPER,
    )
    found = [
        m.span()
        for p in patterns
        for m in p.finditer(text)
        if p is _MONEY_EN_WRITTEN or re.search(r"\d|[壹贰叁肆伍陆柒捌玖拾]", m.group(0))
    ]
    if not found:
        for m in _BARE_AMOUNT_NUM.finditer(text):
            if not _is_non_money_dimension(text, m.start(), m.end()):
                found.append(m.span())
    if not found:
        return None
    return min(found, key=lambda span: (span[0], -(span[1] - span[0])))


def _valid_internal_year(year_str: str) -> bool:
    return 2000 <= int(year_str) <= _CURRENT_YEAR_MAX - 29


def detect_format_fields(text: str) -> list[EntityItem]:
    if not text:
        return []
    items: list[EntityItem] = []

    def add(kind: str, start: int, end: int, subtype: str, confidence: float = 0.96) -> None:
        while start < end and text[start] in " \t\r\n":
            start += 1
        while end > start and text[end - 1] in " \t\r\n":
            end -= 1
        if end > start:
            items.append(EntityItem("", text[start:end], "", kind, SOURCE, confidence, start, end, subtype=subtype))

    # Fast character-presence prefilters: 90%+ of ordinary prose paragraphs contain no
    # '@', 'http'/'www', digits, or ASCII letters. Avoiding regex engine dispatch on
    # strings that cannot possibly match cuts detect_format_fields time dramatically
    # with zero semantic difference.
    has_digit = any("0" <= c <= "9" for c in text)
    has_at = "@" in text
    has_url_cue = "http" in text or "HTTP" in text or "www" in text or "WWW" in text or "://" in text or "：" in text or ":" in text
    has_ascii_upper = any("A" <= c <= "Z" for c in text)
    has_ascii_alpha = has_ascii_upper or any("a" <= c <= "z" for c in text)

    if has_digit:
        for m in _MOBILE_PREFIXED.finditer(text):
            add("PHONE", *m.span(), "phone.mobile")
        for m in _LANDLINE.finditer(text):
            add("PHONE", *m.span(), "phone.landline")
        for m in _INTERNATIONAL.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if 8 <= len(digits) <= 15:
                add("PHONE", *m.span(), "phone.international")

        for m in _PHONE_FOLLOWERS.finditer(text):
            base = m.start("rest")
            for extra in re.finditer(r"[2-9]\d{6,7}", m["rest"]):
                add("PHONE", base + extra.start(), base + extra.end(), "phone.landline", 0.9)

    if has_at or "＠" in text or "at" in text:
        for m in _EMAIL_WRAPPED.finditer(text):
            add("EMAIL", *m.span(), "email")

    if has_url_cue:
        for pattern, subtype in ((_URL_WWW, "url.www"), (_URL_WRAPPED, "url.wrapped")):
            for m in pattern.finditer(text):
                start, end = m.span()
                while end > start and text[end - 1] in _URL_TRAILING:
                    end -= 1
                add("URL", start, end, subtype)

    if has_digit:
        for m in _BANK_CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group(0))
            if 16 <= len(digits) <= 19 and _luhn(digits) and not _valid_id_card(digits):
                add("BANK_ACCOUNT", *m.span(), "bank.card")

        for m in _MONEY_RANGE.finditer(text):
            add("MONEY", *m.span(), "MONEY.range")
        for m in _MONEY_RANGE_EN.finditer(text):
            add("MONEY", *m.span(), "MONEY.range")
        for pattern in (_MONEY_PREFIXED, _MONEY_SUFFIXED, _MONEY_EN_WORD_SUFFIX):
            for m in pattern.finditer(text):
                value = m.group(0)
                if not re.search(r"\d", value):
                    continue
                subtype = "MONEY.unit_price" if re.search(_PER_UNIT, value) else "money.amount"
                add("MONEY", *m.span(), subtype)
        for m in _MONEY_BARE_WAN.finditer(text):
            if _MONEY_CONTEXT.search(text[max(0, m.start() - 10) : m.start()]):
                add("MONEY", *m.span(), "money.wan", 0.9)
    for m in _MONEY_CN_LOWER.finditer(text):
        add("MONEY", *m.span(), "money.amount", 0.9)
    for m in _MONEY_UPPER.finditer(text):
        add("MONEY", *m.span(), "MONEY.upper")
    for m in _MONEY_UPPER_PAIR.finditer(text):
        add("MONEY", *m.span(), "MONEY.upper")
    if has_ascii_alpha:
        for m in _MONEY_EN_WRITTEN.finditer(text):
            add("MONEY", *m.span(), "MONEY.upper")
    if has_digit:
        for s, e in _detect_bare_money_spans(text):
            add("MONEY", s, e, "money.bare", 0.92)

        for m in _DATETIME_ISO.finditer(text):
            add("DATE", *m.span(), "date.datetime")
        for m in _DATE_SPACED.finditer(text):
            day = int(m["d"]) if m["d"] else 1
            if not m["d"] and _PERIOD_AFTER.match(text[m.end() : m.end() + 8]):
                continue
            if _valid_date(int(m["y"]), int(m["m"]), day):
                add("DATE", *m.span(), "date.full" if m["d"] else "date.year_month")
        for m in _DATE_HAO.finditer(text):
            if _valid_date(int(m["y"]), int(m["m"]), int(m["d"])):
                add("DATE", *m.span(), "date.full")
        for m in _DATE_TWO_DIGIT_YEAR.finditer(text):
            if _valid_date(2000 + int(m["y"]), int(m["m"]), int(m["d"])):
                add("DATE", *m.span(), "date.two_digit_year", 0.9)
        for m in _DATE_COMPACT.finditer(text):
            if _valid_date(int(m["y"]), int(m["m"]), int(m["d"])) and _DATE_COMPACT_CONTEXT.search(text[max(0, m.start() - 8) : m.start()]):
                add("DATE", *m.span(), "date.compact", 0.9)
        for m in _DATE_YEAR_MONTH.finditer(text):
            if 1 <= int(m["m"]) <= 12 and not _PERIOD_AFTER.match(text[m.end() : m.end() + 8]):
                add("DATE", *m.span(), "date.year_month", 0.9)
        for m in _DATE_MONTH_DAY.finditer(text):
            if _PERIODIC_BEFORE.search(text[max(0, m.start() - 3) : m.start()]):
                continue
            if text[m.start() - 1 : m.start()] == "年" and text[max(0, m.start() - 2) : m.start()] not in _RELATIVE_YEAR:
                continue
            if _valid_date(2000, int(m["m"]), int(m["d"])):
                add("DATE", *m.span(), "date.month_day", 0.9)
    if has_ascii_alpha and has_digit:
        for m in _DATE_EN.finditer(text):
            add("DATE", *m.span(), "DATE.english")
        for m in _DATE_EN_LEGAL.finditer(text):
            mon = _MONTH_MAP_EN.get(m["m"][:3].lower(), 0)
            if mon and _valid_date(int(m["y"]), mon, int(m["d"])):
                add("DATE", *m.span(), "DATE.english")
        for m in _DATE_EN_YEAR_MONTH.finditer(text):
            add("DATE", *m.span(), "DATE.year_month", 0.92)
    if has_digit:
        for m in _DATE_SLASH_DMY.finditer(text):
            a, b, y = int(m["a"]), int(m["b"]), int(m["y"])
            if _valid_date(y, b, a) or _valid_date(y, a, b):
                add("DATE", *m.span(), "date.slash", 0.9)
    if has_digit and has_ascii_alpha:
        for m in _EN_CLOCK_RANGE.finditer(text):
            add("TIME", *m.span(), "TIME.range", 0.94)
        for m in _EN_CLOCK.finditer(text):
            add("TIME", *m.span(), "TIME.clock", 0.94)

    if "时" in text or "点" in text:
        clocks: list[tuple[int, int]] = []
        for m in _CN_CLOCK.finditer(text):
            hour = _cn_hour(m["hour"])
            if hour is None or hour > 24:
                continue
            after = text[m.end() : m.end() + 4]
            if _CLOCK_REJECT_AFTER.match(after) or text[m.start() - 1 : m.start()] == "第":
                continue
            before = text[max(0, m.start() - 10) : m.start()]
            after_date = re.search(r"[日号][ \t]*$", before) is not None
            joins_previous = bool(clocks) and re.fullmatch(_RANGE_DASH, text[clocks[-1][1] : m.start()]) is not None
            if m["daypart"] or m["rest"] or after_date or joins_previous or _CLOCK_CONTEXT.search(before) or _CLOCK_ACCEPT_AFTER.match(after):
                clocks.append(m.span())
        # 上午9时30分至12时15分 is one time range.
        merged: list[tuple[int, int]] = []
        for start, end in clocks:
            if merged and re.fullmatch(_RANGE_DASH, text[merged[-1][1] : start]):
                merged[-1] = (merged[-1][0], end)
            else:
                merged.append((start, end))
        for start, end in merged:
            add("TIME", start, end, "time.chinese")

    if has_digit:
        for m in _CASE_HEX_BRACKET.finditer(text):
            add("CASE_NUMBER", *m.span(), "case.court")
        for m in _ARBITRATION_CASE.finditer(text):
            add("CASE_NUMBER", *m.span(), "case.arbitration")
        for m in _PROPERTY_CERT.finditer(text):
            add("OTHER_NUMBER", *m.span(), "property.real_estate")

        if "." in text:
            for m in _STOCK_SUFFIX.finditer(text):
                if _valid_a_share(m["code"], m["ex"]):
                    add("STOCK_CODE", *m.span(), "stock.a_share")
            for m in _STOCK_HK.finditer(text):
                add("STOCK_CODE", *m.span(), "stock.hk")
        if has_ascii_alpha:
            for m in _STOCK_PREFIX.finditer(text):
                if _valid_a_share(m["code"], m["ex"]):
                    add("STOCK_CODE", *m.span(), "stock.a_share")
        for m in _STOCK_LABELLED.finditer(text):
            if _valid_a_share(m["code"]):
                add("STOCK_CODE", *m.span("code"), "stock.a_share", 0.94)
        for m in _STOCK_HK_LABELLED.finditer(text):
            add("STOCK_CODE", *m.span("code"), "stock.hk", 0.94)
        for m in _BOND_LABELLED.finditer(text):
            add("STOCK_CODE", *m.span("code"), "stock.bond", 0.94)

        for m in _ANNOUNCEMENT_LABELLED.finditer(text):
            add("OTHER_NUMBER", *m.span("value"), "number.announcement", 0.94)
        for m in _ANNOUNCEMENT_QUOTED.finditer(text):
            add("OTHER_NUMBER", *m.span("value"), "number.announcement", 0.94)
        for m in _REPORT_NUMBER.finditer(text):
            add("OTHER_NUMBER", *m.span(), "number.report")
        for m in _DOC_NUMBER.finditer(text):
            code = m["code"]
            verbs = list(_DOC_VERBS.finditer(code))
            cut = verbs[-1].end() if verbs else 0
            lead = _DOC_LEADING.match(code[cut:])
            cut += lead.end() if lead else 0
            code = code[cut:]
            if not code or "仲" in code or re.search(r"(?:评报|评咨|评估|审计|审|验|鉴|估|阅|专|咨)字$", code):
                continue
            add("POLICY_DOCUMENT_NUMBER", m.start("code") + cut, m.end(), "number.government_document")

        # Same shape as model numbers and standards (RTX4090, ISO27001), so one of: a label,
        # a bracketed list of such numbers, or two of the same length in the document.
        if has_ascii_upper:
            internal = [m for m in _INTERNAL_NUMBER.finditer(text) if _valid_internal_year(m["year"])]
            lengths: dict[int, int] = {}
            for m in internal:
                lengths[len(m["value"])] = lengths.get(len(m["value"]), 0) + 1
            for m in internal:
                labelled = _INTERNAL_LABEL.search(text[max(0, m.start() - 12) : m.start()])
                listed = re.search(r"[（(、，,]\s*$", text[max(0, m.start() - 2) : m.start()]) and re.match(r"\s*[、，,）)]", text[m.end() : m.end() + 2])
                repeated = lengths[len(m["value"])] >= 2
                if labelled or listed or repeated:
                    add("OTHER_NUMBER", *m.span("value"), "number.internal", 0.9)
        if "号" in text:
            for m in _LABELLED_NO_COLON.finditer(text):
                if re.search(r"\d", m["value"]):
                    add("OTHER_NUMBER", *m.span("value"), "number.contract", 0.94)
        if "编号" in text:
            for m in _LABELLED_CODE.finditer(text):
                if re.search(r"\d", m["value"]):
                    add("OTHER_NUMBER", *m.span("value"), "number.labelled", 0.92)

        if has_ascii_upper:
            for m in _PLATE_NEW_ENERGY.finditer(text):
                add("LICENSE_PLATE", *m.span(), "plate.new_energy")

    return items
