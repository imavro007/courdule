#!/usr/bin/env bash
# End-to-end smoke test against a running API: upload → convert → poll → download.
# Usage: ./scripts/smoke_test.sh [base_url]
set -euo pipefail

BASE="${1:-http://127.0.0.1:8000}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${ROOT}/.venv/bin/python"
[[ -x "${PY}" ]] || PY="python3"

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

echo "▸ Building a Bengali sample PDF"
"${PY}" - "${WORK}/sample.pdf" <<'PYCODE'
import sys
import pymupdf

font = "backend/tests/fixtures/fonts/NotoSansBengali-Regular.ttf"
doc = pymupdf.open()
page = doc.new_page(width=595, height=842)
try:
    page.insert_font(fontname="ben", fontfile=font)
    page.insert_text((60, 90), "স্মোক টেস্ট নথি", fontname="ben", fontsize=20)
    page.insert_text((60, 120), "বাংলা ইউনিকোড পরীক্ষা।", fontname="ben", fontsize=12)
except Exception:
    pass
page.insert_text((60, 160), "Smoke test document for Courdule.", fontname="helv", fontsize=12)
doc.save(sys.argv[1])
PYCODE

echo "▸ Health"
curl -fsS "${BASE}/api/health" | "${PY}" -c "import json,sys; d=json.load(sys.stdin); print('  engine:', d['ocr']['engine'], '| available:', d['ocr']['available'])"

echo "▸ Upload"
DOC_ID="$(curl -fsS -F "file=@${WORK}/sample.pdf" "${BASE}/api/documents" | "${PY}" -c "import json,sys; d=json.load(sys.stdin); print(d['document_id'])")"
echo "  document: ${DOC_ID}"

echo "▸ Convert"
JOB_ID="$(curl -fsS -X POST "${BASE}/api/jobs" -H 'Content-Type: application/json' \
  -d "{\"document_id\":\"${DOC_ID}\",\"options\":{\"languages\":\"auto\"}}" \
  | "${PY}" -c "import json,sys; print(json.load(sys.stdin)['job_id'])")"
echo "  job: ${JOB_ID}"

for _ in $(seq 1 60); do
  STATUS="$(curl -fsS "${BASE}/api/jobs/${JOB_ID}" | "${PY}" -c "import json,sys; d=json.load(sys.stdin); print(d['status'], d['progress'])")"
  case "${STATUS}" in
    completed*) break ;;
    failed*|cancelled*) echo "  ✗ job ${STATUS}"; exit 1 ;;
  esac
  sleep 1
done
echo "  status: ${STATUS}"

echo "▸ Download"
curl -fsS -o "${WORK}/out.docx" "${BASE}/api/jobs/${JOB_ID}/download"
"${PY}" - "${WORK}/out.docx" <<'PYCODE'
import sys, docx
document = docx.Document(sys.argv[1])
text = "\n".join(p.text for p in document.paragraphs)
print("  paragraphs:", len(document.paragraphs), "| bengali chars:", sum(1 for c in text if "\u0980" <= c <= "\u09ff"))
print("  preview:", text.splitlines()[0][:60] if text.strip() else "(empty)")
PYCODE

echo "✓ Smoke test passed"
