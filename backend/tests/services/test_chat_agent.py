import os
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path

from app.services import chat_agent

AGNES_KEY = "wk-agnes-test-key-0123456789abcdef"

class ChatAgentTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.previous = {
            "SZZZ_LLM_CONFIG": os.environ.get("SZZZ_LLM_CONFIG"),
            "OPENAI_API_KEY": os.environ.get("OPENAI_API_KEY"),
            "OPENAI_BASE_URL": os.environ.get("OPENAI_BASE_URL"),
            "AGNES_API_KEY": os.environ.get("AGNES_API_KEY"),
            "AGNES_BASE_URL": os.environ.get("AGNES_BASE_URL"),
            "DEEPSEEK_API_KEY": os.environ.get("DEEPSEEK_API_KEY"),
            "DEEPSEEK_BASE_URL": os.environ.get("DEEPSEEK_BASE_URL"),
            "DASHSCOPE_API_KEY": os.environ.get("DASHSCOPE_API_KEY"),
            "DASHSCOPE_BASE_URL": os.environ.get("DASHSCOPE_BASE_URL"),
            "SZZZ_BAI_FREE_MODELS": os.environ.get("SZZZ_BAI_FREE_MODELS"),
            "SZZZ_CHAT_MODEL": os.environ.get("SZZZ_CHAT_MODEL"),
            "SZZZ_CHAT_WEB_SEARCH": os.environ.get("SZZZ_CHAT_WEB_SEARCH"),
            "COMPOSIO_API_KEY": os.environ.get("COMPOSIO_API_KEY"),
        }
        os.environ["SZZZ_LLM_CONFIG"] = str(Path(self.tmp.name) / "llm.json")
        for key in (
            "OPENAI_API_KEY",
            "OPENAI_BASE_URL",
            "AGNES_API_KEY",
            "AGNES_BASE_URL",
            "DEEPSEEK_API_KEY",
            "DEEPSEEK_BASE_URL",
            "DASHSCOPE_API_KEY",
            "DASHSCOPE_BASE_URL",
            "SZZZ_BAI_FREE_MODELS",
            "SZZZ_CHAT_MODEL",
            "SZZZ_CHAT_WEB_SEARCH",
            "COMPOSIO_API_KEY",
        ):
            os.environ.pop(key, None)
        chat_agent._memory_settings.clear()
        chat_agent._defaults_ready = False
        chat_agent._composio_last_error = ""
        chat_agent._TOOLS = None
        self.original_daily_free_models = chat_agent.daily_free_models
        chat_agent.daily_free_models = lambda *_args, **_kwargs: {
            "checked_at": 1,
            "models": [
                {"id": "qwen3.8-flash", "name": "Qwen3.8-Flash"},
                {"id": "hy3", "name": "Hy3"},
                {"id": "mimo-v2.5", "name": "MiMo-V2.5"},
            ],
            "stale": False,
        }

    def tearDown(self):
        chat_agent.daily_free_models = self.original_daily_free_models
        for key, value in self.previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.tmp.cleanup()

    def test_document_brief_includes_name_and_entities(self):
        brief = chat_agent.document_brief(
            {
                "name": "合同.docx",
                "source_text": "修杉杉律师拟代理北京二商",
                "redacted_text": "【人名1】律师拟代理【机构1】",
                "entities": [
                    {
                        "entity_type": "PERSON",
                        "original_text": "修杉杉",
                        "redacted_text": "【人名1】",
                    }
                ],
            }
        )
        self.assertIn("合同.docx", brief)
        self.assertNotIn("修杉杉", brief)
        self.assertIn("【人名1】", brief)
        self.assertIn("人名", brief)
        self.assertIn("1 处", brief)
        self.assertIn("不是待填空", brief)
        self.assertIn("原样保留占位符", brief)

    def test_agent_instructions_teach_placeholder_reading(self):
        text = chat_agent.AGENT_INSTRUCTIONS
        self.assertIn("不是缺字、不是待填空", text)
        self.assertIn("不是完整专名", text)
        self.assertIn("原样保留出现过的占位符", text)
        self.assertIn("编号不同不自动等于", text)
        self.assertIn("不要单开一节「请回填占位符」", text)

    def test_save_and_status(self):
        chat_agent.save_settings({"agnes_api_key": AGNES_KEY, "model": "gpt-4.1-mini", "web_search": True})
        status = chat_agent.chat_status()
        self.assertTrue(status["configured"])
        self.assertTrue(status["agnes_configured"])
        self.assertEqual(status["model"], "agnes-3.0-flash")
        self.assertFalse(status["web_search"])

    def test_empty_api_key_does_not_clear_existing(self):
        chat_agent.save_settings({"api_key": "sk-keep-me", "base_url": "https://example.com/v1"})
        chat_agent.save_settings({"api_key": "", "model": "qwen3.8-flash"})
        self.assertEqual(chat_agent.load_settings().api_key, "sk-keep-me")

    def test_password_like_bai_key_is_rejected_and_healed(self):
        chat_agent.save_settings({"api_key": "sk-real-key", "base_url": "https://api.b.ai/v1"})
        with self.assertRaises(ValueError):
            chat_agent.save_settings({"api_key": "admin12345"})
        self.assertTrue(chat_agent.load_settings().api_key.startswith("sk-"))
        chat_agent._write_stored({"api_key": "admin12345", "base_url": "https://api.b.ai/v1", "model": "qwen3.8-flash"})
        chat_agent._defaults_ready = True
        healed = chat_agent.load_settings()
        self.assertEqual(healed.api_key, "")
        self.assertNotIn("api_key", chat_agent._read_stored())

    def test_friendly_chat_error_maps_invalid_key_format(self):
        message = chat_agent._friendly_chat_error(
            RuntimeError("Errorcode:40101 Invalid api_key format")
        )
        self.assertIn("sk-", message)
        self.assertIn("登录密码", message)

    def test_friendly_chat_error_maps_provider_account_problems(self):
        not_activated = chat_agent._friendly_chat_error(
            RuntimeError("Error code: 400 - {'error': {'message': 'The product is not activated.'}}")
        )
        self.assertIn("百炼", not_activated)
        self.assertIn("开通", not_activated)
        no_balance = chat_agent._friendly_chat_error(RuntimeError("Error code: 402 - Insufficient Balance"))
        self.assertIn("余额", no_balance)

    def test_friendly_chat_error_maps_missing_tool(self):
        message = chat_agent._friendly_chat_error(
            RuntimeError("Tool web_search not found in agent 脱敏问答助手")
        )
        self.assertIn("web_search", message)
        self.assertIn("Composio", message)

    def test_run_bound_web_search_without_key_explains(self):
        original = chat_agent._http_web_search
        chat_agent._http_web_search = lambda query: ""
        try:
            message = chat_agent._run_bound_web_search("今日新闻")
        finally:
            chat_agent._http_web_search = original
        self.assertIn("Composio", message)

    def test_run_bound_web_search_uses_project_key(self):
        chat_agent.save_settings({"composio_api_key": "ak_dummy_project"})
        original_execute = chat_agent._execute_composio_search
        original_http = chat_agent._http_web_search
        chat_agent._execute_composio_search = lambda query, user_id: f"命中:{query}:{user_id}"
        chat_agent._http_web_search = lambda query: "不应走到 HTTP"
        try:
            message = chat_agent._run_bound_web_search("北京天气", "u42")
        finally:
            chat_agent._execute_composio_search = original_execute
            chat_agent._http_web_search = original_http
        self.assertEqual(message, "命中:北京天气:u42")

    def test_custom_base_url_disables_hosted_web_search(self):
        chat_agent.save_settings({"api_key": "sk-test", "base_url": "https://example.com/v1", "web_search": True})
        self.assertFalse(chat_agent.chat_status()["web_search"])

    def test_only_agnes_is_listed(self):
        settings = chat_agent.ensure_default_settings()
        self.assertFalse(settings.agnes_api_key)
        self.assertEqual(settings.model, "agnes-3.0-flash")
        chat_agent.save_settings({"api_key": "sk-bai-test", "dashscope_api_key": "sk-dashscope-test", "deepseek_api_key": "sk-deepseek-test"})
        status = chat_agent.chat_status()
        self.assertEqual([item["id"] for item in status["models"]], ["agnes-3.0-flash"])
        self.assertFalse(status["configured"])
        self.assertEqual(status["models"][0]["status"], "未配置密钥")
        self.assertEqual(status["model"], "")

        chat_agent.save_settings({"agnes_api_key": AGNES_KEY})
        status = chat_agent.chat_status()
        self.assertTrue(status["configured"])
        self.assertEqual(status["model"], "agnes-3.0-flash")
        self.assertEqual(status["models"][0]["name"], "Agnes 3.0 Flash")
        self.assertEqual(status["models"][0]["status"], "免费可用")
        self.assertEqual(status["agnes_base_url"], chat_agent.DEFAULT_AGNES_BASE_URL)
        self.assertFalse(status["composio"])

    def test_bai_free_models_stay_delisted(self):
        chat_agent.save_settings({"api_key": "sk-bai-test", "base_url": "https://api.b.ai/v1", "bai_free_models": True})
        self.assertNotIn("hy3", [item["id"] for item in chat_agent.available_models()])
        self.assertEqual(chat_agent.resolve_model("hy3"), "")
        chat_agent.save_settings({"agnes_api_key": AGNES_KEY})
        self.assertEqual(chat_agent.resolve_model("hy3"), "agnes-3.0-flash")

    def test_saved_delisted_model_falls_back_to_agnes(self):
        chat_agent._write_stored({"api_key": "sk-test", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash"})
        settings = chat_agent.ensure_default_settings()
        self.assertEqual(settings.model, "agnes-3.0-flash")
        os.environ["AGNES_API_KEY"] = AGNES_KEY
        resolved = chat_agent._resolved_chat_settings(chat_agent.load_settings(), "deepseek-flash")
        self.assertEqual(resolved.model, "agnes-3.0-flash")
        self.assertEqual(resolved.api_key, AGNES_KEY)
        self.assertEqual(resolved.base_url, chat_agent.DEFAULT_AGNES_BASE_URL)

    def test_agnes_credentials_are_kept_apart_and_hidden(self):
        chat_agent.save_settings(
            {
                "api_key": "sk-bai-test",
                "base_url": "https://api.b.ai/v1",
                "agnes_api_key": AGNES_KEY,
                "agnes_base_url": "https://apihub.agnes-ai.com/v1",
            }
        )
        settings = chat_agent.load_settings()
        resolved = chat_agent._resolved_chat_settings(settings, "agnes-3.0-flash")
        self.assertEqual(resolved.api_key, AGNES_KEY)
        self.assertEqual(resolved.base_url, "https://apihub.agnes-ai.com/v1")
        self.assertEqual(resolved.upstream_model, "")
        status = chat_agent.chat_status()
        for secret in (AGNES_KEY, "sk-bai-test"):
            self.assertNotIn(secret, str(status))
            self.assertNotIn(secret, repr(settings))
            self.assertNotIn(secret, repr(resolved))

    def test_agnes_key_format(self):
        with self.assertRaises(ValueError):
            chat_agent.save_settings({"agnes_api_key": "admin12345"})
        chat_agent.save_settings({"agnes_api_key": AGNES_KEY})
        chat_agent.save_settings({"agnes_api_key": "", "model": "agnes-3.0-flash"})
        self.assertEqual(chat_agent.load_settings().agnes_api_key, AGNES_KEY)
        os.environ["AGNES_API_KEY"] = "sk-from-env-0123456789abcdef"
        self.assertEqual(chat_agent.load_settings().agnes_api_key, "sk-from-env-0123456789abcdef")

    def test_friendly_chat_error_maps_rate_limit(self):
        message = chat_agent._friendly_chat_error(RuntimeError("Error code: 429 - Too Many Requests"))
        self.assertIn("请求太多", message)

    @unittest.skipUnless(chat_agent._sdk_available(), "openai-agents not installed")
    def test_agent_model_sends_upstream_model_name(self):
        settings = chat_agent.ChatSettings(
            api_key="sk-dashscope-test",
            base_url=chat_agent.DEFAULT_DASHSCOPE_BASE_URL,
            model="glm-5.3-flash",
            upstream_model="ZHIPU/GLM-5.3-Flash",
        )
        self.assertEqual(chat_agent._bound_agent_model(settings).model, "ZHIPU/GLM-5.3-Flash")

    def test_dashscope_key_is_validated_and_kept(self):
        with self.assertRaises(ValueError):
            chat_agent.save_settings({"dashscope_api_key": "admin12345"})
        chat_agent.save_settings({"dashscope_api_key": "sk-dashscope-test"})
        chat_agent.save_settings({"dashscope_api_key": "", "model": "glm-5.3-flash"})
        self.assertEqual(chat_agent.load_settings().dashscope_api_key, "sk-dashscope-test")

    @unittest.skipUnless(os.name == "posix", "POSIX permission bits are verified on Linux CI")
    def test_saved_key_has_private_posix_permissions(self):
        chat_agent.save_settings({"dashscope_api_key": "sk-dashscope-test"})
        mode = Path(os.environ["SZZZ_LLM_CONFIG"]).stat().st_mode & 0o777
        self.assertEqual(mode, 0o600)

    def test_dashscope_env_overrides_stored_key(self):
        chat_agent.save_settings({"dashscope_api_key": "sk-stored"})
        os.environ["DASHSCOPE_API_KEY"] = "sk-from-env"
        self.assertEqual(chat_agent.load_settings().dashscope_api_key, "sk-from-env")

    def test_composio_key_is_saved_without_admin_form(self):
        chat_agent.save_settings({"composio_api_key": "cmp_test_key"})
        self.assertEqual(chat_agent._composio_key(), "cmp_test_key")
        self.assertTrue(chat_agent.chat_status()["composio"])

    def test_sanitize_composio_error_hides_key(self):
        msg = chat_agent._sanitize_composio_error(
            Exception("Error code: 401 - Invalid API key: ck_DUMMYKEYFORTEST123"),
            consumer=True,
        )
        self.assertNotIn("DUMMY", msg)
        self.assertIn("消费者密钥", msg)

    def test_consumer_key_is_detected(self):
        self.assertTrue(chat_agent._is_consumer_key("ck_abc12345"))
        self.assertFalse(chat_agent._is_consumer_key("ak_abc12345"))
        self.assertFalse(chat_agent._is_consumer_key(""))

    def test_invalid_composio_key_is_explained(self):
        chat_agent.save_settings({"composio_api_key": "ak_bad_key"})

        def fake_mount(user_id):
            err = chat_agent._sanitize_composio_error(Exception("Error code: 401 - Invalid API key: ak_SECRET"))
            chat_agent._composio_last_error = err
            return [], [], err

        original = chat_agent._composio_mount
        chat_agent._composio_mount = fake_mount
        try:
            agent = chat_agent._build_agent(chat_agent.load_settings(), use_search=False, user_id="u1")
        finally:
            chat_agent._composio_mount = original
        self.assertIn("项目密钥无效", agent.instructions)
        self.assertNotIn("SECRET", agent.instructions)
        self.assertIn("不要编造检索结果", agent.instructions)

    def test_consumer_key_attaches_mcp_server(self):
        chat_agent.save_settings({"composio_api_key": "ck_dummy_consumer"})
        sentinel = object()

        def fake_mount(user_id):
            return [], [sentinel], ""

        original = chat_agent._composio_mount
        chat_agent._composio_mount = fake_mount
        try:
            agent = chat_agent._build_agent(chat_agent.load_settings(), use_search=False, user_id="u1")
        finally:
            chat_agent._composio_mount = original
        self.assertEqual(agent.mcp_servers, [sentinel])
        self.assertIn("已接通", agent.instructions)
        names = [getattr(tool, "name", "") or getattr(tool, "__name__", "") for tool in agent.tools]
        self.assertIn("web_search", names)

    def test_save_marketplace_key_replaces_invalid(self):
        chat_agent.save_settings({"composio_api_key": "ck_old_invalid"})
        chat_agent._composio_last_error = "Composio 平台密钥无效。"
        probes = []

        def fake_probe(key):
            probes.append(key)
            return "" if key == "ck_new_valid_key" else "Composio 平台密钥无效。"

        original = chat_agent._probe_composio_key
        chat_agent._probe_composio_key = fake_probe
        try:
            msg = chat_agent.save_tool_marketplace_key_value("ck_new_valid_key")
        finally:
            chat_agent._probe_composio_key = original
        self.assertIn("已保存", msg)
        self.assertEqual(chat_agent._composio_key(), "ck_new_valid_key")
        self.assertEqual(chat_agent._composio_last_error, "")
        self.assertEqual(probes, ["ck_new_valid_key"])

    def test_save_marketplace_key_refuses_working_key(self):
        chat_agent.save_settings({"composio_api_key": "ck_working_key"})
        chat_agent._composio_last_error = ""

        def fake_probe(key):
            return ""

        original = chat_agent._probe_composio_key
        chat_agent._probe_composio_key = fake_probe
        try:
            msg = chat_agent.save_tool_marketplace_key_value("ck_another_key")
        finally:
            chat_agent._probe_composio_key = original
        self.assertIn("已由管理员开通", msg)
        self.assertEqual(chat_agent._composio_key(), "ck_working_key")

    def test_attach_brief_to_messages_appends_cited_file(self):
        messages = chat_agent.attach_brief_to_messages(
            [{"role": "user", "content": "文档里有几个机构？"}],
            "文档名：销售日历.xlsx\n字段统计：\n- 机构 12 处",
        )
        self.assertIn("文档里有几个机构？", messages[0]["content"])
        self.assertIn("【已引用脱敏文件", messages[0]["content"])
        self.assertIn("销售日历.xlsx", messages[0]["content"])
        self.assertIn("机构 12 处", messages[0]["content"])

    def test_run_chat_requires_key(self):
        chat_agent._defaults_ready = True
        Path(os.environ["SZZZ_LLM_CONFIG"]).write_text("{}", encoding="utf-8")
        with self.assertRaises(RuntimeError):
            chat_agent.run_chat([{"role": "user", "content": "你好"}])

    def test_run_chat_uses_injected_runner(self):
        os.environ["AGNES_API_KEY"] = AGNES_KEY

        class Result:
            final_output = "这是测试回复"

        seen = {}

        def fake_runner(agent, messages, brief):
            seen["messages"] = messages
            seen["brief"] = brief
            seen["name"] = agent.name
            return Result()

        reply = chat_agent.run_chat(
            [{"role": "user", "content": "当前文档里有谁？"}],
            {"name": "样本.txt", "source_text": "张三", "entities": []},
            runner=fake_runner,
        )
        self.assertEqual(reply["reply"], "这是测试回复")
        self.assertEqual(reply["model"], "agnes-3.0-flash")
        self.assertIn("当前文档里有谁？", seen["messages"][0]["content"])
        self.assertIn("【已引用脱敏文件", seen["messages"][0]["content"])
        self.assertIn("样本.txt", seen["messages"][0]["content"])
        self.assertIn("样本.txt", seen["brief"])

    def test_normalize_keeps_more_than_twenty_short_messages(self):
        messages = [
            {"role": "user" if index % 2 == 0 else "assistant", "content": f"第{index}句"}
            for index in range(40)
        ]
        cleaned = chat_agent._normalize_messages(messages)
        self.assertEqual(len(cleaned), 40)
        self.assertEqual(cleaned[0]["content"], "第0句")
        self.assertEqual(cleaned[-1]["content"], "第39句")

    def test_normalize_folds_oversized_history(self):
        messages = [
            {"role": "user" if index % 2 == 0 else "assistant", "content": ("旧内容" + str(index)) * 400}
            for index in range(30)
        ]
        cleaned = chat_agent._normalize_messages(messages)
        self.assertLess(len(cleaned), 30)
        self.assertIn("更早的对话已折叠", cleaned[0]["content"])
        self.assertIn("旧内容0", cleaned[0]["content"])
        self.assertTrue(cleaned[-1]["content"].startswith("旧内容29"))
        self.assertLessEqual(sum(len(item["content"]) for item in cleaned), chat_agent.HISTORY_CHAR_BUDGET + 200)

    def test_tool_status_maps_search_and_files(self):
        self.assertEqual(chat_agent._tool_status_text("web_search"), "正在检索公开资料…")
        self.assertEqual(chat_agent._tool_status_text("read_redacted_file"), "正在读取脱敏稿…")
        self.assertEqual(chat_agent._tool_status_text("TAVILY_TAVILY_SEARCH"), "正在检索公开资料…")
        self.assertEqual(chat_agent._tool_status_text(""), "正在思考…")
        event = type("E", (), {"type": "run_item_stream_event", "name": "tool_called", "item": type("I", (), {"tool_name": "web_search"})()})()
        self.assertIn("检索", chat_agent._event_status(event))
        done = type("E", (), {"type": "run_item_stream_event", "name": "tool_output", "item": None})()
        self.assertIn("整理", chat_agent._event_status(done))


class ChatReadyHelperTest(unittest.TestCase):
    def test_source_without_redacted_text_is_not_ready(self):
        from types import SimpleNamespace

        from app.services.document_service import is_chat_ready

        source = SimpleNamespace(kind="source", redacted_text="")
        self.assertFalse(is_chat_ready(source))
        self.assertTrue(is_chat_ready(source, {"redacted_text": "【人名1】已处理"}))
        self.assertTrue(is_chat_ready(SimpleNamespace(kind="generated", redacted_text="")))


if __name__ == "__main__":
    unittest.main()
