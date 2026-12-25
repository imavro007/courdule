# Courdule — PDF → Unicode Word (DOCX) Converter

A production-ready web application that converts PDF files into **genuinely editable Microsoft Word
documents** with correct **Unicode Bengali** (and English) text.

* **Hybrid pipeline** — the PDF text layer is used where it exists (PyMuPDF), and only the pages or
  image regions without text are rasterised, preprocessed (OpenCV) and OCR'd (Tesseract).
* **Real OCR, no simulation** — two interchangeable engines: the native `tesseract` binary and a
  `tesseract.js` WASM sidecar that ships Bengali + English traineddata, so the app runs with **no
  system packages** at all.
* **Unicode guarantees** — NFC normalisation, ZWJ/ZWNJ preserved, vowel signs and conjuncts never
  rewritten, and legacy Bijoy/ANSI PDFs are *reported* instead of silently "converted".
* **Layout reconstruction** — headings, paragraphs, columns, alignment, bullet/numbered lists
  (including Bengali ০-৯), Word tables, embedded images, page breaks, headers/footers.
* **Honest quality reporting** — per-page OCR confidence, low-confidence words in the preview, no
  promise of perfect accuracy.

```
FastAPI · PyMuPDF · OpenCV · Tesseract (native CLI + WASM) · python-docx · React 19 · Vite · TypeScript · Tailwind CSS 4
```

---

## Quick start

### 1. Development (two ports: API + Vite dev server)

```bash
./scripts/setup.sh          # .venv, backend deps, OCR sidecar (npm ci), frontend deps
./scripts/dev.sh            # API on :8000 (reload) + Vite on :5173 (proxies /api)
```

Open <http://localhost:5173>. API docs live at <http://localhost:8000/api/docs>.

### 2. Single-origin (what production looks like)

```bash
./scripts/build.sh                                   # builds frontend/dist
cd backend && ../.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open <http://localhost:8000> — FastAPI serves the built SPA and the API from one origin.

### 3. Docker

```bash
docker compose up --build                            # native Tesseract inside the image
docker compose --profile scale up --build            # + Redis + Celery worker
```

### 3b. Deploy on Render (free tier works)

`render.yaml` is a ready Blueprint: **Render → New + → Blueprint → this repo → Apply**. It builds
the Docker image above, serves everything from one HTTPS URL and health-checks `/api/health`.
Step-by-step, environment variables, memory limits and troubleshooting: [`docs/DEPLOY.md`](docs/DEPLOY.md).

### 4. Optional: faster native OCR

```bash
sudo apt-get install -y tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng
```

The app picks the native engine automatically (`OCR_ENGINE=auto`); the WASM sidecar stays as the
fallback. `/api/health` always reports which engine is live.

---

## What the conversion actually does

| Step | Implementation |
| --- | --- |
| Validate upload | `%PDF-` magic bytes + extension, size limit, page limit, encrypted-PDF rejection, UUID storage keys |
| Analyse pages | per page: extractable characters, image coverage, rotation, tables, legacy fonts → `digital` / `scanned` / `mixed` / `empty` |
| Digital pages | `page.get_text("dict")` → spans with font, size, bold/italic flags; tables via `find_tables()` |
| Scanned pages | render at 200/300/400 DPI → denoise (measured) → deskew (Hough/minAreaRect) → CLAHE → optional adaptive threshold → orientation check (projection profiles, 90°/270° retried both ways) → OCR |
| Mixed pages | text layer wins; each raster region ≥ 6 % of the page is OCR'd separately and merged by position, with a confidence gate (≥ 55 %) so photos don't inject gibberish |
| Layout | column detection by vertical overlap, reading order, paragraph regrouping by line gap/overlap, heading levels from size ratios, list markers, alignment (left/centre/right/justify), tables |
| Unicode | NFC, control/soft-hyphen removal, hyphen-join across line wraps, join of marks split by spaces, suspicious-sequence counting, legacy-ANSI detection |
| DOCX | python-docx: page size/margins from the PDF, `Heading 1-3`, `List Bullet`, real tables with borders, images, page breaks, `w:rFonts/@w:cs` + `w:szCs` + `w:hint="cs"` for the chosen Bengali font |

Progress is streamed through six stages (`analyze → extract → ocr → layout → unicode → docx`) and the
UI polls `GET /api/jobs/{id}` every 600 ms.

---

## Bengali / Unicode correctness

* **NFC only.** NFKC/NFKD are never applied (they can fold characters); the canonical nukta form of
  ড়/ঢ় is the only visible transformation, and it is canonically equivalent.
* **Nothing is transliterated.** Bijoy/SutonnyMJ/ANSI encodings map Bengali glyphs onto Latin-1 and
  punctuation codepoints. When such a font or such a text distribution is detected the job emits a
  warning and the preview labels the page — the converter never invents characters.
* **Meaningful invisibles survive.** ZWJ (U+200D) and ZWNJ (U+200C) are preserved; ZWSP/BOM and soft
  hyphens are removed.
* **Combining marks stay attached.** A space inserted between a consonant and its vowel sign
  ("ক া" → "কা") is the only structural repair; nukta/hasant clusters (ড়ি, ক্ষ) are recognised as
  legitimate and never flagged.
* **Digits and punctuation.** Bengali digits ০-৯ and danda ।/॥ are preserved, and so is the
  Bengali/Latin mixing inside a paragraph.

---

## Project layout

```
backend/app/
  api/        health · documents (upload/analyse/thumbnail) · jobs · fonts · SPA serving
  core/       security & validation · temp storage + TTL sweeper · SQLite job store · error types
  jobs/       queue (in-process | Celery) · runner (status, progress, cleanup) · celery entrypoint
  pipeline/   analyze · text_extract · preprocess · ocr/{registry,cli,wasm,sidecar} ·
              structure · tables · unicode_utils · docx_builder · converter
