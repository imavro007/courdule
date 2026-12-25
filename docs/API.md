# API specification

Base URL: `/api`. All responses are JSON unless noted. Errors use a single envelope:

```json
{ "error": { "code": "invalid_pdf", "message": "The uploaded file is not a valid PDF.", "details": {"reason": "missing %PDF header"} } }
```

| HTTP | When |
| --- | --- |
| 400 | validation failure (`invalid_request`, `invalid_pdf`, `unsupported_option`) |
| 404 | unknown document/job id (`not_found`), or artefact expired (`expired`) |
| 413 | upload larger than `MAX_UPLOAD_MB` |
| 415 | wrong content type / magic bytes |
| 422 | pydantic body validation (FastAPI default shape) |
| 429 | queue full (`queue_full`) |
| 500 | `internal_error` (no paths or stack traces in the body) |
| 503 | no OCR engine available (`ocr_unavailable`) |

---

## 1. `GET /api/health`

```json
{
  "status": "ok",
  "version": "1.0.0",
  "ocr": { "engine": "tesseract-wasm", "available": true, "version": "5.3.4",
           "languages": { "ben": true, "eng": true }, "detail": "tesseract.js sidecar v7" },
  "limits": { "max_upload_mb": 50, "max_pages": 200, "page_dpi": {"fast": 200, "balanced": 300, "accurate": 400} },
  "queue": { "backend": "in-process", "workers": 2, "depth": 0 }
}
```

## 2. `POST /api/documents` — upload & analyse

`multipart/form-data`; field `file` (required, `.pdf`).

```json
{
  "document_id": "9f1c…",
  "file_name": "report.pdf",
  "size_bytes": 1048576,
  "page_count": 12,
  "encrypted": false,
  "page_size": { "width_pt": 595.3, "height_pt": 841.9, "label": "A4" },
  "detected_languages": ["ben", "eng"],
  "pages": [
    { "index": 1, "kind": "digital", "text_chars": 1842, "image_coverage": 0.02, "rotation": 0, "has_tables": true },
    { "index": 2, "kind": "scanned", "text_chars": 0, "image_coverage": 0.94, "rotation": 0, "has_tables": false }
  ],
  "summary": { "digital_pages": 10, "scanned_pages": 2, "mixed_pages": 0, "empty_pages": 0 },
  "warnings": ["Page 7 uses an embedded legacy ANSI font (SutonnyMJ) — Bengali text may not be Unicode."]
}
```

`GET /api/documents/{id}` returns the same payload.
`GET /api/documents/{id}/thumbnail?page=1&width=480` → `image/png` (cached raster preview).

## 3. `POST /api/jobs` — start conversion

```json
{
  "document_id": "9f1c…",
  "options": {
    "languages": "auto",              // auto | ben | eng | ben+eng
    "preserve_layout": true,
    "extract_images": true,
    "page_range": "1-8,12",           // or "all"
    "bengali_font": "Nirmala UI",
    "latin_font": "Calibri",
    "ocr_quality": "balanced",        // fast | balanced | accurate
    "deskew": true,
    "denoise": "auto",                // auto | off
    "detect_tables": true,
    "include_headers_footers": false
  }
}
```

`202 Accepted` →

```json
{ "job_id": "c41d…", "status": "queued", "created_at": "2026-12-25T09:31:02Z", "poll_after_ms": 500 }
```

## 4. `GET /api/jobs/{id}` — status & progress

