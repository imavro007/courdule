#!/usr/bin/env bash
# One-shot developer setup: Python venv, backend deps, OCR sidecar, frontend deps.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "▸ Python virtualenv (.venv)"
"${PYTHON_BIN}" -m venv "${ROOT}/.venv"
"${ROOT}/.venv/bin/pip" install --quiet --upgrade pip
"${ROOT}/.venv/bin/pip" install --quiet -r "${ROOT}/backend/requirements-dev.txt" ruff

echo "▸ OCR sidecar dependencies (Tesseract WASM + ben/eng traineddata)"
if command -v npm >/dev/null 2>&1; then
  (cd "${ROOT}/backend/ocr_worker" && npm ci --no-audit --no-fund 2>/dev/null || npm install --no-audit --no-fund)
else
  echo "  ! npm not found — the WASM OCR engine will be unavailable."
  echo "    Install Node 18+, or install native Tesseract (see docs/TESTING.md)."
fi

echo "▸ Frontend dependencies"
if command -v npm >/dev/null 2>&1; then
  (cd "${ROOT}/frontend" && npm ci --no-audit --no-fund 2>/dev/null || npm install --no-audit --no-fund)
fi

echo
echo "✓ Setup complete."
echo "  Backend + OCR check:  cd backend && ../.venv/bin/python -c 'from app.pipeline.ocr.registry import OcrRegistry; from app.config import get_settings; r=OcrRegistry(get_settings()); print(r.health().model_dump()); r.close()'"
echo "  Run everything:       ./scripts/dev.sh"
echo "  Build + serve:        ./scripts/build.sh && cd backend && ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
