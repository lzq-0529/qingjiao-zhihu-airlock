// The sample on an empty workbench opens already redacted, so a first visit shows the result
// without a round trip. Captured from /api/redact-text with the default field types and
// enhanced recognition; regenerate it if SAMPLE_TEXT or the recogniser changes.
export const SAMPLE_NAME = "Sample text";

export const SAMPLE_TEXT = "Northwind Analytics Ltd. signed the Data Processing Agreement with Contoso Health GmbH.\nBilling contact: phone +44 20 7946 0958, email billing@northwind-analytics.co.uk.\nPayments go to IBAN GB82 WEST 1234 5698 7654 32. Contract value GBP 12,000.50, signed on 1 May 2026.";

export const SAMPLE_REDACTION = {
  "redacted_text": "{{ORG_0001}} signed the Data Processing Agreement with {{ORG_0002}}.\nBilling contact: phone {{PHONE_0001}}, email {{EMAIL_0001}}.\nPayments go to IBAN {{BANK_ACCOUNT_0001}}. Contract value GBP 12,000.50, signed on 1 May 2026.",
  "redaction_map": {
    "source_file": "Sample text.txt",
    "created_at": "2026-10-13T08:23:46.211949+00:00",
    "tool_version": "0.1.0",
    "items": [
      {
        "id": "ORGANIZATION_0001",
        "original_text": "Northwind Analytics Ltd.",
        "redacted_text": "{{ORG_0001}}",
        "entity_type": "ORGANIZATION",
        "source": "english-org-regex",
        "confidence": 0.9,
        "start": 0,
        "end": 24,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null,
        "subtype": null
      },
      {
        "id": "ORGANIZATION_0002",
        "original_text": "Contoso Health GmbH",
        "redacted_text": "{{ORG_0002}}",
        "entity_type": "ORGANIZATION",
        "source": "english-org-regex",
        "confidence": 0.9,
        "start": 67,
        "end": 86,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null,
        "subtype": null
      },
      {
        "id": "PHONE_0003",
        "original_text": "+44 20 7946 0958",
        "redacted_text": "{{PHONE_0001}}",
        "entity_type": "PHONE",
        "source": "format-rule",
        "confidence": 0.96,
        "start": 111,
        "end": 127,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null,
        "subtype": "PHONE.international"
      },
      {
        "id": "EMAIL_0004",
        "original_text": "billing@northwind-analytics.co.uk",
        "redacted_text": "{{EMAIL_0001}}",
        "entity_type": "EMAIL",
        "source": "regex",
        "confidence": 1,
        "start": 135,
        "end": 168,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null,
        "subtype": null
      },
      {
        "id": "BANK_ACCOUNT_0005",
        "original_text": "GB82 WEST 1234 5698 7654 32",
        "redacted_text": "{{BANK_ACCOUNT_0001}}",
        "entity_type": "BANK_ACCOUNT",
        "source": "intl-rule",
        "confidence": 0.96,
        "start": 190,
        "end": 217,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null,
        "subtype": "BANK_ACCOUNT.iban"
      }
    ],
    "exclusions": [],
    "regions": [],
    "region_exclusions": [],
    "pdf_layout": {},
    "source_digest": "11f711aaaec5b1b6ee121f9f818495e095e6097110dab08d926c53e37d4e1a86",
    "source_binary_digest": null,
    "redaction_mode": "placeholder",
    "locked_types": [],
    "review_revision": 0,
    "statistics": {
      "total": 5,
      "region_total": 0,
      "ORGANIZATION": 2,
      "PHONE": 1,
      "EMAIL": 1,
      "BANK_ACCOUNT": 1
    }
  },
  "redaction_hints": []
};
