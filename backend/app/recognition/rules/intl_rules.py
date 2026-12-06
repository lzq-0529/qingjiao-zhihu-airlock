"""Identifiers used outside China: personal IDs, company and tax numbers, bank codes,
national phone formats, postcodes, VINs, European amounts and dates.

A value is taken on its own only when its shape is distinctive or it carries a check digit
(IBAN, NHS, Codice Fiscale, MRZ …). Bare digit runs that collide with phone numbers, order
numbers or amounts (SSN without dashes, BSN, Steuer-ID, Aadhaar …) need their label right
before the value. Results carry a full subtype id (field_subtypes.SUBTYPES) as `subtype`.
"""

from __future__ import annotations

import re
from datetime import date

from ...domain.models import EntityItem

SOURCE = "intl-rule"
_HAN = re.compile(r"[\u4e00-\u9fff]")

# Label, then optional "No." / "Number" / "#", then a colon, right before the value.
_LABEL_TAIL = r"(?:\s*(?:no\.?|nr\.?|num\.?|number|nummer|numéro|número|#|id))?\s*[:：#.]?\s*(?:is\s+)?$"


def _label(*words: str) -> re.Pattern[str]:
    return re.compile(rf"(?i:(?<![A-Za-z])(?:{'|'.join(words)}){_LABEL_TAIL})")


def _labelled(text: str, start: int, label: re.Pattern[str], window: int = 40) -> bool:
    return label.search(text[max(0, start - window) : start]) is not None


def _digits(value: str) -> str:
    return re.sub(r"\D", "", value)


def _valid_date(y: int, m: int, d: int) -> bool:
    try:
        date(y, m, d)
    except ValueError:
        return False
    return True


# ---- check digits ------------------------------------------------------------------------
def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _mod97(value: str) -> int:
    """ISO 7064 MOD 97-10 over letters (A=10 … Z=35) and digits; IBAN and LEI need 1."""
    return int("".join(str(int(ch, 36)) for ch in value)) % 97


def _mod11_10(digits: str) -> int:
    """ISO 7064 MOD 11,10 check digit (German Steuer-ID and USt-IdNr)."""
    product = 10
    for ch in digits:
        total = (int(ch) + product) % 10 or 10
        product = total * 2 % 11
    return (11 - product) % 10


_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def _verhoeff(digits: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def _weighted(digits: str, weights: tuple[int, ...]) -> int:
    return sum(int(d) * w for d, w in zip(digits, weights))


def _valid_ssn(value: str) -> bool:
    d = _digits(value)
    area, group, serial = d[:3], d[3:5], d[5:]
    return len(d) == 9 and area not in {"000", "666"} and area[0] != "9" and group != "00" and serial != "0000"


def _valid_itin(value: str) -> bool:
    d = _digits(value)
    return len(d) == 9 and d[0] == "9" and int(d[3:5]) in {*range(50, 66), *range(70, 89), *range(90, 93), *range(94, 100)}


def _valid_nhs(value: str) -> bool:
    d = _digits(value)
    if len(d) != 10:
        return False
    check = 11 - _weighted(d, (10, 9, 8, 7, 6, 5, 4, 3, 2)) % 11
    return check != 10 and check % 11 == int(d[9])


def _valid_steuer_id(value: str) -> bool:
    d = _digits(value)
    return len(d) == 11 and d[0] != "0" and _mod11_10(d[:10]) == int(d[10])


def _valid_de_vat(value: str) -> bool:
    d = _digits(value)
    return len(d) == 9 and _mod11_10(d[:8]) == int(d[8])


def _valid_nir(value: str) -> bool:
    compact = re.sub(r"\s", "", value).upper()
    if len(compact) != 15:
        return False
    body = compact[:13].replace("2A", "19").replace("2B", "18")
    if not body.isdigit() or not compact[13:].isdigit():
        return False
    return 97 - int(body) % 97 == int(compact[13:]) and compact[0] in "1278" and (1 <= int(compact[3:5]) <= 12 or int(compact[3:5]) >= 20)


_DNI_LETTERS = "TRWAGMYFPDXBNJZSQVHLCKE"


def _valid_dni(value: str) -> bool:
    v = value.upper().replace("-", "").replace(" ", "")
    number = {"X": "0", "Y": "1", "Z": "2"}.get(v[0], v[0]) + v[1:8]
    return number.isdigit() and _DNI_LETTERS[int(number) % 23] == v[8]


_CF_ODD = dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                   (1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 1, 0, 5, 7, 9, 13, 15, 17, 19, 21,
                    2, 4, 18, 20, 11, 3, 6, 8, 12, 14, 16, 10, 22, 25, 24, 23)))


