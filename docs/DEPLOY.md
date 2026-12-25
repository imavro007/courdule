# Deploying Courdule on Render

The repo ships everything Render needs: a multi-stage `Dockerfile` (Node build stage for the
React bundle, Python runtime with native Tesseract + `ben`/`eng` traineddata) and a
`render.yaml` Blueprint. FastAPI serves both `/api/*` and the built SPA, so **one web service**
is the whole deployment — no separate static site, no CORS, no hard-coded `localhost` URLs.

Total cost on the Free plan: **$0**. First build takes roughly 5–10 minutes (apt + pip + Vite).

---

## 1. Push the code (already done)

The app lives on `arena/40d598c7-courdule`. Render deploys whatever branch you point it at, so
either:

* merge the branch into `main` first (recommended — `render.yaml` defaults to the repo's default
  branch), or
* point the Render service at `arena/40d598c7-courdule` for now (see step 2b).

## 2. Create the service

### 2a. Blueprint (one click, uses `render.yaml`)

1. Sign in at <https://dashboard.render.com> with GitHub.
2. **New +** → **Blueprint**.
3. Pick the repository `imavro007/courdule`, branch `main` (or the arena branch).
4. Render reads `render.yaml` and shows one service, `courdule` (Docker, Free, Singapore).
5. **Apply**. Render builds the image and boots the container.

### 2b. Manual web service (if you prefer clicking through)

1. **New +** → **Web Service** → connect `imavro007/courdule`.
2. **Language**: `Docker`. **Branch**: the branch you want to deploy.
3. **Region**: Singapore (lowest latency from Bangladesh). **Plan**: Free.
4. **Health Check Path**: `/api/health`.
5. Add the environment variables from the table below (or copy them from `render.yaml`).
6. **Create Web Service**.

Do **not** set `PORT` — Render injects it and the container command already honours it
(`uvicorn --host 0.0.0.0 --port $PORT`).

## 3. Environment variables

| Variable | Suggested value | Why |
| --- | --- | --- |
| `DATA_DIR` | `/data` | Temp uploads, jobs, SQLite. Ephemeral on Render — that is fine, everything is auto-cleaned. |
| `OCR_ENGINE` | `tesseract-cli` | Native Tesseract is in the image (faster, lower RAM than the WASM sidecar). `auto` also works. |
| `MAX_UPLOAD_MB` | `25` | Free plan has 512 MB RAM; large scanned PDFs render big bitmaps. Raise on bigger plans. |
| `MAX_PAGES` | `50` | Same reason. Raise to `200` on Standard (2 GB). |
| `WORKERS` | `1` | The job queue is in-process; one uvicorn worker keeps state consistent. |
| `MAX_QUEUE_DEPTH` | `4` | Rejects new jobs with `429 queue_full` instead of thrashing. |
| `JOB_TTL_MINUTES` | `60` | How long a finished conversion stays downloadable. |
| `OMP_THREAD_LIMIT` | `1` | One Tesseract thread → far lower peak memory. Already baked into the image. |
| `MALLOC_ARENA_MAX` | `2` | Keeps glibc from inflating RSS. Already baked into the image. |

Everything else (fonts, confidence threshold, timeouts) has sane defaults in
`backend/app/config.py` and is documented in the README's configuration table.

## 4. Verify the deployment

1. Open `https://<service-name>.onrender.com/api/health` — expect
   `{"status":"ok",...,"ocr":{"engine":"tesseract-cli","available":true,"languages":{"ben":true,"eng":true}}}`.
2. Open `https://<service-name>.onrender.com/` — the Courdule UI should load from the same origin.
3. Upload a PDF (start with a 2–5 page Bengali scan), press **Convert**, watch the stage progress,
   then **Preview text** and **Download .docx**.
4. Open the DOCX in Word/LibreOffice with the Bengali font you picked (e.g. Nirmala UI, Kalpurush,
   SolaimanLipi, Noto Sans Bengali) to confirm shaping.

The same flow is what `./scripts/smoke_test.sh https://<service-name>.onrender.com` automates,
if you want a terminal check:

```bash
./scripts/smoke_test.sh https://courdule.onrender.com
```

## 5. What behaves differently in the cloud

| Topic | On Render | Notes |
| --- | --- | --- |
| Free plan sleep | Instance spins down after ~15 min idle, next request cold-starts (~30–60 s) | A conversion in flight is lost if it sleeps mid-job. Use Starter ($7/mo) for real use. |
| Disk | Ephemeral | No persistent disk needed; uploads/jobs are temporary and swept after `JOB_TTL_MINUTES`. |
| Memory | 512 MB free / 512 MB starter / 2 GB standard | `MAX_PAGES=50` + `MAX_UPLOAD_MB=25` keeps ~40 pages of 300 DPI OCR inside 512 MB; scanned pages peak the highest because of the rendered bitmap. |
| Concurrency | One uvicorn process, small thread pool | Two simultaneous large conversions queue instead of competing for RAM. |
| Long requests | OCR runs in a background job; the browser polls `/api/jobs/{id}` | Uploads return immediately, downloads are file streams, so no request sits idle for minutes. |
| Scaling out | Not with `QUEUE_BACKEND=in-process` | For multiple instances, add Render Key Value (Redis) + a Background Worker running the same image with `QUEUE_BACKEND=celery`, mirroring the `scale` profile in `docker-compose.yml`. |

## 6. Troubleshooting

* **Build fails at `npm ci`** — the lockfile and `package.json` disagreed; the Dockerfile falls
  back to `npm install`, but re-run `npm install` locally and commit `frontend/package-lock.json`.
* **`/api/health` reports `ocr.available: false`** — the image lost Tesseract; check the build log
  for the `apt-get install tesseract-ocr tesseract-ocr-ben tesseract-ocr-eng` step.
* **First conversion is slow** — cold start plus first Tesseract model load (~1–2 s/page after that).
* **`upload_too_large` (413)** — raise `MAX_UPLOAD_MB`, or split the PDF using the page-range
  setting in the UI.
* **`queue_full` (429)** — `MAX_QUEUE_DEPTH` reached; wait for the running job to finish.
* **Restart loops** — the health check is `/api/health`; if the container is OOM-killed during a
  big job, lower `MAX_PAGES` and `MAX_UPLOAD_MB`.

## 7. Cost summary

| Plan | RAM | Fit |
| --- | --- | --- |
| Free | 512 MB | Demos, documents up to ~10–20 scanned pages. Sleeps when idle. |
| Starter $7/mo | 512 MB | Always-on, no cold starts. |
| Standard $25/mo | 2 GB | `MAX_PAGES=200`, big multi-column scans, several users. |
