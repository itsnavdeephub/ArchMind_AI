#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

API_PORT="${ARCHMIND_API_PORT:-8100}"
WEB_PORT="${ARCHMIND_WEB_PORT:-3000}"

echo "Starting ArchMind AI backend on http://127.0.0.1:${API_PORT} ..."
PYTHONPATH=backend/src .venv/bin/uvicorn archmind.api.app:app --host 127.0.0.1 --port "$API_PORT" &
BACK_PID=$!

cleanup() {
  echo "Stopping ArchMind AI..."
  kill "$BACK_PID" 2>/dev/null || true
}
trap cleanup EXIT

READY=0
for _ in $(seq 1 30); do
  if ! kill -0 "$BACK_PID" 2>/dev/null; then
    echo "ERROR: ArchMind backend exited early (is port ${API_PORT} already in use? Try ARCHMIND_API_PORT=8200 ./deploy/start_local.sh)." >&2
    exit 1
  fi
  if curl -sf "http://127.0.0.1:${API_PORT}/api/health" 2>/dev/null | grep -q '"extractor_mode"'; then
    READY=1
    break
  fi
  sleep 0.5
done

if [ "$READY" -ne 1 ]; then
  echo "ERROR: ArchMind backend did not pass /api/health on port ${API_PORT}." >&2
  exit 1
fi

echo "ArchMind backend ready on :${API_PORT}. Starting frontend on http://127.0.0.1:${WEB_PORT} ..."
ARCHMIND_API_PROXY_TARGET="http://127.0.0.1:${API_PORT}" \
  npm --prefix frontend run dev -- --hostname 127.0.0.1 --port "$WEB_PORT"
