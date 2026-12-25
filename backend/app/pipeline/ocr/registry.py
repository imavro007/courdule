"""OCR engine discovery, selection and language resolution."""

from __future__ import annotations

import logging

from app.config import Settings
from app.core.errors import OcrUnavailableError
from app.models.schemas import LanguageMode, OcrHealth
from app.pipeline.ocr.base import REQUIRED_LANGUAGES, EngineStatus, OcrEngine
from app.pipeline.ocr.tesseract_cli import TesseractCliEngine
from app.pipeline.ocr.tesseract_wasm import TesseractWasmEngine

logger = logging.getLogger(__name__)


class OcrRegistry:
    """Holds every known engine, picks the best available one."""

    def __init__(self, settings: Settings) -> None:
        self._engines: dict[str, OcrEngine] = {
            "tesseract-cli": TesseractCliEngine(),
            "tesseract-wasm": TesseractWasmEngine(
                worker_dir=settings.ocr_worker_dir,
                node_binary=settings.node_binary,
                timeout=settings.ocr_timeout_seconds,
            ),
        }
        self._preference = (settings.ocr_engine or "auto").strip().lower()
        self._selected: OcrEngine | None = None
        self._statuses: dict[str, EngineStatus] = {}

    # ---- discovery -----------------------------------------------------
    def statuses(self, refresh: bool = False) -> dict[str, EngineStatus]:
        if refresh or not self._statuses:
            self._statuses = {name: engine.probe() for name, engine in self._engines.items()}
        return self._statuses

    def select(self) -> OcrEngine:
        """Return the engine to use, honouring ``OCR_ENGINE`` when set."""
        if self._selected is not None:
            return self._selected

        statuses = self.statuses()
        if self._preference not in {"auto", ""}:
            if self._preference not in self._engines:
                raise OcrUnavailableError(
                    f"Unknown OCR_ENGINE '{self._preference}'.",
                    details={"known": sorted(self._engines)},
                )
            status = statuses[self._preference]
            if not status.available:
                raise OcrUnavailableError(
                    f"The configured OCR engine '{self._preference}' is not available.",
                    details={"engine": self._preference, "detail": status.detail},
                )
            self._selected = self._engines[self._preference]
            return self._selected

        # auto: prefer the native binary (faster), fall back to the WASM sidecar.
        for name in ("tesseract-cli", "tesseract-wasm"):
            if statuses[name].available:
                self._selected = self._engines[name]
                logger.info("OCR engine selected: %s", name)
                return self._selected

        raise OcrUnavailableError(
            "No OCR engine is available on this server.",
            details={
                "engines": {name: status.detail for name, status in statuses.items()},
                "hint": "Install tesseract + ben/eng traineddata, or run `npm ci` in backend/ocr_worker.",
            },
        )

    def health(self) -> OcrHealth:
        statuses = self.statuses(refresh=False)
        for name in ("tesseract-cli", "tesseract-wasm"):
            status = statuses[name]
            if status.available:
                return OcrHealth(
                    engine=name,
                    available=True,
                    version=status.version,
                    languages=_language_support(status),
                    detail=status.detail,
                    engines_checked=[s.as_dict() for s in statuses.values()],
                )
        # nothing usable, but keep the report actionable
        best = statuses.get("tesseract-wasm") or statuses.get("tesseract-cli")
        return OcrHealth(
            engine=best.name if best else None,
            available=False,
            version=best.version if best else None,
            languages=_language_support(best) if best else {},
            detail=best.detail if best else "no engine probed",
            engines_checked=[s.as_dict() for s in statuses.values()],
        )

    def reset(self) -> None:
        """Clear cached availability (used after installing new models)."""
        self._selected = None
        self._statuses = {}

    def close(self) -> None:
        for engine in self._engines.values():
            try:
                engine.close()
            except Exception:  # pragma: no cover - best effort shutdown
                logger.debug("engine close failed", exc_info=True)


def _language_support(status: EngineStatus) -> dict[str, bool]:
    support = dict(status.languages)
    for code in REQUIRED_LANGUAGES:
        support.setdefault(code, False)
    return support


def resolve_languages(
    mode: LanguageMode,
    available: dict[str, bool],
    detected: list[str] | None = None,
    page_is_digital: bool = False,
) -> list[str]:
    """Map the UI language mode to a concrete tesseract language list.

    ``auto`` mirrors the languages found in the document's text layer; for pages
    without any text layer (pure scans) it falls back to Bengali + English so
    mixed documents are not silently reduced to one script.
    """
    detected = detected or []
    if mode is LanguageMode.BENGALI:
        return ["ben"] if available.get("ben") else _fallback(available, ["ben"])
    if mode is LanguageMode.ENGLISH:
        return ["eng"] if available.get("eng") else _fallback(available, ["eng"])
    if mode is LanguageMode.BENGALI_ENGLISH:
        return [code for code in ("ben", "eng") if available.get(code)] or _fallback(available, ["eng"])

    # auto
    wants_bengali = "ben" in detected or not detected or page_is_digital
    langs: list[str] = []
    if wants_bengali and available.get("ben"):
        langs.append("ben")
    if available.get("eng"):
        langs.append("eng")
    if not langs:
        return _fallback(available, ["eng"])
    return langs


def _fallback(available: dict[str, bool], preferred: list[str]) -> list[str]:
    for code in preferred:
        if available.get(code):
            return [code]
    for code, ok in available.items():
        if ok:
            return [code]
    raise OcrUnavailableError("No OCR language data is installed (ben/eng).")
