"""Native Tesseract engine (pytesseract + the ``tesseract`` binary).

Preferred when the binary and ``ben``/``eng`` traineddata are installed
(the Docker image does this), because it is typically ~2-3x faster than WASM.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Sequence
from pathlib import Path

from app.pipeline.ocr.base import (
    REQUIRED_LANGUAGES,
    EngineStatus,
    OcrEngine,
    OcrEngineError,
    OcrPage,
    OcrWord,
    group_words_into_lines,
)

logger = logging.getLogger(__name__)


class TesseractCliEngine(OcrEngine):
    name = "tesseract-cli"

    def __init__(self) -> None:
        self._cached_status: EngineStatus | None = None

    def probe(self) -> EngineStatus:
        if self._cached_status and self._cached_status.available:
            return self._cached_status
        binary = shutil.which("tesseract")
        if not binary:
            status = EngineStatus(
                name=self.name,
                available=False,
                detail="the 'tesseract' binary is not on PATH",
                languages=dict.fromkeys(REQUIRED_LANGUAGES, False),
            )
            self._cached_status = status
            return status
        try:
            import pytesseract

            version = str(pytesseract.get_tesseract_version())
            installed = set(pytesseract.get_languages(config=""))
        except Exception as exc:  # pragma: no cover - environment dependent
            status = EngineStatus(
                name=self.name,
                available=False,
                detail=f"tesseract probe failed: {exc}",
                languages=dict.fromkeys(REQUIRED_LANGUAGES, False),
            )
            self._cached_status = status
            return status
        languages = {code: code in installed for code in REQUIRED_LANGUAGES}
        status = EngineStatus(
            name=self.name,
            available=all(languages.values()),
            version=version,
            languages=languages,
            detail=f"binary {binary} · traineddata: {', '.join(sorted(installed))[:120]}",
        )
        self._cached_status = status
        return status

    def recognize(
        self,
        image_path: Path,
        languages: Sequence[str],
        psm: int = 3,
        timeout: float | None = None,
    ) -> OcrPage:
        status = self.probe()
        if not status.available:
            raise OcrEngineError(status.detail or "tesseract is unavailable")
        try:
            import pytesseract
            from PIL import Image
            from pytesseract import Output
        except ImportError as exc:  # pragma: no cover
            raise OcrEngineError("pytesseract/Pillow are required for the CLI engine") from exc

        lang = "+".join(languages)
        config = f"--psm {psm} --dpi 300"
        timeout_s = int(timeout) if timeout else 180
        try:
            with Image.open(image_path) as image:
                data = pytesseract.image_to_data(
                    image.convert("RGB"),
                    lang=lang,
                    config=config,
                    output_type=Output.DICT,
                    timeout=timeout_s,
                )
        except Exception as exc:  # pragma: no cover - environment dependent
            raise OcrEngineError(f"tesseract failed: {exc}") from exc

        words: list[OcrWord] = []
        for index, raw_text in enumerate(data.get("text", [])):
            text = (raw_text or "").strip()
            if not text:
                continue
            try:
                confidence = float(data["conf"][index])
            except (KeyError, TypeError, ValueError):
                confidence = -1.0
            if confidence < 0:
                continue
            left = float(data["left"][index])
            top = float(data["top"][index])
            width = float(data["width"][index])
            height = float(data["height"][index])
            words.append(
                OcrWord(
                    text=text,
                    bbox=(left, top, left + width, top + height),
                    confidence=confidence,
                )
            )
        lines = group_words_into_lines(words)
        confidences = [line.confidence for line in lines]
        return OcrPage(
            lines=lines,
            confidence=sum(confidences) / len(confidences) if confidences else 0.0,
            engine=f"tesseract {status.version}",
            languages=list(languages),
        )
