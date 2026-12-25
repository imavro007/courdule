"""DOCX assembly with python-docx.

Bengali specifics handled here:

* complex-script font (``w:rFonts/@w:cs``) + ``w:szCs`` so Word uses the chosen
  Bengali font for Indic text while Latin text keeps the Latin font;
* ``w:hint="cs"`` on runs that contain Bengali codepoints;
* document defaults patched via ``styles.xml`` so pasted/edited text inherits the
  same fonts;
* text is stored as real Unicode — nothing is encoded or transliterated.
"""

from __future__ import annotations

import io
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from app.models.schemas import ConversionOptions
from app.pipeline.model import Alignment, Block, BlockKind, PageLayout, Span
from app.pipeline.unicode_utils import normalize_block

logger = logging.getLogger(__name__)

BENGALI_RE = re.compile(r"[\u0980-\u09ff]")
MIN_FONT_PT = 6.0
MAX_FONT_PT = 32.0
ALIGNMENT_MAP = {
    Alignment.LEFT: WD_ALIGN_PARAGRAPH.LEFT,
    Alignment.CENTER: WD_ALIGN_PARAGRAPH.CENTER,
    Alignment.RIGHT: WD_ALIGN_PARAGRAPH.RIGHT,
    Alignment.JUSTIFY: WD_ALIGN_PARAGRAPH.JUSTIFY,
}


@dataclass(slots=True)
class DocxStats:
    paragraphs: int = 0
    headings: int = 0
    list_items: int = 0
    tables: int = 0
    images: int = 0
    page_breaks: int = 0
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class PageGeometry:
    width_pt: float = 595.28
    height_pt: float = 841.89
    margin_left_pt: float = 56.7
    margin_top_pt: float = 56.7
    margin_right_pt: float = 56.7
    margin_bottom_pt: float = 56.7

    @property
    def content_width_pt(self) -> float:
        return max(72.0, self.width_pt - self.margin_left_pt - self.margin_right_pt)


def _set_run_fonts(run, latin_font: str, bengali_font: str, has_bengali: bool) -> None:
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin_font)
    rfonts.set(qn("w:hAnsi"), latin_font)
    rfonts.set(qn("w:cs"), bengali_font)
    if has_bengali:
        rfonts.set(qn("w:hint"), "cs")


def _set_run_size(run, size_pt: float, has_bengali: bool) -> None:
    size = Pt(max(MIN_FONT_PT, min(MAX_FONT_PT, size_pt)))
    run.font.size = size
    if has_bengali:  # complex-script size is stored separately
        rpr = run._element.get_or_add_rPr()
        sz_cs = rpr.find(qn("w:szCs"))
        if sz_cs is None:
            sz_cs = OxmlElement("w:szCs")
            rpr.append(sz_cs)
        sz_cs.set(qn("w:val"), str(int(size.pt * 2)))


def _patch_document_defaults(document: Document, latin_font: str, bengali_font: str, size_pt: float) -> None:
    styles_element = document.styles.element
    doc_defaults = styles_element.find(qn("w:docDefaults"))
    if doc_defaults is None:
        return
    rpr_default = doc_defaults.find(qn("w:rPrDefault"))
    if rpr_default is None:
        return
    rpr = rpr_default.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        rpr_default.append(rpr)
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi"):
        rfonts.set(qn(attr), latin_font)
    rfonts.set(qn("w:cs"), bengali_font)
    rfonts.set(qn("w:eastAsia"), latin_font)
    for tag, value in (("w:sz", int(size_pt * 2)), ("w:szCs", int(size_pt * 2))):
        element = rpr.find(qn(tag))
        if element is None:
            element = OxmlElement(tag)
            rpr.append(element)
        element.set(qn("w:val"), str(value))


def _style_fonts(document: Document, style_name: str, latin_font: str, bengali_font: str) -> None:
    try:
        style = document.styles[style_name]
    except KeyError:  # pragma: no cover - style not in template
        return
    rpr = style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin_font)
    rfonts.set(qn("w:hAnsi"), latin_font)
    rfonts.set(qn("w:cs"), bengali_font)