```json
{
  "job_id": "c41d…",
  "document_id": "9f1c…",
  "status": "running",
  "progress": 46,
  "stage": "ocr",
  "stage_label": "Recognising text (OCR) — page 3 of 8",
  "current_page": 3,
  "total_pages": 8,
  "stages": [
    { "key": "analyze",   "label": "Pages analysed",           "status": "done",    "duration_ms": 210 },
    { "key": "extract",   "label": "Digital text extracted",   "status": "done",    "duration_ms": 86 },
    { "key": "ocr",       "label": "Bengali + English OCR",    "status": "running", "duration_ms": 5210 },
    { "key": "unicode",   "label": "Unicode text generated",   "status": "pending" },
    { "key": "docx",      "label": "DOCX generated",           "status": "pending" }
  ],
  "options": { "languages": "auto", "preserve_layout": true, "…": "…" },
  "pages": [
    { "index": 3, "kind": "scanned", "method": "ocr", "confidence": 87.4,
      "char_count": 1650, "block_count": 14, "tables": 0, "images": 1,
      "engine": "tesseract-wasm", "languages": ["ben", "eng"],
      "duration_ms": 4200, "warnings": [] }
  ],
  "summary": null,
  "error": null
}
```

Terminal states: `completed`, `failed` (`error.code` ∈ `ocr_unavailable`, `timeout`, `encrypted_pdf`,
`no_text_found`, `invalid_pdf`, `internal_error`), `cancelled`, `expired`.

When `status == "completed"`:

```json
"summary": {
  "docx_size_bytes": 482311, "pages_processed": 8, "digital_pages": 6, "ocr_pages": 2,
  "characters": 18422, "bengali_characters": 12130, "latin_characters": 6292,
  "avg_confidence": 88.1, "low_confidence_pages": [2],
  "elapsed_ms": 18422, "fonts": { "bengali": "Nirmala UI", "latin": "Calibri" },
  "warnings": ["Page 2: average OCR confidence is 62% — review the preview."]
}
```

## 5. `GET /api/jobs/{id}/preview`

Text per page for review before/after download.

```json
{
  "job_id": "c41d…",
  "pages": [
    { "index": 1, "method": "digital", "confidence": null,
      "text": "§1  ভূমিকা\n…",
      "truncated": false,
      "low_confidence_words": [],
      "unicode": { "bengali": 0.82, "latin": 0.18, "suspicious_sequences": 0 } },
    { "index": 2, "method": "ocr", "confidence": 62.3,
      "text": "…", "truncated": true,
      "low_confidence_words": [{ "text": "পরীক্ষা", "confidence": 41.0 }] }
  ]
}
```

## 6. `GET /api/jobs/{id}/download`

`200` with `application/vnd.openxmlformats-officedocument.wordprocessingml.document` and
`Content-Disposition: attachment; filename="report-courdule.docx"`.
`404 expired` once the TTL sweeper removed the artefact.

## 7. `DELETE /api/jobs/{id}`

`204`. Deletes artefacts immediately (idempotent); the job row is kept as `expired`.

## 8. `POST /api/jobs/{id}/cancel`

`202` — cooperative cancellation; the runner checks the flag between pages.

## 9. `GET /api/fonts`

```json
{
  "default": "Nirmala UI",
  "fonts": [
    { "name": "Nirmala UI", "kind": "bengali", "note": "Ships with Windows 8+ — safest default" },
    { "name": "Noto Sans Bengali", "kind": "bengali", "note": "Cross-platform, open licence" },
    { "name": "Vrinda", "kind": "bengali", "note": "Legacy Windows Bengali" },
    { "name": "Kalpurush", "kind": "bengali", "note": "Popular in Bangladesh" },
    { "name": "SolaimanLipi", "kind": "bengali", "note": "Popular in Bangladesh" }
  ],
  "latin_default": "Calibri",
  "note": "DOCX stores a font name, not the font itself — install it on the machine that opens the file."
}
```

---

### Request lifecycle

```
POST /api/documents  ──▶ document_id (validated, analysed, thumbnails cached)
POST /api/jobs       ──▶ job_id (queued)
GET  /api/jobs/{id}  ──▶ poll every 400–800 ms until terminal
GET  /api/jobs/{id}/preview ──▶ optional review
GET  /api/jobs/{id}/download ──▶ .docx
DELETE /api/jobs/{id} ──▶ free space now instead of waiting for the TTL
```
