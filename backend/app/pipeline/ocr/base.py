"""OCR engine contract.

Adding a new engine (PaddleOCR, Surya, RapidOCR, cloud API) means subclassing
``OcrEngine`` and registering it in ``registry.py`` — no other module changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path


class OcrEngineError(RuntimeError):
    """Raised when an engine cannot fulfil a request (missing model, crash, timeout)."""


@dataclass(slots=True)
class OcrWord:
    text: str
    bbox: tuple[float, float, float, float]
    confidence: float


@dataclass(slots=True)
class OcrLine:
    text: str
    bbox: tuple[float, float, float, float]
    confidence: float
    words: list[OcrWord] = field(default_factory=list)


@dataclass(slots=True)
class OcrPage:
    lines: list[OcrLine]
    confidence: float
    engine: str
    languages: list[str]
    image_width: int = 0
    image_height: int = 0
    duration_ms: int = 0
    rotate_radians: float = 0.0
    warnings: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)

    @property
    def word_count(self) -> int:
        return sum(len(line.words) for line in self.lines)


@dataclass(slots=True)
class EngineStatus:
    name: str
    available: bool
    version: str | None = None
    languages: dict[str, bool] = field(default_factory=dict)
    detail: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "available": self.available,
            "version": self.version,
            "languages": self.languages,
            "detail": self.detail,
        }


REQUIRED_LANGUAGES = ("ben", "eng")


class OcrEngine(ABC):
    name: str = "base"

    @abstractmethod
    def probe(self) -> EngineStatus:
        """Cheap availability check (no OCR performed)."""

    @abstractmethod
    def recognize(
        self,
        image_path: Path,
        languages: Sequence[str],
        psm: int = 3,
        timeout: float | None = None,
    ) -> OcrPage:
        """Run OCR on one image and return lines with bounding boxes + confidence."""

    def close(self) -> None:  # pragma: no cover - optional hook
        """Release resources (subprocesses, models)."""


def group_words_into_lines(words: Sequence[OcrWord], y_tolerance: float = 0.6) -> list[OcrLine]:
    """Group words that share a baseline into lines (used by the CLI engine)."""
    if not words:
        return []
    ordered = sorted(words, key=lambda word: (word.bbox[1], word.bbox[0]))
    lines: list[list[OcrWord]] = []
    for word in ordered:
        center_y = (word.bbox[1] + word.bbox[3]) / 2
        if lines:
            last = lines[-1]
            last_center = sum((w.bbox[1] + w.bbox[3]) / 2 for w in last) / len(last)
            last_height = max(w.bbox[3] - w.bbox[1] for w in last)
            if abs(center_y - last_center) <= max(2.0, y_tolerance * last_height):
                last.append(word)
                continue
        lines.append([word])

    result: list[OcrLine] = []
    for line_words in lines:
        line_words.sort(key=lambda w: w.bbox[0])
        bbox = (
            min(w.bbox[0] for w in line_words),
            min(w.bbox[1] for w in line_words),
            max(w.bbox[2] for w in line_words),
            max(w.bbox[3] for w in line_words),
        )
        text = " ".join(w.text for w in line_words).strip()
        confidences = [w.confidence for w in line_words if w.confidence >= 0]
        confidence = sum(confidences) / len(confidences) if confidences else 0.0
        if text:
            result.append(OcrLine(text=text, bbox=bbox, confidence=confidence, words=list(line_words)))
    return result
