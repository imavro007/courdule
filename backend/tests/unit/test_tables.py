"""OCR table reconstruction from word bounding boxes."""

from __future__ import annotations

from app.pipeline.model import LineInfo, Span
from app.pipeline.tables import detect_ocr_tables


def make_row(cells: list[str], y: float, x_positions: list[float], height: float = 20.0) -> LineInfo:
    words = []
    text_parts = []
    for cell, x in zip(cells, x_positions, strict=False):
        words.append((cell, (x, y, x + 8 * len(cell), y + height), 90.0))
        text_parts.append(cell)
    return LineInfo(
        text=" ".join(text_parts),
        bbox=(x_positions[0], y, x_positions[-1] + 40, y + height),
        spans=[Span(text=" ".join(text_parts), size=12)],
        size=12,
        confidence=90.0,
        words=words,
    )


def test_grid_is_detected_as_a_table():
    x_positions = [60.0, 240.0, 400.0]
    rows = [
        make_row(["Name", "Score", "Grade"], 100.0, x_positions),
        make_row(["Rahim", "78", "A"], 130.0, x_positions),
        make_row(["Karim", "64", "B"], 160.0, x_positions),
    ]
    tables, consumed = detect_ocr_tables(rows, page_width=595)
    assert len(tables) == 1
    assert tables[0].rows == [["Name", "Score", "Grade"], ["Rahim", "78", "A"], ["Karim", "64", "B"]]
    assert consumed == {0, 1, 2}


def test_prose_is_not_turned_into_a_table():
    """Justified prose has no empty gutter between "columns", so it must stay text."""
    sentences = [
        "The quick brown fox jumps over the lazy dog",
        "A second line of ordinary running prose text here",
        "Yet another sentence that wraps across the page",
        "And a fourth line to complete the paragraph body",
    ]
    lines = []
    for index, sentence in enumerate(sentences):
        y = 100.0 + index * 22
        words = []
        x = 60.0
        for token in sentence.split():
            width = 6.0 * len(token)
            words.append((token, (x, y, x + width, y + 18), 88.0))
            x += width + 5.0  # tight inter-word spacing: no gutter
        lines.append(
            LineInfo(
                text=sentence,
                bbox=(60, y, x, y + 20),
                spans=[Span(text=sentence)],
                size=12,
                confidence=88.0,
                words=words,
            )
        )
    tables, consumed = detect_ocr_tables(lines, page_width=595)
    assert tables == []
    assert consumed == set()


def test_two_rows_are_not_enough():
    x_positions = [60.0, 300.0]
    rows = [
        make_row(["A", "B"], 100.0, x_positions),
        make_row(["C", "D"], 130.0, x_positions),
    ]
    tables, _ = detect_ocr_tables(rows, page_width=595)
    assert tables == []


def test_single_column_blocks_are_skipped():
    rows = [make_row([f"word{index}"], 100.0 + index * 25, [60.0]) for index in range(3)]
    tables, _ = detect_ocr_tables(rows, page_width=595)
    assert tables == []


def test_multi_word_cells_are_grouped_by_column():
    x_positions = [60.0, 300.0]
    rows = [
        make_row(["Name", "Details"], 100.0, x_positions),
        LineInfo(
            text="Abdul Karim first class",
            bbox=(60, 130, 420, 150),
            spans=[Span(text="Abdul Karim first class")],
            size=12,
            confidence=90.0,
            words=[
                ("Abdul", (60, 130, 120, 148), 90.0),
                ("Karim", (125, 130, 180, 148), 90.0),
                ("first", (300, 130, 340, 148), 90.0),
                ("class", (345, 130, 385, 148), 90.0),
            ],
        ),
        make_row(["Rina", "ninety"], 160.0, x_positions),
    ]
    tables, _ = detect_ocr_tables(rows, page_width=595)
    assert len(tables) == 1
    assert tables[0].rows[1] == ["Abdul Karim", "first class"]
    assert tables[0].rows[0] == ["Name", "Details"]
