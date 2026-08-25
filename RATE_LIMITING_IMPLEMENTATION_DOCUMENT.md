# Rate Limiting Implementation Document

## Overview
This change adds layered rate limiting to the existing Django + DRF RAG platform without rewriting the retrieval pipeline, PDF ingestion flow, or upload semantics.

The implementation introduces:
- `django-ratelimit` for IP-based request throttling
- authenticated-user daily search quotas via a new `UserSearchQuota` model
- a provider-agnostic daily LLM token guard backed by cache
- upload throttling plus a single-process concurrent-upload semaphore

The current LLM provider remains Groq, but the new token accounting uses generic names such as `llm_tokens_today` and `MAX_DAILY_LLM_TOKENS` so the same design can support Groq, OpenAI, Gemini, Claude, or other providers later.

## Architecture

### Search request flow
`POST /api/search/` now processes requests in this order:
1. IP-based rate limits are evaluated with `django-ratelimit`.
2. Request payload validation runs as before.
3. If `request.user.is_authenticated`, the daily per-user quota is checked.
4. The shared daily LLM token counter is checked.
5. If the request is allowed, the existing answer-generation path runs.
6. On a successful LLM response, token usage is added to the daily cache counter.
7. On a successful search execution, the authenticated user's daily quota row is incremented.

### Upload request flow
`POST /api/documents/upload/` now processes requests in this order:
1. Hourly IP upload limit is evaluated with `django-ratelimit`.
2. A single-process semaphore checks whether fewer than 5 uploads are already in progress.
3. Existing file validation, file save, document creation, and synchronous ingestion continue unchanged.
4. The semaphore is always released in `finally`, including pipeline failure paths.

## Search Rate Limiting

### Per-IP limits
The search endpoint now uses `django-ratelimit` instead of the previous manual cache-based minute limiter.

Configured limits:
- `20/m` per IP
- `100/h` per IP
- `500/d` per IP

Implementation details:
- stacked decorators are applied to `SearchView.post`
- `block=False` is used so the API keeps returning JSON via DRF instead of a default HTML ratelimit response
- a helper checks which window was exceeded and returns a `429` JSON response

Example error response:

```json
{
  "error": "Too many requests. Search rate limit exceeded for the minute window."
}
```

## User Quota Model

### New model
`apps/analytics/models.py` now includes `UserSearchQuota`.

Fields:
- `id`
- `user`
- `session_id`
- `quota_date`
- `search_count`
- `reset_at`
- `created_at`
- `updated_at`

Behavior:
- only authenticated users are subject to this quota in Version 1
- anonymous users continue to use IP throttling only
- one row is stored per authenticated user per UTC day
- the daily cap is controlled by `USER_DAILY_SEARCH_LIMIT`, default `50`

Response on quota exhaustion:

```json
{
  "error": "Daily search limit reached",
  "reset_at": "2026-06-28T00:00:00Z",
  "limit": 50
}
```

## LLM Token Guard

### Cache strategy
Daily LLM usage is stored under the cache key:
- `llm_tokens_today`

No scheduler is used in Version 1.

Instead:
- the key is created with a TTL that expires at the next midnight UTC
- when the key expires, the next request recreates it automatically
- increments reset the value with a fresh TTL that still expires at the next midnight UTC

### Shared helper
`apps/core/rate_limits.py` provides:
- `seconds_until_next_midnight_utc()`
- `get_llm_token_reset_at()`
- `get_llm_token_usage()`
- `increment_llm_token_usage(tokens)`
- helper accessors for settings-backed rate values

### Guard behavior
`SearchView` checks the current usage before calling the answer generator.

If `llm_tokens_today >= MAX_DAILY_LLM_TOKENS`, the endpoint returns `503`:

```json
{
  "error": "The daily LLM usage limit has been reached. Please try again after reset.",
  "reset_at": "2026-06-28T00:00:00Z",
  "limit": 500000
}
```

`LLMService.generate_answer()` increments the token counter only after a successful provider response and uses the provider-reported `total_tokens_used`.

