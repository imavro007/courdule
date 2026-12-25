"""OCR engine registry, language resolution and word/line grouping."""

from __future__ import annotations

from pathlib import Path

import pytest
from app.core.errors import OcrUnavailableError
from app.models.schemas import LanguageMode
from app.pipeline.ocr.base import (
    EngineStatus,
    OcrEngine,
    OcrEngineError,
    OcrLine,
    OcrPage,
    OcrWord,
    group_words_into_lines,
)
from app.pipeline.ocr.registry import OcrRegistry, resolve_languages


def test_group_words_into_lines_splits_on_baseline():
    words = [
        OcrWord("Hello", (10, 10, 60, 26), 95.0),
        OcrWord("world", (65, 11, 120, 27), 90.0),
        OcrWord("Second", (10, 40, 70, 56), 88.0),
        OcrWord("line", (75, 41, 110, 57), 86.0),
    ]
    lines = group_words_into_lines(words)
    assert [line.text for line in lines] == ["Hello world", "Second line"]
    assert lines[0].confidence == pytest.approx(92.5)
    assert lines[0].bbox == (10, 10, 120, 27)


def test_group_words_into_lines_handles_empty_input():
    assert group_words_into_lines([]) == []


def test_group_words_sorts_words_by_x():
    words = [OcrWord("world", (65, 10, 120, 26), 90.0), OcrWord("Hello", (10, 10, 60, 26), 95.0)]
    assert group_words_into_lines(words)[0].text == "Hello world"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        (LanguageMode.BENGALI, ["ben"]),
        (LanguageMode.ENGLISH, ["eng"]),
        (LanguageMode.BENGALI_ENGLISH, ["ben", "eng"]),
    ],
)
def test_resolve_languages_explicit_modes(mode, expected):
    available = {"ben": True, "eng": True}
    assert resolve_languages(mode, available) == expected


def test_resolve_languages_auto_follows_detected_scripts():
    available = {"ben": True, "eng": True}
    # an English-only document does not pay for the Bengali model
    assert resolve_languages(LanguageMode.AUTO, available, ["eng"]) == ["eng"]
    # a Bengali document still keeps English so mixed lines survive
    assert resolve_languages(LanguageMode.AUTO, available, ["ben"]) == ["ben", "eng"]
    # a pure scan has no text layer to detect from -> both models
    assert resolve_languages(LanguageMode.AUTO, available, []) == ["ben", "eng"]


def test_resolve_languages_falls_back_when_a_model_is_missing():
    assert resolve_languages(LanguageMode.BENGALI, {"ben": False, "eng": True}) == ["eng"]
    assert resolve_languages(LanguageMode.AUTO, {"ben": False, "eng": True}, []) == ["eng"]
    with pytest.raises(OcrUnavailableError):
        resolve_languages(LanguageMode.ENGLISH, {"ben": False, "eng": False})


class FakeEngine(OcrEngine):
    name = "fake"

    def __init__(self, available: bool = True) -> None:
        self.available = available
        self.calls: list[Path] = []

    def probe(self) -> EngineStatus:
        return EngineStatus(
            name=self.name,
            available=self.available,
            version="1.0-test",
            languages={"ben": self.available, "eng": True},
            detail=None if self.available else "not installed",
        )

    def recognize(self, image_path, languages, psm=3, timeout=None) -> OcrPage:
        self.calls.append(Path(image_path))
        return OcrPage(
            lines=[OcrLine(text="ok", bbox=(0, 0, 10, 10), confidence=99.0)],
            confidence=99.0,
            engine=self.name,
            languages=list(languages),
        )


def test_registry_reports_engine_health(settings):
    registry = OcrRegistry(settings)
    try:
        health = registry.health()
        assert set(health.engines_checked[0]) == {"name", "available", "version", "languages", "detail"}
        assert health.available == (health.engine is not None and health.detail is not None)
    finally:
        registry.close()


def test_registry_rejects_unknown_engine_preference(settings):
    settings.ocr_engine = "does-not-exist"
    registry = OcrRegistry(settings)
    try:
        with pytest.raises(OcrUnavailableError):
            registry.select()
    finally:
        registry.close()


def test_registry_honours_explicit_preference_and_detects_unavailable(settings):
    settings.ocr_engine = "tesseract-cli"
    registry = OcrRegistry(settings)
    try:
        status = registry.statuses()["tesseract-cli"]
        if status.available:
            assert registry.select().name == "tesseract-cli"
        else:
            with pytest.raises(OcrUnavailableError):
                registry.select()
    finally:
        registry.close()


def test_engine_can_be_swapped_without_touching_the_pipeline(settings):
    engine = FakeEngine()
    status = engine.probe()
    assert status.available
    page = engine.recognize(Path("/tmp/x.png"), ["ben", "eng"])
    assert page.text == "ok"
    assert page.confidence == 99.0

    broken = FakeEngine(available=False)
    assert not broken.probe().available


def test_engine_error_type_is_catchable():
    with pytest.raises(OcrEngineError):
        raise OcrEngineError("engine exploded")