def _configure_document(
    document: Document,
    options: ConversionOptions,
    geometry: PageGeometry,
    page_count: int,
) -> None:
    section = document.sections[0]
    section.page_width = Pt(geometry.width_pt)
    section.page_height = Pt(geometry.height_pt)
    section.left_margin = Pt(geometry.margin_left_pt)
    section.top_margin = Pt(geometry.margin_top_pt)
    section.right_margin = Pt(geometry.margin_right_pt)
    section.bottom_margin = Pt(geometry.margin_bottom_pt)
    section.header_distance = Pt(max(12.0, geometry.margin_top_pt * 0.45))
    section.footer_distance = Pt(max(12.0, geometry.margin_bottom_pt * 0.45))

    _patch_document_defaults(document, options.latin_font, options.bengali_font, 11.0)
    for style_name in (
        "Normal",
        "Heading 1",
        "Heading 2",
        "Heading 3",
        "List Bullet",
        "List Number",
        "Caption",
        "Title",
    ):
        _style_fonts(document, style_name, options.latin_font, options.bengali_font)

    normal = document.styles["Normal"]
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(4)
    normal.paragraph_format.line_spacing = 1.12
    for name, size in (("Heading 1", 19), ("Heading 2", 15.5), ("Heading 3", 13)):
        try:
            style = document.styles[name]
        except KeyError:  # pragma: no cover
            continue
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)
        style.paragraph_format.space_before = Pt(12)
        style.paragraph_format.space_after = Pt(6)


def _write_spans(
    paragraph,
    spans: list[Span],
    options: ConversionOptions,
    *,
    use_sizes: bool,
    default_size_pt: float | None = None,
) -> None:
    for span in spans:
        text = normalize_block(span.text)
        if not text:
            continue
        run = paragraph.add_run(text)
        run.bold = bool(span.bold)
        run.italic = bool(span.italic)
        has_bengali = bool(BENGALI_RE.search(text))
        _set_run_fonts(run, options.latin_font, options.bengali_font, has_bengali)
        size = span.size if (use_sizes and span.size) else default_size_pt
        if size:
            _set_run_size(run, float(size), has_bengali)


def _add_table(document: Document, block: Block, options: ConversionOptions, geometry: PageGeometry) -> bool:
    rows = block.table or []
    if not rows:
        return False
    column_count = max(len(row) for row in rows)
    if column_count < 2:
        return False
    table = document.add_table(rows=len(rows), cols=column_count)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True

    # approximate column widths from the longest cell text
    weights = []
    for column in range(column_count):
        longest = max((len(row[column]) if column < len(row) else 0) for row in rows)
        weights.append(max(4, min(60, longest)))
    total_weight = sum(weights) or 1
    content_width = Pt(geometry.content_width_pt)
    for index, weight in enumerate(weights):
        width = int(int(content_width) * weight / total_weight)
        for row in table.rows:
            row.cells[index].width = width

    for row_index, row in enumerate(rows):
        is_header = block.header_row and row_index == 0
        for column in range(column_count):
            cell = table.cell(row_index, column)
            cell.text = ""
            paragraph = cell.paragraphs[0]
            text = normalize_block(row[column] if column < len(row) else "")
            run = paragraph.add_run(text)
            run.bold = is_header
            _set_run_fonts(run, options.latin_font, options.bengali_font, bool(BENGALI_RE.search(text)))
            _set_run_size(run, 10.0, bool(BENGALI_RE.search(text)))
            paragraph.paragraph_format.space_after = Pt(2)
        if is_header:
            for column in range(column_count):
                cell = table.cell(row_index, column)
                shading = OxmlElement("w:shd")
                shading.set(qn("w:val"), "clear")
                shading.set(qn("w:fill"), "F1F5F9")
                cell._tc.get_or_add_tcPr().append(shading)

    document.add_paragraph().paragraph_format.space_after = Pt(2)
    return True


