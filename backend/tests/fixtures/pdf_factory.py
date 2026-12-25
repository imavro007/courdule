"""Generates real PDF fixtures for the test-suite (no committed binaries).

* digital PDFs are built with a text layer (PyMuPDF ``insert_text``) so extraction,
  heading/list/table detection and DOCX writing can be asserted exactly;
* scanned PDFs are rasterised from MuPDF's HTML renderer (which shapes Bengali
  properly via HarfBuzz) — OCR really has to read pixels;
* mixed PDFs combine both on a single page.
"""

from __future__ import annotations

from pathlib import Path

import pymupdf

FONT_PATH = Path(__file__).parent / "fonts" / "NotoSansBengali-Regular.ttf"

BENGALI_TITLE = "বাংলা ইউনিকোড নথি"
BENGALI_BODY = "আমাদের দেশ বাংলাদেশ এবং আমরা বাংলা ভাষায় লিখি।"
ENGLISH_BODY = "This is a digital PDF used to verify the text extraction path."


def font_available() -> bool:
    return FONT_PATH.exists()


def _archive() -> pymupdf.Archive:
    archive = pymupdf.Archive()
    archive.add(FONT_PATH.read_bytes(), "bn.ttf")
    return archive


def _html_css() -> str:
    return "@font-face { font-family: bengali; src: url(bn.ttf); }"


def make_digital_pdf(path: Path) -> Path:
    """2 pages: Bengali heading + body, English heading, bullets, a table, page numbers."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="ben", fontfile=str(FONT_PATH))
    page.insert_text((60, 90), BENGALI_TITLE, fontname="ben", fontsize=22)
    page.insert_text((60, 130), "এটি পরীক্ষামূলক নথি।", fontname="ben", fontsize=12)
    page.insert_text((60, 150), BENGALI_BODY, fontname="ben", fontsize=12)
    page.insert_text((60, 195), "Introduction", fontname="hebo", fontsize=16)
    page.insert_text((60, 220), ENGLISH_BODY, fontname="helv", fontsize=12)
    page.insert_text((70, 258), "• First bullet point", fontname="helv", fontsize=12)
    page.insert_text((70, 276), "• Second bullet point", fontname="helv", fontsize=12)

    x0, y0 = 60, 320
    cells = [["Name", "Score", "Grade"], ["Rahim", "78", "A"], ["Karim", "64", "B"]]
    for row_index, row in enumerate(cells):
        for column, text in enumerate(row):
            page.insert_text(
                (x0 + column * 140 + 6, y0 + row_index * 28 + 18), text, fontname="helv", fontsize=11
            )
    for row_index in range(len(cells) + 1):
        page.draw_line(
            pymupdf.Point(x0, y0 + row_index * 28), pymupdf.Point(x0 + 3 * 140, y0 + row_index * 28)
        )
    for column in range(4):
        page.draw_line(
            pymupdf.Point(x0 + column * 140, y0), pymupdf.Point(x0 + column * 140, y0 + len(cells) * 28)
        )

    page2 = doc.new_page(width=595, height=842)
    page2.insert_font(fontname="ben", fontfile=str(FONT_PATH))
    page2.insert_text((60, 100), "দ্বিতীয় পৃষ্ঠা", fontname="ben", fontsize=18)
    page2.insert_text((60, 130), "দ্বিতীয় পৃষ্ঠার বিষয়বস্তু এখানে রয়েছে।", fontname="ben", fontsize=12)

    # repeated page numbers -> the header/footer detector should pull them out
    for page_number in (1, 2):
        current = doc[page_number - 1]
        current.insert_text((520, 800), str(page_number), fontname="helv", fontsize=9)

    doc.save(path)
    doc.close()
    return path


def _render_html_page(html: str, width: int, height: int, dpi: int, target: Path) -> Path:
    tmp = pymupdf.open()
    page = tmp.new_page(width=width, height=height)
    page.insert_htmlbox(
        pymupdf.Rect(20, 20, width - 20, height - 20),
        html,
        css=_html_css(),
        archive=_archive(),
    )
    pixmap = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    pixmap.save(target)
    tmp.close()
    return target


def make_scanned_pdf(path: Path, image_path: Path, rotation: float = 0.0) -> Path:
    """A single page that is nothing but a raster image of Bengali + English text."""
    html = (
        '<h1 style="font-family: bengali; font-size:22pt">স্ক্যান করা নথি</h1>'
        '<p style="font-family: bengali; font-size:13pt">'
        "এই নথিটি স্ক্যান করা হয়েছে এবং বাংলা লেখা রয়েছে।</p>"
        '<p style="font-size:13pt">Scanned page with English text for OCR verification.</p>'
    )
    _render_html_page(html, 595, 400, 300, image_path)
    if rotation:
        from PIL import Image

        with Image.open(image_path) as image:
            image.rotate(rotation, expand=True, fillcolor=255).save(image_path)

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(0, 0, 595, 500), filename=str(image_path))
    doc.save(path)
    doc.close()
    return path


def make_mixed_pdf(path: Path, image_path: Path) -> Path:
    """Digital text plus a scanned inset that only OCR can recover."""
    html = (
        '<p style="font-family: bengali; font-size:14pt">ছবির ভেতরের লেখা</p>'
        '<p style="font-size:12pt">Text inside the embedded picture.</p>'
    )
    _render_html_page(html, 400, 180, 300, image_path)

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="ben", fontfile=str(FONT_PATH))
    page.insert_text((60, 80), "মিশ্র পৃষ্ঠা", fontname="ben", fontsize=20)
    page.insert_text((60, 110), "এই পৃষ্ঠায় টেক্সট ও ছবি উভয়ই আছে।", fontname="ben", fontsize=12)
    page.insert_image(pymupdf.Rect(60, 150, 535, 420), filename=str(image_path))
    doc.save(path)
    doc.close()
    return path


def make_text_pdf(path: Path, lines: list[str], fontsize: float = 12) -> Path:
    """Simple English-only PDF used for path-traversal / validation tests."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for index, line in enumerate(lines):
        page.insert_text((60, 80 + index * (fontsize + 8)), line, fontname="helv", fontsize=fontsize)
    doc.save(path)
    doc.close()
    return path


def make_sideways_pdf(path: Path, image_path: Path, quarters: int = 1) -> Path:
    """A page whose scan is rotated by 90°/270° — exercises orientation detection."""
    from PIL import Image

    html = (
        '<h1 style="font-family: bengali; font-size:22pt">পাশ ফেরানো নথি</h1>'
        '<p style="font-family: bengali; font-size:13pt">এই নথিটি কাত করে স্ক্যান করা হয়েছে।</p>'
        '<p style="font-size:13pt">A sideways scanned page for orientation detection.</p>'
    )
    _render_html_page(html, 700, 300, 300, image_path)
    with Image.open(image_path) as image:
        rotated = image.rotate(90 * quarters, expand=True, fillcolor=255)
    rotated.save(image_path)

    # insert with the correct aspect ratio so the text really is sideways
    width_px, height_px = rotated.size
    scale = min(455.0 / width_px, 700.0 / height_px)
    target_w, target_h = width_px * scale, height_px * scale
    left = (595 - target_w) / 2
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(pymupdf.Rect(left, 70, left + target_w, 70 + target_h), filename=str(image_path))
    doc.save(path)
    doc.close()
    return path
