// The sample on an empty workbench opens already redacted, so a first visit shows the result
// without a round trip. Captured from /api/redact-text with the default field types and
// enhanced recognition; regenerate it if SAMPLE_TEXT or the recogniser changes.
export const SAMPLE_NAME = "示例文本";

export const SAMPLE_TEXT = "张三与北京星河科技有限公司签署《数据处理服务合同》。\n联系电话：13812345678，邮箱：zhangsan@example.com。\n合同金额人民币12,000.50元，签署日期2026年5月1日。";

export const SAMPLE_REDACTION = {
  "redacted_text": "{{人名_0001}}与{{机构_0002}}签署《数据处理服务合同》。\n联系电话：{{电话_0001}}，邮箱：{{邮箱_0001}}。\n合同金额人民币12,000.50元，签署日期2026年5月1日。",
  "redaction_map": {
    "source_file": "示例文本.txt",
    "created_at": "2026-09-28T10:04:24.937419+00:00",
    "tool_version": "0.1.0",
    "items": [
      {
        "id": "PERSON_0001",
        "original_text": "张三",
        "redacted_text": "{{人名_0001}}",
        "entity_type": "PERSON",
        "source": "modelscope-raner",
        "confidence": 0.4143022894859314,
        "start": 0,
        "end": 2,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null
      },
      {
        "id": "ORGANIZATION_0002",
        "original_text": "北京星河科技有限公司",
        "redacted_text": "{{机构_0002}}",
        "entity_type": "ORGANIZATION",
        "source": "modelscope-raner",
        "confidence": 0.3742690086364746,
        "start": 3,
        "end": 13,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null
      },
      {
        "id": "PHONE_0003",
        "original_text": "13812345678",
        "redacted_text": "{{电话_0001}}",
        "entity_type": "PHONE",
        "source": "contract-field",
        "confidence": 1.0,
        "start": 32,
        "end": 43,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null
      },
      {
        "id": "EMAIL_0004",
        "original_text": "zhangsan@example.com",
        "redacted_text": "{{邮箱_0001}}",
        "entity_type": "EMAIL",
        "source": "contract-field",
        "confidence": 1.0,
        "start": 47,
        "end": 67,
        "confirmed": false,
        "role": null,
        "field_name": null,
        "custom_type_id": null,
        "rule_id": null
      }
    ],
    "exclusions": [],
    "regions": [],
    "region_exclusions": [],
    "pdf_layout": {},
    "source_digest": "ac3bf3fc79547644d72a7274cdbcfb1d3959fcac1f557ab1cbbde6f774c76053",
    "source_binary_digest": null,
    "redaction_mode": "placeholder",
    "locked_types": [],
    "review_revision": 0,
    "statistics": {
      "total": 4,
      "region_total": 0,
      "PERSON": 1,
      "ORGANIZATION": 1,
      "PHONE": 1,
      "EMAIL": 1
    }
  },
  "redaction_hints": []
};