def _valid_codice_fiscale(value: str) -> bool:
    v = value.upper()
    total = sum(_CF_ODD[ch] if i % 2 == 0 else int(ch, 36) - (10 if ch.isalpha() else 0) for i, ch in enumerate(v[:15]))
    return chr(ord("A") + total % 26) == v[15]


def _valid_bsn(value: str) -> bool:
    d = _digits(value)
    return len(d) == 9 and (_weighted(d, (9, 8, 7, 6, 5, 4, 3, 2)) - int(d[8])) % 11 == 0


def _valid_belgian_nrn(value: str) -> bool:
    d = _digits(value)
    if len(d) != 11:
        return False
    check = int(d[9:])
    return 97 - int(d[:9]) % 97 == check or 97 - int("2" + d[:9]) % 97 == check


def _valid_nif(value: str) -> bool:
    d = _digits(value)
    if len(d) != 9 or d[0] not in "1235689":
        return False
    r = _weighted(d, (9, 8, 7, 6, 5, 4, 3, 2)) % 11
    return (0 if r < 2 else 11 - r) == int(d[8])


def _valid_pesel(value: str) -> bool:
    d = _digits(value)
    return len(d) == 11 and (10 - _weighted(d, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)) % 10) % 10 == int(d[10])


def _valid_swedish_pnr(value: str) -> bool:
    d = _digits(value)[-10:]
    return len(d) == 10 and _valid_date(2000 + int(d[:2]), int(d[2:4]), int(d[4:6]) % 60 or 1) and _luhn(d)


def _valid_hetu(value: str) -> bool:
    v = value.upper()
    if not _valid_date(2000, int(v[2:4]), int(v[:2])):
        return False
    return "0123456789ABCDEFHJKLMNPRSTUVWXY"[int(v[:6] + v[7:10]) % 31] == v[10]


def _valid_ppsn(value: str) -> bool:
    v = value.upper()
    total = _weighted(v[:7], (8, 7, 6, 5, 4, 3, 2))
    if len(v) == 9 and v[8] != "W":
        total += (ord(v[8]) - 64) * 9
    return "WABCDEFGHIJKLMNOPQRSTUV"[total % 23] == v[7]


def _valid_ahv(value: str) -> bool:
    d = _digits(value)
    return len(d) == 13 and (10 - _weighted(d, (1, 3) * 6) % 10) % 10 == int(d[12])


def _valid_nric(value: str) -> bool:
    v = value.upper()
    total = _weighted(v[1:8], (2, 7, 6, 5, 4, 3, 2)) + (4 if v[0] in "TG" else 0)
    letters = "JZIHGFEDCBA" if v[0] in "ST" else "XWUTRQPNMLK"
    return letters[total % 11] == v[8]


def _valid_tfn(value: str) -> bool:
    d = _digits(value)
    return len(d) == 9 and _weighted(d, (1, 4, 3, 7, 5, 8, 6, 9, 10)) % 11 == 0


def _valid_aba(value: str) -> bool:
    d = _digits(value)
    return len(d) == 9 and (3 * (int(d[0]) + int(d[3]) + int(d[6])) + 7 * (int(d[1]) + int(d[4]) + int(d[7])) + int(d[2]) + int(d[5]) + int(d[8])) % 10 == 0


def _valid_ch_uid(value: str) -> bool:
    d = _digits(value)
    if len(d) != 9:
        return False
    check = 11 - _weighted(d, (5, 4, 3, 2, 7, 6, 5, 4)) % 11
    return check != 10 and check % 11 == int(d[8])


