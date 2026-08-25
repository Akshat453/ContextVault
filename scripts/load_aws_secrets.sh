#!/usr/bin/env bash
set -euo pipefail

# Example startup helper for AWS Secrets Manager.
# Fetch each secret before starting Django/Celery, then export it so the app
# can keep using the same environment variable names in every environment.

export DJANGO_SECRET_KEY="$(aws secretsmanager get-secret-value --secret-id "$AWS_DJANGO_SECRET_ID" --query SecretString --output text)"
export DB_PASSWORD="$(aws secretsmanager get-secret-value --secret-id "$AWS_DB_PASSWORD_SECRET_ID" --query SecretString --output text)"
export GROQ_API_KEY="$(aws secretsmanager get-secret-value --secret-id "$AWS_GROQ_API_KEY_SECRET_ID" --query SecretString --output text)"
export QDRANT_API_KEY="$(aws secretsmanager get-secret-value --secret-id "$AWS_QDRANT_API_KEY_SECRET_ID" --query SecretString --output text)"

exec "$@"
