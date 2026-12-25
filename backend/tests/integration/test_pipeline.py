"""End-to-end conversion tests against real PDFs (extraction, OCR, layout, DOCX)."""

from __future__ import annotations

import difflib
import time
import zipfile
from pathlib import Path

import docx
import pytest
from app.core.errors import NoTextFoundError
from app.models.schemas import ConversionOptions
from app.pipeline.converter import ConversionRequest, run_conversion

from tests.conftest import requires_bengali_font, requires_ocr
from tests.fixtures import pdf_factory


def build_request(
    settings,
    registry,
    pdf: Path,
    tmp_path: Path,
    options: ConversionOptions | None = None,
    detected: list[str] | None = None,
) -> ConversionRequest:
    job_id = f"{abs(hash(pdf.name)) % (16**16):032x}"
    (tmp_path / "pages").mkdir(parents=True, exist_ok=True)
    return ConversionRequest(
        job_id=job_id,
        document_id="b" * 32,
        pdf_path=pdf,
        output_path=tmp_path / f"{pdf.stem}.docx",
        preview_path=tmp_path / f"{pdf.stem}.preview.json",
        page_images_dir=tmp_path / "pages",
        options=options or ConversionOptions(),
        settings=settings,
        engine=registry.select(),
        file_name=pdf.name,
        detected_languages=detected if detected is not None else ["ben", "eng"],
    )


def docx_text(path: Path) -> str:
    document = docx.Document(str(path))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.extend(cell.text for cell in row.cells)
    return "\n".join(parts)


def test_digital_pdf_extraction_and_docx(settings, registry, digital_pdf, tmp_path):
    request = build_request(settings, registry, digital_pdf, tmp_path)
    progress = []
    result = run_conversion(request, progress.append)

    assert [page.method.value for page in result.pages] == ["digital", "digital"]
    assert all(page.confidence is None for page in result.pages)  # no OCR ran
    assert result.summary.bengali_characters > 50
    assert result.summary.docx_size_bytes > 5000
    assert request.output_path.exists()

    text = docx_text(request.output_path)
    assert pdf_factory.BENGALI_TITLE in text
    assert pdf_factory.BENGALI_BODY in text
    assert pdf_factory.ENGLISH_BODY in text
    # bullets became a real list style, the table became a Word table
    document = docx.Document(str(request.output_path))
    assert len(document.tables) == 1
    cells = [cell.text for cell in document.tables[0].rows[0].cells]
    assert cells == ["Name", "Score", "Grade"]
    assert any(paragraph.style.name == "List Bullet" for paragraph in document.paragraphs)

    # repeated page numbers were classified as footer, not body text
    assert "1" not in [paragraph.text.strip() for paragraph in document.paragraphs]

    # progress is monotonic and reaches 100
    values = [update.progress for update in progress]
    assert values == sorted(values)
    assert values[-1] == 100
    assert {update.stage for update in progress} >= {"analyze", "extract", "layout", "unicode", "docx"}


def test_page_range_only_converts_selected_pages(settings, registry, digital_pdf, tmp_path):
    request = build_request(
        settings, registry, digital_pdf, tmp_path, ConversionOptions(page_range="2")
    )
    result = run_conversion(request, lambda update: None)
    assert [page.index for page in result.pages] == [2]
    assert result.summary.pages_processed == 1
    document = docx.Document(str(request.output_path))
    assert "দ্বিতীয় পৃষ্ঠা" in "\n".join(paragraph.text for paragraph in document.paragraphs)


def test_preserve_layout_off_still_produces_docx(settings, registry, digital_pdf, tmp_path):
    request = build_request(
        settings, registry, digital_pdf, tmp_path, ConversionOptions(preserve_layout=False)
    )
    result = run_conversion(request, lambda update: None)
    assert result.summary.pages_processed == 2
    assert "বাংলা" in docx_text(request.output_path)


def test_preview_file_is_written(settings, registry, digital_pdf, tmp_path):
    request = build_request(settings, registry, digital_pdf, tmp_path)
    result = run_conversion(request, lambda update: None)
    assert request.preview_path.exists()
    assert result.preview[0].text.startswith(pdf_factory.BENGALI_TITLE.split()[0])
    assert result.preview[0].unicode.bengali_ratio > 0


def test_cancellation_stops_the_job(settings, registry, digital_pdf, tmp_path):
    request = build_request(settings, registry, digital_pdf, tmp_path)
    from app.core.errors import ProcessingError

    with pytest.raises(ProcessingError):
        run_conversion(request, lambda update: None, is_cancelled=lambda: True)


def test_timeout_is_enforced(settings, registry, digital_pdf, tmp_path):
    from app.core.errors import TimeoutExpired

    request = build_request(settings, registry, digital_pdf, tmp_path)
    request.deadline = time.time() - 1
    with pytest.raises(TimeoutExpired):
        run_conversion(request, lambda update: None)