def _add_image(
    document: Document,
    block: Block,
    geometry: PageGeometry,
    stats: DocxStats,
) -> bool:
    if not block.image_bytes:
        return False
    try:
        stream = io.BytesIO(block.image_bytes)
        content_width = Pt(geometry.content_width_pt)
        if block.image_width_px and block.image_height_px:
            if block.image_width_px > geometry.content_width_pt:
                ratio = geometry.content_width_pt / block.image_width_px
                width = content_width
                height = Pt(block.image_height_px * ratio * 0.75)
                document.add_picture(stream, width=width, height=height)
            else:
                document.add_picture(stream, width=Pt(block.image_width_px * 0.75))
        else:
            document.add_picture(stream, width=content_width)
        return True
    except Exception as exc:  # corrupt/unsupported image payload
        logger.debug("image skipped: %s", exc)
        stats.warnings.append("One embedded image could not be embedded (unsupported format).")
        return False


def build_docx(
    pages: list[PageLayout],
    options: ConversionOptions,
    geometry: PageGeometry,
    output_path: Path,
    *,
    title: str = "Converted document",
    use_sizes: bool = True,
) -> DocxStats:
    """Write ``pages`` to ``output_path`` as a real .docx file."""
    document = Document()
    _configure_document(document, options, geometry, len(pages))
    stats = DocxStats()

    if pages:
        header_text = next((page.header_text for page in pages if page.header_text), None)
        footer_text = next((page.footer_text for page in pages if page.footer_text), None)
        section = document.sections[0]
        if options.include_headers_footers:
            if header_text:
                section.header.paragraphs[0].text = normalize_block(header_text)
            if footer_text:
                section.footer.paragraphs[0].text = normalize_block(footer_text)

    first_page = True
    for page in pages:
        if not first_page:
            document.add_page_break()
            stats.page_breaks += 1
        first_page = False
        page_use_sizes = use_sizes and page.method in {"digital", "mixed"}

        for block in page.blocks:
            if block.kind is BlockKind.HEADING:
                level = max(1, min(3, block.level or 1))
                paragraph = document.add_paragraph(style=f"Heading {level}")
                if options.preserve_layout:
                    paragraph.alignment = ALIGNMENT_MAP.get(block.alignment, WD_ALIGN_PARAGRAPH.LEFT)
                _write_spans(paragraph, block.spans, options, use_sizes=page_use_sizes)
                stats.headings += 1
                stats.paragraphs += 1

            elif block.kind is BlockKind.LIST_ITEM:
                if block.ordered and block.bullet:
                    # keep the source numbering: an auto-numbered Word list would
                    # renumber items and no longer match the PDF
                    paragraph = document.add_paragraph()
                    paragraph.paragraph_format.left_indent = Pt(18 * (block.level + 1))
                    paragraph.paragraph_format.first_line_indent = Pt(-14)
                    text = normalize_block(f"{block.bullet} {block.text}")
                    run = paragraph.add_run(text)
                    run.bold = False
                    _set_run_fonts(run, options.latin_font, options.bengali_font, bool(BENGALI_RE.search(text)))
                    if page_use_sizes and block.spans:
                        _set_run_size(run, float(block.spans[0].size), bool(BENGALI_RE.search(text)))
                else:
                    paragraph = document.add_paragraph(style="List Bullet")
                    paragraph.paragraph_format.left_indent = Pt(18 * (block.level + 1))
                    _write_spans(paragraph, block.spans, options, use_sizes=page_use_sizes)
                stats.list_items += 1
                stats.paragraphs += 1

            elif block.kind is BlockKind.TABLE:
                if _add_table(document, block, options, geometry):
                    stats.tables += 1
                else:
                    paragraph = document.add_paragraph()
                    text = "\n".join("\t".join(row) for row in (block.table or []))
                    _write_spans(paragraph, [Span(text=text)], options, use_sizes=False)

            elif block.kind is BlockKind.IMAGE:
                if options.extract_images and _add_image(document, block, geometry, stats):
                    stats.images += 1

            else:  # paragraph
                paragraph = document.add_paragraph()
                if options.preserve_layout:
                    paragraph.alignment = ALIGNMENT_MAP.get(block.alignment, WD_ALIGN_PARAGRAPH.LEFT)
                _write_spans(paragraph, block.spans, options, use_sizes=page_use_sizes)
                stats.paragraphs += 1

    if not pages:
        document.add_paragraph("")

    properties = document.core_properties
    properties.title = title
    properties.comments = (
        "Generated by Courdule. Text is Unicode; Bengali complex-script font: "
        f"{options.bengali_font}."
    )
    properties.author = "Courdule"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(output_path))
    return stats