_MRZ_VALUES = {**{str(i): i for i in range(10)}, **{chr(65 + i): 10 + i for i in range(26)}, "<": 0}


def _mrz_check(field: str, check: str) -> bool:
    total = sum(_MRZ_VALUES[ch] * (7, 3, 1)[i % 3] for i, ch in enumerate(field))
    return str(total % 10) == check


_VIN_VALUES = {**{str(i): i for i in range(10)}, **dict(zip("ABCDEFGHJKLMNPRSTUVWXYZ",
               (1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4, 5, 7, 9, 2, 3, 4, 5, 6, 7, 8, 9)))}


def _valid_vin(value: str) -> bool:
    total = sum(_VIN_VALUES[ch] * w for ch, w in zip(value, (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)))
    return "0123456789X"[total % 11] == value[8]


# ---- patterns ------------------------------------------------------------------------------
_B = r"(?<![A-Za-z0-9])"
_E = r"(?![A-Za-z0-9])"

_SSN = re.compile(rf"(?<![\d\-]){_B}\d{{3}}[- ]\d{{2}}[- ]\d{{4}}(?![\d\-]){_E}")
_SSN_BARE = re.compile(rf"(?<![\d\-])\d{{9}}(?![\d\-])")
_SSN_LABEL = _label("SSN", "social security", "SS#", "ITIN", "taxpayer identification")
_MBI = re.compile(
    rf"{_B}[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?"
    rf"[AC-HJKMNP-RT-Y]{{2}}\d{{2}}{_E}"
)
_NINO = re.compile(
    rf"{_B}(?!BG|GB|KN|NK|NT|TN|ZZ)[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z] ?\d{{2}} ?\d{{2}} ?\d{{2}} ?[A-D]{_E}"
)
_NHS = re.compile(r"(?<![\d\-])\d{3}[ \-]?\d{3}[ \-]?\d{4}(?![\d\-])")
_NHS_LABEL = _label("NHS", "CHI", "health service")
_MRZ_LINE1 = re.compile(r"(?m)^P[A-Z<][A-Z<]{3}[A-Z<]{39}$")
_MRZ_LINE2 = re.compile(r"(?m)^(?P<doc>[A-Z0-9<]{9})(?P<dc>\d)[A-Z<]{3}(?P<dob>\d{6})(?P<bc>\d)[MFX<](?P<exp>\d{6})(?P<ec>\d)[A-Z0-9<]{14}[\d<]\d$")
_PASSPORT = re.compile(rf"{_B}(?=[A-Z0-9]*\d)[A-Z0-9]{{6,9}}{_E}")
_PASSPORT_LABEL = _label("passport", "reisepass", "passeport", "pasaporte", "passaporto", "paspoort", "护照(?:号码)?")
_SIN = re.compile(r"(?<![\d\-])\d{3}[ \-]?\d{3}[ \-]?\d{3}(?![\d\-])")
_SIN_LABEL = _label("SIN", "social insurance")
_TFN_LABEL = _label("TFN", "tax file")
_STEUER = re.compile(r"(?<![\d\-])\d{2} ?\d{3} ?\d{3} ?\d{3}(?![\d\-])")
_STEUER_LABEL = _label("steuer-?id", "steuer-?idnr", "steueridentifikationsnummer", "identifikationsnummer", "IdNr", "tax id", "TIN")
_NIR = re.compile(r"(?<![\d])[1278] ?\d{2} ?\d{2} ?(?:\d{2}|2A|2B) ?\d{3} ?\d{3} ?\d{2}(?!\d)")
_DNI = re.compile(rf"{_B}(?:\d{{8}}|[XYZ]\d{{7}})-?[A-HJ-NP-TV-Z]{_E}")
_CF = re.compile(rf"{_B}[A-Z]{{6}}[0-9LMNP-V]{{2}}[ABCDEHLMPRST][0-9LMNP-V]{{2}}[A-Z][0-9LMNP-V]{{3}}[A-Z]{_E}")
_BSN = re.compile(r"(?<![\d\-.])\d{4}\.?\d{2}\.?\d{3}(?![\d\-.])")
_BSN_LABEL = _label("BSN", "burgerservicenummer", "sofinummer")
_NRN = re.compile(r"(?<![\d.])\d{2}\.\d{2}\.\d{2}-\d{3}\.\d{2}(?![\d.])")
_NRN_BARE = re.compile(r"(?<![\d\-.])\d{11}(?![\d\-.])")
_NRN_LABEL = _label("rijksregisternummer", "numéro national", "national register", "NRN", "INSZ")
_NIF = re.compile(r"(?<![\d\-])\d{3} ?\d{3} ?\d{3}(?![\d\-])")
_NIF_LABEL = _label("NIF", "contribuinte")
_PESEL = re.compile(r"(?<![\d\-])\d{11}(?![\d\-])")
_PESEL_LABEL = _label("PESEL")
# The ten-digit form is too close to order and file numbers to stand alone; the twelve-digit
# form with the century is not.
_SE_PNR = re.compile(r"(?<![A-Za-z\d\-])(?:19|20)\d{6}[-+]?\d{4}(?![\d\-]|\.\d)")
_SE_PNR_SHORT = re.compile(r"(?<![\d\-])\d{6}[-+]\d{4}(?![\d\-])")
_SE_PNR_LABEL = _label("personnummer", "personnr", "pnr", "personal identity", "samordningsnummer")
_HETU = re.compile(rf"{_B}\d{{6}}[-+A-FU-Y]\d{{3}}[0-9A-FHJ-NPR-Y]{_E}")
_PPSN = re.compile(rf"{_B}\d{{7}}[A-W][A-IW]?{_E}")
_PPSN_LABEL = _label("PPS", "PPSN", "personal public service")
_AHV = re.compile(r"(?<![\d.])756\.?\d{4}\.?\d{4}\.?\d{2}(?![\d.])")
_PAN = re.compile(rf"{_B}[A-Z]{{3}}[PCHFATBLJG][A-Z]\d{{4}}[A-Z]{_E}")
_AADHAAR = re.compile(r"(?<![\d\-])[2-9]\d{3} ?\d{4} ?\d{4}(?![\d\-])")
_AADHAAR_LABEL = _label("aadhaar", "UID", "UIDAI")
_NRIC = re.compile(rf"{_B}[STFG]\d{{7}}[A-Z]{_E}")

