"""Image preprocessing: noise/illumination estimates and deskew."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from app.pipeline.preprocess import (
    estimate_skew,
    preprocess_image,
    rotate,
)
from app.pipeline.unicode_utils import clean_inline  # noqa: F401  (keeps imports explicit)


def make_text_image(width: int = 900, height: int = 400, noise: float = 0.0) -> np.ndarray:
    image = np.full((height, width), 255, dtype=np.uint8)
    for row in range(40, height - 40, 34):
        cv2.line(image, (50, row), (width - 60, row), 0, 3)
    if noise:
        rng = np.random.default_rng(42)
        noisy = rng.normal(0, noise, image.shape)
        image = np.clip(image.astype(np.float32) + noisy, 0, 255).astype(np.uint8)
    return image


def test_estimate_skew_detects_rotation_and_correction_recovers_it():
    image = make_text_image()
    rotated = rotate(image, 4.0)
    angle = estimate_skew(rotated)
    # the estimate is the skew of the text lines, so it should be close to the
    # correction angle needed (~4 degrees, sign depending on convention)
    assert abs(abs(angle) - 4.0) < 1.0


def test_preprocess_deskews_and_writes_png(tmp_path: Path):
    rotated = rotate(make_text_image(), 3.0)
    source = tmp_path / "page.png"
    cv2.imwrite(str(source), rotated)
    target = tmp_path / "page-out.png"
    report = preprocess_image(source, target, deskew=True, denoise="auto", quality="balanced")
    assert target.exists()
    assert "deskew" in report.applied
    assert abs(report.skew_angle) > 0.35


def test_clean_image_is_left_alone(tmp_path: Path):
    source = tmp_path / "clean.png"
    cv2.imwrite(str(source), make_text_image())
    target = tmp_path / "clean-out.png"
    report = preprocess_image(source, target, deskew=True, denoise="auto", quality="balanced")
    assert target.exists()
    assert "deskew" not in report.applied
    assert "denoise" not in report.applied
    assert report.notes  # explains why nothing was applied


def test_noisy_image_gets_denoised(tmp_path: Path):
    source = tmp_path / "noisy.png"
    cv2.imwrite(str(source), make_text_image(noise=28))
    report = preprocess_image(source, tmp_path / "noisy-out.png", deskew=True, denoise="auto", quality="balanced")
    assert "denoise" in report.applied
    assert report.noise_score > 4.5


def test_uneven_illumination_triggers_adaptive_threshold_at_high_quality(tmp_path: Path):
    image = make_text_image().astype(np.float32)
    gradient = np.tile(np.linspace(0.55, 1.0, image.shape[1]), (image.shape[0], 1))
    shaded = np.clip(image * gradient, 0, 255).astype(np.uint8)
    source = tmp_path / "shaded.png"
    cv2.imwrite(str(source), shaded)
    report = preprocess_image(source, tmp_path / "shaded-out.png", deskew=True, denoise="auto", quality="accurate")
    assert report.illumination_score > 0.16
    assert "adaptive_threshold" in report.applied


def test_sideways_detection_distinguishes_line_direction():
    from app.pipeline.preprocess import is_sideways, orientation_profile_scores, rotate_quarters

    upright = make_text_image()
    assert not is_sideways(upright)
    assert is_sideways(rotate_quarters(upright, 1))
    assert is_sideways(rotate_quarters(upright, 3))
    row_score, column_score = orientation_profile_scores(upright)
    assert row_score > column_score


def test_rotate_quarters_round_trips():
    from app.pipeline.preprocess import rotate_quarters

    image = make_text_image(300, 200)
    assert np.array_equal(rotate_quarters(rotate_quarters(image, 1), 3), image)
    assert rotate_quarters(image, 4).shape == image.shape


def test_blank_page_is_not_flagged_sideways():
    from app.pipeline.preprocess import is_sideways

    blank = np.full((400, 300), 255, dtype=np.uint8)
    assert not is_sideways(blank)


def test_unrotate_bbox_maps_back_to_page_space():
    from app.pipeline.converter import _unrotate_bbox

    width, height = 1000.0, 600.0  # original (landscape) page bitmap
    # a box in the 90°-CCW turned bitmap (600x1000) ...
    turned = (100.0, 200.0, 140.0, 220.0)
    expected = (width - 1 - 220.0, 100.0, width - 1 - 200.0, 140.0)
    assert _unrotate_bbox(turned, 1, width, height) == pytest.approx(expected)
    # 180° mirrors both axes
    assert _unrotate_bbox((10.0, 20.0, 30.0, 40.0), 2, width, height) == pytest.approx(
        (width - 1 - 30.0, height - 1 - 40.0, width - 1 - 10.0, height - 1 - 20.0)
    )
    # 270° swaps into the other quarter
    assert _unrotate_bbox((10.0, 20.0, 30.0, 40.0), 3, width, height) == pytest.approx(
        (20.0, height - 1 - 30.0, 40.0, height - 1 - 10.0)
    )
    # no rotation is a no-op
    assert _unrotate_bbox((1.0, 2.0, 3.0, 4.0), 0, width, height) == (1.0, 2.0, 3.0, 4.0)


def test_missing_file_raises():
    with pytest.raises(ValueError):
        preprocess_image(Path("/nonexistent.png"), Path("/tmp/out.png"))
