#!/usr/bin/env bash
# Development mode: FastAPI (auto-reload, port 8000) + Vite dev server (port 5173).
# The Vite server proxies /api to the backend, so the frontend talks to one origin.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${HOST:-0.0.0.0}"
API_PORT="${API_PORT:-8000}"
WEB_PORT="${WEB_PORT:-5173}"

cleanup() {
  [[ -n "${API_PID:-}" ]] && kill "${API_PID}" 2>/dev/null || true
  [[ -n "${WEB_PID:-}" ]] && kill "${WEB_PID}" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "▸ API   http://localhost:${API_PORT}  (docs: /api/docs)"
(cd "${ROOT}/backend" && "${ROOT}/.venv/bin/python" -m uvicorn app.main:app \
  --host "${HOST}" --port "${API_PORT}" --reload --log-level info) &
API_PID=$!

echo "▸ Web   http://localhost:${WEB_PORT}"
(cd "${ROOT}/frontend" && VITE_API_PROXY="http://127.0.0.1:${API_PORT}" \
  npm run dev -- --host "${HOST}" --port "${WEB_PORT}") &
WEB_PID=$!

wait -n "${API_PID}" "${WEB_PID}"
