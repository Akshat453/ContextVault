"""
Shared cache helpers for query result caching, embedding caching, and analytics invalidation.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
from collections.abc import Iterable

from django.core.cache import cache

try:
    from django_redis import get_redis_connection
except ImportError:  # pragma: no cover - optional in some test environments
    get_redis_connection = None


CACHE_KEY_VERSION = "v1"

SEARCH_RESPONSE_PREFIX = f"{CACHE_KEY_VERSION}:search:response"
SEARCH_DOCMAP_PREFIX = f"{CACHE_KEY_VERSION}:search:docmap"
SEARCH_STATS_HITS_KEY = f"{CACHE_KEY_VERSION}:search:stats:hits"
SEARCH_STATS_MISSES_KEY = f"{CACHE_KEY_VERSION}:search:stats:misses"
EMBEDDING_QUERY_PREFIX = f"{CACHE_KEY_VERSION}:embedding:query"
ANALYTICS_CACHE_PREFIXES = {
    "summary": f"{CACHE_KEY_VERSION}:analytics:summary",
    "search_volume": f"{CACHE_KEY_VERSION}:analytics:search-volume",
    "top_queries": f"{CACHE_KEY_VERSION}:analytics:top-queries",
    "document_coverage": f"{CACHE_KEY_VERSION}:analytics:document-coverage",
    "confidence_trend": f"{CACHE_KEY_VERSION}:analytics:confidence-trend",
}

NORMAL_QUERY_CACHE_TTL_SECONDS = 60 * 60
TIME_SENSITIVE_QUERY_CACHE_TTL_SECONDS = 15 * 60
EMBEDDING_CACHE_TTL_SECONDS = 24 * 60 * 60

TIME_SENSITIVE_QUERY_PATTERN = re.compile(r"\b(latest|recent|today|current)\b", re.IGNORECASE)


def canonicalize_filters(filters: dict | None) -> dict:
    """
    Return a deterministically ordered, JSON-safe version of the filter payload.
    """
    if not filters:
        return {}

    normalized = {}
    for key in sorted(filters):
        value = filters[key]
        if isinstance(value, dict):
            normalized[key] = canonicalize_filters(value)
        elif isinstance(value, list):
            normalized[key] = [
                canonicalize_filters(item) if isinstance(item, dict) else item
                for item in value
            ]
        else:
            normalized[key] = value
    return normalized


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_hexdigest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_search_response_cache_key(query_text: str, filters: dict | None) -> str:
    canonical_filters = canonicalize_filters(filters)
    cache_material = canonical_json(
        {
            "query_text": (query_text or "").strip(),
            "filters": canonical_filters,
        }
    )
    return f"{SEARCH_RESPONSE_PREFIX}:{sha256_hexdigest(cache_material)}"


def build_embedding_cache_key(query_text: str) -> str:
    return f"{EMBEDDING_QUERY_PREFIX}:{sha256_hexdigest((query_text or '').strip())}"


def build_document_cache_mapping_key(document_id: str) -> str:
    return f"{SEARCH_DOCMAP_PREFIX}:{document_id}"


def is_time_sensitive_query(query_text: str) -> bool:
    return bool(TIME_SENSITIVE_QUERY_PATTERN.search((query_text or "").strip()))


def get_search_response_cache_ttl(query_text: str) -> int:
    if is_time_sensitive_query(query_text):
        return TIME_SENSITIVE_QUERY_CACHE_TTL_SECONDS
    return NORMAL_QUERY_CACHE_TTL_SECONDS


def compress_json_payload(payload: object) -> bytes:
    return gzip.compress(canonical_json(payload).encode("utf-8"))


def decompress_json_payload(payload: bytes | bytearray | memoryview | str | None) -> object | None:
    if payload is None:
        return None
    if isinstance(payload, memoryview):
        payload = payload.tobytes()
    if isinstance(payload, bytearray):
        payload = bytes(payload)
    if isinstance(payload, bytes):
        return json.loads(gzip.decompress(payload).decode("utf-8"))
    if isinstance(payload, str):
        return json.loads(payload)
    return payload


def _get_redis_client():
    if get_redis_connection is None:
        return None
    try:
        return get_redis_connection("default")
    except Exception:
        return None


def increment_cache_stat(counter_key: str) -> int:
    try:
        return cache.incr(counter_key)
    except ValueError:
        cache.set(counter_key, 1, timeout=None)
        return 1
    except Exception:
        current_value = int(cache.get(counter_key, 0) or 0) + 1
        cache.set(counter_key, current_value, timeout=None)
        return current_value


def get_search_cache_stats() -> dict:
    hits = int(cache.get(SEARCH_STATS_HITS_KEY, 0) or 0)
    misses = int(cache.get(SEARCH_STATS_MISSES_KEY, 0) or 0)
    total = hits + misses
    hit_rate_percent = round((hits / total) * 100, 2) if total else 0.0
    return {
        "hits": hits,
        "misses": misses,
        "hit_rate_percent": hit_rate_percent,
    }


def register_query_cache_documents(document_ids: Iterable[str], cache_key: str) -> None:
    document_ids = {doc_id for doc_id in document_ids if doc_id}
    if not document_ids:
        return

    redis_client = _get_redis_client()
    if redis_client is not None:
        for document_id in document_ids:
            redis_client.sadd(build_document_cache_mapping_key(document_id), cache_key)
        return

    for document_id in document_ids:
        mapping_key = build_document_cache_mapping_key(document_id)
        existing_keys = set(cache.get(mapping_key, []))
        existing_keys.add(cache_key)
        cache.set(mapping_key, sorted(existing_keys), timeout=NORMAL_QUERY_CACHE_TTL_SECONDS)


def invalidate_document_query_caches(document_id: str) -> int:
    if not document_id:
        return 0

    mapping_key = build_document_cache_mapping_key(document_id)
    redis_client = _get_redis_client()
    if redis_client is not None:
        members = redis_client.smembers(mapping_key)
        cache_keys = [
            member.decode("utf-8") if isinstance(member, bytes) else str(member)
            for member in members
        ]
        if cache_keys:
            cache.delete_many(cache_keys)
        redis_client.delete(mapping_key)
        return len(cache_keys)

    cache_keys = list(cache.get(mapping_key, []))
    if cache_keys:
        cache.delete_many(cache_keys)
    cache.delete(mapping_key)
    return len(cache_keys)


def clear_analytics_caches() -> None:
    delete_pattern = getattr(cache, "delete_pattern", None)
    if callable(delete_pattern):
        for prefix in ANALYTICS_CACHE_PREFIXES.values():
            delete_pattern(f"*{prefix}*")
        return

    redis_client = _get_redis_client()
    if redis_client is not None:
        for prefix in ANALYTICS_CACHE_PREFIXES.values():
            keys = redis_client.keys(f"*{prefix}*")
            if keys:
                redis_client.delete(*keys)
        return

    # LocMemCache stores backend-transformed keys in a private dict.
    # We limit the fallback deletion to analytics entries so search caching
    # behavior remains testable without Redis.
    local_cache = getattr(cache, "_cache", None)
    local_expiry = getattr(cache, "_expire_info", None)
    if isinstance(local_cache, dict) and isinstance(local_expiry, dict):
        keys_to_delete = [
            internal_key
            for internal_key in list(local_cache.keys())
            if any(prefix in internal_key for prefix in ANALYTICS_CACHE_PREFIXES.values())
        ]
        for internal_key in keys_to_delete:
            local_cache.pop(internal_key, None)
            local_expiry.pop(internal_key, None)