_EIN = re.compile(r"(?<![\d\-])\d{2}-?\d{7}(?![\d\-])")
_EIN_LABEL = _label("EIN", "FEIN", "employer identification", "federal tax id", "tax id", "TIN")
# EU VAT prefixes and national lengths (EU VIES formats, UK GB/XI, Swiss CHE).
_VAT = re.compile(
    rf"{_B}(?:ATU\d{{8}}|BE ?[01]\d{{9}}|BG ?\d{{9,10}}|CY ?\d{{8}}[A-Z]|CZ ?\d{{8,10}}|DE ?\d{{9}}|DK ?\d{{8}}|EE ?\d{{9}}|"
    rf"EL ?\d{{9}}|ES ?[A-Z0-9]\d{{7}}[A-Z0-9]|FI ?\d{{8}}|FR ?[A-HJ-NP-Z0-9]{{2}} ?\d{{9}}|HR ?\d{{11}}|HU ?\d{{8}}|"
    rf"IE ?\d{{7}}[A-W][A-I]?|IE ?\d[A-Z+*]\d{{5}}[A-W]|IT ?\d{{11}}|LT ?(?:\d{{9}}|\d{{12}})|LU ?\d{{8}}|LV ?\d{{11}}|"
    rf"MT ?\d{{8}}|NL ?\d{{9}}B\d{{2}}|PL ?\d{{10}}|PT ?\d{{9}}|RO ?\d{{6,10}}|SE ?\d{{12}}|SI ?\d{{8}}|SK ?\d{{10}}|"
    rf"(?:GB|XI) ?\d{{3}} ?\d{{4}} ?\d{{2}}(?: ?\d{{3}})?|(?:GB|XI)(?:GD|HA)\d{{3}})(?: ?(?:MWST|TVA|IVA))?{_E}"
)
_VAT_LABEL = _label("VAT", "USt-?IdNr", "Umsatzsteuer-?ID", "TVA", "IVA", "BTW", "NIP", "partita iva", "CIF", "增值税")
_CH_UID = re.compile(rf"{_B}CHE[- ]?\d{{3}}\.?\d{{3}}\.?\d{{3}}(?: ?(?:MWST|TVA|IVA|HR))?{_E}")
_UK_COMPANY = re.compile(rf"{_B}(?:\d{{8}}|(?:SC|NI|OC|SO|NC|LP|SL|NL|R0|FC|GE)\d{{6}}){_E}")
_UK_COMPANY_LABEL = _label("company", "company registration", "registered", "registered in england(?: and wales)?(?: with)?(?: company)?", "companies house", "CRN")
_LEI = re.compile(rf"{_B}[A-Z0-9]{{18}}\d{{2}}{_E}")
_DUNS = re.compile(r"(?<![\d\-])\d{2}-?\d{3}-?\d{4}(?![\d\-])")
_DUNS_LABEL = _label("D-?U-?N-?S", "dun ?& ?bradstreet", "邓白氏")

_IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29, "BY": 28,
    "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18,
    "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22,
    "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20,
    "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15,
    "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SC": 31, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}
_COUNTRIES = set(_IBAN_LENGTHS) | set(
    "US CA MX AR CL CO PE CN HK MO TW JP KR SG MY TH VN ID PH IN AU NZ ZA NG KE MA RU".split()
)
_IBAN = re.compile(rf"{_B}[A-Z]{{2}}\d{{2}}(?: ?[A-Z0-9]{{4}}){{2,7}}(?: ?[A-Z0-9]{{1,3}})?{_E}")
_BIC = re.compile(rf"{_B}[A-Z]{{4}}(?P<cc>[A-Z]{{2}})[A-Z0-9]{{2}}(?:[A-Z0-9]{{3}})?{_E}")
_BIC_LABEL = _label("SWIFT", "BIC", "SWIFT/BIC", "SWIFT code", "BIC code", "swift ?code")
_SORT_CODE = re.compile(r"(?<![\d\-])\d{2}-\d{2}-\d{2}(?![\d\-])")
_SORT_CODE_LABEL = _label("sort ?code")
_ACCOUNT_EN = re.compile(r"(?<![\d\-])\d{6,17}(?![\d\-])")
_ACCOUNT_EN_LABEL = _label("account", "acct\\.?", "a/c", "konto(?:nummer)?", "compte", "cuenta", "conto", "rekeningnummer")
_ABA = re.compile(r"(?<![\d\-])\d{9}(?![\d\-])")
_ABA_LABEL = _label("routing", "ABA", "RTN", "routing transit", "wire routing", "ACH routing")
_CARD = re.compile(r"(?<![\d\-])(?:4\d{3}|5[1-5]\d{2}|2[2-7]\d{2}|3[47]\d{2}|6011|65\d{2}|35\d{2})(?:-\d{4}){2,3}(?:-\d{1,3})?(?![\d\-])")

# 400 is no North American area code; 400-xxx-xxxx is a Chinese service number.
_US_PHONE = re.compile(
    r"(?<![\d+\-.(])(?:\+?1[ \-.])?(?!\(?400)(?:\([2-9]\d{2}\) ?|[2-9]\d{2}[\-.])[2-9]\d{2}[\-.]\d{4}"
    r"(?:\s?(?:x|ext\.?)\s?\d{1,6})?(?![\d\-.])"
)
_UK_PHONE = re.compile(r"(?<![\d+\-])0(?:\d{2} \d{4} \d{4}|\d{3} \d{3} \d{4}|\d{4} \d{6}|7\d{3} \d{6}|\d{4} \d{5})(?![\d\-])")

