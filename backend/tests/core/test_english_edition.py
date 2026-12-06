"""English / SZZZ_REGION=global edition checks on the unified backend."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.core import config
from app.core.messages_en import MESSAGES, to_english
from app.domain.lexicon import TOKEN_LABELS, LocalLexicon, _token_parts, token_aliases
from app.domain.models import EntityItem, RedactionMap
from app.domain.restorer import PLACEHOLDER_PATTERN, restore_text
from app.recognition.redactor import DISPLAY_LABELS, _is_redaction_placeholder_value, redact_text
from app.recognition.rules.any_rules import BUILTIN_HINTS, EXTRA_ENTITY_LABELS, catalog_payload
from app.services.document_service import (
    _EXPORTED_SUFFIX,
    _EXPORTED_TOKEN,
    _MASKED_EXPORT_SUFFIX,
    guess_kind_from_name,
)

HAN = re.compile(r"[\u4e00-\u9fff]")
BACKEND_DIR = Path(__file__).resolve().parents[2]


class ToEnglishTest(unittest.TestCase):
    def test_concurrent_mapping_conflicts_translate_without_leaking_chinese(self) -> None:
        exact = to_english("原文已分配其他占位符，不能保存冲突映射。")
        templated = to_english("占位符 {{PHONE_0001}} 映射冲突，请重新脱敏后保存。")
        self.assertIn("different placeholder", exact)
        self.assertIn("{{PHONE_0001}}", templated)
        self.assertIn("Redact the file again", templated)
        self.assertIsNone(HAN.search(exact + templated))

    def test_exact_messages(self) -> None:
        self.assertEqual(to_english("文件不存在"), "File not found.")
        self.assertEqual(to_english("请先登录"), "Sign in to continue.")
        self.assertEqual(to_english("服务器处理失败，请稍后重试"), "Something went wrong on the server. Try again later.")

    def test_templates_fill_in_values(self) -> None:
        self.assertEqual(to_english("文件超过 40MB。"), "Files can't be larger than 40 MB.")
        self.assertEqual(to_english("暂不支持的文件类型：.key"), "Unsupported file type: .key")
        self.assertEqual(
            to_english("试用期间最多处理 5 个文件，注册后不限数量"),
            "Guests can process up to 5 files. Sign up for unlimited files.",
        )
        self.assertEqual(
            to_english("检测到图片型或扫描型 PDF（页码：2、5）。请在设置中打开「PDF OCR 兜底」，将使用管理员配置的 MinerU API 解析整份文档。"),
            "This PDF has image-only or scanned pages (pages 2, 5). Turn on “PDF OCR fallback” in Settings to parse "
            "the whole document with the MinerU API your admin set up.",
        )

    def test_nested_and_joined_messages(self) -> None:
        self.assertEqual(
            to_english("无法读取 PDF：PDF 已加密，当前版本不支持输入密码解密，请先在本地解密后再上传。"),
            "Couldn't read the PDF: This PDF is encrypted, and password-protected PDFs aren't supported yet. "
            "Decrypt it locally and upload it again.",
        )
        self.assertEqual(
            to_english("生产配置不安全：生产环境必须启用 Secure Cookie；配置 SZZZ_OIDC_ISSUER 后必须同时设置 SZZZ_OIDC_CLIENT_ID"),
            "Unsafe production configuration: Secure cookies must be enabled in production; "
            "SZZZ_OIDC_CLIENT_ID must be set when SZZZ_OIDC_ISSUER is configured",
        )

    def test_unknown_text_is_returned_unchanged(self) -> None:
        self.assertEqual(to_english("Already English."), "Already English.")
        self.assertEqual(to_english("没有收录的消息"), "没有收录的消息")
        self.assertEqual(to_english(""), "")

    def test_table_values_are_english(self) -> None:
        for chinese, english in MESSAGES.items():
            self.assertIsNone(HAN.search(english), chinese)

    def test_exported_suffixes_accept_english_and_chinese_names(self) -> None:
        for stem in ("合同_redacted", "合同_blacked_out", "合同_masked (2)", "合同_脱敏", "合同_涂黑", "合同_星号脱敏 (1)"):
            self.assertEqual(_EXPORTED_SUFFIX.sub("", stem), "合同", stem)
        for stem in ("合同_blacked_out", "合同_masked", "合同_涂黑 (1)", "合同_星号脱敏"):
            self.assertEqual(_MASKED_EXPORT_SUFFIX.sub("", stem), "合同", stem)
        for stem in ("合同_redacted", "合同_脱敏", "合同_blacked", "合同"):
            self.assertIsNone(_MASKED_EXPORT_SUFFIX.search(stem), stem)
        self.assertIsNone(_EXPORTED_SUFFIX.search("合同_redact"))

    def test_kind_from_name_accepts_both_languages(self) -> None:
        self.assertEqual(guess_kind_from_name("合同_restored.pdf"), "restored")
        self.assertEqual(guess_kind_from_name("合同_还原.pdf"), "restored")
        self.assertEqual(guess_kind_from_name("合同_redacted.txt"), "redacted")
        self.assertEqual(guess_kind_from_name("合同_脱敏.txt"), "redacted")
        self.assertEqual(guess_kind_from_name("合同.txt"), "source")

    def test_underscore_labels_parse_in_every_token_regex(self) -> None:
        for token in ("{{ID_NUMBER_0001}}", "{{BANK_ACCOUNT_0012}}", "{{INTL_ID_0003}}", "{{ORG_ABBR_0100}}"):
            label, number = _token_parts(token)
            self.assertEqual(f"{{{{{label}_{number:04d}}}}}", token)
            self.assertIn(token, token_aliases(token))
            self.assertTrue(PLACEHOLDER_PATTERN.fullmatch(token), token)
            self.assertTrue(_EXPORTED_TOKEN.fullmatch(token), token)
            self.assertTrue(_is_redaction_placeholder_value(token), token)


if config.is_global_region():

    class _IsolatedLexicon(unittest.TestCase):
        def setUp(self) -> None:
            self.tmp = TemporaryDirectory()
            self.previous = {
                key: os.environ.get(key)
                for key in ("SZZZ_LEXICON_PATH", "SZZZ_LEXICON_ISOLATE", "SZZZ_NER_BACKEND")
            }
            os.environ["SZZZ_LEXICON_PATH"] = str(Path(self.tmp.name) / "lexicon.json")
            os.environ["SZZZ_LEXICON_ISOLATE"] = "0"
            os.environ["SZZZ_NER_BACKEND"] = "raner"
            import app.domain.lexicon as lexicon_mod

            lexicon_mod._cached = None
            lexicon_mod._cached_path = None

        def tearDown(self) -> None:
            import app.domain.lexicon as lexicon_mod

            lexicon_mod._cached = None
            lexicon_mod._cached_path = None
            for key, value in self.previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            self.tmp.cleanup()

    class EnglishPlaceholderTest(_IsolatedLexicon):
        def test_token_labels_are_short_uppercase_ascii(self) -> None:
            for entity_type, label in TOKEN_LABELS.items():
                self.assertRegex(label, r"^[A-Z][A-Z_]*[A-Z]$", entity_type)
            self.assertEqual(len(set(TOKEN_LABELS.values())), len(TOKEN_LABELS))
            self.assertEqual(TOKEN_LABELS["PERSON"], "NAME")
            self.assertEqual(TOKEN_LABELS["ID_CARD"], "ID_NUMBER")

        def test_redaction_writes_english_tokens(self) -> None:
            text = "Contact 联系人：李四，电话13800138000，邮箱 li.si@example.com。"
            redacted, redaction_map = redact_text(text, source_file="a.txt")
            tokens = {item.original_text: item.redacted_text for item in redaction_map.items}
            self.assertEqual(tokens["李四"], "{{NAME_0001}}")
            self.assertEqual(tokens["13800138000"], "{{PHONE_0001}}")
            self.assertEqual(tokens["li.si@example.com"], "{{EMAIL_0001}}")
            for token in tokens.values():
                self.assertIsNone(HAN.search(token), token)
                self.assertIn(token, redacted)

        def test_redact_then_restore_round_trips(self) -> None:
            text = "Contact 联系人：李四，ID 身份证号：110101199003071234，email li.si@example.com, phone 13800138000."
            redacted, redaction_map = redact_text(text, source_file="a.txt", entity_types=list(TOKEN_LABELS))
            self.assertIn("{{ID_NUMBER_0001}}", redacted)
            self.assertNotIn("李四", redacted)
            self.assertEqual(restore_text(redacted, redaction_map), text)
            self.assertEqual(restore_text(redacted), text)

        def test_lexicon_numbers_continue_after_underscore_labels(self) -> None:
            lexicon = LocalLexicon(Path(self.tmp.name) / "numbers.json")
            self.assertEqual(lexicon.assign("ID_CARD", "110101199003071234"), "{{ID_NUMBER_0001}}")
            self.assertEqual(lexicon.assign("ID_CARD", "110101199003071235"), "{{ID_NUMBER_0002}}")
            reloaded = LocalLexicon(Path(self.tmp.name) / "numbers.json")
            self.assertEqual(reloaded.assign("ID_CARD", "110101199003071236"), "{{ID_NUMBER_0003}}")
            mapping = reloaded.token_to_original()
            self.assertEqual(mapping["{{ID_NUMBER_0002}}"], "110101199003071235")

        def test_restore_with_map_uses_english_tokens(self) -> None:
            redaction_map = RedactionMap(
                source_file="a.txt",
                items=[
                    EntityItem(id="1", original_text="Acme 有限公司", redacted_text="{{ORG_0001}}", entity_type="ORGANIZATION", source="test", confidence=1, start=0, end=10),
                    EntityItem(id="2", original_text="6222021234567890128", redacted_text="{{BANK_ACCOUNT_0001}}", entity_type="BANK_ACCOUNT", source="test", confidence=1, start=11, end=30),
                ],
            )
            self.assertEqual(
                restore_text("{{ORG_0001}} 账号 {{BANK_ACCOUNT_0001}}", redaction_map),
                "Acme 有限公司 账号 6222021234567890128",
            )

    class EnglishLabelTest(unittest.TestCase):
        def test_display_labels_have_no_chinese(self) -> None:
            for mapping in (DISPLAY_LABELS, EXTRA_ENTITY_LABELS, BUILTIN_HINTS):
                for key, label in mapping.items():
                    self.assertIsNone(HAN.search(label), f"{key}: {label}")
            self.assertEqual(DISPLAY_LABELS["PERSON"], "Name")
            self.assertEqual(DISPLAY_LABELS["ID_CARD"], "Chinese ID number")
            self.assertEqual(DISPLAY_LABELS["EMPTY_FIELD"], "Blank field")

        def test_field_picker_catalog_labels_have_no_chinese(self) -> None:
            payload = catalog_payload()
            self.assertIsNone(HAN.search(payload["source"]["name"]))
            for entry in payload["types"]:
                self.assertIsNone(HAN.search(entry["label"]), entry["id"])
                self.assertIsNone(HAN.search(entry["hint"]), entry["id"])
                for subtype in entry["subtypes"]:
                    self.assertIsNone(HAN.search(subtype["label"]), subtype["id"])
                    self.assertIsNone(HAN.search(subtype["example"]), subtype["id"])

    class EnglishFileNameTest(unittest.TestCase):
        def test_export_names_use_english_suffixes(self) -> None:
            from app.services.engine import _output_name

            self.assertEqual(_output_name("合同.docx", "placeholder", ".docx"), "合同_redacted.docx")
            self.assertEqual(_output_name("合同.pdf", "black_box", ".pdf"), "合同_blacked_out.pdf")
            self.assertEqual(_output_name("合同.pdf", "asterisk", ".pdf"), "合同_masked.pdf")

    class AdminSeedTest(unittest.TestCase):
        def _seed_with(self, display_name: str) -> str:
            from sqlalchemy import create_engine
            from sqlalchemy.orm import Session

            from app.core.db import _seed
            from app.core.orm import Base, User

            engine = create_engine("sqlite://")
            Base.metadata.create_all(engine)
            with Session(engine) as session:
                session.add(User(id="u1", username=config.admin_username(), password_hash="x", display_name=display_name, role="admin"))
                session.commit()
                _seed(session)
                return session.get(User, "u1").display_name

        def test_seed_renames_the_old_default_admin_name(self) -> None:
            self.assertEqual(self._seed_with("管理员"), "Administrator")

        def test_seed_keeps_a_chosen_admin_name(self) -> None:
            self.assertEqual(self._seed_with("Dana"), "Dana")

    class EnglishApiErrorTest(unittest.TestCase):
        def setUp(self) -> None:
            self.tmp = TemporaryDirectory()
            root = Path(self.tmp.name)
            keys = ("SZZZ_DATA_DIR", "SZZZ_ADMIN_USERNAME", "SZZZ_ADMIN_PASSWORD", "SZZZ_LEXICON_ISOLATE", "SZZZ_NER_BACKEND")
            self.previous = {key: os.environ.get(key) for key in keys}
            os.environ["SZZZ_DATA_DIR"] = str(root / "data")
            os.environ["SZZZ_ADMIN_USERNAME"] = "admin"
            os.environ["SZZZ_ADMIN_PASSWORD"] = "admin12345"
            os.environ["SZZZ_LEXICON_ISOLATE"] = "1"
            os.environ["SZZZ_NER_BACKEND"] = "raner"
            import app.core.db as db_mod

            db_mod.engine = None
            db_mod.SessionLocal = None
            from app.api.web import create_app

            self.client = TestClient(create_app())

        def tearDown(self) -> None:
            for key, value in self.previous.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            self.tmp.cleanup()

        def test_http_exception_detail_is_english(self) -> None:
            response = self.client.get("/api/auth/me")
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json(), {"error": "Sign in to continue."})

        def test_value_error_is_english(self) -> None:
            response = self.client.post(
                "/api/auth/register",
                json={"email": "alice@example.com", "username": "alice", "password": "secret12", "display_name": "alice"},
            )
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post("/api/restore-text", json={"redacted_text": "{{NAME_0099}}"})
            self.assertEqual(response.status_code, 400, response.text)
            self.assertEqual(
                response.json(), {"error": "Your account has no redaction records yet, so there's nothing to restore."}
            )

        def test_redact_and_restore_through_the_api(self) -> None:
            self.client.post(
                "/api/auth/register",
                json={"email": "bob@example.com", "username": "bob", "password": "secret12", "display_name": "bob"},
            )
            text = "Signed by 联系人：李四, phone 13800138000."
            redacted = self.client.post("/api/redact-text", json={"text": text})
            self.assertEqual(redacted.status_code, 200, redacted.text)
            body = redacted.json()
            self.assertIn("{{NAME_0001}}", body["redacted_text"])
            self.assertIn("{{PHONE_0001}}", body["redacted_text"])
            restored = self.client.post("/api/restore-text", json={"redacted_text": body["redacted_text"]})
            self.assertEqual(restored.status_code, 200, restored.text)
            self.assertEqual(restored.json()["restored_text"], text)

        def test_download_names_are_english(self) -> None:
            self.client.post(
                "/api/auth/register",
                json={"email": "carol@example.com", "username": "carol", "password": "secret12", "display_name": "carol"},
            )
            uploaded = self.client.post(
                "/api/documents/upload",
                files={"file": ("合同.txt", "联系人：李四。".encode("utf-8"), "text/plain")},
            )
            doc_id = uploaded.json()["id"]
            redacted = self.client.post(
                "/api/redact-text",
                json={"text": "联系人：李四。", "source_file": "合同.txt", "document_id": doc_id, "entity_types": ["PERSON"]},
            )
            self.assertEqual(redacted.status_code, 200, redacted.text)

            def attachment_name(response) -> str:
                return unquote(response.headers["content-disposition"].split("''", 1)[1])

            both = self.client.get(f"/api/documents/archive?include=both&ids={doc_id}")
            self.assertEqual(both.status_code, 200, both.text)
            self.assertEqual(attachment_name(both), "originals_and_redacted.zip")
            with zipfile.ZipFile(io.BytesIO(both.content)) as archive:
                names = archive.namelist()
            self.assertEqual(set(names), {"originals/合同.txt", "redacted/合同_redacted.txt", "manifest.json"})
            for name in names:
                self.assertIsNone(HAN.search(name.split("/")[0]), name)

            single = self.client.get(f"/api/documents/archive?include=redacted&single=true&ids={doc_id}")
            self.assertEqual(single.status_code, 200, single.text)
            self.assertEqual(attachment_name(single), "合同_redacted.txt")

else:

    class GlobalEnglishEditionSubprocessTest(unittest.TestCase):
        def test_full_english_edition_suite_under_global_region(self) -> None:
            env = dict(os.environ)
            env["SZZZ_REGION"] = "global"
            env["SZZZ_LEXICON_ISOLATE"] = "1"
            proc = subprocess.run(
                [sys.executable, "-m", "unittest", "tests.core.test_english_edition"],
                cwd=str(BACKEND_DIR),
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc.returncode, 0, f"{proc.stdout}\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
