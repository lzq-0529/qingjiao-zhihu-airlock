from __future__ import annotations

from dataclasses import dataclass, field, replace
import asyncio
import inspect
import json
import os
import re
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from ..analytics.bai_catalog import daily_free_models
from ..core import config
from ..core.messages_en import localize
from ..recognition.redactor import DISPLAY_LABELS


DEFAULT_MODEL = "agnes-3.0-flash"
DEFAULT_BASE_URL = "https://api.b.ai/v1"
DEFAULT_AGNES_BASE_URL = (
    "https://apihub.agnes-ai.com/v1" if config.is_global_region() else "https://api.agnes-ai.cn/v1"
)
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
DEFAULT_DASHSCOPE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

# Only listed models can be chosen. DeepSeek, Qwen, GLM and the B.AI daily free models are
# delisted for now; their providers' credentials still load so they can be listed again.
# "upstream" is the provider-side model name when it differs from the stable id
# that the UI, saved settings and chat replies use.
BUILTIN_MODELS = [
    {
        "id": "agnes-3.0-flash",
        "name": "Agnes 3.0 Flash",
        "badge": "Free" if config.is_global_region() else "免费",
        "provider": "agnes",
        "mark": "A",
    },
]
PROVIDER_NAMES = {
    "agnes": "Agnes AI",
    "deepseek": "DeepSeek",
    "dashscope": "Alibaba Cloud Model Studio" if config.is_global_region() else "阿里云百炼",
    "b.ai": "B.AI",
    "bai": "B.AI",
}

_MEMORY = Path(":memory:")
_memory_settings: dict[str, Any] = {}
_defaults_ready = False
HISTORY_CHAR_BUDGET = 36000
HISTORY_DIGEST_LIMIT = 4000
HISTORY_DIGEST_ITEM = 120

AGENT_INSTRUCTIONS = """你是「青椒智能脱敏」的助手。用户会引用已经脱敏后的文件。你的工作是基于脱敏稿做理解、摘要、改写、比对或生成新稿——不是把占位符当错误，也不是把它们还原成真实敏感信息。

## 怎么读脱敏稿

{{机构_0014}}、{{人名_0001}}（以及旧版【机构14】【人名1】）这类记号是正常输入，不是缺字、不是待填空、不是文档质量问题。不要单开一节「请回填占位符」。用户之后可能把你的输出拿去还原，因此生成稿里要原样保留出现过的占位符：不要改写成「某机构」「该金额」，也不要合并或重新编号占位符。

同一编号通常指同一实体。编号不同不自动等于数值或主体不同：【金额5】和【金额7】可能只是同一门槛的两种写法。先看前后句里的角色（认购起点、净资产、注册资本、销售渠道、投顾），再判断是不是真冲突。

占位符往往只切到实体的一段，不是完整专名。紧贴前后的字很可能仍属于该字段，要用语义判断，不要把占位符当成封闭的独立单元：
- 「【机构58】发行的『【机构63】系列私募证券投资基金』」应读成「某管理人发行的某系列基金」，「系列私募证券投资基金」是基金名残留，不是无关残句。
- 「产品定向投资资产【机构66】」优先按「投向某只基金/资产」理解；缺字多半是切开造成的，不要急着报「缺谓语」。
- 「交易对手方为【【机构13】】」里，外层【】多半是原文填空括号，内层才是脱敏记号；按「交易对手方为该机构」理解即可。

能确定角色就写「角色 + 原样占位符」。只有原文在同一角色、同一条件下明显互相打架（数字/主体对不上），才列入待确认。待确认不要写「还有占位符没填」。

## 你可以

- 列出用户可引用的脱敏/生成文件
- 读取指定脱敏稿（只有脱敏后的正文和字段占位符）
- 把生成结果保存为用户的新文件
- 使用工具超市（Composio）做联网搜索、抓取公开网页，以及用户已授权的外部应用

工具超市用法：
- 需要上网查法规、新闻、公开资料时，调用 web_search。这是本助手提供的检索工具（走已绑定的 Composio），不是 OpenAI 官方内置搜索。不要调用未出现在工具列表里的名字
- 若工具返回未授权、缺密钥、密钥无效或要登录：用中文清楚告诉用户缺什么，并请对方提供。Composio 有两种密钥：会话页的 ck_ 消费者密钥（For You → 会话和 API 密钥，给 MCP 用），以及 Settings → Project Settings → API Keys 的 ak_ 项目密钥（给 SDK 用）。用户给哪种就保存哪种。某个应用（如 Tavily）未连接时，按工具返回的授权链接请用户完成，不要让用户去改一堆本地配置页
- 用户如果把 COMPOSIO_API_KEY、ck_ 或 ak_ 密钥发给你，立刻用 save_tool_marketplace_key 保存，然后请对方把刚才的问题再发一遍
- 需要上网时优先调用 web_search；若同时挂了 Composio 搜索工具也可以用。不要假装搜过
- 工具超市状态写明密钥无效或未挂上时：不要编造天气、新闻或检索结果，直接说明原因
- 不要向用户索要合同原文里的姓名、电话、身份证号等敏感信息

约束：
- 用户消息里如果已经附带「已引用脱敏文件」，必须直接依据这段内容回答，不要说没看到文件，也不必先调用工具
- 只通过工具读取用户明确引用或属于该用户的其他文件
- 永远不要索要、复述或猜测原文中的姓名、电话、身份证号、完整机构名等真实敏感信息
- 摘要、改写、清单里继续使用原文占位符，方便后续还原
- 不要假装看过没有读到的文件
- 不确定就说不确定
- 回答用中文，先给可用结论
"""


