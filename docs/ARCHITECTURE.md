# Courdule — PDF → Unicode Word (DOCX) Converter

Technical architecture, folder structure, data model, OCR workflow and roadmap.

> Courdule converts PDF files (digital, scanned, image-only or mixed) into genuinely editable
> Microsoft Word `.docx` documents with correct **Unicode** Bengali (and English) text.
> No Bijoy/ANSI legacy encoding is ever produced, and no OCR result is simulated.

---

## 1. High-level architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│  Browser (React 18 + Vite + TypeScript + Tailwind)                           │
│  • drag & drop upload, settings, live progress, page preview, results, DL    │
└───────────────────────────────┬──────────────────────────────────────────────┘
                                │ HTTPS / JSON + multipart  (same origin, /api/*)
┌───────────────────────────────▼──────────────────────────────────────────────┐
│  FastAPI application (single ASGI process)                                   │
│                                                                              │
│  api/          routes: /health /documents /jobs /fonts /static SPA           │
│  core/         security & validation, temp storage, TTL sweeper, JobStore    │
│  jobs/         JobQueue (in-process thread pool | optional Celery)           │
│  pipeline/     the conversion engine (pure Python, framework agnostic)       │
└───────┬─────────────────────┬──────────────────────┬─────────────────────────┘
        │                     │                      │
        │ PyMuPDF             │ OpenCV / Pillow      │ python-docx
        ▼                     ▼                      ▼
┌───────────────┐   ┌───────────────────┐   ┌─────────────────────┐
│ PDF parse,    │   │ render 200–400 dpi│   │ DOCX writer: styles,│
│ text + layout │   │ denoise, deskew,  │   │ runs, tables, images│
│ extraction    │   │ CLAHE, threshold  │   │ page breaks, fonts  │
└───────────────┘   └─────────┬─────────┘   └─────────────────────┘
                              │ PNG page / region
                    ┌─────────▼──────────────────────────────┐
                    │ OCR engine registry (pluggable)        │
                    │  • TesseractCliEngine  (native binary) │
                    │  • TesseractWasmEngine (Node sidecar)  │
                    └────────────────────────────────────────┘
```

**Why a pluggable OCR layer?** `pipeline/ocr/base.py` defines `OcrEngine` (a *vision → words*
contract). Engines are registered in `pipeline/ocr/registry.py` and selected by
`OCR_ENGINE=auto|tesseract-cli|tesseract-wasm` — or programmatically by
`registry.register(MyEngine())`. Adding Surya/PaddleOCR/RapidOCR later means adding one subclass;
no other file changes. `OcrEngine.probe()` powers `/api/health`, so the UI can tell the operator
exactly which engine is live.

**Two interchangeable Tesseract transports**

| Engine | What it is | Needs |
| --- | --- | --- |
| `tesseract-cli` | native `tesseract` binary via `pytesseract` (`image_to_data` → words/blocks/conf) | `apt install tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng` |
| `tesseract-wasm` | `tesseract.js` WASM running in a long-lived Node sidecar (`backend/ocr_worker`), traineddata shipped by the `@tesseract.js-data/{ben,eng}` npm packages | Node 18+ and `npm ci` in `backend/ocr_worker` |

Both speak the same internal word/line/block model (bbox + confidence), so all downstream layout,
Unicode and DOCX code is transport-independent.

**Processing is asynchronous.** `POST /api/jobs` returns immediately with a `job_id`; the job runs in
a worker thread (`jobs/queue.py`) or, with `QUEUE_BACKEND=celery`, in a Celery worker sharing the same
`pipeline.run_conversion` function and the same job store. The UI polls `GET /api/jobs/{id}`.

---

## 2. Folder structure

```
courdule/
├── docs/                          ARCHITECTURE.md · API.md · ROADMAP.md · TESTING.md
├── backend/
│   ├── app/
│   │   ├── main.py                FastAPI app factory, lifespan, SPA mounting
│   │   ├── config.py              pydantic-settings (limits, TTL, DPI, engine)
│   │   ├── models/schemas.py      request/response + job models (single source of truth)
│   │   ├── api/
│   │   │   ├── routes_health.py   engine + capability probe
│   │   │   ├── routes_documents.py upload → validate → analyse → thumbnail
│   │   │   ├── routes_jobs.py     create / poll / preview / download / delete
│   │   │   ├── routes_fonts.py    Bengali font catalogue
│   │   │   └── spa.py             serve built frontend with SPA fallback
│   │   ├── core/
│   │   │   ├── security.py        magic-byte sniffing, size/page limits, path safety
│   │   │   ├── storage.py         per-document/job temp dirs, unique names, TTL sweeper
│   │   │   ├── store.py           SQLite-backed JobStore (JSON payload per job)
│   │   │   └── errors.py          AppError hierarchy → HTTP problem responses
│   │   ├── jobs/
│   │   │   ├── queue.py           InProcessQueue + CeleryQueue adapter
│   │   │   ├── runner.py          job lifecycle: status, progress, cleanup, timeouts
│   │   │   └── celery_app.py      optional Celery worker entrypoint
│   │   └── pipeline/
│   │       ├── analyze.py         per-page classification (digital / scanned / mixed / empty)
│   │       ├── render.py          page & region rasterisation (zoom from DPI), thumbnails
│   │       ├── preprocess.py      grayscale, denoise, deskew, CLAHE, adaptive/Otsu threshold
│   │       ├── text_extract.py    PyMuPDF dict extraction → styled blocks, tables, columns
│   │       ├── structure.py       shared layout reconstruction (headings, lists, paragraphs)
│   │       ├── tables.py          grid detection (digital + OCR word grid)
│   │       ├── unicode_utils.py   NFC, safe cleanup, Bengali integrity, legacy-ANSI detection
│   │       ├── docx_builder.py    python-docx document assembly
│   │       ├── converter.py       orchestration + progress callbacks
│   │       └── ocr/
│   │           ├── base.py        OcrEngine ABC, OcrWord/OcrLine/OcrPage dataclasses
│   │           ├── tesseract_cli.py
│   │           ├── tesseract_wasm.py  (JSON-lines protocol to the Node sidecar)
│   │           ├── sidecar.py     process supervision, restart, timeouts
│   │           └── registry.py    engine discovery / selection
│   ├── ocr_worker/                Node sidecar: worker.mjs, package.json
│   ├── tests/                     pytest (unit + API + end-to-end fixtures)
│   └── requirements.txt
├── frontend/
│   └── src/
│       ├── api/client.ts          typed fetch client
│       ├── types.ts               shared API types
│       ├── hooks/                 useDocumentUpload, useJobProgress
│       └── components/            Header, Hero, Dropzone, SettingsPanel, ProgressPanel,
│                                  ResultsPanel, TextPreview, Features, Footer, ui/*
├── scripts/                       dev.sh · setup_ocr.sh · smoke_test.sh
├── docker-compose.yml             api (+ frontend build) · optional redis + celery worker
└── Dockerfile                     multi-stage: node build → python runtime with tesseract
```

---

## 3. Data model (persistence)

The core flow is intentionally **stateless for documents** — artefacts live in a per-job temp
directory and are deleted by the TTL sweeper. Only job metadata is persisted, so a restart does not
leave orphaned user content and the database never stores the uploaded PDF or the produced DOCX.

SQLite by default (`backend/data/courdule.db`), PostgreSQL via `DATABASE_URL` (SQLAlchemy is *not*
required — the store uses a single `jobs` table and plain SQL):

```sql
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,          -- uuid4 hex (public identifier)
    document_id TEXT NOT NULL,             -- uuid4 hex of the analysed upload
    status      TEXT NOT NULL,             -- queued|running|completed|failed|cancelled|expired
    stage       TEXT,                      -- current pipeline stage key
    progress    INTEGER NOT NULL DEFAULT 0,
    payload     TEXT NOT NULL,             -- full JobRecord JSON (pages, summary, errors)
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    expires_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_expires ON jobs(expires_at);
```

Optional relational extension for a multi-tenant deployment (documented, not needed for single-node):

```sql
documents(id, original_name, size_bytes, page_count, sha256, created_at, expires_at)
jobs(id, document_id → documents.id, options_json, status, created_at, finished_at)
pages(id, job_id → jobs.id, page_no, kind, method, confidence, char_count, warnings_json)
```
Business rules encoded in that design: every page belongs to exactly one job; job rows are the only
source of truth for progress; `expires_at` drives both the SQL prune and the filesystem sweeper.

---

## 4. OCR processing workflow

```
upload ──▶ validate (magic bytes %PDF, size, pages≤MAX, not encrypted, unique temp name)
        ──▶ analyse  (per page: extractable chars, image coverage, rotation)
        ──▶ queue job (options: languages, page range, layout, dpi/quality, font)
              │
              ├─ for each selected page ─────────────────────────────────────────┐
              │   1. digital text present?  → PyMuPDF "dict" extraction           │
              │        · spans carry font, size, bold/italic flags, colour        │
              │        · tables via page.find_tables()                            │
              │        · header/footer band detection (repeated across pages)     │
              │   2. raster image region?   → render @DPI → preprocess            │
              │        · grayscale → denoise (noise estimate) → deskew (Hough)    │
              │        · CLAHE contrast → Otsu/adaptive threshold when helpful    │
              │        · raster budget from the container memory limit (cgroup):   │
              │          512 MB → ~4.2 MP (~250 DPI A4), 1 GB → 7 MP, 2 GB → 10 MP │
              │        · orientation: projection-profile test for 90°/270° scans; │
              │          both quarter turns are tried and the better OCR pass is  │
              │          kept (bboxes mapped back with an inverse rotation)       │
              │        · OCR engine → words + line/block bboxes + confidence      │
              │   3. mixed page?  → merge both result sets, ordered by y, with    │
              │        the text layer winning inside overlapping regions          │
              │   4. layout: columns → reading order, paragraphs (line spacing),  │
              │        headings (size vs. document median), lists (bullet/number  │
              │        patterns incl. Bengali ০-৯), tables (grid), images          │
              │   5. unicode: NFC, control/soft-hyphen cleanup, hyphen join,      │
              │        Bengali integrity pass, legacy ANSI/Bijoy detection        │
              └───────────────────────────── progress callback each step ─────────┘
              │
        ──▶ DOCX assembly (styles, cs-fonts, tables, images, page breaks, header/footer)
        ──▶ result: /api/jobs/{id} (summary + per-page confidence) · /download
        ──▶ TTL sweeper deletes PDF, page images and DOCX after JOB_TTL_MINUTES
```

**Layout reconstruction rules** (identical for digital and OCR sources, hence `structure.py`):

* lines are grouped into paragraphs when vertical gap ≤ 1.6 × median line height and the horizontal
  overlap ≥ 60 %, honouring hanging indents;
* heading level = f(block max font size / document median size, bold flag, line count ≤ 2);
* list items = leading marker regex (`•`, `▪`, `1.`, `১।`, `(a)`, …) → `List Bullet` / `List Number`;
* alignment = block bbox vs. the page text column (left / centre / right / justify);
* reading order = column bands (largest-gap clustering of line centres) then top-to-bottom;
* tables require ≥2 rows × ≥2 columns with consistent column x-positions, otherwise the block stays
  plain text (conservative: a bad table is worse than no table).

**Unicode guarantees**

* Text is normalised to **NFC** only — never NFKC/NFKD, never glyph→codepoint remapping.
* ZWJ (U+200D) / ZWNJ (U+200C) are preserved: they are meaningful in Indic text.
* Vowel signs, conjuncts, nukta, chandrabindu and Bengali digits are never substituted; the only
  cleanup is joining a space that splits a consonant cluster (`ক` + space + `া` → `কা`).
* If a PDF embeds a legacy ANSI/Bijoy font (Bijoy, SutonnyMJ, Boishakhi, …) or the extracted codepoints
  fall in the Latin-1 supplement with high density, the job emits a **warning** and shows the affected
  pages in the UI. It never silently "converts" garbage into something that looks Bengali.

**Accuracy is reported, never promised** — every OCR page carries the Tesseract confidence, and the
preview endpoint returns words below the confidence threshold so users can spot errors.

---

## 5. Security & performance

| Concern | Control |
| --- | --- |
| File type | `%PDF-` magic-byte sniff + extension check, 400 on mismatch |
| Size / pages | `MAX_UPLOAD_MB` (default 50) and `MAX_PAGES` (default 200) enforced before parsing |
| Malicious PDFs | parsed with PyMuPDF only, never executed; encrypted PDFs rejected with a clear message |
| Path traversal | client filenames are discarded — storage keys are `uuid4` hex, paths built from the data root and re-validated with `Path.resolve().is_relative_to()` |
| Temp files | per-job dir, unique names, `finally:` cleanup on failure, TTL sweeper + `DELETE /api/jobs/{id}` |
| Info leaks | API returns job ids only, never filesystem paths; downloads use `Content-Disposition` |
| Resource use | page-by-page processing (no whole-PDF in memory), render zoom from DPI, `JOB_TIMEOUT_SECONDS`, worker pool size cap, `MAX_QUEUE_DEPTH` back-pressure |
| Concurrency | bounded thread pool, per-job lock in the store, sweeper runs on a timer |

---

## 6. Development roadmap

| Phase | Scope | State |
| --- | --- | --- |
| 1 | Project setup, design system, app shell, settings UI | done |
| 2 | Upload + validation + per-page PDF analysis + preview thumbnails | done |
| 3 | Digital text extraction (PyMuPDF, spans/styles, tables, header/footer) | done |
| 4 | Bengali + English OCR (CLI & WASM engines, preprocessing, orientation, confidence, memory budget) | done |
| 5 | Unicode processing & Bengali integrity safeguards | done |
| 6 | DOCX generation (styles, cs-fonts, tables, images, page breaks) | done |
| 7 | Layout preservation (columns, headings, lists, alignment, reading order) | done |
| 8 | Background job queue, progress reporting, timeouts, TTL cleanup | done |
| 9 | Testing (unit, API, end-to-end fixtures) — see `docs/TESTING.md` | done |
| 10 | Deployment (Docker image, compose profiles, health checks) | done |

Future work (documented, not stubbed): Celery + Redis horizontal scaling for >10 concurrent jobs,
PaddleOCR/Surya engines for higher Bengali accuracy, a fully vector PDF writer that re-emits original
glyph positions, and an editable in-browser review step before export.
