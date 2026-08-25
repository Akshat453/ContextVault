#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VENV_PYTHON="$ROOT_DIR/venv/bin/python"
VENV_CELERY="$ROOT_DIR/venv/bin/celery"
FRONTEND_DIR="$ROOT_DIR/frontend"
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

if [[ ! -d "$FRONTEND_DIR" ]]; then
  echo "Missing frontend directory at $FRONTEND_DIR"
  exit 1
fi

if [[ ! -d "$FRONTEND_DIR/node_modules" ]]; then
  echo "Frontend dependencies are missing. Run: cd frontend && npm install"
  exit 1
fi

echo "Starting Redis with Docker Compose..."
docker compose up -d redis

RUNSERVER_LOG="$LOG_DIR/django.log"
WORKER_LOG="$LOG_DIR/celery_worker.log"
BEAT_LOG="$LOG_DIR/celery_beat.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"

echo "Starting Django runserver..."
"$VENV_PYTHON" manage.py runserver >"$RUNSERVER_LOG" 2>&1 &
RUNSERVER_PID=$!

echo "Starting Celery worker (macOS-safe solo pool)..."
"$VENV_CELERY" -A config worker --loglevel=info --pool=solo >"$WORKER_LOG" 2>&1 &
WORKER_PID=$!

echo "Starting Celery beat..."
"$VENV_CELERY" -A config beat --loglevel=info >"$BEAT_LOG" 2>&1 &
BEAT_PID=$!

echo "Starting frontend dev server..."
(
  cd "$FRONTEND_DIR"
  npm run dev
) >"$FRONTEND_LOG" 2>&1 &
FRONTEND_PID=$!

cleanup() {
  echo
  echo "Stopping local Django/Celery/frontend processes..."
  kill "$RUNSERVER_PID" "$WORKER_PID" "$BEAT_PID" "$FRONTEND_PID" 2>/dev/null || true
  wait "$RUNSERVER_PID" "$WORKER_PID" "$BEAT_PID" "$FRONTEND_PID" 2>/dev/null || true
}

trap cleanup EXIT INT TERM

cat <<EOF

Full dev stack is starting.

Processes:
  Django:       $RUNSERVER_PID
  CeleryWorker: $WORKER_PID
  CeleryBeat:   $BEAT_PID
  Frontend:     $FRONTEND_PID

Logs:
  $RUNSERVER_LOG
  $WORKER_LOG
  $BEAT_LOG
  $FRONTEND_LOG

Press Ctrl+C to stop Django/Celery/frontend.
Redis stays managed by Docker Compose.

EOF

tail -n 20 -f "$RUNSERVER_LOG" "$WORKER_LOG" "$BEAT_LOG" "$FRONTEND_LOG"
