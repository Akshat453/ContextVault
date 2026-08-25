# Production Security Hardening

## What changed
- Production-only Django security headers and secure cookie flags are enabled when `DEBUG=False` or `DJANGO_SECURE_SSL=True`.
- Upload validation now checks real file content with `python-magic`, not just file extensions.
- Markdown uploads are sanitised before they are stored or indexed.
- User API keys are stored as hashes, and raw keys are only returned once on create/rotate.
- Search queries are sanitised before retrieval and suspicious patterns are logged to `SecurityLog`.
- Qdrant clients now support `QDRANT_API_KEY`, and production Compose guidance includes secret-backed env loading.

## Why each Django setting matters
- `SECURE_BROWSER_XSS_FILTER`: adds the legacy `X-XSS-Protection` header for older browsers and audit compatibility.
- `SECURE_CONTENT_TYPE_NOSNIFF`: prevents browsers from MIME-sniffing a file into a different type than declared.
- `X_FRAME_OPTIONS='DENY'`: blocks framing and reduces clickjacking risk.
- `SECURE_HSTS_SECONDS=31536000`: tells browsers to keep using HTTPS for one year.
- `SECURE_HSTS_INCLUDE_SUBDOMAINS=True`: extends HSTS protection to subdomains.
- `SESSION_COOKIE_SECURE=True`: prevents session cookies from being sent over plain HTTP.
- `CSRF_COOKIE_SECURE=True`: prevents CSRF cookies from being sent over plain HTTP.

## Qdrant exposure guidance
Qdrant should stay on a private network and must not be exposed directly to the public internet. It stores internal embeddings, chunk text metadata, and collection-management APIs that can be abused for data exfiltration or destructive writes.

## Secrets guidance
- Local development can keep using `.env`.
- Production should use Docker secrets or an equivalent secret store.
- On AWS, fetch secrets from Secrets Manager during container startup and export them as environment variables before Django or Celery starts.
- Rotate any currently exposed local sample credentials before using the project outside development.
