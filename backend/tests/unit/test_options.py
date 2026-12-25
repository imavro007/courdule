"""Conversion option validation (pydantic models)."""

from __future__ import annotations

import pytest
from app.models.schemas import ConversionOptions, LanguageMode, OcrQuality
from pydantic import ValidationError


def test_defaults_are_sane():
    options = ConversionOptions()
    assert options.languages is LanguageMode.AUTO
    assert options.dpi == 300
    assert options.selected_pages(3) == [1, 2, 3]


@pytest.mark.parametrize(
    ("quality", "dpi"),
    [(OcrQuality.FAST, 200), (OcrQuality.BALANCED, 300), (OcrQuality.ACCURATE, 400)],
)
def test_dpi_follows_quality(quality: OcrQuality, dpi: int):
    assert ConversionOptions(ocr_quality=quality).dpi == dpi


@pytest.mark.parametrize("page_range", ["all", "1", "1-5", "1-3,7,9-11", " 2 , 4 "])
def test_valid_page_ranges(page_range: str):
    assert ConversionOptions(page_range=page_range).page_range == page_range.strip()


@pytest.mark.parametrize("page_range", ["", "1..5", "abc", "1-", "-3", "1;2", "1-2-3"])
def test_invalid_page_ranges(page_range: str):
    with pytest.raises(ValidationError):
        ConversionOptions(page_range=page_range)


@pytest.mark.parametrize("font", ["Nirmala UI", "Kalpurush", "Noto Sans Bengali"])
def test_valid_fonts(font: str):
    assert ConversionOptions(bengali_font=font).bengali_font == font


@pytest.mark.parametrize("font", ["", "   ", "<script>", "a" * 100])
def test_invalid_fonts(font: str):
    with pytest.raises(ValidationError):
        ConversionOptions(bengali_font=font)


def test_selected_pages_is_deduplicated_and_sorted():
    options = ConversionOptions(page_range="3,1,3,2-4")
    assert options.selected_pages(10) == [1, 2, 3, 4]
