# Testing strategy

The OCR-heavy nature of this project means tests must exercise **real** pipelines, not mocks: any
mock would hide exactly the failures (broken Unicode, mis-detected layout, empty OCR output) that
matter. Fixtures are therefore generated as real PDFs at test time.

```bash
cd backend
../.venv/bin/python -m pytest                 # everything (real OCR included, ~25 s)
../.venv/bin/python -m pytest tests/unit      # fast, no OCR
../.venv/bin/python -m pytest -k scanned -v    # just the OCR scans
../.venv/bin/python -m pytest --cov=app --cov-report=term-missing
../.venv/bin/ruff check app tests              # lint
```

## Fixtures (`backend/tests/fixtures/pdf_factory.py`)

| Fixture | How it is built | What it proves |
| --- | --- | --- |
| `digital.pdf` | PyMuPDF text layer with an embedded Noto Sans Bengali font, bold heading, bullets, ruled table, repeated page numbers | extraction of styled spans, heading/list/table detection, header/footer removal, DOCX fidelity |
| `scanned.pdf` | MuPDF HTML renderer (HarfBuzz shaping) → 300 DPI raster → image-only PDF | the OCR path end-to-end, Bengali *and* English in one page |
| `rotated.pdf` | same scan, rotated 3.5° | deskew before OCR keeps confidence usable |
| `mixed.pdf` | digital text + a scanned inset ≥ 6 % of the page | merged text-layer + region-OCR output, image embedding |
| `sideways.pdf` / `sideways-cw.pdf` | scan rotated 90° CCW / CW | orientation detection, quarter-turn retry, rotation warning, inverse bbox mapping |
| `text.pdf` / blank page | plain English / empty page | validation paths and `no_text_found` |

Bengali rendering needs a font with real Bengali glyphs; `backend/tests/fixtures/fonts/` ships Noto
Sans Bengali (OFL 1.1). Tests that need it are skipped automatically when the file is missing.

## Coverage by area

| Area | Tests |
| --- | --- |
| Unicode safety (`test_unicode_utils.py`) | NFC-only normalisation, canonical equivalence, ZWJ/ZWNJ retention, mark/space repair, hyphen joining at string *and* run level, Bengali digits, legacy-ANSI detection, suspicious-sequence counting |
| Layout (`test_structure.py`) | single vs. two-column detection, heading-vs-column ambiguity, paragraph regrouping, list markers (Latin + Bengali), alignment, flatten mode, header/footer band removal |
| Tables (`test_tables.py`) | grid detection, multi-word cells, prose rejection (no gutter ⇒ no table), minimum rows/columns |
| Preprocessing (`test_preprocess.py`) | skew estimation/correction, noise-driven denoise, illumination-driven adaptive threshold, clean page left untouched, sideways detection, quarter-turn round trip, inverse rotation of bboxes |
| Resources & recovery (`test_resources.py`) | cgroup memory-limit parsing, container-aware OCR pixel budget, DPI clamping, scans skip PyMuPDF's ~165 MB table finder, interrupted jobs fail with `server_restarted` after a restart |
| DOCX (`test_docx_builder.py`) | page geometry, `w:cs`/`w:szCs`/`w:hint` Bengali font wiring, document defaults, headings/lists/tables/images, corrupt image handling, OCR pixel sizes never written as points |
| OCR layer (`test_ocr_engines.py`) | engine registry, explicit vs. auto selection, health reporting, language resolution/fallback, word→line grouping, swap-in of a custom engine |
| Pipeline (`test_pipeline.py`) | digital conversion, page ranges, flatten mode, preview artefacts, cancellation, timeout, empty PDF, OCR of scans, rotated scans, mixed pages, English-only OCR mode |
| API (`test_api.py`) | health/fonts/openapi, upload validation (415/413/422), analysis payload, thumbnails, job lifecycle, preview, download headers (Bengali file names), delete, cancel idempotency, error envelope |

## Frontend render check

There is no browser runner in CI here, so every UI state is rendered with React's server renderer
using realistic Bengali fixtures:

```bash
cd frontend && npm run check:render
```

It fails on a crash, missing copy, or a broken conditional branch across the app shell, upload card
(with error), document card, settings panel, progress panel (running/failed), results panel and the
text-preview modal.

## Manual checks worth doing after changes

1. `./scripts/smoke_test.sh` against a running server (upload → convert → download → open the DOCX).
2. Open a generated `.docx` in Word/LibreOffice with **Nirmala UI** and **Kalpurush** installed:
   Bengali text must be joined correctly, numbers/latin must use the latin font, tables must have
   borders.
3. `GET /api/health` after toggling `OCR_ENGINE` between `auto`, `tesseract-cli` and
   `tesseract-wasm`.
4. Upload an encrypted PDF (expect `encrypted_pdf`), a 60 MB file (expect `413`), and a `.docx`
   renamed to `.pdf` (expect `415 invalid_pdf`).

## Continuous integration outline

```yaml
# .github/workflows/ci.yml (not committed — add if you enable CI)
- run: python -m pip install -r backend/requirements-dev.txt
- run: (cd backend/ocr_worker && npm ci)          # WASM OCR engine
- run: cd backend && python -m pytest --cov=app
- run: cd frontend && npm ci && npm run build     # type-check + bundle
- run: ruff check backend/app backend/tests
```
