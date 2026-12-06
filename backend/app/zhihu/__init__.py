"""Zhihu Open Platform (developer.zhihu.com) Cross-Border Privacy Airlock package."""

from .airlock import (
    build_safe_zhihu_post,
    extract_document_airlock_data,
    extract_safe_risk_queries,
    match_zhihu_pitfalls,
    run_zhida_airlock_audit,
    verify_zero_leak,
)
from .client import ZhihuApiError, ZhihuOpenClient, get_zhihu_client
from .oauth import (
    ZhihuOAuthConfig,
    exchange_authorization_code,
    fetch_zhihu_user_profile,
    get_oauth_config,
)
from .samples import HACKATHON_SAMPLES, get_sample

__all__ = [
    "HACKATHON_SAMPLES",
    "ZhihuApiError",
    "ZhihuOAuthConfig",
    "ZhihuOpenClient",
    "build_safe_zhihu_post",
    "exchange_authorization_code",
    "extract_document_airlock_data",
    "extract_safe_risk_queries",
    "get_oauth_config",
    "get_sample",
    "get_zhihu_client",
    "match_zhihu_pitfalls",
    "run_zhida_airlock_audit",
    "verify_zero_leak",
]