## Upload Rate Limiting

### Per-IP upload limit
`POST /api/documents/upload/` now has:
- `10/h` per IP

### Concurrent upload guard
A single-process bounded semaphore is used with capacity:
- `MAX_CONCURRENT_UPLOADS`, default `5`

If no slot is available, the endpoint returns `429`:

```json
{
  "error": "Too many uploads in progress. Please try again shortly."
}
```

## Settings and Configuration

### New settings
Added in `config/settings.py`:
- `SEARCH_RATE_LIMIT_PER_MINUTE`
- `SEARCH_RATE_LIMIT_PER_HOUR`
- `SEARCH_RATE_LIMIT_PER_DAY`
- `USER_DAILY_SEARCH_LIMIT`
- `UPLOAD_RATE_LIMIT_PER_HOUR`
- `MAX_CONCURRENT_UPLOADS`
- `MAX_DAILY_LLM_TOKENS`

### Dependency
Added in `requirements.txt`:
- `django-ratelimit==4.1.0`

## Files Changed

### New files
- `apps/core/rate_limits.py`
- `apps/analytics/migrations/0002_usersearchquota.py`
- `RATE_LIMITING_IMPLEMENTATION_DOCUMENT.md`

### Modified files
- `requirements.txt`
- `config/settings.py`
- `apps/analytics/models.py`
- `apps/retrieval/views.py`
- `apps/chat/llm_service.py`
- `apps/documents/views.py`
- `apps/retrieval/tests.py`
- `apps/documents/tests.py`
- `IMPLEMENTATION_SUMMARY.md`

## API Behavior

### `POST /api/search/`
Unchanged request body.

New possible responses:
- `429` for IP limit exceeded
- `429` for authenticated-user daily quota exceeded
- `503` for daily LLM token limit exceeded

### `POST /api/documents/upload/`
Unchanged multipart request contract.

New possible responses:
- `429` for upload IP limit exceeded
- `429` for concurrent-upload saturation

## Testing Performed

### Dependency installation
- Command:
  - `./venv/bin/pip install django-ratelimit==4.1.0`
- Result:
  - Passed

### Django system check
- Command:
  - `./venv/bin/python manage.py check`
- Result:
  - Passed

### Python compilation
- Command:
  - `./venv/bin/python -m compileall apps config manage.py`
- Result:
  - Passed

### Non-database regression tests
- Command:
  - `DJANGO_SETTINGS_MODULE=config.settings ./venv/bin/python -m pytest apps/retrieval/tests.py -k "DailyLlmTokenHelperTests or HybridSearchRegressionTests or SemanticSearchFilterTests"`
- Result:
  - Passed: `4 passed, 4 deselected`

- Command:
  - `DJANGO_SETTINGS_MODULE=config.settings ./venv/bin/python -m pytest apps/chat/tests.py`
- Result:
  - Passed: `5 passed`

### Database-backed test attempt
- Command:
  - `./venv/bin/python manage.py test apps.retrieval.tests apps.documents.tests apps.chat.tests`
- Result:
  - Blocked in this sandbox because PostgreSQL on `localhost:5432` was not reachable from the execution environment

## Scalability Note
The concurrent-upload guard is intentionally a single-process semaphore because the application currently runs as a single Django instance.

If the app is later deployed with:
- multiple Gunicorn workers
- multiple Docker containers
- Kubernetes

then this guard should be replaced with one of:
- a Redis-backed distributed semaphore
- a queued upload pipeline managed by Celery

## Known Limitations
- The LLM daily token guard is pre-check based, so concurrent requests can still race slightly near the daily cap.
- The semaphore-based upload concurrency guard applies only within one Django process.
- Full DB-backed tests could not be executed in this sandbox because PostgreSQL access was unavailable.

## Next Steps
- Run migrations in the target environment.
- Re-run the DB-backed test suite where PostgreSQL is reachable.
- Add admin/reporting views for `UserSearchQuota` if quota observability becomes important.
- If multi-worker deployment is introduced, replace the semaphore with Redis or queue-backed coordination.
