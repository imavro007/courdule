#!/usr/bin/env bash
# Build the frontend bundle so the API serves the whole app from a single origin.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
(cd "${ROOT}/frontend" && npm ci --no-audit --no-fund 2>/dev/null || npm install --no-audit --no-fund)
(cd "${ROOT}/frontend" && npm run build)
echo "✓ frontend/dist ready — start the API and open http://localhost:8000"
