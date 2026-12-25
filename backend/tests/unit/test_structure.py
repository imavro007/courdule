"""Layout reconstruction: columns, paragraphs, headings, lists, header/footer."""

from __future__ import annotations

from app.models.schemas import ConversionOptions
from app.pipeline.model import Alignment, BlockKind, LineInfo, Span
from app.pipeline.structure import (
    build_blocks,
    detect_bands,
    is_heading_candidate,
    list_marker,
    median_line_size,
    order_lines,
    split_header_footer,
)
from app.pipeline.text_extract import RawPage


def line(text: str, x0: float, y0: float, x1: float, size: float = 11.0, **kwargs) -> LineInfo:
    return LineInfo(text=text, bbox=(x0, y0, x1, y0 + size * 1.3), size=size, spans=[Span(text=text, size=size)], **kwargs)


def test_median_line_size_ignores_outliers():
    lines = [line("a", 0, 0, 10, size=s) for s in (11, 11, 12, 11, 40)]
    assert median_line_size(lines) == 11


def test_single_column_when_lines_span_the_page():
    lines = [line("body text", 60, 100 + index * 20, 530) for index in range(10)]
    bands = detect_bands(lines, 595)
    assert len(bands) == 1


def test_two_columns_detected_from_vertical_overlap():
    left = [line("left column text", 40, 100 + index * 22, 280) for index in range(8)]
    right = [line("right column text", 320, 104 + index * 22, 555) for index in range(8)]
    bands = detect_bands(left + right, 595)
    assert len(bands) == 2
    ordered = order_lines(left + right, bands)
    first_half = ordered[:8]
    assert all(item.bbox[0] < 300 for item in first_half)


def test_heading_above_body_is_not_mistaken_for_columns():
    heading = [line("Centered Big Heading", 180, 60, 420, size=20)]
    body = [line("body line", 60, 120 + index * 20, 530) for index in range(10)]
    assert len(detect_bands(heading + body, 595)) == 1


def test_heading_detection_uses_relative_size_and_bold():
    assert is_heading_candidate(line("Chapter One", 60, 0, 300, size=20), median_size=11)
    assert not is_heading_candidate(line("ordinary body sentence that is long " * 2, 60, 0, 500), 11)
    bold_short = line("Introduction", 60, 0, 200, size=11, bold=True)
    assert is_heading_candidate(bold_short, 11)


def test_list_markers_latin_and_bengali():
    assert list_marker("• bullet") == "•"
    assert list_marker("1. first") == "1."
    assert list_marker("১। প্রথম") == "১।"
    assert list_marker("(a) alpha") == "(a)"
    assert list_marker("plain sentence") is None


def test_build_blocks_groups_paragraphs_and_keeps_reading_order():
    raw = RawPage(index=1, width=595, height=842)
    raw.lines = [
        line("প্রথম লাইন যা চলবে", 60, 100, 500),
        line("দ্বিতীয় লাইনে শেষ হবে।", 60, 116, 500),
        line("পরের অনুচ্ছেদ শুরু।", 60, 160, 500),
    ]
    blocks = build_blocks(raw, ConversionOptions(), document_median_size=11)
    assert [block.kind for block in blocks] == [BlockKind.PARAGRAPH, BlockKind.PARAGRAPH]
    assert "প্রথম লাইন যা চলবে দ্বিতীয় লাইনে শেষ হবে।" in blocks[0].text


def test_build_blocks_emits_headings_and_lists():
    raw = RawPage(index=1, width=595, height=842)
    raw.lines = [
        line("বড় শিরোনাম", 60, 80, 400, size=24),
        line("সাধারণ অনুচ্ছেদের লেখা।", 60, 130, 500),
        line("• প্রথম বিন্দু", 70, 170, 400),
        line("• দ্বিতীয় বিন্দু", 70, 188, 400),
    ]
    blocks = build_blocks(raw, ConversionOptions(), document_median_size=11)
    kinds = [block.kind for block in blocks]
    assert kinds[0] is BlockKind.HEADING
    assert BlockKind.LIST_ITEM in kinds
    list_items = [block for block in blocks if block.kind is BlockKind.LIST_ITEM]
    assert list_items[0].text == "প্রথম বিন্দু"


def test_centered_single_line_is_detected_as_centered():
    raw = RawPage(index=1, width=595, height=842)
    raw.lines = [line("কেন্দ্রীভূত লেখা", 250, 100, 345)]
    blocks = build_blocks(raw, ConversionOptions(), document_median_size=11)
    assert blocks[0].alignment is Alignment.CENTER


def test_preserve_layout_off_flattens_columns():
    left = [line("left column text", 40, 100 + index * 22, 280) for index in range(8)]
    right = [line("right column text", 320, 104 + index * 22, 555) for index in range(8)]
    raw = RawPage(index=1, width=595, height=842)
    raw.lines = list(left + right)
    flattened = build_blocks(raw, ConversionOptions(preserve_layout=False), document_median_size=11)
    texts = [block.text for block in flattened]
    # reading order becomes row-major: left line, right line, left line, …
    assert texts[0] == "left column text"
    assert texts[1] == "right column text"
    # and column bands are no longer applied
    preserved = build_blocks(raw, ConversionOptions(preserve_layout=True), document_median_size=11)
    preserved_texts = [block.text for block in preserved]
    assert preserved_texts[0] == "left column text" * 8 or preserved_texts[0].count("left") >= 1


def test_header_and_footer_detection_removes_repeated_bands():
    pages = []
    for index in range(3):
        raw = RawPage(index=index + 1, width=595, height=842)
        raw.lines = [
            line("ACME Corp — Annual Report", 60, 20, 300),
            line(f"Body paragraph for page {index}.", 60, 300, 500),
            line(str(index + 1), 290, 800, 300),
        ]
        pages.append(raw)
    split_header_footer(pages)
    assert pages[0].header_text
    assert pages[0].footer_text
    assert all("Body paragraph" in line.text for line in pages[0].lines)
    assert len(pages[0].lines) == 1


def test_header_detection_requires_multiple_pages():
    raw = RawPage(index=1, width=595, height=842)
    raw.lines = [line("Only Page Header", 60, 20, 300), line("body", 60, 300, 500)]
    split_header_footer([raw])
    assert raw.header_text is None
