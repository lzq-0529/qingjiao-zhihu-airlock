"""Zhihu Hackathon S3 Privacy Airlock & MCP Server package."""

from .airlock import (
    build_safe_zhihu_post,
    extract_document_airlock_data,
    extract_safe_risk_queries,
    match_zhihu_pitfalls,
    run_zhida_airlock_audit,
    verify_zero_leak,
)
from .client import ZhihuApiError, ZhihuOpenClient, get_zhihu_client
from .mcp_server import (
    MCP_TOOLS,
    execute_mcp_tool,
    mcp_router,
    merge_crossborder_entities,
    run_prepublish_check,
    supplement_crossborder_entities,
)
from .oauth import (
    ZhihuOAuthConfig,
    exchange_authorization_code,
    fetch_zhihu_user_profile,
    get_oauth_config,
)
from .samples import HACKATHON_SAMPLES, get_sample, sample_pdf_path

__all__ = [
    "HACKATHON_SAMPLES",
    "MCP_TOOLS",
    "ZhihuApiError",
    "ZhihuOAuthConfig",
    "ZhihuOpenClient",
    "build_safe_zhihu_post",
    "exchange_authorization_code",
    "execute_mcp_tool",
    "extract_document_airlock_data",
    "extract_safe_risk_queries",
    "fetch_zhihu_user_profile",
    "get_oauth_config",
    "get_sample",
    "get_zhihu_client",
    "match_zhihu_pitfalls",
    "mcp_router",
    "merge_crossborder_entities",
    "run_prepublish_check",
    "run_zhida_airlock_audit",
    "sample_pdf_path",
    "supplement_crossborder_entities",
    "verify_zero_leak",
]
