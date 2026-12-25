"""Upload validation, page selection and download-header safety."""

from __future__ import annotations

import pytest
from app.core.errors import InvalidPdfError, UploadTooLargeError
from app.core.security import (
    content_disposition,
    ensure_within,
    resolve_page_selection,
    safe_download_name,
    sniff_pdf,
    validate_extension,
    validate_size,
)


def test_sniff_pdf_accepts_header_with_leading_junk():
    assert sniff_pdf(b"%PDF-1.7\n...")
    assert sniff_pdf(b"\xef\xbb\xbf%PDF-1.4")
    assert not sniff_pdf(b"<html>not a pdf</html>")
    assert not sniff_pdf(b"")


def test_validate_extension_requires_pdf():
    validate_extension("report.PDF")
    with pytest.raises(InvalidPdfError):
        validate_extension("report.docx")


def test_validate_size_limits():
    validate_size(1024, 2048)
    with pytest.raises(InvalidPdfError):
        validate_size(0, 2048)
    with pytest.raises(UploadTooLargeError):
        validate_size(4096, 2048)


def test_ensure_within_blocks_traversal(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    inside = root / "job" / "file.pdf"
    assert ensure_within(inside, root) == inside.resolve()
    with pytest.raises(InvalidPdfError):
        ensure_within(tmp_path / "outside.pdf", root)
    with pytest.raises(InvalidPdfError):
        ensure_within(root / ".." / "escape.pdf", root)


def test_safe_download_name_keeps_bengali_and_strips_separators():
    name = safe_download_name("../../etc/স্ক্যান নথি.pdf")
    assert name.endswith("-courdule.docx")
    assert "/" not in name and ".." not in name
    assert "স্ক্যান" in name


def test_content_disposition_has_ascii_fallback():
    header = content_disposition("বাংলা-courdule.docx")
    assert "filename*=UTF-8''" in header
    assert 'filename="' in header
    ascii_part = header.split(";")[0]
    assert ascii_part.isascii()


def test_resolve_page_selection_clamps_to_document():
    assert resolve_page_selection("all", 5) == [1, 2, 3, 4, 5]
    assert resolve_page_selection("2-4", 5) == [2, 3, 4]
    assert resolve_page_selection("9,2", 5) == [2]
    assert resolve_page_selection("4-2", 5) == [2, 3, 4]
