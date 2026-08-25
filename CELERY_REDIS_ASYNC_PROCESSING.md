# Celery + Redis Async Processing

This project uses Celery with Redis because it is the most common Django pattern for background work that should not block HTTP requests.

Why this is the standard pattern:
- Celery is mature and widely used in Django deployments.
- Redis is simple to operate and works well as a broker and result backend.
- Celery supports retries, scheduling, worker scaling, routing, and monitoring.
- The Django app can enqueue tasks with very small API changes while keeping business logic in normal Python services like `IngestionPipeline`.

What now runs asynchronously:
- document ingestion after `POST /api/documents/upload/`
- organisation codebase sync after `POST /api/org/sync/`
- onboarding jobs triggered from `POST /api/org/setup/`
- daily cleanup of old `SearchLog` and `Feedback` data at `2:00 AM`

Worker startup:
```bash
celery -A config worker --loglevel=info
```

Beat startup:
```bash
celery -A config beat --loglevel=info
```

Alternatives:
- Django Q: Django-friendly and simpler, but smaller ecosystem than Celery
- Huey: lightweight and easy to run for modest workloads
- RQ: straightforward Redis queue with a smaller feature set
- Dramatiq: clean developer experience, but less common in Django teams than Celery

Frontend polling model:
- uploads return `202 Accepted` immediately
- the response includes `document_id`
- the frontend polls `GET /api/documents/{id}/` every 3 seconds
- polling stops when status becomes `indexed` or `failed`
