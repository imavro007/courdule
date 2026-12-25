"""Image preprocessing for OCR: denoise, deskew, contrast, adaptive threshold.

All steps are measured first (noise level, skew angle, illumination unevenness) and
only applied when the measurement says they will help — blind binarisation of a
clean 300 DPI scan makes Tesseract *worse*, so it is opt-in behind ``accurate``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

logger = logging.getLogger(__name__)

SKEW_THRESHOLD_DEG = 0.35
NOISE_THRESHOLD = 4.5
ILLUMINATION_THRESHOLD = 0.16
MAX_SKEW_ESTIMATION_WIDTH = 1200


@dataclass(slots=True)
class PreprocessReport:
    applied: list[str] = field(default_factory=list)
    skew_angle: float = 0.0
    noise_score: float = 0.0
    illumination_score: float = 0.0
    notes: list[str] = field(default_factory=list)


def _load_gray(path: Path) -> np.ndarray:
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"cannot read image: {path.name}")
    return image


MAX_SAMPLE_SIDE = 1200


def _centre_crop(gray: np.ndarray, max_side: int = MAX_SAMPLE_SIDE) -> np.ndarray:
    """A full-resolution centre crop — bounded memory for the measurement passes.

    A 300 DPI A4 page is ~8.7 MP; every ``astype(np.int16)``/blur copy of it costs
    tens of MB, which matters on 512 MB hosts. Measurements are statistical, so a
    crop is representative while using a fraction of the memory.
    """
    height, width = gray.shape[:2]
    if height <= max_side and width <= max_side:
        return gray
    crop_h = min(height, max_side)
    crop_w = min(width, max_side)
    top = (height - crop_h) // 2
    left = (width - crop_w) // 2
    return gray[top : top + crop_h, left : left + crop_w]


def estimate_noise(gray: np.ndarray) -> float:
    """Median absolute high-pass response — good proxy for scanner grain."""
    sample = _centre_crop(gray, 1000)
    blurred = cv2.medianBlur(sample, 3)
    diff = np.abs(sample.astype(np.int16) - blurred.astype(np.int16))
    return float(np.median(diff))


def estimate_illumination(gray: np.ndarray) -> float:
    """Relative variation of the local background (shadow / uneven lighting).

    Computed on a downscaled copy: the variation is low-frequency, so the ratio is
    stable, while the blur only touches ~0.3 MP instead of the full page.
    """
    height, width = gray.shape[:2]
    sample = gray
    if max(height, width) > 900:
        scale = 900 / max(height, width)
        sample = cv2.resize(
            gray, (max(1, int(width * scale)), max(1, int(height * scale))), interpolation=cv2.INTER_AREA
        )
    sample_h, sample_w = sample.shape[:2]
    kernel = max(15, (min(sample_h, sample_w) // 20) | 1)
    background = cv2.blur(sample, (kernel, kernel))
    mean = float(np.mean(background)) or 1.0
    return float(np.std(background) / mean)


def estimate_skew(gray: np.ndarray) -> float:
    """Estimate page skew in degrees using the dominant text-line angle."""
    height, width = gray.shape[:2]
    if width > MAX_SKEW_ESTIMATION_WIDTH:
        scale = MAX_SKEW_ESTIMATION_WIDTH / width
        gray = cv2.resize(gray, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_AREA)

    # Dark text pixels → morphological close to form line blobs → minAreaRect.
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if not np.any(binary):
        return 0.0
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 5))
    closed = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel, iterations=2)
    contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return 0.0
    angles: list[float] = []
    weights: list[float] = []
    for contour in contours:
        area = cv2.contourArea(contour)
        if area < 400:
            continue
        (_, _), (rect_w, rect_h), angle = cv2.minAreaRect(contour)
        if min(rect_w, rect_h) < 5:
            continue
        if rect_w < rect_h:  # vertical blob: rotate estimate into text-line space
            angle -= 90.0
        # Normalise into (-45, 45]
        while angle <= -45:
            angle += 90
        while angle > 45:
            angle -= 90
        angles.append(angle)
        weights.append(area)
    if not angles:
        return 0.0
    return float(np.average(angles, weights=weights))


def rotate(gray: np.ndarray, angle: float) -> np.ndarray:
    height, width = gray.shape[:2]
    center = (width / 2, height / 2)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    border = 255 if float(np.mean(gray)) > 127 else 0
    return cv2.warpAffine(
        gray,
        matrix,
        (width, height),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=border,
    )


def orientation_profile_scores(gray: np.ndarray) -> tuple[float, float]:
    """Projection-profile peakiness for rows vs columns (text lines create peaks)."""
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if not np.any(binary):
        return 0.0, 0.0
    row_profile = binary.sum(axis=1, dtype=np.float64)
    column_profile = binary.sum(axis=0, dtype=np.float64)

    def score(profile: np.ndarray) -> float:
        mean = float(profile.mean()) or 1.0
        return float(profile.var() / (mean * mean))

    return score(row_profile), score(column_profile)


def is_sideways(gray: np.ndarray, ratio: float = 2.0, minimum: float = 0.35) -> bool:
    """True when text lines run vertically — the page needs a 90° rotation.

    Horizontal text produces strong peaks in the *row* profile; a page scanned
    sideways produces them in the column profile instead. 180° flips are not
    distinguishable this way, which is why the OCR step retries the opposite
    quarter turn when confidence is poor.
    """
    row_score, column_score = orientation_profile_scores(gray)
    if max(row_score, column_score) < minimum:
        return False
    return column_score > ratio * row_score


def rotate_quarters(gray: np.ndarray, quarters: int) -> np.ndarray:
    """Rotate by ``quarters`` × 90° counter-clockwise (numpy semantics)."""
    if quarters % 4 == 0:
        return gray
    return np.ascontiguousarray(np.rot90(gray, quarters % 4))


def preprocess_image(
    source: Path,
    destination: Path,
    *,
    deskew: bool = True,
    denoise: str = "auto",
    quality: str = "balanced",
) -> PreprocessReport:
    """Denoise/deskew/enhance ``source`` and write the OCR-ready PNG to ``destination``."""
    report = PreprocessReport()
    gray = _load_gray(source)

    report.noise_score = estimate_noise(gray)
    report.illumination_score = estimate_illumination(gray)
    working = gray

    wants_denoise = denoise != "off" and report.noise_score >= NOISE_THRESHOLD
    if wants_denoise:
        if quality == "fast":
            working = cv2.bilateralFilter(working, 5, 40, 40)
        else:
            working = cv2.fastNlMeansDenoising(working, None, h=7, templateWindowSize=7, searchWindowSize=21)
        report.applied.append("denoise")

    if deskew:
        angle = estimate_skew(working)
        report.skew_angle = round(angle, 2)
        if abs(angle) >= SKEW_THRESHOLD_DEG:
            working = rotate(working, angle)
            report.applied.append("deskew")
        elif abs(angle) > 0.05:
            report.notes.append(f"skew {angle:.2f}° below correction threshold")

    # Local contrast normalisation (helps faded scans and JPEG-ish bitmaps).
    if report.illumination_score > 0.05 or quality != "fast":
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(working)
        if float(np.std(enhanced)) >= float(np.std(working)):
            working = enhanced
            report.applied.append("clahe")

    # Adaptive threshold only for uneven lighting, and only at high quality:
    # Tesseract's own Otsu is better on evenly lit pages.
    if quality == "accurate" and report.illumination_score >= ILLUMINATION_THRESHOLD:
        block = max(15, (min(working.shape[:2]) // 40) | 1)
        working = cv2.adaptiveThreshold(
            working, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 11
        )
        report.applied.append("adaptive_threshold")

    destination.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(destination), working, [int(cv2.IMWRITE_PNG_COMPRESSION), 3])
    if not report.applied:
        report.notes.append("image already clean — original pixels preserved for OCR")
    return report
