#!/usr/bin/env bash
# Optional: install the *native* Tesseract engine (faster than the WASM sidecar).
# Not required — backend/ocr_worker already provides real Bengali + English OCR.
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  echo "This script needs root (apt-get). Re-run with sudo, or install manually:"
  echo "  sudo apt-get install -y tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng"
  exit 1
fi

apt-get update
apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng

echo "▸ Installed languages:"
tesseract --list-langs
echo "✓ Restart the API with OCR_ENGINE=auto to use the native engine."