_UK_POSTCODE = re.compile(
    rf"{_B}(?:GIR 0AA|(?:[A-PR-UWYZ]\d[A-HJKPSTUW]|[A-PR-UWYZ][A-HK-Y]\d[ABEHMNPRVWXY]|[A-PR-UWYZ][A-HK-Y]?\d{{1,2}}) "
    rf"\d[ABD-HJLNP-UW-Z]{{2}}){_E}"
)
_CA_POSTCODE = re.compile(rf"{_B}[ABCEGHJ-NPRSTVXY]\d[ABCEGHJ-NPRSTV-Z] \d[ABCEGHJ-NPRSTV-Z]\d{_E}")
_US_STATES = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|"
    "OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|PR"
)
_US_ZIP = re.compile(rf"(?<![A-Za-z])(?:{_US_STATES}),? (?P<zip>\d{{5}}(?:-\d{{4}})?)(?![\d\-])")
_ZIP_LABELLED = re.compile(r"(?i:zip(?: ?code)?|postcode|postal code|PLZ|code postal|código postal|CAP)\s*[:：]?\s*(?P<zip>\d{4,5}(?:-\d{4})?)(?![\d\-])")

_VIN = re.compile(rf"{_B}(?=[A-HJ-NPR-Z0-9]*[A-HJ-NPR-Z])(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{{17}}{_E}")
_VIN_LABEL = _label("VIN", "chassis", "vehicle identification", "fahrgestellnummer", "FIN", "车架号", "车辆识别代号")

_EURO_MAG = r"(?:(?:MM|bn|mn|Bn|Mn|[kKmMbB])(?![A-Za-z0-9])|[ \t]+(?:(?i:thousand|million|billion|trillion)|MM|bn|mn|Mio\.|Mrd\.)(?![A-Za-z]))"
_EURO_AMOUNT = re.compile(
    rf"(?<![\d.,])(?:(?:€|EUR|CHF|GBP|£)[ \t]?)?\d{{1,3}}(?:\.\d{{3}})+(?:,\d{{1,2}})?(?:{_EURO_MAG})?[ \t]?(?:€|EUR|Euro|CHF)?(?![\d.,])"
    rf"|(?<![\d.,])(?:€|EUR|CHF|GBP|£)[ \t]?\d+,\d{{1,2}}(?:{_EURO_MAG})?(?![\d.,])"
    rf"|(?<![\d.,])\d+,\d{{1,2}}(?:{_EURO_MAG})?[ \t]?(?:€|EUR|Euro|CHF)(?![A-Za-z])"
    rf"|(?<![\d.,])(?:€|EUR|CHF|GBP|£)[ \t]?\d+(?:\.\d+)?{_EURO_MAG}(?![\d.,])"
)
_CODE_SUFFIX_AMOUNT = re.compile(
    rf"(?<![\d.,])\d{{1,3}}(?:,\d{{3}})*(?:\.\d{{1,2}})?(?:{_EURO_MAG})?[ \t]?(?:USD|GBP|EUR|CHF|CAD|AUD|NZD|JPY|SGD|HKD|SEK|NOK|DKK|INR|CNY|RMB)(?![A-Za-z])"
)
_DOT_DATE = re.compile(r"(?<![\d.])(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>(?:19|20)\d{2})(?![\d.])")