backend/ocr_worker/   Node sidecar: tesseract.js + @tesseract.js-data/{ben,eng}
backend/tests/        pytest: unit · integration (API + end-to-end PDFs) · fixtures
frontend/src/         App, api client, hooks, components (Header/Hero/Upload/Settings/Progress/Results/…)
docs/                 ARCHITECTURE.md · API.md · TESTING.md · DEPLOY.md (Render) · roadmap in ARCHITECTURE.md
Dockerfile · docker-compose.yml · render.yaml · Makefile · scripts/
```

---

## Configuration

All settings are environment variables (or `backend/.env`, see `.env.example`).

| Variable | Default | Purpose |
| --- | --- | --- |
| `MAX_UPLOAD_MB` | `50` | upload size limit |
| `MAX_PAGES` | `200` | page-count limit |
| `MAX_OCR_PIXELS` | auto from cgroup | raster budget for OCR (e.g. `4200000` on 512 MB) |
| `WORKERS` | `2` | in-process conversion threads |
| `MAX_QUEUE_DEPTH` | `8` | back-pressure before `429 queue_full` |
| `JOB_TIMEOUT_SECONDS` | `900` | cooperative per-job deadline |
| `JOB_TTL_MINUTES` | `90` | artefact retention (PDF, page rasters, DOCX) |
| `OCR_ENGINE` | `auto` | `auto` / `tesseract-cli` / `tesseract-wasm` |
| `OCR_TIMEOUT_SECONDS` | `180` | per-page OCR timeout |
| `QUEUE_BACKEND` | `in-process` | `celery` for the Redis/Celery profile |
| `DATA_DIR` | `backend/data` | temp artefacts + SQLite store |
| `FRONTEND_DIST_DIR` | `frontend/dist` | built SPA served by FastAPI |
| `SERVE_FRONTEND` | `true` | set `false` for API-only deployments |
| `CORS_ORIGINS` | `*` | comma-separated allow-list |

---

## API (summary)

`POST /api/documents` → analysis · `POST /api/jobs` → job · `GET /api/jobs/{id}` → progress ·
`GET /api/jobs/{id}/preview` → per-page Unicode text + low-confidence words ·
`GET /api/jobs/{id}/download` → `.docx` · `DELETE /api/jobs/{id}` · `POST /api/jobs/{id}/cancel` ·
`GET /api/health` · `GET /api/fonts`.

Full contract with payloads and error codes: [`docs/API.md`](docs/API.md).

---

## Testing

```bash
cd backend && ../.venv/bin/python -m pytest            # 139 tests, real OCR included
cd backend && ../.venv/bin/python -m pytest --cov=app  # coverage ~88 %
make lint                                              # ruff + TypeScript
cd frontend && npm run check:render                    # renders every UI state headlessly
./scripts/smoke_test.sh                                # end-to-end against a live server
```

The suite builds its own PDF fixtures (digital text layer, rasterised Bengali scan, rotated scan,
mixed page, table page) and asserts on the produced DOCX, including OCR similarity for Bengali.
Details: [`docs/TESTING.md`](docs/TESTING.md).

---

## Limits & honesty

* OCR accuracy depends on the scan: 300 DPI+ printed Bengali with the `ben` model typically reaches
  ~85-95 % confidence; handwriting, very small type and low-resolution faxes are much worse. Every
  OCR page exposes its confidence and the preview highlights uncertain words.
* Bengali shaping in Word depends on the chosen font being installed on the reader's machine — the
  DOCX stores a font *name*, not the font.
* Orientation handling covers 90°/270° sideway scans (both directions) and fine skew; a page scanned
  fully upside-down (180°) is not flipped unless Tesseract's own line detection copes with it.
* OCR memory is bounded by a pixel budget derived from the container limit (512 MB → ≈250 DPI on A4,
  1 GB → 300 DPI). Set `MAX_OCR_PIXELS` to trade accuracy for RAM; a 14-page Bengaliscan peaks at
  ~445 MB including the OCR engine, so 512 MB hosts survive but 2 GB is comfortable. See `docs/DEPLOY.md`.
* One section per document: pages with mixed sizes keep the first page's size (a documented
  simplification; page breaks and margins are still preserved).
* Job metadata lives in SQLite; PDFs and results are ephemeral by design (TTL sweeper). Add
  PostgreSQL + object storage if you need multi-tenant history.

## Licence notes

Test fixtures include Noto Sans Bengali (SIL OFL 1.1, see
`backend/tests/fixtures/fonts/README.md`). Tesseract traineddata come from the `@tesseract.js-data`
npm packages (Apache-2.0).
