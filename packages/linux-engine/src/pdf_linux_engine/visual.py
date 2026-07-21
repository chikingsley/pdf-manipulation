from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import pymupdf

RGB_CHANNELS = 3


def compare_page_renderings(
    before: bytes,
    after: bytes,
    *,
    page_index: int = 0,
    scale: float = 2.0,
    expected_change_bounds: dict[str, float] | None = None,
    padding_points: float = 1.0,
    output_directory: Path | None = None,
) -> dict[str, Any]:
    """Render two PDF revisions and localize their exact pixel delta."""
    if scale <= 0:
        raise ValueError("Visual-diff scale must be positive")
    if padding_points < 0:
        raise ValueError("Visual-diff padding must be nonnegative")
    with (
        pymupdf.open(stream=before, filetype="pdf") as before_document,
        pymupdf.open(stream=after, filetype="pdf") as after_document,
    ):
        if page_index < 0 or page_index >= before_document.page_count:
            message = f"Before page {page_index + 1} is outside the document"
            raise ValueError(message)
        if page_index >= after_document.page_count:
            message = f"After page {page_index + 1} is outside the document"
            raise ValueError(message)
        before_page = before_document[page_index]
        after_page = after_document[page_index]
        before_pixmap = before_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        after_pixmap = after_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
        if (before_pixmap.width, before_pixmap.height, before_pixmap.n) != (
            after_pixmap.width,
            after_pixmap.height,
            after_pixmap.n,
        ):
            raise ValueError("Visual-diff pages rendered at different dimensions or color depths")
        allowed_pixels = _allowed_pixel_bounds(
            expected_change_bounds,
            page_height=before_page.rect.height,
            scale=scale,
            padding_points=padding_points,
            width=before_pixmap.width,
            height=before_pixmap.height,
        )
        metrics, diff_samples = _compare_samples(
            before_pixmap.samples,
            after_pixmap.samples,
            channels=before_pixmap.n,
            width=before_pixmap.width,
            height=before_pixmap.height,
            allowed_pixels=allowed_pixels,
            page_height=before_page.rect.height,
            scale=scale,
        )
        artifacts: dict[str, str] = {}
        if output_directory is not None:
            output_directory.mkdir(parents=True, exist_ok=True)
            before_path = output_directory / "before.png"
            after_path = output_directory / "after.png"
            diff_path = output_directory / "diff.png"
            before_pixmap.save(before_path)
            after_pixmap.save(after_path)
            pymupdf.Pixmap(
                pymupdf.csRGB,
                before_pixmap.width,
                before_pixmap.height,
                diff_samples,
                False,  # noqa: FBT003 - PyMuPDF exposes alpha only as a positional constructor argument.
            ).save(diff_path)
            artifacts = {
                "after": str(after_path),
                "before": str(before_path),
                "diff": str(diff_path),
            }
        return {
            "afterSha256": hashlib.sha256(after).hexdigest(),
            "artifacts": artifacts,
            "beforeSha256": hashlib.sha256(before).hexdigest(),
            "expectedChangeBounds": expected_change_bounds,
            "pageIndex": page_index,
            "paddingPoints": padding_points,
            "render": {
                "height": before_pixmap.height,
                "scale": scale,
                "width": before_pixmap.width,
            },
            **metrics,
        }


def _allowed_pixel_bounds(
    expected: dict[str, float] | None,
    *,
    page_height: float,
    scale: float,
    padding_points: float,
    width: int,
    height: int,
) -> tuple[int, int, int, int] | None:
    if expected is None:
        return None
    required = {"bottom", "left", "right", "top"}
    if set(expected) != required:
        raise ValueError("Expected change bounds must contain bottom, left, right, and top")
    if expected["right"] <= expected["left"] or expected["top"] <= expected["bottom"]:
        raise ValueError("Expected change bounds must have positive width and height")
    left = math.floor((expected["left"] - padding_points) * scale)
    right = math.ceil((expected["right"] + padding_points) * scale) - 1
    top = math.floor((page_height - expected["top"] - padding_points) * scale)
    bottom = math.ceil((page_height - expected["bottom"] + padding_points) * scale) - 1
    return (
        max(0, left),
        max(0, top),
        min(width - 1, right),
        min(height - 1, bottom),
    )


def _compare_samples(
    before: bytes,
    after: bytes,
    *,
    channels: int,
    width: int,
    height: int,
    allowed_pixels: tuple[int, int, int, int] | None,
    page_height: float,
    scale: float,
) -> tuple[dict[str, Any], bytes]:
    if channels < RGB_CHANNELS:
        raise ValueError("Visual-diff requires an RGB render")
    changed = 0
    outside = 0
    minimum_x = width
    minimum_y = height
    maximum_x = -1
    maximum_y = -1
    diff = bytearray(width * height * 3)
    for sample_index in range(0, len(before), channels):
        pixel_index = sample_index // channels
        x = pixel_index % width
        y = pixel_index // width
        first = before[sample_index : sample_index + channels]
        second = after[sample_index : sample_index + channels]
        output_index = pixel_index * 3
        if first == second:
            luminance = (int(first[0]) + int(first[1]) + int(first[2])) // 3
            background = 224 + luminance // 8
            diff[output_index : output_index + 3] = bytes((background, background, background))
            continue
        changed += 1
        minimum_x = min(minimum_x, x)
        minimum_y = min(minimum_y, y)
        maximum_x = max(maximum_x, x)
        maximum_y = max(maximum_y, y)
        if allowed_pixels is not None and not _contains(allowed_pixels, x, y):
            outside += 1
            diff[output_index : output_index + 3] = b"\x00\x66\xff"
        else:
            diff[output_index : output_index + 3] = b"\xff\x25\x64"
    pixel_bounds = None
    pdf_bounds = None
    if changed:
        pixel_bounds = {
            "bottom": maximum_y,
            "left": minimum_x,
            "right": maximum_x,
            "top": minimum_y,
        }
        pdf_bounds = {
            "bottom": page_height - (maximum_y + 1) / scale,
            "left": minimum_x / scale,
            "right": (maximum_x + 1) / scale,
            "top": page_height - minimum_y / scale,
        }
    return (
        {
            "changedFraction": changed / max(width * height, 1),
            "changedPdfBounds": pdf_bounds,
            "changedPixelBounds": pixel_bounds,
            "changedPixels": changed,
            "expectedPixelBounds": (
                None
                if allowed_pixels is None
                else {
                    "bottom": allowed_pixels[3],
                    "left": allowed_pixels[0],
                    "right": allowed_pixels[2],
                    "top": allowed_pixels[1],
                }
            ),
            "outsideExpectedPixels": outside,
            "withinExpectedBounds": allowed_pixels is None or outside == 0,
        },
        bytes(diff),
    )


def _contains(bounds: tuple[int, int, int, int], x: int, y: int) -> bool:
    left, top, right, bottom = bounds
    return left <= x <= right and top <= y <= bottom
