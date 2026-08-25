#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VENV_PYTHON="$ROOT_DIR/venv/bin/python"
VENV_CELERY="$ROOT_DIR/venv/bin/celery"
LOG_DIR="$ROOT_DIR/.dev_logs"

mkdir -p "$LOG_DIR"

if [[ ! -x "$VENV_PYTHON" ]]; then
  echo "Missing virtualenv python at $VENV_PYTHON"
  exit 1
fi

if [[ ! -x "$VENV_CELERY" ]]; then
  echo "Missing Celery binary at $VENV_CELERY"
  exit 1
fi

echo "Starting Redis with Docker Compose..."
docker compose up -d redis

RUNSERVER_LOG="$LOG_DIR/django.log"
WORKER_LOG="$LOG_DIR/celery_worker.log"
BEAT_LOG="$LOG_DIR/celery_beat.log"

echo "Starting Django runserver..."
"$VENV_PYTHON" manage.py runserver >"$RUNSERVER_LOG" 2>&1 &
RUNSERVER_PID=$!

echo "Starting Celery worker (macOS-safe solo pool)..."
"$VENV_CELERY" -A config worker --loglevel=info --pool=solo >"$WORKER_LOG" 2>&1 &
WORKER_PID=$!

echo "Starting Celery beat..."
"$VENV_CELERY" -A config beat --loglevel=info >"$BEAT_LOG" 2>&1 &
BEAT_PID=$!

cleanup() {
  echo
  echo "Stopping local Django/Celery processes..."
  kill "$RUNSERVER_PID" "$WORKER_PID" "$BEAT_PID" 2>/dev/null || true
  wait "$RUNSERVER_PID" "$WORKER_PID" "$BEAT_PID" 2>/dev/null || true
}

trap cleanup EXIT INT TERM

cat <<EOF

Async dev stack is starting.

Processes:
  Django:       $RUNSERVER_PID
  CeleryWorker: $WORKER_PID
  CeleryBeat:   $BEAT_PID

Logs:
  $RUNSERVER_LOG
  $WORKER_LOG
  $BEAT_LOG

Press Ctrl+C to stop Django/Celery.
Redis stays managed by Docker Compose.

EOF

tail -n 20 -f "$RUNSERVER_LOG" "$WORKER_LOG" "$BEAT_LOG"