def detect_intl_fields(text: str) -> list[EntityItem]:
    if not text:
        return []
    items: list[EntityItem] = []

    def add(kind: str, start: int, end: int, subtype: str, confidence: float = 0.96) -> None:
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            items.append(EntityItem("", text[start:end], "", kind, SOURCE, confidence, start, end, subtype=subtype))

    def scan(pattern: re.Pattern[str], kind: str, subtype: str, valid=None, label=None, group: int | str = 0, confidence: float = 0.96) -> None:
        for m in pattern.finditer(text):
            value = m.group(group)
            start, end = m.span(group)
            if valid is not None and not valid(value):
                continue
            if label is not None and not _labelled(text, start, label):
                continue
            add(kind, start, end, subtype, confidence)

    # People.
    for m in _SSN.finditer(text):
        if _valid_itin(m.group(0)):
            add("INTL_ID", *m.span(), "INTL_ID.us_itin")
        elif _valid_ssn(m.group(0)):
            add("INTL_ID", *m.span(), "INTL_ID.us_ssn", 0.94)
    for m in _SSN_BARE.finditer(text):
        if _labelled(text, m.start(), _SSN_LABEL) and (_valid_ssn(m.group(0)) or _valid_itin(m.group(0))):
            add("INTL_ID", *m.span(), "INTL_ID.us_itin" if _valid_itin(m.group(0)) else "INTL_ID.us_ssn")
    scan(_MBI, "INTL_ID", "INTL_ID.us_mbi")
    scan(_NINO, "INTL_ID", "INTL_ID.uk_nino")
    scan(_NHS, "INTL_ID", "INTL_ID.uk_nhs", _valid_nhs, _NHS_LABEL)
    for m in _MRZ_LINE2.finditer(text):
        if _mrz_check(m["doc"], m["dc"]) and _mrz_check(m["dob"], m["bc"]) and _mrz_check(m["exp"], m["ec"]):
            add("INTL_ID", *m.span(), "INTL_ID.passport_mrz")
            line1 = _MRZ_LINE1.search(text, max(0, m.start() - 47), m.start())
            if line1:
                add("INTL_ID", *line1.span(), "INTL_ID.passport_mrz")
    scan(_PASSPORT, "INTL_ID", "INTL_ID.passport", label=_PASSPORT_LABEL, confidence=0.92)
    scan(_SIN, "INTL_ID", "INTL_ID.ca_sin", lambda v: _luhn(_digits(v)), _SIN_LABEL)
    scan(_SIN, "INTL_ID", "INTL_ID.au_tfn", _valid_tfn, _TFN_LABEL)
    scan(_STEUER, "INTL_ID", "INTL_ID.de_tax_id", _valid_steuer_id, _STEUER_LABEL)
    scan(_NIR, "INTL_ID", "INTL_ID.fr_nir", _valid_nir)
    scan(_DNI, "INTL_ID", "INTL_ID.es_dni", _valid_dni)
    scan(_CF, "INTL_ID", "INTL_ID.it_cf", _valid_codice_fiscale)
    scan(_BSN, "INTL_ID", "INTL_ID.nl_bsn", _valid_bsn, _BSN_LABEL)
    scan(_NRN, "INTL_ID", "INTL_ID.be_nrn", _valid_belgian_nrn)
    scan(_NRN_BARE, "INTL_ID", "INTL_ID.be_nrn", _valid_belgian_nrn, _NRN_LABEL)
    scan(_NIF, "INTL_ID", "INTL_ID.pt_nif", _valid_nif, _NIF_LABEL)
    scan(_PESEL, "INTL_ID", "INTL_ID.pl_pesel", _valid_pesel, _PESEL_LABEL)
    scan(_SE_PNR, "INTL_ID", "INTL_ID.se_pnr", _valid_swedish_pnr)
    scan(_SE_PNR_SHORT, "INTL_ID", "INTL_ID.se_pnr", _valid_swedish_pnr, _SE_PNR_LABEL)
    scan(_HETU, "INTL_ID", "INTL_ID.fi_hetu", _valid_hetu)
    scan(_PPSN, "INTL_ID", "INTL_ID.ie_ppsn", _valid_ppsn, _PPSN_LABEL)
    scan(_AHV, "INTL_ID", "INTL_ID.ch_ahv", _valid_ahv)
    scan(_PAN, "INTL_ID", "INTL_ID.in_pan")
    scan(_AADHAAR, "INTL_ID", "INTL_ID.in_aadhaar", lambda v: _verhoeff(_digits(v)), _AADHAAR_LABEL)
    scan(_NRIC, "INTL_ID", "INTL_ID.sg_nric", _valid_nric)

    # Companies and tax registrations.
    scan(_EIN, "INTL_ORG_ID", "INTL_ORG_ID.us_ein", label=_EIN_LABEL)
    # Most VAT formats have no public check digit; in Chinese prose a prefix plus digits is far
    # more often a filing or order number (编号 CZ2025120001), so there it needs a VAT label.
    for m in _VAT.finditer(text):
        value = m.group(0)
        if value.startswith("DE") and not _valid_de_vat(value):
            continue
        labelled = _labelled(text, m.start(), _VAT_LABEL)
        if not labelled and not value.startswith("DE") and _HAN.search(text[max(0, m.start() - 20) : m.end() + 20]):
            continue
        add("INTL_ORG_ID", *m.span(), "INTL_ORG_ID.eu_vat", 0.96 if labelled else 0.9)
    scan(_CH_UID, "INTL_ORG_ID", "INTL_ORG_ID.ch_uid", _valid_ch_uid)
    scan(_UK_COMPANY, "INTL_ORG_ID", "INTL_ORG_ID.uk_company", label=_UK_COMPANY_LABEL)
    scan(_LEI, "INTL_ORG_ID", "INTL_ORG_ID.lei", lambda v: _mod97(v) == 1)
    scan(_DUNS, "INTL_ORG_ID", "INTL_ORG_ID.duns", label=_DUNS_LABEL)

    # Banks.
    for m in _IBAN.finditer(text):
        compact = m.group(0).replace(" ", "")
        if _IBAN_LENGTHS.get(compact[:2]) == len(compact) and _mod97(compact[4:] + compact[:4]) == 1:
            add("BANK_ACCOUNT", *m.span(), "BANK_ACCOUNT.iban")
    scan(_BIC, "BANK_ACCOUNT", "BANK_ACCOUNT.swift", lambda v: v[4:6] in _COUNTRIES, _BIC_LABEL)
    scan(_SORT_CODE, "BANK_ACCOUNT", "BANK_ACCOUNT.uk_sort_code", label=_SORT_CODE_LABEL)
    scan(_ABA, "BANK_ACCOUNT", "BANK_ACCOUNT.us_routing", _valid_aba, _ABA_LABEL)
    scan(_ACCOUNT_EN, "BANK_ACCOUNT", "BANK_ACCOUNT.account", label=_ACCOUNT_EN_LABEL, confidence=0.92)
    scan(_CARD, "BANK_ACCOUNT", "BANK_ACCOUNT.card", lambda v: _luhn(_digits(v)))

    # Phones written the national way (no +country code). UK and Chinese landlines share the
    # 0xx xxxx xxxx shape (020 London, 021 Shanghai), so Chinese prose around one keeps it Chinese.
    scan(_US_PHONE, "PHONE", "PHONE.international")
    for m in _UK_PHONE.finditer(text):
        if not _HAN.search(text[max(0, m.start() - 20) : m.end() + 20]):
            add("PHONE", *m.span(), "PHONE.international", 0.92)

    # Postcodes.
    scan(_UK_POSTCODE, "POSTAL_CODE", "POSTAL_CODE.uk")
    scan(_CA_POSTCODE, "POSTAL_CODE", "POSTAL_CODE.ca")
    scan(_US_ZIP, "POSTAL_CODE", "POSTAL_CODE.us", group="zip")
    scan(_ZIP_LABELLED, "POSTAL_CODE", "POSTAL_CODE.us", group="zip", confidence=0.92)

    # Vehicles: the check digit is mandatory in North America and China, optional in Europe.
    for m in _VIN.finditer(text):
        if _valid_vin(m.group(0)) or _labelled(text, m.start(), _VIN_LABEL):
            add("OTHER_NUMBER", *m.span(), "OTHER_NUMBER.vin")

    # Amounts and dates in European notation.
    for pattern in (_EURO_AMOUNT, _CODE_SUFFIX_AMOUNT):
        for m in pattern.finditer(text):
            if re.search(r"€|EUR|Euro|CHF|GBP|£|USD|CAD|AUD|NZD|JPY|SGD|HKD|SEK|NOK|DKK|INR|CNY|RMB", m.group(0)):
                add("MONEY", *m.span(), "MONEY.foreign")
    for m in _DOT_DATE.finditer(text):
        if _valid_date(int(m["y"]), int(m["m"]), int(m["d"])):
            add("DATE", *m.span(), "DATE.full", 0.92)

    return items


def subtype_of(entity_type: str, value: str) -> str | None:
    """Subtype of a value found elsewhere (manual marks), when its shape alone tells."""
    for item in detect_intl_fields(value):
        if item.entity_type == entity_type and item.start == 0 and item.end == len(value):
            return item.subtype
    return None
