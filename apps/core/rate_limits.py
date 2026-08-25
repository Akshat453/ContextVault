"""
Shared helpers for API rate limiting and daily LLM token accounting.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest
from django_ratelimit.core import is_ratelimited


LLM_TOKENS_CACHE_KEY = "llm_tokens_today"


def seconds_until_next_midnight_utc(now: datetime | None = None) -> int:
    """
    Return the number of whole seconds until the next midnight UTC.
    """
    now = now or datetime.now(timezone.utc)
    next_midnight = datetime.combine(
        (now + timedelta(days=1)).date(),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    return max(int((next_midnight - now).total_seconds()), 1)


def get_llm_token_reset_at(now: datetime | None = None) -> datetime:
    """
    Return the next UTC midnight when the daily token counter resets.
    """
    now = now or datetime.now(timezone.utc)
    return datetime.combine(
        (now + timedelta(days=1)).date(),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )


def get_llm_token_usage() -> int:
    """
    Read the daily LLM token usage counter from cache.
    """
    usage = cache.get(LLM_TOKENS_CACHE_KEY)
    if usage is None:
        cache.set(LLM_TOKENS_CACHE_KEY, 0, timeout=seconds_until_next_midnight_utc())
        return 0
    return int(usage)


def increment_llm_token_usage(tokens: int) -> int:
    """
    Increment the daily LLM token counter while preserving midnight-UTC expiry.
    """
    token_delta = max(int(tokens or 0), 0)
    current_value = get_llm_token_usage()
    new_value = current_value + token_delta
    cache.set(LLM_TOKENS_CACHE_KEY, new_value, timeout=seconds_until_next_midnight_utc())
    return new_value


def get_daily_search_limit() -> int:
    return int(getattr(settings, "USER_DAILY_SEARCH_LIMIT", 50))


def get_max_daily_llm_tokens() -> int:
    return int(
        getattr(
            settings,
            "MAX_DAILY_LLM_TOKENS",
            getattr(settings, "MAX_DAILY_TOKENS", 500000),
        )
    )


def get_search_rate_limits() -> list[tuple[str, str]]:
    return [
        ("minute", getattr(settings, "SEARCH_RATE_LIMIT_PER_MINUTE", "20/m")),
        ("hour", getattr(settings, "SEARCH_RATE_LIMIT_PER_HOUR", "100/h")),
        ("day", getattr(settings, "SEARCH_RATE_LIMIT_PER_DAY", "500/d")),
    ]


def get_upload_rate_limit() -> str:
    return getattr(settings, "UPLOAD_RATE_LIMIT_PER_HOUR", "10/h")


def get_exceeded_rate_limit_window(
    request: HttpRequest,
    rates: list[tuple[str, str]],
    *,
    group: str,
) -> tuple[str, str] | None:
    """
    Return the first rate-limit window currently exceeded for this request.
    """
    for label, rate in rates:
        if is_ratelimited(
            request=request,
            group=group,
            key="ip",
            rate=rate,
            method="POST",
            increment=False,
        ):
            return label, rate
    return None
