"""DOCX output: complex-script fonts, styles, tables, images, page breaks."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest
from app.models.schemas import ConversionOptions
from app.pipeline.docx_builder import PageGeometry, build_docx
from app.pipeline.model import Alignment, Block, BlockKind, PageLayout, Span
from docx import Document


def paragraph(text: str, size: float = 11.0, bold: bool = False) -> Block:
    return Block(kind=BlockKind.PARAGRAPH, spans=[Span(text=text, size=size, bold=bold)])


def page(index: int = 1, blocks: list[Block] | None = None, method: str = "digital") -> PageLayout:
    return PageLayout(index=index, width=595, height=842, blocks=blocks or [], method=method)


def test_document_properties_and_geometry(tmp_path: Path):
    options = ConversionOptions(bengali_font="Kalpurush", latin_font="Georgia")
    output = tmp_path / "out.docx"
    stats = build_docx(
        [page(1, [paragraph("টেক্সট")])], options, PageGeometry(width_pt=595, height_pt=842), output
    )
    assert output.exists()
    assert stats.paragraphs == 1
    document = Document(str(output))
    section = document.sections[0]
    assert round(section.page_width.pt) == 595
    assert round(section.page_height.pt) == 842


def test_bengali_runs_get_complex_script_font(tmp_path: Path):
    output = tmp_path / "bn.docx"
    build_docx(
        [page(1, [paragraph("বাংলা ইউনিকোড")])],
        ConversionOptions(bengali_font="Kalpurush"),
        PageGeometry(),
        output,
    )
    with zipfile.ZipFile(output) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
        styles = archive.read("word/styles.xml").decode("utf-8")
    assert 'w:cs="Kalpurush"' in xml
    assert 'w:hint="cs"' in xml
    assert "w:szCs" in xml
    assert "Kalpurush" in styles  # document defaults patched too
    assert "বাংলা ইউনিকোড" in xml


def test_headings_lists_tables_and_page_breaks(tmp_path: Path):
    blocks = [
        Block(kind=BlockKind.HEADING, spans=[Span(text="শিরোনাম", size=20, bold=True)], level=1),
        paragraph("body text"),
        Block(kind=BlockKind.LIST_ITEM, spans=[Span(text="প্রথম")], bullet="•"),
        Block(kind=BlockKind.LIST_ITEM, spans=[Span(text="সংখ্যাযুক্ত")], bullet="1.", ordered=True),
        Block(kind=BlockKind.TABLE, table=[["Name", "Score"], ["Rahim", "78"]], header_row=True),
    ]
    output = tmp_path / "mixed.docx"
    stats = build_docx([page(1, blocks), page(2, [paragraph("second page")])], ConversionOptions(), PageGeometry(), output)
    assert stats.headings == 1
    assert stats.list_items == 2
    assert stats.tables == 1
    assert stats.page_breaks == 1

    document = Document(str(output))
    styles = [p.style.name for p in document.paragraphs]
    assert "Heading 1" in styles
    assert "List Bullet" in styles
    assert len(document.tables) == 1
    assert document.tables[0].cell(0, 0).text == "Name"
    # ordered list keeps the original marker instead of Word auto-numbering
    assert any(p.text.startswith("1. সংখ্যাযুক্ত") for p in document.paragraphs)


def test_image_blocks_are_embedded(tmp_path: Path):
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(buffer, format="PNG")
    blocks = [
        Block(
            kind=BlockKind.IMAGE,
            image_bytes=buffer.getvalue(),
            image_ext="png",
            image_width_px=200,
            image_height_px=100,
        )
    ]
    output = tmp_path / "image.docx"
    stats = build_docx([page(1, blocks)], ConversionOptions(), PageGeometry(), output)
    assert stats.images == 1
    with zipfile.ZipFile(output) as archive:
        assert any(name.startswith("word/media/") for name in archive.namelist())


def test_corrupt_image_is_skipped_with_warning(tmp_path: Path):
    blocks = [Block(kind=BlockKind.IMAGE, image_bytes=b"not-an-image", image_width_px=10, image_height_px=10)]
    output = tmp_path / "bad-image.docx"
    stats = build_docx([page(1, blocks)], ConversionOptions(), PageGeometry(), output)
    assert stats.images == 0
    assert stats.warnings


def test_extracted_sizes_only_for_digital_pages(tmp_path: Path):
    """OCR font sizes are pixel estimates — never written as points."""
    output = tmp_path / "ocr.docx"
    blocks = [paragraph("স্ক্যান করা লেখা", size=48.0)]
    build_docx([page(1, blocks, method="ocr")], ConversionOptions(), PageGeometry(), output)
    document = Document(str(output))
    sizes = {run.font.size.pt for p in document.paragraphs for run in p.runs if run.font.size}
    assert 48.0 not in sizes


def test_alignment_is_applied(tmp_path: Path):
    block = Block(kind=BlockKind.PARAGRAPH, spans=[Span(text="centered")], alignment=Alignment.CENTER)
    output = tmp_path / "align.docx"
    build_docx([page(1, [block])], ConversionOptions(preserve_layout=True), PageGeometry(), output)
    document = Document(str(output))
    assert document.paragraphs[0].alignment is not None


@pytest.mark.parametrize("page_count", [1, 3])
def test_page_count_matches_input(tmp_path: Path, page_count: int):
    output = tmp_path / f"pages-{page_count}.docx"
    pages = [page(index + 1, [paragraph(f"page {index + 1}")]) for index in range(page_count)]
    stats = build_docx(pages, ConversionOptions(), PageGeometry(), output)
    assert stats.page_breaks == page_count - 1
