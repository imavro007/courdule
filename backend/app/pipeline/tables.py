"""Table reconstruction for OCR pages (where no vector grid exists).

A run of consecutive lines is a table only when **all** of these hold:

* at least three rows, all of similar height, with tight row gaps;
* the word starts form 2–6 stable column clusters;
* every pair of neighbouring columns is separated by a real gutter that no word
  crosses — the property that distinguishes a table from justified prose, where
  words run right up to the next column position.

The rules are deliberately conservative: a wrong table is worse than plain text.
"""

from __future__ import annotations

import statistics

from app.pipeline.model import LineInfo
from app.pipeline.text_extract import TableData

MIN_ROWS = 3
MAX_COLUMNS = 6
ROW_GAP_FACTOR = 2.4       # of median line height
HEIGHT_TOLERANCE = 0.75   # rows must have similar line heights
GUTTER_RATIO = 0.015      # minimum empty gutter, as a fraction of page width
MIN_SHARED_STARTS = 2


def _starts(line: LineInfo) -> list[float]:
    return [word[1][0] for word in line.words]


def _columns(rows: list[LineInfo], min_gutter: float) -> list[tuple[float, float]]:
    """Segment the row band into columns using the gutters empty across all rows."""
    intervals = sorted((word[1][0], word[1][2]) for row in rows for word in row.words)
    if not intervals:
        return []
    merged: list[list[float]] = [[intervals[0][0], intervals[0][1]]]
    for left, right in intervals[1:]:
        if left - merged[-1][1] < min_gutter:
            merged[-1][1] = max(merged[-1][1], right)
        else:
            merged.append([left, right])
    return [(left, right) for left, right in merged]


def _assign(word, columns: list[tuple[float, float]]) -> int:
    """Column whose x-range contains the word (or the nearest one)."""
    x0, x1 = word[1][0], word[1][2]
    for position, (left, right) in enumerate(columns):
        if left - 1.0 <= x0 and x1 <= right + 1.0:
            return position
        if x0 < left:
            return max(0, position - 1)
    return len(columns) - 1


def _row_cells(row: LineInfo, columns: list[tuple[float, float]]) -> list[str]:
    buckets: list[list[str]] = [[] for _ in columns]
    for word in row.words:
        buckets[_assign(word, columns)].append(word[0])
    return [" ".join(bucket).strip() for bucket in buckets]


def detect_ocr_tables(lines: list[LineInfo], page_width: float) -> tuple[list[TableData], set[int]]:
    """Return (tables, consumed_line_indices)."""
    if len(lines) < MIN_ROWS or page_width <= 0:
        return [], set()

    tolerance = max(4.0, 0.02 * page_width)
    min_gutter = max(6.0, GUTTER_RATIO * page_width)
    heights = [line.height for line in lines if line.height > 0]
    median_height = statistics.median(heights) if heights else 12.0
    max_gap = median_height * ROW_GAP_FACTOR

    tables: list[TableData] = []
    consumed: set[int] = set()
    index = 0

    while index < len(lines):
        if len(lines[index].words) < 2:
            index += 1
            continue

        run: list[LineInfo] = [lines[index]]
        cursor = index + 1
        while cursor < len(lines):
            previous, current = run[-1], lines[cursor]
            if len(current.words) < 2:
                break
            if current.bbox[1] - previous.bbox[3] > max_gap:
                break
            if abs(current.height - previous.height) > HEIGHT_TOLERANCE * median_height:
                break
            shared = sum(
                1 for x in _starts(current) if any(abs(x - y) <= tolerance for y in _starts(previous))
            )
            if shared < MIN_SHARED_STARTS:
                break
            run.append(current)
            cursor += 1

        if len(run) >= MIN_ROWS:
            columns = _columns(run, min_gutter)
            if 2 <= len(columns) <= MAX_COLUMNS:
                rows = [_row_cells(row, columns) for row in run]
                filled = sum(1 for row in rows for cell in row if cell)
                multi_cell_rows = sum(1 for row in rows if sum(1 for cell in row if cell) >= 2)
                # every column must be used by at least two rows, otherwise it is
                # a stray wide word rather than a real column
                column_usage = [
                    sum(1 for row in rows if row[position]) for position in range(len(columns))
                ]
                if (
                    filled >= len(rows) * 1.5
                    and multi_cell_rows >= MIN_ROWS - 1
                    and min(column_usage) >= 2
                ):
                    tables.append(
                        TableData(
                            bbox=(
                                min(row.bbox[0] for row in run),
                                min(row.bbox[1] for row in run),
                                max(row.bbox[2] for row in run),
                                max(row.bbox[3] for row in run),
                            ),
                            rows=rows,
                            header_row=True,
                        )
                    )
                    consumed.update(range(index, index + len(run)))
                    index += len(run)
                    continue

        index += 1

    return tables, consumed
