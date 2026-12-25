"""Internal document model shared by extraction, layout and the DOCX writer."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class BlockKind(str, Enum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE = "table"
    IMAGE = "image"
    PAGE_BREAK = "page_break"


class Alignment(str, Enum):
    LEFT = "left"
    CENTER = "center"
    RIGHT = "right"
    JUSTIFY = "justify"


@dataclass(slots=True)
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    size: float = 11.0
    font: str = ""
    underline: bool = False


@dataclass(slots=True)
class LineInfo:
    """A single visual line, from the PDF text layer or from OCR."""

    text: str
    bbox: tuple[float, float, float, float]
    spans: list[Span] = field(default_factory=list)
    size: float = 11.0
    bold: bool = False
    italic: bool = False
    confidence: float | None = None
    words: list[tuple[str, tuple[float, float, float, float], float]] = field(default_factory=list)

    @property
    def height(self) -> float:
        return max(1.0, self.bbox[3] - self.bbox[1])

    @property
    def width(self) -> float:
        return max(0.0, self.bbox[2] - self.bbox[0])

    @property
    def center_x(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2


@dataclass(slots=True)
class Block:
    kind: BlockKind
    spans: list[Span] = field(default_factory=list)
    alignment: Alignment = Alignment.LEFT
    level: int = 0
    bullet: str | None = None
    ordered: bool = False
    bbox: tuple[float, float, float, float] | None = None
    table: list[list[str]] | None = None
    header_row: bool = False
    image_bytes: bytes | None = None
    image_ext: str = "png"
    image_width_px: int = 0
    image_height_px: int = 0
    confidence: float | None = None

    @property
    def text(self) -> str:
        return "".join(span.text for span in self.spans)


@dataclass(slots=True)
class PageLayout:
    index: int
    width: float
    height: float
    blocks: list[Block] = field(default_factory=list)
    method: str = "digital"
    confidence: float | None = None
    warnings: list[str] = field(default_factory=list)
    tables: int = 0
    images: int = 0
    engine: str | None = None
    languages: list[str] = field(default_factory=list)
    duration_ms: int = 0
    header_text: str | None = None
    footer_text: str | None = None
    source_lines: int = 0

    @property
    def text(self) -> str:
        parts: list[str] = []
        for block in self.blocks:
            if block.kind in {BlockKind.HEADING, BlockKind.PARAGRAPH, BlockKind.LIST_ITEM}:
                parts.append(block.text)
            elif block.kind is BlockKind.TABLE and block.table:
                parts.extend(" | ".join(cell for cell in row) for row in block.table)
        return "\n".join(part for part in parts if part.strip())
