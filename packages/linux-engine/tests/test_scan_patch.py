from __future__ import annotations

import cv2
import numpy as np
from pdf_linux_engine.scan_patch import (
    FONT_CANDIDATES,
    _edit_region,
    estimate_background,
    inpaint_foreground,
    match_font,
)
from PIL import Image, ImageDraw, ImageFont


def test_background_estimation_distinguishes_plain_gradient_and_texture() -> None:
    foreground = np.zeros((100, 200), dtype=bool)
    foreground[40:60, 80:120] = True
    plain = np.full((100, 200, 3), 245, dtype=np.uint8)
    gradient_channel = np.repeat(np.linspace(210, 250, 200, dtype=np.uint8)[None, :], 100, axis=0)
    gradient = np.repeat(gradient_channel[:, :, None], 3, axis=2)
    generator = np.random.default_rng(42)
    texture_channel = np.clip(220 + generator.normal(0, 22, (100, 200)), 0, 255).astype(np.uint8)
    texture = np.repeat(texture_channel[:, :, None], 3, axis=2)

    plain_result = estimate_background(plain, foreground)
    gradient_result = estimate_background(gradient, foreground)
    texture_result = estimate_background(texture, foreground)

    assert plain_result.kind == "plain"
    assert plain_result.color == (245, 245, 245)
    assert gradient_result.kind == "gradient"
    assert gradient_result.plane_rmse < 1
    assert texture_result.kind == "textured"
    assert texture_result.plane_rmse > 10


def test_numeric_scan_text_prefers_liberation_sans_when_the_shape_matches() -> None:
    font = ImageFont.truetype("/usr/share/fonts/liberation/LiberationSans-Regular.ttf", 80)
    bounds = font.getbbox("2026", anchor="lt")
    image = Image.new(
        "L",
        (round(bounds[2] - bounds[0] + 20), round(bounds[3] - bounds[1] + 20)),
        0,
    )
    ImageDraw.Draw(image).text((10, 10), "2026", anchor="lt", fill=255, font=font)
    mask = np.asarray(image) > 0

    result = match_font(mask, "2026", tuple(candidate for candidate in FONT_CANDIDATES if candidate.path.is_file()))

    assert result.family == "Liberation Sans"
    assert result.weight == "regular"
    assert result.slant == "upright"
    assert result.font_size_pixels == 80
    # Ink bounds omit side bearings, so this estimate is intentionally approximate.
    assert abs(result.letter_spacing_pixels) < 3


def test_classical_inpainting_meets_nonuniform_background_thresholds() -> None:
    height, width = 180, 360
    y_values, x_values = np.mgrid[:height, :width]
    gray_gradient = np.clip(205 + 45 * x_values / width, 0, 255).astype(np.uint8)
    gradient = np.repeat(gray_gradient[:, :, None], 3, axis=2)
    generator = np.random.default_rng(42)
    gray_texture = np.clip(
        232 + 5 * np.sin(x_values / 4) + 4 * np.sin(y_values / 7) + generator.normal(0, 2, (height, width)),
        0,
        255,
    ).astype(np.uint8)
    texture = np.repeat(gray_texture[:, :, None], 3, axis=2)
    plain = np.full((height, width, 3), 242, dtype=np.uint8)
    rule = gradient.copy()
    cv2.line(rule, (0, 95), (width - 1, 95), (130, 170, 210), 2)
    stamp = plain.copy()
    cv2.circle(stamp, (180, 90), 58, (210, 105, 105), 3)
    cv2.line(stamp, (130, 90), (230, 90), (210, 105, 105), 2)
    thresholds = {
        "gradient": 0.2,
        "paper-texture": 3.0,
        "plain": 0.1,
        "rule": 3.0,
        "stamp": 6.0,
    }
    foreground = np.zeros((height, width), dtype=np.uint8)
    cv2.putText(foreground, "REPAIR", (65, 105), cv2.FONT_HERSHEY_SIMPLEX, 1.5, 255, 4, cv2.LINE_AA)
    mask = foreground > 0

    for name, background in {
        "gradient": gradient,
        "paper-texture": texture,
        "plain": plain,
        "rule": rule,
        "stamp": stamp,
    }.items():
        damaged = background.copy()
        damaged[mask] = (25, 25, 25)
        repaired = inpaint_foreground(damaged, mask, fallback_color=(240, 240, 240))
        error = float(np.mean(np.abs(repaired[mask].astype(float) - background[mask].astype(float))))
        assert error <= thresholds[name], f"{name} repair MAE {error:.3f} exceeds {thresholds[name]:.3f}"


def test_joined_glyphs_use_an_explicit_full_line_repair() -> None:
    rgb = np.full((80, 160, 3), 245, dtype=np.uint8)
    foreground = np.zeros((80, 160), dtype=bool)
    foreground[25:55, 40:120] = True
    rgb[foreground] = (20, 20, 20)

    region = _edit_region(rgb, foreground, "ab", "ac")

    assert region.minimal is False
    assert region.fallback_reason == "joined-or-ambiguous-glyphs"