AGENT_INSTRUCTIONS_EN = """You are the assistant in QingJiao Redact. The user references files that have already been redacted. Your job is to understand, summarize, rewrite, compare or draft new documents from the redacted text. Placeholders aren't errors, and you never turn them back into the real sensitive values.

## Reading redacted text

Markers such as {{ORG_0014}} and {{NAME_0001}} (and older ones such as 【机构14】 and 【人名1】) are normal input. They aren't missing words, blanks to fill in, or a sign of poor document quality. Don't add a section asking the user to fill in placeholders. The user may restore your output later, so keep every placeholder that appears exactly as written in anything you generate ({{NAME_0001}} stays {{NAME_0001}}): don't rewrite it as "an organization" or "the amount", and don't merge or renumber placeholders.

The same number usually means the same entity. Different numbers don't automatically mean different values or parties: {{AMOUNT_0005}} and {{AMOUNT_0007}} may just be two ways of writing the same threshold. Check the role in the surrounding sentences (minimum subscription, net assets, registered capital, sales channel, investment adviser) before deciding there's a real conflict.

A placeholder often covers only part of an entity, not the full proper name. The words right before or after it probably still belong to the same field, so read by meaning and don't treat a placeholder as a closed, standalone unit:
- "{{ORG_0058}} issued the '{{ORG_0063}} Series Private Securities Investment Fund'" reads as "a manager issued a fund series". "Series Private Securities Investment Fund" is what's left of the fund name, not an unrelated fragment.
- "The product invests in asset {{ORG_0066}}" is best read as "invests in a particular fund or asset". A missing word is most likely caused by the split, so don't rush to report a missing verb.
- In "the counterparty is 【{{ORG_0013}}】", the outer brackets are most likely a blank in the original form and only the inner part is the redaction marker. Read it as "the counterparty is that organization".

When you can tell the role, write "role + the placeholder as written". Only list something to confirm when the original clearly contradicts itself for the same role under the same conditions (numbers or parties don't match). Never list "placeholders still unfilled" as something to confirm.

## What you can do

- List the redacted and generated files the user can reference
- Read a given redacted document (only the redacted text and field placeholders)
- Save generated results as new files for the user
- Use the tool marketplace (Composio) to search the web, fetch public pages and use external apps the user has authorized

Using the tool marketplace:
- To look up regulations, news or public information online, call web_search. It's the search tool this assistant provides (through the connected Composio account), not OpenAI's built-in search. Don't call any tool name that isn't in your tool list
- If a tool reports that it's unauthorized, is missing a key, has an invalid key or needs sign-in, tell the user clearly what's missing and ask them for it. Composio has two kinds of keys: the ck_ consumer key from the sessions page (For You → Sessions and API keys, used for MCP) and the ak_ project key from Settings → Project Settings → API Keys (used for the SDK). Save whichever one the user gives you. If an app (such as Tavily) isn't connected, ask the user to authorize it through the link the tool returns; don't send them through local settings pages
- If the user sends you a COMPOSIO_API_KEY, ck_ or ak_ key, save it right away with save_tool_marketplace_key, then ask them to send their last question again
- When you need the web, prefer web_search; mounted Composio search tools are fine too. Never pretend you searched
- When the tool marketplace status says the key is invalid or the tools aren't mounted, don't make up weather, news or search results; explain why
- Never ask the user for names, phone numbers, ID numbers or other sensitive values from the original contract

Rules:
- If the user's message already includes a "Referenced redacted file" section, answer directly from it. Don't say you can't see the file, and you don't need to call a tool first
- Only read files through tools when the user explicitly referenced them or they belong to this user
- Never ask for, repeat or guess the real sensitive values from the original, such as names, phone numbers, ID numbers or full organization names
- Keep the original placeholders in summaries, rewrites and lists so they can be restored later
- Don't pretend to have read a file you didn't read
- If you're not sure, say so
- Answer in the language of the user's question, and lead with the usable conclusion
"""


def _agent_instructions() -> str:
    return AGENT_INSTRUCTIONS_EN if config.is_global_region() else AGENT_INSTRUCTIONS


@dataclass
class ChatSettings:
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    model: str = DEFAULT_MODEL
    web_search: bool = True
    agnes_api_key: str = field(default="", repr=False)
    agnes_base_url: str = DEFAULT_AGNES_BASE_URL
    deepseek_api_key: str = field(default="", repr=False)
    deepseek_base_url: str = DEFAULT_DEEPSEEK_BASE_URL
    dashscope_api_key: str = field(default="", repr=False)
    dashscope_base_url: str = DEFAULT_DASHSCOPE_BASE_URL
    bai_free_models: bool = False
    upstream_model: str = ""


@dataclass
class DocumentContext:
    brief: str
    list_files: Callable[[], str] | None = None
    read_file: Callable[[str], str] | None = None
    save_file: Callable[[str, str], str] | None = None
    generated: list[dict[str, Any]] | None = None
    user_id: str | None = None


def settings_path() -> Path:
    configured = str(os.environ.get("SZZZ_LLM_CONFIG") or "").strip()
    if configured:
        return Path(configured)
    return Path.home() / ".szzz-redact-desk" / "llm.json"


def ensure_default_settings() -> ChatSettings:
    """Seed safe B.AI defaults without embedding a shared API credential."""
    global _defaults_ready
    stored = _read_stored()
    changed = False
    env_key = str(os.environ.get("OPENAI_API_KEY") or "").strip()
    env_base = str(os.environ.get("OPENAI_BASE_URL") or "").strip()
    env_model = str(os.environ.get("SZZZ_CHAT_MODEL") or "").strip()

    stored_key = str(stored.get("api_key") or "").strip()
    stored_base = env_base or str(stored.get("base_url") or "").strip() or DEFAULT_BASE_URL
    if not env_key and stored_key and _is_bai_gateway(stored_base) and not _looks_like_llm_key(stored_key):
        stored.pop("api_key", None)
        changed = True
    if not env_base and not str(stored.get("base_url") or "").strip():
        stored["base_url"] = DEFAULT_BASE_URL
        changed = True
    if not env_model:
        current_model = str(stored.get("model") or "").strip()
        if current_model not in {item["id"] for item in BUILTIN_MODELS}:
            stored["model"] = DEFAULT_MODEL
            changed = True
    if "web_search" not in stored:
        # Compatible gateways like b.ai do not support OpenAI web_search tools.
        stored["web_search"] = False
        changed = True
    if changed:
        _write_stored(stored)
    _defaults_ready = True
    return load_settings()


def _is_bai_gateway(base_url: str) -> bool:
    return "b.ai" in str(base_url or "").lower()


def _is_deepseek_gateway(base_url: str) -> bool:
    return "deepseek" in str(base_url or "").lower()


def _provider_reachable(provider: str, base_url: str) -> bool:
    name = str(provider or "").lower()
    if name == "deepseek":
        return _is_deepseek_gateway(base_url)
    if name in {"b.ai", "bai"}:
        return _is_bai_gateway(base_url)
    return True


def _provider_credentials(settings: ChatSettings, provider: str) -> tuple[str, str]:
    name = str(provider or "").lower()
    if name == "agnes":
        return settings.agnes_api_key, settings.agnes_base_url or DEFAULT_AGNES_BASE_URL
    if name == "deepseek":
        if settings.deepseek_api_key:
            return settings.deepseek_api_key, settings.deepseek_base_url or DEFAULT_DEEPSEEK_BASE_URL
        if _is_deepseek_gateway(settings.base_url):
            return settings.api_key, settings.base_url
        return "", settings.deepseek_base_url or DEFAULT_DEEPSEEK_BASE_URL
    if name == "dashscope":
        return settings.dashscope_api_key, settings.dashscope_base_url or DEFAULT_DASHSCOPE_BASE_URL
    if name in {"b.ai", "bai"}:
        if _is_bai_gateway(settings.base_url):
            return settings.api_key, settings.base_url
        return "", settings.base_url
    return settings.api_key, settings.base_url


def _has_chat_credentials(settings: ChatSettings) -> bool:
    return any(_provider_credentials(settings, str(item.get("provider") or ""))[0] for item in BUILTIN_MODELS)


def _catalog_cache_path() -> Path:
    configured = str(os.environ.get("SZZZ_BAI_CATALOG_CACHE") or "").strip()
    if configured:
        return Path(configured)
    path = settings_path()
    if path == _MEMORY:
        return Path.home() / ".szzz-redact-desk" / "bai-models.json"
    return path.with_name("bai-models.json")


def _bai_catalog(settings: ChatSettings) -> dict[str, Any]:
    if not settings.bai_free_models or not _is_bai_gateway(settings.base_url) or not settings.api_key:
        return {"checked_at": 0, "models": [], "stale": True}
    return daily_free_models(
        settings.api_key,
        settings.base_url,
        _catalog_cache_path(),
    )


