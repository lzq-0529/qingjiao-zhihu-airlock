import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from app.core import config
from app.recognition.redactor import detect_entities, redact_text
from app.recognition.rules.any_rules import catalog_payload
from app.recognition.rules.field_subtypes import SUBTYPE_IDS, classify
from app.recognition.rules.intl_rules import detect_intl_fields

BACKEND_DIR = Path(__file__).resolve().parents[2]


def found(text: str) -> set[tuple[str, str]]:
    return {(i.subtype, i.original_text) for i in detect_intl_fields(text)}


class IntlRulesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.env = mock.patch.dict(os.environ, {"SZZZ_NER_BACKEND": "raner"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()

    def test_personal_ids(self) -> None:
        cases = [
            ("SSN: 123-45-6789", "INTL_ID.us_ssn", "123-45-6789"),
            ("ITIN 912-70-1234", "INTL_ID.us_itin", "912-70-1234"),
            ("SSN: 123456789", "INTL_ID.us_ssn", "123456789"),
            ("Medicare 1EG4-TE5-MK73", "INTL_ID.us_mbi", "1EG4-TE5-MK73"),
            ("NI number AB 12 34 56 C", "INTL_ID.uk_nino", "AB 12 34 56 C"),
            ("NHS No: 943 476 5919", "INTL_ID.uk_nhs", "943 476 5919"),
            ("Passport No.: 123456789", "INTL_ID.passport", "123456789"),
            ("护照号码：E12345678", "INTL_ID.passport", "E12345678"),
            ("SIN: 046 454 286", "INTL_ID.ca_sin", "046 454 286"),
            ("TFN: 123 456 782", "INTL_ID.au_tfn", "123 456 782"),
            ("Steuer-ID: 65929970489", "INTL_ID.de_tax_id", "65929970489"),
            ("NIR 1 84 12 76 451 089 46", "INTL_ID.fr_nir", "1 84 12 76 451 089 46"),
            ("DNI 12345678Z, NIE X1234567L", "INTL_ID.es_dni", "X1234567L"),
            ("Codice Fiscale RSSMRA85T10A562S", "INTL_ID.it_cf", "RSSMRA85T10A562S"),
            ("BSN: 111222333", "INTL_ID.nl_bsn", "111222333"),
            ("Rijksregisternummer 85.07.30-033.28", "INTL_ID.be_nrn", "85.07.30-033.28"),
            ("NIF: 123456789", "INTL_ID.pt_nif", "123456789"),
            ("PESEL: 44051401359", "INTL_ID.pl_pesel", "44051401359"),
            ("personnummer 811228-9874", "INTL_ID.se_pnr", "811228-9874"),
            ("HETU 131052-308T", "INTL_ID.fi_hetu", "131052-308T"),
            ("PPSN: 1234567T", "INTL_ID.ie_ppsn", "1234567T"),
            ("AHV 756.9217.0769.85", "INTL_ID.ch_ahv", "756.9217.0769.85"),
            ("PAN ABCPE1234F", "INTL_ID.in_pan", "ABCPE1234F"),
            ("Aadhaar: 2345 6789 0124", "INTL_ID.in_aadhaar", "2345 6789 0124"),
            ("NRIC S1234567D", "INTL_ID.sg_nric", "S1234567D"),
        ]
        for text, subtype, value in cases:
            self.assertIn((subtype, value), found(text), text)

    def test_passport_machine_readable_zone(self) -> None:
        text = "P<UTOERIKSSON<<ANNA<MARIA<<<<<<<<<<<<<<<<<<<\nL898902C36UTO7408122F1204159ZE184226B<<<<<10"
        self.assertEqual({s for s, _ in found(text)}, {"INTL_ID.passport_mrz"})
        self.assertEqual(len(detect_intl_fields(text)), 2)
        self.assertEqual(found(text.replace("L898902C36", "L898902C37")), set())

    def test_company_and_tax_numbers(self) -> None:
        self.assertIn(("INTL_ORG_ID.eu_vat", "DE136695976"), found("USt-IdNr. DE136695976"))
        self.assertNotIn("INTL_ORG_ID.eu_vat", {s for s, _ in found("USt-IdNr. DE136695975")})
        self.assertIn(("INTL_ORG_ID.us_ein", "12-3456789"), found("EIN: 12-3456789"))
        self.assertIn(("INTL_ORG_ID.uk_company", "01234567"), found("Registered in England and Wales with company number 01234567"))
        self.assertIn(("INTL_ORG_ID.ch_uid", "CHE-116.281.710"), found("UID CHE-116.281.710"))
        self.assertIn(("INTL_ORG_ID.lei", "5493001KJTIIGC8Y1R12"), found("LEI 5493001KJTIIGC8Y1R12"))
        self.assertIn(("INTL_ORG_ID.duns", "15-048-3782"), found("D-U-N-S Number: 15-048-3782"))

    def test_bank_codes(self) -> None:
        self.assertIn(("BANK_ACCOUNT.iban", "DE89 3704 0044 0532 0130 00"), found("IBAN DE89 3704 0044 0532 0130 00"))
        self.assertIn(("BANK_ACCOUNT.iban", "GB82WEST12345698765432"), found("IBAN GB82WEST12345698765432"))
        self.assertEqual(found("IBAN GB82WEST12345698765433"), set())
        self.assertIn(("BANK_ACCOUNT.swift", "DEUTDEFF500"), found("SWIFT: DEUTDEFF500"))
        self.assertEqual(found("Please DEUTDEFF500 now"), set())
        self.assertIn(("BANK_ACCOUNT.us_routing", "021000021"), found("Routing number: 021000021"))
        self.assertEqual(
            found("Sort code: 12-34-56, Account number: 31926819"),
            {("BANK_ACCOUNT.uk_sort_code", "12-34-56"), ("BANK_ACCOUNT.account", "31926819")},
        )
        self.assertIn(("BANK_ACCOUNT.card", "4111-1111-1111-1111"), found("Card 4111-1111-1111-1111"))

    def test_phones_postcodes_vehicles_amounts_dates(self) -> None:
        self.assertEqual(
            found("Call (415) 555-0123 or 020 7946 0958 or 07700 900123"),
            {("PHONE.international", "(415) 555-0123"), ("PHONE.international", "020 7946 0958"), ("PHONE.international", "07700 900123")},
        )
        self.assertEqual(
            found("London SW1A 1AA, Toronto M5V 3L9, San Francisco, CA 94103"),
            {("POSTAL_CODE.uk", "SW1A 1AA"), ("POSTAL_CODE.ca", "M5V 3L9"), ("POSTAL_CODE.us", "94103")},
        )
        self.assertIn(("OTHER_NUMBER.vin", "1M8GDM9AXKP042788"), found("VIN 1M8GDM9AXKP042788"))
        self.assertIn(("MONEY.foreign", "€1.234,56"), found("Fee €1.234,56 due"))
        self.assertIn(("MONEY.foreign", "1,234.56 USD"), found("Fee 1,234.56 USD due"))
        self.assertIn(("DATE.full", "31.12.2026"), found("Signed 31.12.2026"))

    def test_ambiguous_numbers_need_their_label(self) -> None:
        for text in ("Order 111222333 shipped", "Ref 123456789", "Invoice 44051401359", "Ticket 2345 6789 0124", "Ref 12-3456789"):
            self.assertEqual(found(text), set(), text)

    def test_chinese_filings_stay_quiet(self) -> None:
        cases = [
            "发明专利：ZL202011109663.9（法兰气密性检测）",
            "北京证券交易所出具的《受理通知书》（编号CZ2025120001）。",
            "联系电话 400-626-3333 传真 010-12345678",
            "电话 021 6123 4567，邮编 200120",
        ]
        for text in cases:
            subtypes = {s for s, _ in found(text)}
            self.assertFalse(subtypes & {"INTL_ID.se_pnr", "INTL_ORG_ID.eu_vat", "PHONE.international"}, text)


if config.is_global_region():

    class IntlPipelineGlobalTest(unittest.TestCase):
        def setUp(self) -> None:
            self.env = mock.patch.dict(os.environ, {"SZZZ_NER_BACKEND": "raner", "SZZZ_LEXICON_ISOLATE": "1"})
            self.env.start()

        def tearDown(self) -> None:
            self.env.stop()

        def test_masked_with_overseas_placeholders_and_subtypes(self) -> None:
            text = "Employee SSN: 123-45-6789, IBAN DE89 3704 0044 0532 0130 00."
            redacted, mapping = redact_text(text, entity_types=["INTL_ID", "BANK_ACCOUNT"])
            self.assertNotIn("123-45-6789", redacted)
            self.assertNotIn("DE89", redacted)
            self.assertIn("{{INTL_ID_0001}}", redacted)
            self.assertEqual(
                {(i.entity_type, i.subtype) for i in mapping.items},
                {("INTL_ID", "INTL_ID.us_ssn"), ("BANK_ACCOUNT", "BANK_ACCOUNT.iban")},
            )
            narrowed = redact_text(text, entity_types=["INTL_ID", "BANK_ACCOUNT", "-BANK_ACCOUNT.iban"])[1].items
            self.assertEqual([i.original_text for i in narrowed], ["123-45-6789"])

        def test_detected_through_the_full_pipeline(self) -> None:
            items = {(i.entity_type, i.original_text) for i in detect_entities("Contact: NI number AB 12 34 56 C, London SW1A 1AA")}
            self.assertIn(("INTL_ID", "AB 12 34 56 C"), items)
            self.assertIn(("POSTAL_CODE", "SW1A 1AA"), items)

        def test_catalog_and_classification(self) -> None:
            types = {t["id"]: t for t in catalog_payload()["types"]}
            self.assertEqual(types["INTL_ID"]["group"], "number")
            self.assertIn("INTL_ID.uk_nino", {s["id"] for s in types["INTL_ID"]["subtypes"]})
            self.assertIn("INTL_ORG_ID.lei", {s["id"] for s in types["INTL_ORG_ID"]["subtypes"]})
            for kind, value, expected in [
                ("INTL_ID", "AB 12 34 56 C", "INTL_ID.uk_nino"),
                ("BANK_ACCOUNT", "DE89 3704 0044 0532 0130 00", "BANK_ACCOUNT.iban"),
                ("POSTAL_CODE", "SW1A 1AA", "POSTAL_CODE.uk"),
                ("POSTAL_CODE", "100101", "POSTAL_CODE.cn"),
                ("OTHER_NUMBER", "1M8GDM9AXKP042788", "OTHER_NUMBER.vin"),
            ]:
                self.assertEqual(classify(kind, value), expected, value)
                self.assertIn(expected, SUBTYPE_IDS)

else:

    class IntlPipelineGlobalSubprocessTest(unittest.TestCase):
        def test_intl_pipeline_in_global_region(self) -> None:
            env = dict(os.environ)
            env["SZZZ_REGION"] = "global"
            env["SZZZ_LEXICON_ISOLATE"] = "1"
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "tests.recognition.test_intl_rules.IntlPipelineGlobalTest"],
                cwd=str(BACKEND_DIR),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"{proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