def test_empty_pdf_raises_no_text_found(settings, registry, tmp_path):
    import pymupdf

    blank = tmp_path / "blank.pdf"
    document = pymupdf.open()
    document.new_page()
    document.save(blank)
    document.close()

    request = build_request(settings, registry, blank, tmp_path)
    with pytest.raises(NoTextFoundError):
        run_conversion(request, lambda update: None)


@requires_bengali_font
@requires_ocr
@pytest.mark.slow
def test_scanned_pdf_is_ocrd_into_unicode_bengali(settings, registry, scanned_pdf, tmp_path):
    request = build_request(settings, registry, scanned_pdf, tmp_path)
    result = run_conversion(request, lambda update: None)

    page = result.pages[0]
    assert page.method.value == "ocr"
    assert page.confidence is not None and page.confidence > 60
    assert page.engine and "tesseract" in page.engine.lower()

    text = docx_text(request.output_path)
    lines = [line.strip() for line in text.splitlines() if line.strip()]

    def best_match(target: str) -> float:
        return max((difflib.SequenceMatcher(None, target, line).ratio() for line in lines), default=0.0)

    # every source line must come back recognisably, character for character
    assert best_match("স্ক্যান করা নথি") > 0.8
    assert best_match("এই নথিটি স্ক্যান করা হয়েছে এবং বাংলা লেখা রয়েছে।") > 0.7
    assert best_match("Scanned page with English text for OCR verification.") > 0.8
    # Bengali is written as real Unicode, not mojibake
    assert any("\u0980" <= char <= "\u09ff" for char in text)


@requires_bengali_font
@requires_ocr
@pytest.mark.slow
def test_rotated_scan_is_deskewed_before_ocr(settings, registry, rotated_pdf, tmp_path):
    request = build_request(settings, registry, rotated_pdf, tmp_path)
    result = run_conversion(request, lambda update: None)
    page = result.pages[0]
    assert page.method.value == "ocr"
    assert page.confidence is not None and page.confidence > 50
    assert "বাংলা" in docx_text(request.output_path)


@requires_bengali_font
@requires_ocr
@pytest.mark.slow
@pytest.mark.parametrize(
    ("fixture_name", "needs_rotation"),
    [
        # 90° counter-clockwise: Tesseract cannot read this as-is, so the pipeline
        # must detect it, turn the bitmap and report the rotation to the user
        ("sideways_pdf", True),
        # 90° clockwise: Tesseract's block rotation happens to cope, the pipeline
        # keeps the better pass and must *not* claim it rotated anything
        ("sideways_cw_pdf", False),
    ],
)
def test_sideways_scan_is_rotated_before_ocr(
    settings, registry, request, fixture_name, needs_rotation, tmp_path
):
    pdf = request.getfixturevalue(fixture_name)
    conversion = build_request(settings, registry, pdf, tmp_path)
    result = run_conversion(conversion, lambda update: None)

    page = result.pages[0]
    assert page.method.value == "ocr"
    assert page.confidence is not None and page.confidence > 55
    rotated = any("rotated" in warning for warning in page.warnings)
    if needs_rotation:
        assert rotated, page.warnings

    text = docx_text(conversion.output_path)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    target = "A sideways scanned page for orientation detection."
    best = max((difflib.SequenceMatcher(None, target, line).ratio() for line in lines), default=0.0)
    assert best > 0.7
    assert "পাশ" in text


@requires_bengali_font
@requires_ocr
@pytest.mark.slow
def test_mixed_page_combines_text_layer_and_ocr(settings, registry, mixed_pdf, tmp_path):
    request = build_request(settings, registry, mixed_pdf, tmp_path)
    result = run_conversion(request, lambda update: None)

    page = result.pages[0]
    assert page.method.value == "mixed"
    text = docx_text(request.output_path)
    assert "মিশ্র পৃষ্ঠা" in text          # from the text layer
    assert "ছবির" in text                  # from OCR of the embedded image
    assert page.images == 1
    with zipfile.ZipFile(request.output_path) as archive:
        assert any(name.startswith("word/media/") for name in archive.namelist())


@requires_bengali_font
@requires_ocr
@pytest.mark.slow
def test_english_only_ocr_mode_skips_bengali_model(settings, registry, scanned_pdf, tmp_path):
    request = build_request(
        settings,
        registry,
        scanned_pdf,
        tmp_path,
        ConversionOptions(languages="eng"),
    )
    result = run_conversion(request, lambda update: None)
    assert result.pages[0].languages == ["eng"]
    text = docx_text(request.output_path)
    assert "Scanned" in text or "English" in text
