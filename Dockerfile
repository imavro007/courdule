# syntax=docker/dockerfile:1

# ---------- stage 1: build the React frontend ----------
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- stage 2: python runtime with native Tesseract ----------
FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata \
    DATA_DIR=/data

# Tesseract + Bengali/English language data + OpenCV runtime libraries
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      tesseract-ocr \
      tesseract-ocr-ben \
      tesseract-ocr-eng \
      libglib2.0-0 \
      libgl1 \
      libgomp1 \
      curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY backend/ backend/
COPY --from=frontend /app/frontend/dist frontend/dist

RUN useradd --create-home --uid 10001 courdule \
 && mkdir -p /data \
 && chown -R courdule:courdule /data /app

USER courdule
ENV PORT=8000 \
    OCR_ENGINE=auto \
    FRONTEND_DIST_DIR=/app/frontend/dist \
    DATA_DIR=/data

# Small-container defaults (512 MB instances such as Render Free / Starter):
# one OpenMP thread per Tesseract call and capped glibc arenas keep peak RSS
# well inside the limit at a small speed cost.
ENV OMP_THREAD_LIMIT=1 \
    MALLOC_ARENA_MAX=2
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/api/health" >/dev/null || exit 1

CMD ["sh", "-c", "cd backend && python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1 --proxy-headers"]
