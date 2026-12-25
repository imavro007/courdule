"""Serve the built React app (single-origin production deployment)."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

logger = logging.getLogger(__name__)

PLACEHOLDER = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>Courdule API</title>
<style>body{font-family:ui-sans-serif,system-ui,sans-serif;margin:60px auto;max-width:640px;color:#1f2937}
code{background:#f1f5f9;padding:2px 5px;border-radius:4px}</style></head>
<body>
<h1>Courdule API is running</h1>
<p>The frontend bundle was not found. Either build it (<code>cd frontend &amp;&amp; npm run build</code>)
or run the Vite dev server, which proxies <code>/api</code> to this process.</p>
<p>API docs: <a href="/api/docs">/api/docs</a> · Health: <a href="/api/health">/api/health</a></p>
</body></html>
"""


def mount_frontend(app: FastAPI, dist_dir: Path) -> None:
    index = dist_dir / "index.html"
    assets = dist_dir / "assets"

    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    @app.get("/", include_in_schema=False)
    def root() -> Response:
        if index.exists():
            return FileResponse(index)
        return HTMLResponse(PLACEHOLDER, status_code=200)

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            return HTMLResponse("Not found", status_code=404)
        candidate = (dist_dir / full_path).resolve()
        if dist_dir.resolve() in candidate.parents and candidate.is_file():
            return FileResponse(candidate)
        if index.exists():
            return FileResponse(index)
        return HTMLResponse(PLACEHOLDER, status_code=200)

    logger.info("frontend bundle served from %s (present=%s)", dist_dir, index.exists())
