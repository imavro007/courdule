"""Container / process resource probes.

Small instances (e.g. Render Free = 512 MB) are easy to OOM with OCR: one
300 DPI A4 page is ~8.7 megapixels, and OpenCV needs a handful of copies of it
while it measures noise, skew and illumination.  Every megapixel costs roughly
6–10 MB of peak RSS in that window, on top of the Tesseract model (~150 MB).

So instead of hard-coding a DPI we derive a *pixel budget* from the memory the
process is actually allowed to use, and let ``MAX_OCR_PIXELS`` override it.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

CGROUP_V2 = Path("/sys/fs/cgroup/memory.max")
CGROUP_V1 = Path("/sys/fs/cgroup/memory/memory.limit_in_bytes")
UNLIMITED = 1 << 60


def _read_limit(path: Path) -> int | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw or raw == "max":
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if 0 < value < UNLIMITED else None


def memory_limit_mb() -> int | None:
    """Hard memory ceiling of the container, or ``None`` when unlimited."""
    for path in (CGROUP_V2, CGROUP_V1):
        limit = _read_limit(path)
        if limit is not None:
            return limit // (1024 * 1024)
    return None


def rss_mb() -> float:
    """Current resident set size of this process in MB (0.0 if unknown)."""
    try:
        with open("/proc/self/status", encoding="ascii", errors="ignore") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:  # pragma: no cover - non-Linux platforms
        return 0.0
    return 0.0


def peak_rss_mb() -> float:
    """High-water RSS of this process in MB (0.0 if unknown)."""
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    except Exception:  # pragma: no cover - resource module unavailable
        return 0.0
    return round(usage / 1024, 1)  # Linux reports kilobytes


DEFAULT_MAX_PIXELS = 12_000_000  # A3 @ 300 DPI stays under this

# Pixel budgets by container size.  A 512 MB instance cannot afford an 8.7 MP
# working set per page next to a Tesseract model, so it drops to ~250 DPI A4.
_BUDGETS_MB: tuple[tuple[int, int], ...] = (
    (700, 4_200_000),  # 512 MB tier → ~248 DPI on A4
    (1_200, 7_000_000),  # 1 GB tier → ~300 DPI on A4
    (2_000, 10_000_000),
)


def auto_max_pixels() -> int | None:
    """Pixel budget implied by the container limit, or ``None`` if unknown."""
    limit = memory_limit_mb()
    if limit is None:
        return None
    for ceiling, budget in _BUDGETS_MB:
        if limit <= ceiling:
            return budget
    return DEFAULT_MAX_PIXELS


def resolve_max_pixels(configured: int | None) -> int:
    """Explicit setting wins; otherwise use the container-aware default."""
    if configured and configured > 0:
        return configured
    auto = auto_max_pixels()
    if auto is not None:
        logger.info("OCR pixel budget %s MP (container limit %s MB)", round(auto / 1e6, 1), memory_limit_mb())
        return auto
    return int(os.getenv("MAX_OCR_PIXELS", DEFAULT_MAX_PIXELS) or DEFAULT_MAX_PIXELS)


def release_memory() -> float:
    """Return freed heap pages to the OS after a job (glibc keeps arenas otherwise).

    Python's allocator and glibc both hold onto freed memory: after one 14-page
    scan the process can stay at its high-water mark until the next restart. On a
    512 MB container that headroom belongs to the *next* job, so hand it back.
    Returns the RSS in MB after the trim.
    """
    import gc

    gc.collect()
    try:
        import ctypes

        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):  # pragma: no cover - musl / non-glibc
        pass
    return rss_mb()