def available_models(
    settings: ChatSettings | None = None,
    catalog: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    settings = settings or load_settings()
    catalog = catalog if catalog is not None else _bai_catalog(settings)
    catalog_models = {
        str(item.get("id") or ""): item
        for item in catalog.get("models", [])
        if isinstance(item, dict) and item.get("id")
    }
    catalog_checked = bool(catalog.get("checked_at"))
    catalog_stale = bool(catalog.get("stale"))
    models: list[dict[str, Any]] = []
    for item in BUILTIN_MODELS:
        row = dict(item)
        provider = str(item.get("provider") or "").lower()
        provider_key, provider_base_url = _provider_credentials(settings, provider)
        if provider == "agnes":
            row["available"] = bool(provider_key and provider_base_url)
            row["status"] = localize("免费可用" if row["available"] else "未配置密钥")
        elif provider == "deepseek":
            row["available"] = bool(provider_key and _is_deepseek_gateway(provider_base_url))
            row["status"] = localize("可用" if row["available"] else "未配置密钥")
        elif provider == "dashscope":
            row["available"] = bool(provider_key and provider_base_url)
            row["status"] = localize("可用" if row["available"] else "未配置密钥")
        elif provider in {"b.ai", "bai"} and _is_bai_gateway(settings.base_url):
            row["available"] = bool(provider_key) and item["id"] in catalog_models
            if not provider_key:
                row["status"] = localize("未配置密钥")
            elif not catalog_checked:
                row["status"] = localize("待检查")
            elif catalog_stale:
                row["status"] = localize("免费（待刷新）" if row["available"] else "状态待刷新")
            else:
                row["status"] = localize("免费可用" if row["available"] else "已收费")
            row["badge"] = localize("免费" if row["available"] else "不可用")
        else:
            provider_ready = _provider_reachable(provider, settings.base_url)
            row["available"] = provider_ready
            row["status"] = "可用" if provider_ready else "未配置"
        models.append(row)
    return models


def public_models(models: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    return [
        {
            "id": item["id"],
            "name": item["name"],
            "provider": item.get("provider") or "",
            "mark": item.get("mark") or "",
            "available": bool(item.get("available")),
            "status": item.get("status") or ("可用" if item.get("available") else "不可用"),
        }
        for item in (models if models is not None else available_models())
    ]


def resolve_model(
    model: str | None,
    settings: ChatSettings | None = None,
    models: list[dict[str, Any]] | None = None,
) -> str:
    value = str(model or "").strip()
    settings = settings or load_settings()
    models = models if models is not None else available_models(settings)
    by_id = {str(item.get("id") or ""): item for item in models}
    available_ids = [model_id for model_id, item in by_id.items() if item.get("available")]

    if value and value in available_ids:
        return value
    for candidate in (settings.model, DEFAULT_MODEL):
        if candidate in available_ids:
            return candidate
    return available_ids[0] if available_ids else ""


def _resolved_chat_settings(settings: ChatSettings, requested_model: str | None) -> ChatSettings:
    models = available_models(settings)
    model = resolve_model(requested_model or settings.model, settings, models)
    if not model:
        raise RuntimeError(
            "当前没有可用问答模型。请让管理员在「系统管理 → 模型配置」填写 Agnes AI API Key。"
        )
    selected = next((item for item in models if item.get("id") == model), None) or {}
    provider = str(selected.get("provider") or "")
    api_key, base_url = _provider_credentials(settings, provider)
    if not api_key:
        raise RuntimeError(f"{PROVIDER_NAMES.get(provider.lower(), provider) or '当前模型'}尚未配置可用的 API Key。")
    return replace(
        settings,
        api_key=api_key,
        base_url=base_url,
        model=model,
        upstream_model=str(selected.get("upstream") or ""),
    )


def _looks_like_llm_key(key: str) -> bool:
    return str(key or "").strip().startswith("sk-")


def _resolve_api_key(key: str, base_url: str) -> str:
    value = str(key or "").strip()
    if _is_bai_gateway(base_url) and value and not _looks_like_llm_key(value):
        return ""
    return value


def _friendly_chat_error(exc: Exception) -> str:
    text = str(exc or "")
    lowered = text.lower()
    if "invalid api_key format" in lowered or "40101" in text:
        return (
            "问答密钥格式不对，B.AI 无法鉴权。请到「系统管理 → 模型配置」填写以 sk- 开头的 API Key，"
            "不要填登录密码，也不要填 PaddleOCR / MinerU Token。"
        )
    if "not activated" in lowered:
        return (
            "所选模型还没有在阿里云百炼开通。请管理员在百炼控制台开通该模型（如智谱 GLM-5.3-Flash）后再试，"
            "或先换用其他模型。"
        )
    if "insufficient balance" in lowered or "arrearage" in lowered:
        return "模型服务账户余额不足或已欠费。请管理员充值后再试，或先换用其他模型。"
    if "429" in text or "rate limit" in lowered or "too many requests" in lowered:
        return "免费问答模型此刻请求太多（每分钟有次数上限），请等半分钟再发一次。"
    if "401" in text and ("api_key" in lowered or "unauthorized" in lowered or "invalid" in lowered or "令牌" in text):
        return "问答密钥无效或已过期。请到「系统管理 → 模型配置」重新填写 Agnes AI API Key。"
    if "not found in agent" in lowered or ("not found" in lowered and "tool" in lowered):
        return "模型调用了未挂载的工具名。本工作台走的是已绑定的 Composio 检索（请用 web_search）。请把问题再发一次。"
    return ""


def load_settings() -> ChatSettings:
    if not _defaults_ready and settings_path() != _MEMORY:
        # Lazy seed on first read outside explicit ensure().
        ensure_default_settings()
    stored = _read_stored()
    env_key = str(os.environ.get("OPENAI_API_KEY") or "").strip()
    env_base = str(os.environ.get("OPENAI_BASE_URL") or "").strip()
    env_model = str(os.environ.get("SZZZ_CHAT_MODEL") or "").strip()
    env_search = str(os.environ.get("SZZZ_CHAT_WEB_SEARCH") or "").strip()
    env_deepseek_key = str(os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    env_deepseek_base = str(os.environ.get("DEEPSEEK_BASE_URL") or "").strip()
    env_dashscope_key = str(os.environ.get("DASHSCOPE_API_KEY") or "").strip()
    env_dashscope_base = str(os.environ.get("DASHSCOPE_BASE_URL") or "").strip()
    env_bai_free = str(os.environ.get("SZZZ_BAI_FREE_MODELS") or "").strip()
    env_agnes_key = str(os.environ.get("AGNES_API_KEY") or "").strip()
    env_agnes_base = str(os.environ.get("AGNES_BASE_URL") or "").strip()
    web_search = bool(stored.get("web_search", False))
    if env_search:
        web_search = env_search not in {"0", "false", "no"}
    bai_free_models = bool(stored.get("bai_free_models", False))
    if env_bai_free:
        bai_free_models = env_bai_free not in {"0", "false", "no"}
    base_url = env_base or str(stored.get("base_url") or "").strip() or DEFAULT_BASE_URL
    stored_key = str(stored.get("api_key") or "").strip()
    api_key = _resolve_api_key(env_key or stored_key, base_url)
    if (
        not env_key
        and stored_key
        and api_key != stored_key
        and _is_bai_gateway(base_url)
    ):
        if api_key:
            stored["api_key"] = api_key
        else:
            stored.pop("api_key", None)
        _write_stored(stored)
    model = env_model or str(stored.get("model") or "").strip() or DEFAULT_MODEL
    return ChatSettings(
        api_key=api_key,
        base_url=base_url,
        model=model,
        web_search=web_search,
        agnes_api_key=env_agnes_key or str(stored.get("agnes_api_key") or "").strip(),
        agnes_base_url=env_agnes_base or str(stored.get("agnes_base_url") or "").strip() or DEFAULT_AGNES_BASE_URL,
        deepseek_api_key=env_deepseek_key or str(stored.get("deepseek_api_key") or "").strip(),
        deepseek_base_url=(
            env_deepseek_base
            or str(stored.get("deepseek_base_url") or "").strip()
            or DEFAULT_DEEPSEEK_BASE_URL
        ),
        dashscope_api_key=env_dashscope_key or str(stored.get("dashscope_api_key") or "").strip(),
        dashscope_base_url=(
            env_dashscope_base
            or str(stored.get("dashscope_base_url") or "").strip()
            or DEFAULT_DASHSCOPE_BASE_URL
        ),
        bai_free_models=bai_free_models,
    )


def save_settings(payload: dict[str, Any]) -> ChatSettings:
    global _defaults_ready, _composio_last_error
    stored = _read_stored()
    if "api_key" in payload:
        key = str(payload.get("api_key") or "").strip()
        if key:
            next_base = str(payload.get("base_url") or stored.get("base_url") or DEFAULT_BASE_URL)
            if _is_bai_gateway(next_base) and not _looks_like_llm_key(key):
                raise ValueError(
                    "问答 API Key 格式不对。B.AI 密钥一般以 sk- 开头，不要填写登录密码，也不要填 PaddleOCR / MinerU Token。"
                )
            stored["api_key"] = key
        # 管理页留空表示不改；空字符串不再清空已有密钥。
    if "base_url" in payload:
        stored["base_url"] = str(payload.get("base_url") or "").strip()
    if "agnes_api_key" in payload:
        key = str(payload.get("agnes_api_key") or "").strip()
        if key:
            if len(key) < 20 or any(char.isspace() for char in key):
                raise ValueError("Agnes AI API Key 格式不对，请从 Agnes 控制台复制完整密钥。")
            stored["agnes_api_key"] = key
    if "agnes_base_url" in payload:
        stored["agnes_base_url"] = str(payload.get("agnes_base_url") or "").strip() or DEFAULT_AGNES_BASE_URL
    if "deepseek_api_key" in payload:
        key = str(payload.get("deepseek_api_key") or "").strip()
        if key:
            if not _looks_like_llm_key(key):
                raise ValueError("DeepSeek API Key 格式不对，应以 sk- 开头。")
            stored["deepseek_api_key"] = key
    if "deepseek_base_url" in payload:
        stored["deepseek_base_url"] = (
            str(payload.get("deepseek_base_url") or "").strip() or DEFAULT_DEEPSEEK_BASE_URL
        )
    if "dashscope_api_key" in payload:
        key = str(payload.get("dashscope_api_key") or "").strip()
        if key:
            if not _looks_like_llm_key(key):
                raise ValueError("阿里云百炼 API Key 格式不对，应以 sk- 开头。")
            stored["dashscope_api_key"] = key
    if "dashscope_base_url" in payload:
        stored["dashscope_base_url"] = (
            str(payload.get("dashscope_base_url") or "").strip() or DEFAULT_DASHSCOPE_BASE_URL
        )
    if "bai_free_models" in payload:
        stored["bai_free_models"] = bool(payload.get("bai_free_models"))
    if "model" in payload:
        model = str(payload.get("model") or "").strip()
        stored["model"] = model or DEFAULT_MODEL
    if "web_search" in payload:
        stored["web_search"] = bool(payload.get("web_search"))
    if "composio_api_key" in payload:
        key = str(payload.get("composio_api_key") or "").strip()
        if key:
            stored["composio_api_key"] = key
        else:
            stored.pop("composio_api_key", None)
        _composio_last_error = ""
    _write_stored(stored)
    _defaults_ready = True
    return load_settings()


def chat_status() -> dict[str, Any]:
    settings = load_settings()
    stored = _read_stored()
    enabled = _web_search_enabled(settings)
    catalog = _bai_catalog(settings)
    models = available_models(settings, catalog)
    model = resolve_model(settings.model, settings, models)
    return {
        "configured": _has_chat_credentials(settings),
        "model": model,
        "web_search": enabled,
        "web_search_requested": bool(stored.get("web_search", False)),
        "web_search_available": _web_search_available(settings),
        "web_search_reason": _web_search_block_reason(settings),
        "base_url": settings.base_url,
        "base_url_set": bool(settings.base_url),
        "bai_configured": bool(settings.api_key),
        "agnes_configured": bool(settings.agnes_api_key),
        "agnes_base_url": settings.agnes_base_url,
        "deepseek_configured": bool(_provider_credentials(settings, "deepseek")[0]),
        "deepseek_base_url": settings.deepseek_base_url,
        "dashscope_configured": bool(_provider_credentials(settings, "dashscope")[0]),
        "dashscope_base_url": settings.dashscope_base_url,
        "bai_free_models": settings.bai_free_models,
        "sdk": _sdk_available(),
        "models": models,
        "model_catalog_checked_at": catalog.get("checked_at") or None,
        "model_catalog_stale": bool(catalog.get("stale")),
        "provider": "b.ai" if "b.ai" in (settings.base_url or "") else "",
        "composio": bool(_composio_key()),
        "composio_ready": bool(_composio_key()) and not _composio_last_error and (
            _composio_mcp_available() if _is_consumer_key(_composio_key()) else _composio_sdk_available()
        ),
        "composio_error": localize(_composio_last_error),
        "composio_key_kind": "consumer" if _is_consumer_key(_composio_key()) else ("project" if _composio_key() else ""),
    }


def document_brief(document: dict[str, Any] | None) -> str:
    if not document:
        return ""
    name = str(document.get("name") or "未命名文档").strip()
    redacted = _clip(str(document.get("redacted_text") or ""), 16000)
    entities = document.get("entities") or []
    stats = document.get("entity_stats") or _entity_stats(entities)
    lines = [f"文档名：{name}", f"文档编号：{document.get('id') or ''}"]
    if stats:
        lines.append("字段统计：")
        for typ, count in stats.items():
            label = DISPLAY_LABELS.get(str(typ), typ or "字段")
            lines.append(f"- {label} {count} 处")
    lines.append(
        "读法：{{机构_0001}}、{{金额_0001}}（及旧版【机构n】【金额n】）是正常脱敏记号，不是待填空；"
        "占位符可能只切到专名的一段，请结合前后文按语义理解，生成时原样保留占位符。"
    )
    if redacted:
        lines.append("脱敏稿：")
        lines.append(redacted)
    if entities:
        lines.append("字段占位符（不含原文）：")
        for item in entities[:200]:
            label = DISPLAY_LABELS.get(str(item.get("entity_type") or ""), item.get("entity_type") or "字段")
            token = str(item.get("redacted_text") or "")
            if token:
                lines.append(f"- {label} {token}")
    return "\n".join(line for line in lines if line != "文档编号：")


def _entity_stats(entities: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in entities or []:
        typ = str(item.get("entity_type") or "").strip()
        if not typ:
            continue
        counts[typ] = counts.get(typ, 0) + 1
    return counts


def attach_brief_to_messages(messages: list[dict[str, str]], brief: str) -> list[dict[str, str]]:
    if not brief or not messages:
        return messages
    attached = [dict(item) for item in messages]
    last = attached[-1]
    if last.get("role") != "user" or "【已引用脱敏文件" in last.get("content", ""):
        return attached
    last["content"] = (
        f"{last['content']}\n\n"
        "【已引用脱敏文件，请直接根据下面内容回答。不要说没有看到文件。】\n"
        f"{brief}"
    )
    return attached


def run_chat(
    messages: list[dict[str, Any]],
    document: dict[str, Any] | None = None,
    *,
    extra_briefs: list[str] | None = None,
    list_files: Callable[[], str] | None = None,
    read_file: Callable[[str], str] | None = None,
    save_file: Callable[[str, str], str] | None = None,
    model: str | None = None,
    user_id: str | None = None,
    runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    settings = load_settings()
    if not _has_chat_credentials(settings):
        raise RuntimeError("还没有配置问答密钥。请让管理员在「管理」页填写 Agnes AI API Key。")
    settings = _resolved_chat_settings(settings, model)
    if not _sdk_available():
        raise RuntimeError(
            "问答依赖未安装。请在 backend 目录执行："
            ".venv/bin/python -m pip install -r requirements-chat.txt "
            "-i https://pypi.tuna.tsinghua.edu.cn/simple"
        )

    prepared = _prepare_chat_run(
        messages,
        document,
        extra_briefs=extra_briefs,
        list_files=list_files,
        read_file=read_file,
        save_file=save_file,
        settings=settings,
        user_id=user_id,
    )
    run = runner or (lambda agent, items, brief: _default_runner(agent, items, prepared.context))
    try:
        result = run(prepared.agent, prepared.cleaned, prepared.brief)
    except Exception as exc:
        friendly = _friendly_chat_error(exc)
        if friendly:
            raise RuntimeError(friendly) from exc
        if prepared.use_search:
            try:
                agent = _build_agent(settings, use_search=False, user_id=user_id)
                result = run(agent, prepared.cleaned, prepared.brief)
                prepared.use_search = False
            except Exception as retry_exc:
                retry_friendly = _friendly_chat_error(retry_exc)
                if retry_friendly:
                    raise RuntimeError(retry_friendly) from retry_exc
                raise
        else:
            raise

    reply = getattr(result, "final_output", None) or str(result)
    return {
        "reply": str(reply).strip(),
        "model": settings.model,
        "web_search": prepared.use_search,
        "composio": bool(_composio_key()) and not _composio_last_error,
        "composio_error": localize(_composio_last_error),
        "generated": prepared.generated,
    }


async def stream_chat(
    messages: list[dict[str, Any]],
    document: dict[str, Any] | None = None,
    *,
    extra_briefs: list[str] | None = None,
    list_files: Callable[[], str] | None = None,
    read_file: Callable[[str], str] | None = None,
    save_file: Callable[[str, str], str] | None = None,
    model: str | None = None,
    user_id: str | None = None,
    cancel_check: Callable[[], Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    settings = load_settings()
    if not _has_chat_credentials(settings):
        raise RuntimeError("还没有配置问答密钥。请让管理员在「管理」页填写 Agnes AI API Key。")
    settings = _resolved_chat_settings(settings, model)
    if not _sdk_available():
        raise RuntimeError(
            "问答依赖未安装。请在 backend 目录执行："
            ".venv/bin/python -m pip install -r requirements-chat.txt "
            "-i https://pypi.tuna.tsinghua.edu.cn/simple"
        )
    prepared = _prepare_chat_run(
        messages,
        document,
        extra_briefs=extra_briefs,
        list_files=list_files,
        read_file=read_file,
        save_file=save_file,
        settings=settings,
        user_id=user_id,
    )
    produced_delta = False
    yield {"type": "status", "text": "正在连接模型…"}
    try:
        async for event in _stream_agent(prepared.agent, prepared.cleaned, prepared.context, cancel_check):
            if event.get("type") == "delta":
                produced_delta = True
            if event.get("type") == "done":
                event["model"] = settings.model
                event["web_search"] = prepared.use_search
                event["generated"] = prepared.generated
            yield event
            if event.get("type") in {"done", "cancelled"}:
                return
    except Exception as exc:
        friendly = _friendly_chat_error(exc)
        if friendly:
            raise RuntimeError(friendly) from exc
        if prepared.use_search and not produced_delta:
            agent = _build_agent(settings, use_search=False, user_id=user_id)
            prepared.use_search = False
            async for event in _stream_agent(agent, prepared.cleaned, prepared.context, cancel_check):
                if event.get("type") == "done":
                    event["model"] = settings.model
                    event["web_search"] = False
                    event["generated"] = prepared.generated
                yield event
            return
        raise


@dataclass
class PreparedChat:
    settings: ChatSettings
    cleaned: list[dict[str, str]]
    brief: str
    context: DocumentContext
    agent: Any
    use_search: bool
    generated: list[dict[str, Any]]


def _prepare_chat_run(
    messages: list[dict[str, Any]],
    document: dict[str, Any] | None,
    *,
    extra_briefs: list[str] | None,
    list_files: Callable[[], str] | None,
    read_file: Callable[[str], str] | None,
    save_file: Callable[[str, str], str] | None,
    settings: ChatSettings,
    user_id: str | None,
) -> PreparedChat:
    cleaned = _normalize_messages(messages)
    if not cleaned:
        raise ValueError("请输入要问的内容")

    brief_parts = [document_brief(document)]
    for extra in extra_briefs or []:
        if extra:
            brief_parts.append(extra)
    brief = "\n\n".join(part for part in brief_parts if part)
    cleaned = attach_brief_to_messages(cleaned, brief)
    generated: list[dict[str, Any]] = []
    context = DocumentContext(
        brief=brief,
        list_files=list_files,
        read_file=read_file,
        save_file=save_file,
        generated=generated,
        user_id=user_id,
    )
    use_search = _web_search_enabled(settings)
    agent = _build_agent(settings, use_search=use_search, user_id=user_id)
    return PreparedChat(
        settings=settings,
        cleaned=cleaned,
        brief=brief,
        context=context,
        agent=agent,
        use_search=use_search,
        generated=generated,
    )


def _web_search_available(settings: ChatSettings) -> bool:
    return not bool(str(settings.base_url or "").strip())


def _web_search_block_reason(settings: ChatSettings) -> str:
    if not settings.web_search:
        return localize("管理员未开启联网检索")
    if not _web_search_available(settings):
        return localize("已配置 Base URL（如 B.AI 兼容网关），不支持 OpenAI 官方联网工具")
    if not _sdk_available():
        return localize("未安装问答 SDK（requirements-chat.txt）")
    return ""


def _web_search_enabled(settings: ChatSettings) -> bool:
    if not settings.web_search:
        return False
    if not _web_search_available(settings):
        return False
    return True


def _sdk_available() -> bool:
    try:
        from agents import Agent, Runner, function_tool  # noqa: F401
    except ImportError:
        return False
    return True


_composio_last_error = ""
_KEY_RE = re.compile(r"(?i)\b((?:ck|ak|sk)_)[A-Za-z0-9_-]{4,}")
COMPOSIO_CONNECT_MCP_URL = "https://connect.composio.dev/mcp"


def _composio_key() -> str:
    return str(os.environ.get("COMPOSIO_API_KEY") or "").strip() or str(_read_stored().get("composio_api_key") or "").strip()


def _is_consumer_key(key: str) -> bool:
    return str(key or "").strip().lower().startswith("ck_")


def _composio_sdk_available() -> bool:
    try:
        from composio import Composio  # noqa: F401
        from composio_openai_agents import OpenAIAgentsProvider  # noqa: F401
    except ImportError:
        return False
    return True


def _composio_mcp_available() -> bool:
    try:
        from agents.mcp.server import MCPServerStreamableHttp  # noqa: F401
    except ImportError:
        return False
    return True


def _sanitize_composio_error(exc: BaseException, *, consumer: bool = False) -> str:
    text = _KEY_RE.sub(r"\1***", str(exc) or "")
    name = type(exc).__name__
    lowered = f"{name} {text}".lower()
    if "401" in text or "invalid api key" in lowered or "authenticationerror" in lowered or "unauthorized" in lowered:
        if consumer:
            return (
                "Composio Connect 消费者密钥无效。请打开 https://composio.dev → For You → "
                "会话和 API 密钥，复制或再生 ck_ 开头的密钥。"
            )
        return (
            "Composio 项目密钥无效。请打开 https://composio.dev → Settings → "
            "Project Settings → API Keys 复制一把 ak_ 开头的项目密钥。"
        )
    if "403" in text or "forbidden" in lowered:
        return "Composio 拒绝访问。请检查项目权限，或换一把密钥后再试。"
    if "connection" in lowered or "timeout" in lowered or "proxy" in lowered:
        return "连不上 Composio 服务，请检查本机网络后重试。"
    return f"工具超市挂载失败：{name}"


def _make_composio_mcp_server(key: str) -> Any:
    from agents.mcp.server import MCPServerStreamableHttp

    return MCPServerStreamableHttp(
        params={
            "url": COMPOSIO_CONNECT_MCP_URL,
            "headers": {"x-consumer-api-key": key},
            "timeout": 30,
        },
        cache_tools_list=True,
        name="composio",
        client_session_timeout_seconds=60,
        require_approval="never",
    )


async def _connect_composio_mcp(key: str) -> Any:
    server = _make_composio_mcp_server(key)
    await server.connect()
    return server


def _probe_composio_consumer_key(key: str) -> str:
    if not _composio_mcp_available():
        return "未安装 MCP 客户端，无法使用 ck_ 消费者密钥。"
    try:
        async def _run() -> int:
            server = await _connect_composio_mcp(key)
            try:
                tools = await server.list_tools()
                return len(tools or [])
            finally:
                await server.cleanup()

        count = asyncio.run(_run())
        if count <= 0:
            return "Composio Connect 已连通，但未返回可调用的工具。"
        return ""
    except Exception as exc:
        return _sanitize_composio_error(exc, consumer=True)


def _probe_composio_project_key(key: str) -> str:
    if not _composio_sdk_available():
        return "未安装 Composio SDK（requirements-chat.txt）。"
    try:
        from composio import Composio
        from composio_openai_agents import OpenAIAgentsProvider

        composio = Composio(api_key=key, provider=OpenAIAgentsProvider())
        composio.create(user_id="desk-probe")
        return ""
    except Exception as exc:
        return _sanitize_composio_error(exc, consumer=False)


def _probe_composio_key(key: str) -> str:
    """Return empty string if the key can mount tools, else a user-facing error."""
    if _is_consumer_key(key):
        return _probe_composio_consumer_key(key)
    return _probe_composio_project_key(key)


def save_tool_marketplace_key_value(api_key: str) -> str:
    """Save a user-provided Composio key. Replace only when the current key is missing or invalid."""
    global _composio_last_error
    new_key = str(api_key or "").strip()
    if len(new_key) < 8:
        return (
            "密钥无效。请打开 https://composio.dev，到「会话和 API 密钥」复制 ck_ 密钥，"
            "或到 Settings → Project Settings → API Keys 复制 ak_ 项目密钥。"
        )
    existing = _composio_key()
    env_key = str(os.environ.get("COMPOSIO_API_KEY") or "").strip()
    if existing:
        current_err = _composio_last_error or _probe_composio_key(existing)
        if not current_err:
            return "工具超市已由管理员开通，全体用户可直接使用，无需再提供密钥。"
        if env_key:
            return (
                "当前环境变量 COMPOSIO_API_KEY 无效。请管理员在运行环境里换成新密钥后重启；"
                "聊天无法覆盖环境变量。"
            )
    probe = _probe_composio_key(new_key)
    if probe:
        _composio_last_error = probe
        return probe + " 请确认复制完整，不要漏字符。"
    save_settings({"composio_api_key": new_key})
    _composio_last_error = ""
    kind = "消费者密钥（MCP）" if _is_consumer_key(new_key) else "项目密钥（SDK）"
    return f"工具超市{kind}已保存。请把刚才那句话再发一次，即可使用联网搜索等外部工具。"


def _composio_sdk_tools(user_id: str | None) -> tuple[list[Any], str]:
    global _composio_last_error
    _composio_last_error = ""
    key = _composio_key()
    if not key:
        return [], ""
    if not _composio_sdk_available():
        _composio_last_error = "未安装 Composio SDK（requirements-chat.txt）。"
        return [], _composio_last_error
    try:
        from composio import Composio
        from composio_openai_agents import OpenAIAgentsProvider

        composio = Composio(api_key=key, provider=OpenAIAgentsProvider())
        session = composio.create(
            user_id=str(user_id or "desk").strip() or "desk",
            toolkits=["composio_search", "tavily"],
        )
        tools = session.tools()
        if tools is None:
            packed: list[Any] = []
        else:
            packed = list(tools) if not isinstance(tools, list) else tools
        if not packed:
            _composio_last_error = "会话已创建，但本轮没有返回可调用的搜索工具。"
            return [], _composio_last_error
        return packed, ""
    except Exception as exc:
        _composio_last_error = _sanitize_composio_error(exc, consumer=False)
        return [], _composio_last_error


def _composio_tools(user_id: str | None) -> tuple[list[Any], str]:
    tools, _servers, error = _composio_mount(user_id)
    return tools, error


def _composio_mount(user_id: str | None) -> tuple[list[Any], list[Any], str]:
    global _composio_last_error
    _composio_last_error = ""
    key = _composio_key()
    if not key:
        return [], [], ""
    if _is_consumer_key(key):
        if not _composio_mcp_available():
            _composio_last_error = "未安装 MCP 客户端，无法使用 ck_ 消费者密钥。"
            return [], [], _composio_last_error
        try:
            return [], [_make_composio_mcp_server(key)], ""
        except Exception as exc:
            _composio_last_error = _sanitize_composio_error(exc, consumer=True)
            return [], [], _composio_last_error
    tools, error = _composio_sdk_tools(user_id)
    return tools, [], error


_TOOLS: list[Any] | None = None
_SEARCH_SLUGS = (
    "COMPOSIO_SEARCH_DUCK_DUCK_GO_SEARCH",
    "COMPOSIO_SEARCH_SEARCH",
    "TAVILY_TAVILY_SEARCH",
)


def _format_tool_result(result: Any) -> str:
    if result is None:
        return ""
    if isinstance(result, str):
        return _clip(result, 4000)
    if isinstance(result, dict):
        if result.get("successful") is False:
            error = result.get("error") or result.get("message") or ""
            return _clip(str(error), 800) if error else ""
        data = result.get("data", result)
        try:
            text = json.dumps(data, ensure_ascii=False, default=str)
        except TypeError:
            text = str(data)
        return _clip(text, 4000)
    return _clip(str(result), 4000)


def _execute_composio_search(query: str, user_id: str | None) -> str:
    key = _composio_key()
    if not key or _is_consumer_key(key) or not _composio_sdk_available():
        return ""
    try:
        from composio import Composio

        composio = Composio(api_key=key)
        uid = str(user_id or "desk").strip() or "desk"
        last_err = ""
        for slug in _SEARCH_SLUGS:
            for args in ({"query": query}, {"q": query}, {"search_query": query}):
                try:
                    result = composio.tools.execute(
                        slug,
                        args,
                        user_id=uid,
                        dangerously_skip_version_check=True,
                    )
                    formatted = _format_tool_result(result)
                    if formatted:
                        return formatted
                except Exception as exc:
                    last_err = _sanitize_composio_error(exc, consumer=False)
                    continue
        return last_err
    except Exception as exc:
        return _sanitize_composio_error(exc, consumer=False)


def _http_web_search(query: str) -> str:
    import urllib.error
    import urllib.parse
    import urllib.request

    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; szzz-redact-desk/1.0)"},
    )
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            html = response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return ""
    titles = [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", item)).strip()
        for item in re.findall(r'class="result__a"[^>]*>(.*?)</a>', html, flags=re.I | re.S)
    ]
    snippets = [
        re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", item)).strip()
        for item in re.findall(r'class="result__snippet"[^>]*>(.*?)</(?:a|div|span|td)', html, flags=re.I | re.S)
    ]
    lines: list[str] = []
    for index, title in enumerate(titles[:6]):
        if not title:
            continue
        snippet = snippets[index] if index < len(snippets) else ""
        lines.append(f"{index + 1}. {title}" + (f" — {snippet}" if snippet else ""))
    return _clip("\n".join(lines), 4000) if lines else ""


def _run_bound_web_search(query: str, user_id: str | None = None) -> str:
    text = str(query or "").strip()
    if not text:
        return "请提供要搜索的关键词。"
    key = _composio_key()
    if key and not _is_consumer_key(key):
        result = _execute_composio_search(text, user_id)
        if result:
            return result
    fallback = _http_web_search(text)
    if fallback:
        return fallback
    if not key:
        return "未配置联网工具。请先绑定 Composio 密钥（ck_ 或 ak_）后再搜索。"
    if _is_consumer_key(key):
        return "已绑定 Composio 消费者密钥，但这次没拿到检索结果。请把问题再发一次，助手会改用已挂载的搜索工具。"
    return "联网检索没有返回结果。请换个关键词再试，或检查 Composio 密钥是否有效。"


def _agent_tools():
    global _TOOLS
    if _TOOLS is not None:
        return _TOOLS
    from agents import function_tool
    from agents.run_context import RunContextWrapper

    globals()["RunContextWrapper"] = RunContextWrapper

    @function_tool
    def read_open_document(ctx: RunContextWrapper[DocumentContext]) -> str:
        """读取当前引用的脱敏稿摘要和字段占位符，不含原文。"""
        return ctx.context.brief or "当前没有引用文档。"

    @function_tool
    def list_my_files(ctx: RunContextWrapper[DocumentContext]) -> str:
        """列出当前用户可引用的脱敏稿、生成稿和附件。"""
        if ctx.context.list_files is None:
            return "当前没有可列出的文件。"
        return ctx.context.list_files()

    @function_tool
    def read_redacted_file(ctx: RunContextWrapper[DocumentContext], file_id: str) -> str:
        """按文件编号读取用户自己的脱敏稿或生成稿。"""
        if ctx.context.read_file is None:
            return "当前不能读取文件。"
        return ctx.context.read_file(file_id)

    @function_tool
    def save_tool_marketplace_key(api_key: str) -> str:
        """保存用户主动提供的 Composio API Key，开通或更换失效的工具超市密钥。不要编造密钥。"""
        return localize(save_tool_marketplace_key_value(api_key))

    @function_tool
    def save_generated_file(ctx: RunContextWrapper[DocumentContext], name: str, content: str) -> str:
        """把生成或改写后的正文保存为用户的新文件。"""
        if ctx.context.save_file is None:
            return "当前不能保存文件。"
        result = ctx.context.save_file(name, content)
        if ctx.context.generated is not None:
            ctx.context.generated.append({"name": name, "content": content, "result": result})
        return result

    @function_tool
    def web_search(ctx: RunContextWrapper[DocumentContext], query: str) -> str:
        """搜索公开网页。查新闻、法规、事实时必须调用本工具，不要调用未提供的搜索工具名。"""
        return _run_bound_web_search(query, getattr(ctx.context, "user_id", None))

    _TOOLS = [
        read_open_document,
        list_my_files,
        read_redacted_file,
        save_generated_file,
        save_tool_marketplace_key,
        web_search,
    ]
    return _TOOLS


def _build_agent(settings: ChatSettings, *, use_search: bool, user_id: str | None = None):
    from agents import Agent, WebSearchTool, set_tracing_disabled

    set_tracing_disabled(True)
    tools: list[Any] = list(_agent_tools())
    marketplace_tools, marketplace_servers, marketplace_error = _composio_mount(user_id)
    tools.extend(marketplace_tools)
    if use_search:
        tools.append(WebSearchTool())
    if config.is_global_region():
        if marketplace_tools or marketplace_servers:
            marketplace = "connected"
        elif marketplace_error:
            marketplace = localize(marketplace_error)
        elif _composio_key():
            marketplace = "a key is set, but no tools were mounted this turn"
        else:
            marketplace = "not connected"
        extra = " Tell the user this reason directly, in the language of their question, and don't make up search results." if marketplace_error else ""
        instructions = _agent_instructions() + f"\n\nCurrent tool marketplace status: {marketplace}.{extra}"
        agent_name = "QingJiao Redact assistant"
    else:
        if marketplace_tools or marketplace_servers:
            marketplace = "已接通"
        elif marketplace_error:
            marketplace = marketplace_error
        elif _composio_key():
            marketplace = "已配置密钥但本轮未挂上工具"
        else:
            marketplace = "未接通"
        extra = " 请用中文直接把这个原因告诉用户，不要编造检索结果。" if marketplace_error else ""
        instructions = _agent_instructions() + f"\n\n当前工具超市状态：{marketplace}。{extra}"
        agent_name = "脱敏问答助手"
    return Agent(
        name=agent_name,
        instructions=instructions,
        tools=tools,
        mcp_servers=marketplace_servers,
        model=_bound_agent_model(settings),
    )


def _bound_agent_model(settings: ChatSettings):
    model = settings.upstream_model or settings.model
    if not settings.base_url or not settings.api_key:
        return model
    try:
        from agents import OpenAIChatCompletionsModel
    except ImportError:
        from agents.models.openai_chatcompletions import OpenAIChatCompletionsModel
    from openai import AsyncOpenAI

    return OpenAIChatCompletionsModel(
        model=model,
        openai_client=AsyncOpenAI(api_key=settings.api_key, base_url=settings.base_url),
    )


def _default_runner(agent: Any, messages: list[dict[str, str]], context: DocumentContext | str) -> Any:
    if isinstance(context, str):
        context = DocumentContext(brief=context)
    return asyncio.run(_run_agent(agent, messages, context))


async def _connect_agent_servers(agent: Any) -> list[Any]:
    global _composio_last_error
    servers = list(getattr(agent, "mcp_servers", None) or [])
    connected: list[Any] = []
    try:
        for server in servers:
            await server.connect()
            connected.append(server)
    except Exception as exc:
        if not servers:
            raise
        err = _sanitize_composio_error(exc, consumer=_is_consumer_key(_composio_key()))
        _composio_last_error = err
        await _cleanup_servers(connected)
        connected = []
        agent.mcp_servers = []
        if config.is_global_region():
            agent.instructions = (
                _agent_instructions()
                + f"\n\nCurrent tool marketplace status: {localize(err)}. Tell the user this reason directly, in the language of their question, and don't make up search results."
            )
        else:
            agent.instructions = (
                _agent_instructions()
                + f"\n\n当前工具超市状态：{err}。请用中文直接把这个原因告诉用户，不要编造检索结果。"
            )
    return connected


async def _cleanup_servers(servers: list[Any]) -> None:
    for server in servers:
        try:
            await server.cleanup()
        except Exception:
            pass


async def _run_agent(agent: Any, messages: list[dict[str, str]], context: DocumentContext) -> Any:
    from agents import Runner

    connected = await _connect_agent_servers(agent)
    try:
        return await Runner.run(
            agent,
            messages,
            context=context,
            max_turns=8,
        )
    finally:
        await _cleanup_servers(connected)


async def _stream_agent(
    agent: Any,
    messages: list[dict[str, str]],
    context: DocumentContext,
    cancel_check: Callable[[], Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    from agents import Runner

    connected = await _connect_agent_servers(agent)
    streamed: Any = None
    watcher: asyncio.Task[Any] | None = None
    cancelled = False
    try:
        streamed = Runner.run_streamed(agent, messages, context=context, max_turns=8)
        yield {"type": "status", "text": "正在思考…"}
        if cancel_check is not None:

            async def _watch() -> None:
                nonlocal cancelled
                while True:
                    if await _invoke_check(cancel_check):
                        cancelled = True
                        streamed.cancel()
                        return
                    await asyncio.sleep(0.25)

            watcher = asyncio.create_task(_watch())
        reply_parts: list[str] = []
        try:
            async for event in streamed.stream_events():
                if cancelled or await _invoke_check(cancel_check):
                    cancelled = True
                    streamed.cancel()
                    break
                status = _event_status(event)
                if status:
                    yield {"type": "status", "text": status}
                delta = _event_text_delta(event)
                if delta:
                    reply_parts.append(delta)
                    yield {"type": "delta", "text": delta}
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            if cancelled or await _invoke_check(cancel_check):
                cancelled = True
            else:
                raise
        if cancelled or await _invoke_check(cancel_check):
            yield {"type": "cancelled"}
            return
        reply = "".join(reply_parts).strip() or str(getattr(streamed, "final_output", "") or "").strip()
        if not reply:
            raise RuntimeError("模型没有返回内容，请再试一次。")
        yield {
            "type": "done",
            "reply": reply,
            "model": getattr(agent, "model", "") or "",
            "web_search": False,
            "composio": bool(_composio_key()) and not _composio_last_error,
            "composio_error": localize(_composio_last_error),
            "generated": list(context.generated or []),
        }
    finally:
        if watcher is not None:
            watcher.cancel()
            try:
                await watcher
            except (asyncio.CancelledError, Exception):
                pass
        await _cleanup_servers(connected)


async def _invoke_check(check: Callable[[], Any] | None) -> bool:
    if check is None:
        return False
    result = check()
    if inspect.isawaitable(result):
        result = await result
    return bool(result)


def _event_text_delta(event: Any) -> str:
    if getattr(event, "type", "") != "raw_response_event":
        return ""
    data = getattr(event, "data", None)
    data_type = getattr(data, "type", "") if data is not None else ""
    if data_type not in {"response.output_text.delta", "response.text.delta"}:
        return ""
    return str(getattr(data, "delta", "") or "")


_TOOL_STATUS = {
    "web_search": "正在检索公开资料…",
    "read_open_document": "正在读取脱敏稿…",
    "read_redacted_file": "正在读取脱敏稿…",
    "list_my_files": "正在查看可引用文件…",
    "save_generated_file": "正在保存生成稿…",
    "save_tool_marketplace_key": "正在保存工具密钥…",
}


def _tool_status_text(name: str) -> str:
    key = str(name or "").strip()
    if key in _TOOL_STATUS:
        return _TOOL_STATUS[key]
    lowered = key.lower()
    if any(token in lowered for token in ("search", "tavily", "duck")):
        return "正在检索公开资料…"
    if key:
        return "正在调用工具…"
    return "正在思考…"


def _event_status(event: Any) -> str:
    if getattr(event, "type", "") != "run_item_stream_event":
        return ""
    name = getattr(event, "name", "")
    if name in {"tool_called", "tool_search_called"}:
        return _tool_status_text(_tool_name_from_item(getattr(event, "item", None)))
    if name in {"tool_output", "tool_search_output_created"}:
        return "正在整理工具结果…"
    if name == "reasoning_item_created":
        return "正在分析…"
    return ""


def _tool_name_from_item(item: Any) -> str:
    if item is None:
        return ""
    for attr in ("tool_name", "title", "name"):
        value = getattr(item, attr, None)
        if value:
            return str(value)
    raw = getattr(item, "raw_item", None)
    if isinstance(raw, dict):
        return str(raw.get("name") or "")
    return str(getattr(raw, "name", "") or "")


def _normalize_messages(messages: list[dict[str, Any]]) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for item in messages:
        role = str(item.get("role") or "").strip()
        content = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        cleaned.append({"role": role, "content": content})
    return _fit_history(cleaned)


def _message_chars(items: list[dict[str, str]]) -> int:
    return sum(len(item.get("content") or "") + 8 for item in items)


def _fit_history(cleaned: list[dict[str, str]]) -> list[dict[str, str]]:
    if not cleaned or _message_chars(cleaned) <= HISTORY_CHAR_BUDGET:
        return cleaned
    reserved = HISTORY_DIGEST_LIMIT + 80
    kept: list[dict[str, str]] = []
    used = 0
    for item in reversed(cleaned):
        size = len(item["content"]) + 8
        if kept and used + size > HISTORY_CHAR_BUDGET - reserved:
            break
        if not kept and size > HISTORY_CHAR_BUDGET - reserved:
            clipped = dict(item)
            clipped["content"] = _clip(item["content"], max(HISTORY_CHAR_BUDGET - reserved, 200))
            kept.append(clipped)
            used += len(clipped["content"]) + 8
            break
        kept.append(item)
        used += size
    kept.reverse()
    omitted = cleaned[: max(0, len(cleaned) - len(kept))]
    if not omitted:
        return kept
    return [
        {"role": "user", "content": _history_digest(omitted)},
        {"role": "assistant", "content": "已了解更早对话的要点，下面继续。"},
        *kept,
    ]


def _history_digest(items: list[dict[str, str]]) -> str:
    lines = [f"【更早的对话已折叠，共 {len(items)} 条】"]
    for item in items:
        role = "用户" if item.get("role") == "user" else "助手"
        snippet = re.sub(r"\s+", " ", str(item.get("content") or "")).strip()
        if len(snippet) > HISTORY_DIGEST_ITEM:
            snippet = snippet[:HISTORY_DIGEST_ITEM] + "…"
        lines.append(f"- {role}：{snippet}")
    return _clip("\n".join(lines), HISTORY_DIGEST_LIMIT)


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def _read_stored() -> dict[str, Any]:
    path = settings_path()
    if path == _MEMORY:
        return dict(_memory_settings)
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_stored(data: dict[str, Any]) -> None:
    path = settings_path()
    if path == _MEMORY:
        _memory_settings.clear()
        _memory_settings.update(data)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2))
    path.chmod(0o600)
