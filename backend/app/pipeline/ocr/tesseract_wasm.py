"""Tesseract (WASM) engine — real OCR with no system packages required."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from app.pipeline.ocr.base import (
    REQUIRED_LANGUAGES,
    EngineStatus,
    OcrEngine,
    OcrEngineError,
    OcrLine,
    OcrPage,
    OcrWord,
)
from app.pipeline.ocr.sidecar import NodeSidecar

logger = logging.getLogger(__name__)


class TesseractWasmEngine(OcrEngine):
    name = "tesseract-wasm"

    def __init__(
        self,
        worker_dir: Path,
        node_binary: str = "node",
        timeout: float = 180.0,
    ) -> None:
        self._sidecar = NodeSidecar(worker_dir, node_binary=node_binary, default_timeout=timeout)
        self._cached_status: EngineStatus | None = None

    # ---- probe ---------------------------------------------------------
    def probe(self) -> EngineStatus:
        if self._cached_status and self._cached_status.available:
            return self._cached_status
        try:
            info = self._sidecar.request({"cmd": "ping"}, timeout=90.0)
        except OcrEngineError as exc:
            status = EngineStatus(
                name=self.name,
                available=False,
                detail=str(exc),
                languages=dict.fromkeys(REQUIRED_LANGUAGES, False),
            )
            self._cached_status = status
            return status
        languages = {code: bool(info.get("languages", {}).get(code)) for code in REQUIRED_LANGUAGES}
        status = EngineStatus(
            name=self.name,
            available=all(languages.values()),
            version=info.get("version"),
            languages=languages,
            detail=f"Node {info.get('node')} · sidecar {info.get('workerDir')}",
        )
        self._cached_status = status
        return status

    # ---- OCR -----------------------------------------------------------
    def recognize(
        self,
        image_path: Path,
        languages: Sequence[str],
        psm: int = 3,
        timeout: float | None = None,
    ) -> OcrPage:
        response = self._sidecar.request(
            {
                "cmd": "recognize",
                "image": str(Path(image_path).resolve()),
                "languages": list(languages),
                "psm": psm,
            },
            timeout=timeout,
        )
        lines: list[OcrLine] = []
        for raw_line in response.get("lines", []):
            words = [
                OcrWord(
                    text=str(word.get("text", "")),
                    bbox=tuple(float(v) for v in word.get("bbox", (0, 0, 0, 0))),  # type: ignore[arg-type]
                    confidence=float(word.get("confidence", 0.0)),
                )
                for word in raw_line.get("words", [])
            ]
            bbox = tuple(float(v) for v in raw_line.get("bbox", (0, 0, 0, 0)))
            text = str(raw_line.get("text", "")).strip()
            if not text:
                continue
            lines.append(
                OcrLine(
                    text=text,
                    bbox=bbox,  # type: ignore[arg-type]
                    confidence=float(raw_line.get("confidence", 0.0)),
                    words=words,
                )
            )
        return OcrPage(
            lines=lines,
            confidence=float(response.get("confidence", 0.0)),
            engine=str(response.get("engine", "tesseract.js")),
            languages=list(response.get("languages", languages)),
            duration_ms=int(response.get("durationMs", 0)),
            rotate_radians=float(response.get("rotateRadians", 0.0) or 0.0),
        )

    def close(self) -> None:
        self._sidecar.stop()
