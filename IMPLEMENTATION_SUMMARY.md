# Implementation Summary

## Overview
This update adds incremental rate limiting to the existing Django + DRF RAG platform without rewriting retrieval, PDF ingestion, or upload behavior.

The main additions are:
- `django-ratelimit` for layered IP-based throttling on search and upload
- authenticated-user daily search quotas via `UserSearchQuota`
- a provider-agnostic daily LLM token guard using cache TTL until next midnight UTC
- a single-process concurrent-upload semaphore for the synchronous upload path

The current LLM provider remains Groq, but the new guard uses generic naming such as `llm_tokens_today` and `MAX_DAILY_LLM_TOKENS` so the architecture remains portable across providers.

## Additional Discovered Features
- The backend already uses a hybrid retrieval flow with confidence and faithfulness scoring.
- The upload endpoint still performs synchronous ingestion inside the request, which is why the concurrent-upload guard was added around the current path rather than moved into a background queue.
- The project already includes GitHub ingestion, source-aware citations, and Chrome extension work, all of which were preserved untouched by this rate-limiting change.

## Brief Codebase Audit
- Search throttling previously relied on a custom cache-based minute limiter inside `apps/retrieval/views.py`.
- The LLM boundary already exposed provider token counts through `LLMService.generate_answer()`, making it a clean integration point for the daily usage guard.
- Upload processing is still single-request synchronous, so a bounded semaphore fits the current deployment model without changing ingestion architecture.

## Files Created

### Backend
- `apps/core/rate_limits.py`
  - Shared helper for:
    - UTC-midnight TTL calculation
    - daily LLM token usage reads/increments
    - settings-backed rate values
    - JSON-friendly rate-limit detection support

- `apps/analytics/migrations/0002_usersearchquota.py`
  - Adds the `UserSearchQuota` table and unique-per-user-per-day constraint.

### Root
- `RATE_LIMITING_IMPLEMENTATION_DOCUMENT.md`
  - Detailed handoff document for the rate-limiting implementation.

## Files Modified

### Models and Settings
- `apps/analytics/models.py`
  - Added `UserSearchQuota`.

- `config/settings.py`
  - Added:
    - `SEARCH_RATE_LIMIT_PER_MINUTE`
    - `SEARCH_RATE_LIMIT_PER_HOUR`
    - `SEARCH_RATE_LIMIT_PER_DAY`
    - `USER_DAILY_SEARCH_LIMIT`
    - `UPLOAD_RATE_LIMIT_PER_HOUR`
    - `MAX_CONCURRENT_UPLOADS`
    - `MAX_DAILY_LLM_TOKENS`

- `requirements.txt`
  - Added `django-ratelimit==4.1.0`.

### Search and LLM Flow
- `apps/retrieval/views.py`
  - Replaced the old manual IP limiter with stacked `django-ratelimit` decorators.
  - Added authenticated-user daily quota enforcement.
  - Added the pre-LLM daily usage guard.
  - Preserved the existing search response structure.

- `apps/chat/llm_service.py`
  - Added provider-agnostic daily token accounting after successful LLM responses.

### Upload Flow
- `apps/documents/views.py`
  - Added hourly IP upload throttling.
  - Added a single-process bounded semaphore for max concurrent uploads.
  - Ensured the semaphore is released on both success and failure.

### Tests
- `apps/retrieval/tests.py`
  - Added:
    - helper tests for daily LLM token usage
    - search rate-limit tests
    - user quota tests
    - daily LLM usage guard tests

- `apps/documents/tests.py`
  - Added:
    - upload IP rate-limit tests
    - upload concurrency rejection test
    - semaphore-release-on-failure test

## Files Deleted
- The previous `IMPLEMENTATION_SUMMARY.md` was replaced with this updated summary so the latest rate-limiting behavior and verification results are reflected accurately.

## Database and Model Updates

### New Model: `UserSearchQuota`
Tracks daily search usage for authenticated users.

Fields:
- `user`
- `session_id`
- `quota_date`
- `search_count`
- `reset_at`
- `created_at`
- `updated_at`

Behavior:
- enforced only when `request.user.is_authenticated`
- one row per authenticated user per UTC day
- `reset_at` points to the next midnight UTC

## Migrations Added
- `apps/analytics/migrations/0002_usersearchquota.py`

## API Changes

### `POST /api/search/`
Request body is unchanged.

New possible responses:
- `429` for per-IP rate-limit breaches
- `429` for authenticated-user daily quota breaches
- `503` for daily LLM usage limit breaches

### `POST /api/documents/upload/`
Request body is unchanged.

New possible responses:
- `429` for hourly upload IP limit
- `429` for concurrent-upload saturation

## Configuration Changes
- Search IP rate limits are configurable through Django settings.
- Daily authenticated-user quota is configurable through `USER_DAILY_SEARCH_LIMIT`.
- Daily provider-agnostic token limit is configurable through `MAX_DAILY_LLM_TOKENS`.
- Concurrent uploads are configurable through `MAX_CONCURRENT_UPLOADS`.

## Architectural Decisions

### 1. Replace the manual search limiter, not the search pipeline
The old minute-only manual limiter was removed, but the retrieval, reranking, logging, and answer-generation flow stayed intact.

### 2. Use cache TTL instead of a scheduler for V1
`llm_tokens_today` now expires automatically at the next midnight UTC. No APScheduler, Celery beat, or cron reset job was introduced in this version.

### 3. Keep token accounting provider-agnostic
Even though Groq is the current runtime provider, the naming and helper layer are generic so the same mechanism can work with OpenAI, Gemini, Claude, or future providers.

### 4. Keep upload concurrency single-process for now
The semaphore is intentionally scoped to one Django process because that matches the current single-instance deployment model.

## Backward Compatibility
- Existing search request and success response shapes were preserved.
- Existing document ingestion validation and synchronous pipeline behavior were preserved.
- Existing PDF ingestion, retrieval, citations, and viewer behavior were not changed.
- Existing GitHub ingestion and citation work was not rewritten or removed.
- Existing analytics/search logging behavior was preserved.

## Testing Performed

### Dependency install
- Command:
  - `./venv/bin/pip install django-ratelimit==4.1.0`
- Result:
  - Passed

### Django system check
- Command:
  - `./venv/bin/python manage.py check`
- Result:
  - Passed: `System check identified no issues (0 silenced).`

### Python compilation
- Command:
  - `./venv/bin/python -m compileall apps config manage.py`
- Result:
  - Passed

### Non-database tests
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
  - Could not run to completion in this sandbox because PostgreSQL on `localhost:5432` was not reachable from the execution environment

## Notes for the Next Engineer
- Run `python manage.py migrate` before exercising the quota model in a real environment.
- Re-run the DB-backed test suite in an environment where PostgreSQL is reachable.
- If deployment moves to multiple Gunicorn workers, multiple containers, or Kubernetes, replace the upload semaphore with Redis-backed or Celery-backed coordination.
- For deeper implementation detail, see `RATE_LIMITING_IMPLEMENTATION_DOCUMENT.md`.
