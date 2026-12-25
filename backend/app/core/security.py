"""Upload validation and filesystem-safety helpers.

Every control listed in docs/ARCHITECTURE.md §5 lives here so the API layer stays
thin and the rules are unit-testable.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from app.core.errors import InvalidPdfError, UploadTooLargeError

PDF_MAGIC = b"%PDF-"
PDF_HEADER_PROBE = 1024  # %PDF- must appear in the first kilobyte
CHUNK_SIZE = 1024 * 256
_UNSAFE_NAME = re.compile(r"[^\w\-. ()\[\]\u0980-\u09FF]+", re.UNICODE)


def sniff_pdf(head: bytes) -> bool:
    """True when the buffer starts like a PDF (tolerates leading junk/BOM)."""
    return PDF_MAGIC in head[:PDF_HEADER_PROBE]


def validate_pdf_bytes(head: bytes, filename: str) -> None:
    if not sniff_pdf(head):
        raise InvalidPdfError(
            "The uploaded file is not a valid PDF.",
            details={"reason": "missing %PDF header", "file_name": filename},
        )


def validate_extension(filename: str) -> None:
    if not filename.lower().endswith(".pdf"):
        raise InvalidPdfError(
            "Only .pdf files are accepted.",
            details={"file_name": filename},
        )


def validate_size(size_bytes: int, max_bytes: int) -> None:
    if size_bytes <= 0:
        raise InvalidPdfError("The uploaded file is empty.")
    if size_bytes > max_bytes:
        raise UploadTooLargeError(
            f"File is larger than the {max_bytes // (1024 * 1024)} MB limit.",
            details={"size_bytes": size_bytes, "max_bytes": max_bytes},
        )


def ensure_within(path: Path, root: Path) -> Path:
    """Resolve ``path`` and guarantee it stays inside ``root`` (path traversal guard)."""
    resolved_root = root.resolve()
    resolved = path.resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise InvalidPdfError("Invalid file path.", details={"reason": "path traversal blocked"})
    return resolved


def safe_download_name(original_name: str, suffix: str = "courdule.docx") -> str:
    """Build a Content-Disposition friendly file name (ASCII + Unicode safe)."""
    stem = Path(original_name or "document").stem
    stem = unicodedata.normalize("NFC", stem)
    stem = _UNSAFE_NAME.sub("_", stem).strip(" ._") or "document"
    return f"{stem[:80]}-{suffix}"


def content_disposition(filename: str) -> str:
    """RFC 5987 compliant header value supporting Bengali file names."""
    ascii_fallback = filename.encode("ascii", "ignore").decode("ascii")
    ascii_fallback = ascii_fallback.replace(" ", "-").strip("-._") or "document-courdule.docx"
    if not ascii_fallback.endswith(".docx"):
        ascii_fallback = f"{ascii_fallback}.docx"
    quoted = unicodedata.normalize("NFC", filename).replace('"', "")
    from urllib.parse import quote

    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{quote(quoted)}"


def resolve_page_selection(page_range: str, total_pages: int) -> list[int]:
    """Standalone page-range parser used outside pydantic (defensive re-check)."""
    from app.models.schemas import ConversionOptions

    return ConversionOptions(page_range=page_range).selected_pages(total_pages)
