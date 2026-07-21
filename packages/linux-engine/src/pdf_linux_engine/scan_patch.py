from __future__ import annotations

import hashlib
import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np
import pymupdf
from pdf_pipeline.clearscan.letter_boxes import components
from PIL import Image, ImageDraw, ImageFont

DEFAULT_PATCH_DPI = 300
MIN_PATCH_DPI = 144
MIN_FONT_SIZE = 4.0
MASK_MIN_AREA = 3
MASK_DILATION_PIXELS = 2
INPAINT_RADIUS_PIXELS = 1
MAX_FOREGROUND_FRACTION = 0.6
PLAIN_BACKGROUND_STD = 7.0
GRADIENT_BACKGROUND_RMSE = 10.0
FONT_CONFIDENCE_WARNING = 0.55
MASK_CONFIDENCE_WARNING = 0.65
MIN_BACKGROUND_SAMPLES = 12
MIN_PLANE_SAMPLES = 4
NUMERIC_FONT_SCORE_MARGIN = 0.02
MIN_TRACKED_TEXT_LENGTH = 2
SIMPLE_TRACKING_CODEPOINT_MAX = 0x2FF
LETTER_SPACING_EPSILON = 0.01
PDF_RECT_VALUES = 4
RGB_DIMENSIONS = 3
RGB_CHANNELS = 3
MASK_CANVAS_PADDING = 4
EDIT_REGION_PADDING_PIXELS = 10
SELECTION_CONTEXT_POINTS = 3.0
TRANSPARENT_REDACTION_FILL: Any = False

BackgroundKind = Literal["gradient", "plain", "textured"]


@dataclass(frozen=True, slots=True)
class FontCandidate:
    family: str
    path: Path
    slant: Literal["italic", "upright"]
    weight: Literal["bold", "regular"]


@dataclass(frozen=True, slots=True)
class FontMatch:
    baseline_pixels: float
    confidence: float
    family: str
    font_size_pixels: int
    letter_spacing_pixels: float
    origin_x_pixels: float
    path: Path
    score: float
    slant: Literal["italic", "upright"]
    weight: Literal["bold", "regular"]


@dataclass(frozen=True, slots=True)
class BackgroundEstimate:
    color: tuple[int, int, int]
    confidence: float
    kind: BackgroundKind
    plane_rmse: float
    standard_deviation: float


@dataclass(frozen=True, slots=True)
class EditRegion:
    bottom: int
    glyph_left: int
    left: int
    minimal: bool
    fallback_reason: str | None
    replacement_text: str
    right: int
    top: int


FONT_CANDIDATES = tuple(
    FontCandidate(family, Path(f"/usr/share/fonts/liberation/{filename}"), slant, weight)
    for family, filename, slant, weight in (
        ("Liberation Sans", "LiberationSans-Regular.ttf", "upright", "regular"),
        ("Liberation Sans", "LiberationSans-Bold.ttf", "upright", "bold"),
        ("Liberation Sans", "LiberationSans-Italic.ttf", "italic", "regular"),
        ("Liberation Sans", "LiberationSans-BoldItalic.ttf", "italic", "bold"),
        ("Liberation Serif", "LiberationSerif-Regular.ttf", "upright", "regular"),
        ("Liberation Serif", "LiberationSerif-Bold.ttf", "upright", "bold"),
        ("Liberation Serif", "LiberationSerif-Italic.ttf", "italic", "regular"),
        ("Liberation Serif", "LiberationSerif-BoldItalic.ttf", "italic", "bold"),
        ("Liberation Mono", "LiberationMono-Regular.ttf", "upright", "regular"),
        ("Liberation Mono", "LiberationMono-Bold.ttf", "upright", "bold"),
        ("Liberation Mono", "LiberationMono-Italic.ttf", "italic", "regular"),
        ("Liberation Mono", "LiberationMono-BoldItalic.ttf", "italic", "bold"),
    )
)


def apply_scan_patch(
    document: pymupdf.Document,
    *,
    page_index: int,
    rect: dict[str, float],
    text: str,
    background: dict[str, int] | None = None,
    baseline_offset: float | None = None,
    font_family: str | None = None,
    font_size: float | None = None,
    font_slant: Literal["italic", "upright"] | None = None,
    font_weight: Literal["bold", "regular"] | None = None,
    letter_spacing: float | None = None,
    source_text: str | None = None,
    text_color: dict[str, int] | None = None,
    dpi: int = DEFAULT_PATCH_DPI,
) -> dict[str, Any]:
    _validate_patch_request(document, page_index=page_index, text=text, dpi=dpi)
    page = document[page_index]
    requested_rect = _page_rect(page, rect)
    if requested_rect.is_empty or requested_rect.is_infinite:
        raise ValueError("The scan patch rectangle must have positive width and height")
    if not page.rect.contains(requested_rect):
        raise ValueError("The scan patch rectangle must stay inside the page")
    selection_rect = (
        pymupdf.Rect(
            requested_rect.x0 - SELECTION_CONTEXT_POINTS,
            requested_rect.y0 - SELECTION_CONTEXT_POINTS,
            requested_rect.x1 + SELECTION_CONTEXT_POINTS,
            requested_rect.y1 + SELECTION_CONTEXT_POINTS,
        )
        & page.rect
    )

    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72), clip=selection_rect, alpha=False)
    rgb = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, pixmap.n)[:, :, :3].copy()
    foreground_mask, mask_confidence = foreground_mask_from_border(rgb)
    background_estimate = estimate_background(rgb, foreground_mask)
    sampled_text_color = median_color(rgb[foreground_mask], default=(0, 0, 0))
    replacement_background = _manual_color(background) if background is not None else background_estimate.color
    replacement_text_color = _manual_color(text_color) if text_color is not None else sampled_text_color

    normalized_source = source_text.strip() if source_text is not None else ""
    available_fonts = tuple(candidate for candidate in FONT_CANDIDATES if candidate.path.is_file())
    if available_fonts == ():
        raise FileNotFoundError("No scan-repair fonts are installed")
    candidates = _select_fonts(available_fonts, family=font_family, slant=font_slant, weight=font_weight)
    match = match_font(foreground_mask, normalized_source, candidates)
    edit_region = _edit_region(rgb, foreground_mask, normalized_source, text)
    region_rgb = rgb[edit_region.top : edit_region.bottom, edit_region.left : edit_region.right]
    region_mask = foreground_mask[edit_region.top : edit_region.bottom, edit_region.left : edit_region.right]
    repaired = inpaint_foreground(region_rgb, region_mask, fallback_color=replacement_background)
    scale_x = pixmap.width / selection_rect.width
    scale_y = pixmap.height / selection_rect.height
    estimated_font_size = match.font_size_pixels / scale_y
    applied_font_size = float(font_size) if font_size is not None else estimated_font_size
    applied_letter_spacing = (
        float(letter_spacing) if letter_spacing is not None else match.letter_spacing_pixels / scale_x
    )
    _require_font_size(applied_font_size)
    warnings = _patch_warnings(normalized_source, match, mask_confidence, page_index)
    warnings.extend(_edit_region_warnings(edit_region, page_index))

    baseline = selection_rect.y0 + match.baseline_pixels / scale_y + float(baseline_offset or 0)
    change_rect = _pixel_region_to_page_rect(selection_rect, pixmap.width, pixmap.height, edit_region)
    visible_origin_x = selection_rect.x0 + edit_region.glyph_left / scale_x
    applied_font_size, fit_warning = _fit_font_size(
        match.path,
        edit_region.replacement_text,
        applied_font_size,
        letter_spacing=applied_letter_spacing,
        max_width=change_rect.x1 - visible_origin_x,
    )
    if fit_warning is not None:
        warnings.append({**fit_warning, "pageIndex": page_index})
    repaired = _draw_patch_text(
        repaired,
        baseline_pixels=match.baseline_pixels - edit_region.top + float(baseline_offset or 0) * scale_y,
        color=replacement_text_color,
        font_path=match.path,
        font_size_pixels=max(1, round(applied_font_size * scale_y)),
        letter_spacing_pixels=applied_letter_spacing * scale_x,
        origin_x_pixels=edit_region.glyph_left - edit_region.left,
        text=edit_region.replacement_text,
    )

    text_spans_removed = _overlapping_text_span_count(page, selection_rect)
    page.add_redact_annot(selection_rect, fill=TRANSPARENT_REDACTION_FILL)
    page.apply_redactions(images=0, graphics=0, text=0)
    page.insert_image(change_rect, stream=_png_bytes(repaired), overlay=True)

    resource_name = f"ScanPatch{hashlib.sha256(match.path.read_bytes()).hexdigest()[:10]}"
    page.insert_font(fontname=resource_name, fontfile=str(match.path))
    hidden_origin_x = selection_rect.x0 + match.origin_x_pixels / scale_x
    hidden_font_size, _hidden_fit_warning = _fit_font_size(
        match.path,
        text,
        applied_font_size,
        letter_spacing=applied_letter_spacing,
        max_width=selection_rect.x1 - hidden_origin_x,
    )
    page.insert_text(
        (hidden_origin_x, baseline),
        text,
        color=(0, 0, 0),
        fontfile=str(match.path),
        fontname=resource_name,
        fontsize=hidden_font_size,
        overlay=False,
        render_mode=3,
    )

    return {
        "_warnings": warnings,
        "background": {
            "color": _color_record(replacement_background),
            "confidence": background_estimate.confidence,
            "kind": background_estimate.kind,
            "planeRmse": background_estimate.plane_rmse,
            "standardDeviation": background_estimate.standard_deviation,
        },
        "changeBounds": _contract_rect(page, change_rect),
        "font": {
            "baseline": baseline,
            "confidence": match.confidence,
            "family": match.family,
            "letterSpacing": applied_letter_spacing,
            "originX": visible_origin_x,
            "path": str(match.path),
            "sha256": hashlib.sha256(match.path.read_bytes()).hexdigest(),
            "size": applied_font_size,
            "slant": match.slant,
            "weight": match.weight,
        },
        "inpainting": {
            "foregroundFraction": float(np.count_nonzero(region_mask) / region_mask.size),
            "maskConfidence": mask_confidence,
            "method": "opencv-navier-stokes",
            "radiusPixels": INPAINT_RADIUS_PIXELS,
        },
        "sourceText": normalized_source or None,
        "text": text,
        "visibleReplacementText": edit_region.replacement_text,
        "textColor": _color_record(replacement_text_color),
        "textSpansRemoved": text_spans_removed,
    }


def _validate_patch_request(document: pymupdf.Document, *, page_index: int, text: str, dpi: int) -> None:
    if page_index < 0 or page_index >= document.page_count:
        message = f"Page {page_index + 1} is outside this {document.page_count}-page document"
        raise ValueError(message)
    if not text.strip():
        raise ValueError("Replacement scan text must not be blank")
    if dpi < MIN_PATCH_DPI:
        message = f"Scan patch rendering must use at least {MIN_PATCH_DPI} DPI"
        raise ValueError(message)


def _require_font_size(font_size: float) -> None:
    if font_size < MIN_FONT_SIZE:
        message = f"The scan patch font size must be at least {MIN_FONT_SIZE:g} points"
        raise ValueError(message)


def _patch_warnings(
    source_text: str,
    match: FontMatch,
    mask_confidence: float,
    page_index: int,
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    if source_text == "":
        warnings.append(
            {
                "code": "scan_patch_source_text_missing",
                "message": "Font matching used geometry only because the original text was not supplied",
                "pageIndex": page_index,
                "severity": "warning",
            }
        )
    if match.confidence < FONT_CONFIDENCE_WARNING:
        warnings.append(
            {
                "code": "scan_patch_font_match_low_confidence",
                "message": f"Font match confidence is {match.confidence:.2f}; manual font correction is available",
                "pageIndex": page_index,
                "severity": "warning",
            }
        )
    if mask_confidence < MASK_CONFIDENCE_WARNING:
        warnings.append(
            {
                "code": "scan_patch_mask_low_confidence",
                "message": f"Foreground-mask confidence is {mask_confidence:.2f}; inspect the repaired background",
                "pageIndex": page_index,
                "severity": "warning",
            }
        )
    warnings.append(
        {
            "code": "scan_patch_not_redaction",
            "message": "Visible scan repair is not security redaction; the source raster remains recoverable",
            "pageIndex": page_index,
            "severity": "info",
        }
    )
    return warnings


def _edit_region_warnings(edit_region: EditRegion, page_index: int) -> list[dict[str, Any]]:
    if edit_region.minimal:
        return [
            {
                "code": "scan_patch_minimal_glyph_repair",
                "message": "Only the changed glyph region was repainted; unchanged scan ink was preserved",
                "pageIndex": page_index,
                "severity": "info",
            }
        ]
    if edit_region.fallback_reason == "joined-or-ambiguous-glyphs":
        return [
            {
                "code": "scan_patch_joined_glyphs_full_repair",
                "message": "Glyph boundaries were joined or ambiguous, so the complete selected line was repainted",
                "pageIndex": page_index,
                "severity": "warning",
            }
        ]
    return []


def _edit_region(
    rgb: np.ndarray,
    foreground_mask: np.ndarray,
    source_text: str,
    replacement_text: str,
) -> EditRegion:
    full = _full_edit_region(rgb, foreground_mask, replacement_text)
    if source_text == "" or len(source_text) != len(replacement_text) or source_text == replacement_text:
        return full
    differences = [
        index for index, pair in enumerate(zip(source_text, replacement_text, strict=True)) if pair[0] != pair[1]
    ]
    first_difference = differences[0]
    last_difference = differences[-1]
    if differences != list(range(first_difference, last_difference + 1)):
        return full
    if any(source_text[index].isspace() or replacement_text[index].isspace() for index in differences):
        return full
    source_nonspace_indexes = [index for index, character in enumerate(source_text) if not character.isspace()]
    if any(source_text[index].isspace() != replacement_text[index].isspace() for index in range(len(source_text))):
        return full
    first_glyph = source_nonspace_indexes.index(first_difference)
    last_glyph = source_nonspace_indexes.index(last_difference)
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    boxes = components(gray, min_area=8, min_h=6)
    if len(boxes) != len(source_nonspace_indexes):
        return _full_edit_region(
            rgb,
            foreground_mask,
            replacement_text,
            fallback_reason="joined-or-ambiguous-glyphs",
        )
    selected = boxes[first_glyph : last_glyph + 1]
    left = min(box[0] for box in selected)
    top = min(box[1] for box in selected)
    right = max(box[0] + box[2] for box in selected)
    bottom = max(box[1] + box[3] for box in selected)
    height, width = rgb.shape[:2]
    return EditRegion(
        bottom=min(height, bottom + EDIT_REGION_PADDING_PIXELS),
        glyph_left=left,
        left=max(0, left - EDIT_REGION_PADDING_PIXELS),
        minimal=True,
        fallback_reason=None,
        replacement_text=replacement_text[first_difference : last_difference + 1],
        right=min(width, right + EDIT_REGION_PADDING_PIXELS),
        top=max(0, top - EDIT_REGION_PADDING_PIXELS),
    )


def _full_edit_region(
    rgb: np.ndarray,
    foreground_mask: np.ndarray,
    replacement_text: str,
    *,
    fallback_reason: str | None = None,
) -> EditRegion:
    height, width = rgb.shape[:2]
    _y0, glyph_left, _y1, _x1 = _mask_bounds(foreground_mask)
    return EditRegion(
        bottom=height,
        glyph_left=glyph_left,
        left=0,
        minimal=False,
        fallback_reason=fallback_reason,
        replacement_text=replacement_text,
        right=width,
        top=0,
    )


def _pixel_region_to_page_rect(
    selection: pymupdf.Rect,
    pixel_width: int,
    pixel_height: int,
    region: EditRegion,
) -> pymupdf.Rect:
    scale_x = selection.width / pixel_width
    scale_y = selection.height / pixel_height
    return pymupdf.Rect(
        selection.x0 + region.left * scale_x,
        selection.y0 + region.top * scale_y,
        selection.x0 + region.right * scale_x,
        selection.y0 + region.bottom * scale_y,
    )


def foreground_mask_from_border(rgb: np.ndarray) -> tuple[np.ndarray, float]:
    _require_rgb(rgb)
    height, width = rgb.shape[:2]
    border_width = max(2, min(height, width) // 12)
    border_mask = np.zeros((height, width), dtype=bool)
    border_mask[:border_width, :] = True
    border_mask[-border_width:, :] = True
    border_mask[:, :border_width] = True
    border_mask[:, -border_width:] = True
    border_pixels = rgb[border_mask].astype(np.float32)
    background = np.median(border_pixels, axis=0)
    distance = np.linalg.norm(rgb.astype(np.float32) - background, axis=2)
    border_distance = distance[border_mask]
    noise = float(np.percentile(border_distance, 95))
    threshold = max(18.0, noise * 2.25)
    mask = distance > threshold

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    blurred = cv2.GaussianBlur(gray, (3, 3), 0)
    otsu_threshold, _ = cv2.threshold(blurred, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    background_luminance = float(
        np.mean(cv2.cvtColor(background.reshape(1, 1, RGB_CHANNELS).astype(np.uint8), cv2.COLOR_RGB2GRAY))
    )
    if background_luminance >= otsu_threshold:
        contrast_mask = blurred < min(float(otsu_threshold), background_luminance - 10)
    else:
        contrast_mask = blurred > max(float(otsu_threshold), background_luminance + 10)
    mask |= contrast_mask & (distance > max(8.0, noise * 1.25))

    mask = _clean_mask(mask)
    foreground_fraction = float(np.count_nonzero(mask) / mask.size)
    if foreground_fraction == 0:
        raise ValueError("No visible scan ink was detected in the selected rectangle")
    touches = float(np.count_nonzero(mask & border_mask) / max(np.count_nonzero(mask), 1))
    fraction_score = 1.0 - min(abs(foreground_fraction - 0.18) / 0.42, 1.0)
    confidence = max(0.1, min(0.99, 0.6 * fraction_score + 0.4 * (1 - min(touches * 4, 1))))
    if foreground_fraction > MAX_FOREGROUND_FRACTION:
        confidence = min(confidence, 0.35)
    return mask, confidence


def estimate_background(rgb: np.ndarray, foreground_mask: np.ndarray) -> BackgroundEstimate:
    _require_rgb(rgb)
    if foreground_mask.shape != rgb.shape[:2]:
        raise ValueError("Foreground mask dimensions do not match the scan patch")
    height, width = foreground_mask.shape
    border_width = max(2, min(height, width) // 12)
    border_mask = np.zeros((height, width), dtype=bool)
    border_mask[:border_width, :] = True
    border_mask[-border_width:, :] = True
    border_mask[:, :border_width] = True
    border_mask[:, -border_width:] = True
    sample_mask = border_mask & ~foreground_mask
    if np.count_nonzero(sample_mask) < MIN_BACKGROUND_SAMPLES:
        sample_mask = ~foreground_mask
    samples = rgb[sample_mask].astype(np.float64)
    color = tuple(round(value) for value in np.median(samples, axis=0))
    standard_deviation = float(np.mean(np.std(samples, axis=0)))
    plane_rmse = _plane_rmse(rgb, sample_mask)
    if standard_deviation <= PLAIN_BACKGROUND_STD:
        kind: BackgroundKind = "plain"
        confidence = 1 - standard_deviation / max(PLAIN_BACKGROUND_STD * 2, 1)
    elif plane_rmse <= GRADIENT_BACKGROUND_RMSE:
        kind = "gradient"
        confidence = 1 - plane_rmse / max(GRADIENT_BACKGROUND_RMSE * 2, 1)
    else:
        kind = "textured"
        confidence = max(0.25, 1 - plane_rmse / 64)
    return BackgroundEstimate(
        color=color,
        confidence=max(0.1, min(0.99, confidence)),
        kind=kind,
        plane_rmse=plane_rmse,
        standard_deviation=standard_deviation,
    )


def inpaint_foreground(
    rgb: np.ndarray,
    foreground_mask: np.ndarray,
    *,
    fallback_color: tuple[int, int, int],
) -> np.ndarray:
    _require_rgb(rgb)
    mask = foreground_mask.astype(np.uint8) * 255
    if np.count_nonzero(mask) == mask.size:
        return np.full_like(rgb, fallback_color)
    return cv2.inpaint(rgb, mask, INPAINT_RADIUS_PIXELS, cv2.INPAINT_NS)


def match_font(
    foreground_mask: np.ndarray,
    source_text: str,
    candidates: tuple[FontCandidate, ...],
) -> FontMatch:
    if candidates == ():
        raise ValueError("At least one scan-patch font candidate is required")
    tight = _tight_mask(foreground_mask)
    source_y0, source_x0, source_y1, _source_x1 = _mask_bounds(foreground_mask)
    if source_text == "":
        candidate = candidates[0]
        font_size_pixels = max(8, round((source_y1 - source_y0) / 0.72))
        anchor_box = ImageFont.truetype(candidate.path, font_size_pixels).getbbox("Hg", anchor="ls")
        return FontMatch(
            baseline_pixels=float(source_y0 - anchor_box[1]),
            confidence=0.25,
            family=candidate.family,
            font_size_pixels=font_size_pixels,
            letter_spacing_pixels=0,
            origin_x_pixels=float(source_x0),
            path=candidate.path,
            score=0,
            slant=candidate.slant,
            weight=candidate.weight,
        )

    scores: list[tuple[float, FontCandidate, int, tuple[int | float, int | float, int | float, int | float]]] = []
    target_height = max(source_y1 - source_y0, 1)
    for candidate in candidates:
        font_size_pixels = _font_size_for_ink_height(candidate.path, source_text, target_height)
        font = ImageFont.truetype(candidate.path, font_size_pixels)
        rendered = _render_text_mask(font, source_text)
        score = _mask_similarity(tight, rendered)
        scores.append((score, candidate, font_size_pixels, font.getbbox(source_text, anchor="ls")))
    scores.sort(key=lambda item: item[0], reverse=True)
    score, candidate, font_size_pixels, anchor_box = scores[0]
    runner_up = scores[1][0] if len(scores) > 1 else 0.0
    margin = max(score - runner_up, 0)
    if not any(character.isalpha() for character in source_text) and margin < NUMERIC_FONT_SCORE_MARGIN:
        sans_regular = next(
            (
                item
                for item in scores
                if item[1].family == "Liberation Sans"
                and item[1].weight == "regular"
                and item[1].slant == "upright"
                and item[0] >= score - NUMERIC_FONT_SCORE_MARGIN
            ),
            None,
        )
        if sans_regular is not None:
            score, candidate, font_size_pixels, anchor_box = sans_regular
    confidence = max(0.1, min(0.99, score * 0.65 + min(margin / 0.1, 1) * 0.35))
    return FontMatch(
        baseline_pixels=float(source_y0 - anchor_box[1]),
        confidence=confidence,
        family=candidate.family,
        font_size_pixels=font_size_pixels,
        letter_spacing_pixels=_estimate_letter_spacing(
            foreground_mask,
            source_text,
            candidate.path,
            font_size_pixels,
        ),
        origin_x_pixels=float(source_x0 - anchor_box[0]),
        path=candidate.path,
        score=score,
        slant=candidate.slant,
        weight=candidate.weight,
    )


def _clean_mask(mask: np.ndarray) -> np.ndarray:
    value = mask.astype(np.uint8) * 255
    count, labels, stats, _centroids = cv2.connectedComponentsWithStats(value, connectivity=8)
    cleaned = np.zeros(mask.shape, dtype=np.uint8)
    for label in range(1, count):
        if int(stats[label, cv2.CC_STAT_AREA]) >= MASK_MIN_AREA:
            cleaned[labels == label] = 255
    kernel = np.ones((3, 3), np.uint8)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)
    cleaned = cv2.dilate(cleaned, np.ones((MASK_DILATION_PIXELS, MASK_DILATION_PIXELS), np.uint8))
    return cleaned > 0


def _plane_rmse(rgb: np.ndarray, sample_mask: np.ndarray) -> float:
    y_values, x_values = np.nonzero(sample_mask)
    if len(x_values) < MIN_PLANE_SAMPLES:
        return 255.0
    design = np.column_stack((x_values, y_values, np.ones_like(x_values))).astype(np.float64)
    observed = rgb[sample_mask].astype(np.float64)
    coefficients, *_ = np.linalg.lstsq(design, observed, rcond=None)
    predicted = design @ coefficients
    return float(np.sqrt(np.mean(np.square(observed - predicted))))


def _select_fonts(
    candidates: tuple[FontCandidate, ...],
    *,
    family: str | None,
    slant: Literal["italic", "upright"] | None,
    weight: Literal["bold", "regular"] | None,
) -> tuple[FontCandidate, ...]:
    normalized_family = family.casefold().strip() if family is not None else None
    selected = tuple(
        candidate
        for candidate in candidates
        if (normalized_family is None or candidate.family.casefold() == normalized_family)
        and (slant is None or candidate.slant == slant)
        and (weight is None or candidate.weight == weight)
    )
    if selected == ():
        available = ", ".join(
            sorted(f"{candidate.family} {candidate.weight} {candidate.slant}" for candidate in candidates)
        )
        message = f"No installed scan patch font matches the requested style; choose one of: {available}"
        raise ValueError(message)
    return selected


def _estimate_letter_spacing(mask: np.ndarray, text: str, path: Path, font_size_pixels: int) -> float:
    if len(text) < MIN_TRACKED_TEXT_LENGTH or any(ord(character) > SIMPLE_TRACKING_CODEPOINT_MAX for character in text):
        return 0
    _top, source_left, _bottom, source_right = _mask_bounds(mask)
    rendered_box = ImageFont.truetype(path, font_size_pixels).getbbox(text)
    rendered_width = float(rendered_box[2] - rendered_box[0])
    spacing = ((source_right - source_left) - rendered_width) / (len(text) - 1)
    return max(-font_size_pixels * 0.25, min(font_size_pixels * 0.5, spacing))


def _font_size_for_ink_height(path: Path, text: str, target_height: int) -> int:
    best = (math.inf, max(target_height, 8))
    upper = max(target_height * 3, 24)
    for size in range(6, upper + 1):
        bbox = ImageFont.truetype(path, size).getbbox(text)
        height = max(bbox[3] - bbox[1], 1)
        delta = abs(height - target_height)
        if delta < best[0]:
            best = (delta, size)
        if height > target_height and delta > best[0]:
            break
    return best[1]


def _render_text_mask(font: ImageFont.FreeTypeFont, text: str) -> np.ndarray:
    bbox = font.getbbox(text)
    width = max(round(bbox[2] - bbox[0]), 1)
    height = max(round(bbox[3] - bbox[1]), 1)
    image = Image.new("L", (width, height), 0)
    ImageDraw.Draw(image).text((-bbox[0], -bbox[1]), text, fill=255, font=font)
    return np.asarray(image) > 0


def _mask_similarity(source: np.ndarray, candidate: np.ndarray) -> float:
    canvas_size = (256, 96)
    source_canvas = _fit_mask(source, canvas_size)
    candidate_canvas = _fit_mask(candidate, canvas_size)
    source_dilated = cv2.dilate(source_canvas.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    candidate_dilated = cv2.dilate(candidate_canvas.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    intersection = np.count_nonzero(source_dilated & candidate_dilated)
    union = max(np.count_nonzero(source_dilated | candidate_dilated), 1)
    iou = intersection / union
    source_aspect = source.shape[1] / max(source.shape[0], 1)
    candidate_aspect = candidate.shape[1] / max(candidate.shape[0], 1)
    aspect_score = math.exp(-abs(math.log(max(candidate_aspect, 1e-6) / max(source_aspect, 1e-6))))
    return float(0.75 * iou + 0.25 * aspect_score)


def _fit_mask(mask: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    target_width, target_height = size
    height, width = mask.shape
    scale = min(
        (target_width - MASK_CANVAS_PADDING) / max(width, 1),
        (target_height - MASK_CANVAS_PADDING) / max(height, 1),
    )
    resized_width = max(1, round(width * scale))
    resized_height = max(1, round(height * scale))
    resized = cv2.resize(
        mask.astype(np.uint8),
        (resized_width, resized_height),
        interpolation=cv2.INTER_NEAREST,
    )
    canvas = np.zeros((target_height, target_width), dtype=bool)
    left = (target_width - resized_width) // 2
    top = (target_height - resized_height) // 2
    canvas[top : top + resized_height, left : left + resized_width] = resized > 0
    return canvas


def _tight_mask(mask: np.ndarray) -> np.ndarray:
    y0, x0, y1, x1 = _mask_bounds(mask)
    return mask[y0:y1, x0:x1]


def _mask_bounds(mask: np.ndarray) -> tuple[int, int, int, int]:
    y_values, x_values = np.nonzero(mask)
    if len(x_values) == 0:
        raise ValueError("The scan patch has no foreground pixels")
    return int(y_values.min()), int(x_values.min()), int(y_values.max()) + 1, int(x_values.max()) + 1


def _fit_font_size(
    path: Path,
    text: str,
    font_size: float,
    *,
    letter_spacing: float = 0,
    max_width: float,
) -> tuple[float, dict[str, Any] | None]:
    font = pymupdf.Font(fontfile=str(path))
    width = font.text_length(text, fontsize=font_size) + max(len(text) - 1, 0) * letter_spacing
    if width <= max_width or max_width <= 0:
        return font_size, None
    fitted = max(MIN_FONT_SIZE, font_size * max_width / width)
    return (
        fitted,
        {
            "code": "scan_patch_text_fitted",
            "message": f"Replacement font size was reduced from {font_size:.2f} to {fitted:.2f} points to fit",
            "severity": "info",
        },
    )


def _overlapping_text_span_count(page: pymupdf.Page, target: pymupdf.Rect) -> int:
    count = 0
    for span in page.get_texttrace():
        bbox = span.get("bbox")
        if isinstance(bbox, tuple | list) and len(bbox) == PDF_RECT_VALUES and pymupdf.Rect(bbox).intersects(target):
            count += 1
    return count


def _page_rect(page: pymupdf.Page, rect: dict[str, float]) -> pymupdf.Rect:
    left = float(rect["left"])
    right = float(rect["right"])
    bottom = float(rect["bottom"])
    top = float(rect["top"])
    return pymupdf.Rect(left, page.rect.height - top, right, page.rect.height - bottom)


def _contract_rect(page: pymupdf.Page, rect: pymupdf.Rect) -> dict[str, float]:
    return {
        "bottom": float(page.rect.height - rect.y1),
        "left": float(rect.x0),
        "right": float(rect.x1),
        "top": float(page.rect.height - rect.y0),
    }


def _manual_color(value: dict[str, int]) -> tuple[int, int, int]:
    return (int(value["red"]), int(value["green"]), int(value["blue"]))


def _color_record(value: tuple[int, int, int]) -> dict[str, int]:
    return {"alpha": 255, "blue": value[2], "green": value[1], "red": value[0]}


def median_color(pixels: np.ndarray, *, default: tuple[int, int, int]) -> tuple[int, int, int]:
    if pixels.size == 0:
        return default
    return tuple(round(value) for value in np.median(pixels, axis=0))


def _draw_patch_text(
    rgb: np.ndarray,
    *,
    baseline_pixels: float,
    color: tuple[int, int, int],
    font_path: Path,
    font_size_pixels: int,
    letter_spacing_pixels: float,
    origin_x_pixels: float,
    text: str,
) -> np.ndarray:
    image = Image.fromarray(rgb)
    font = ImageFont.truetype(font_path, font_size_pixels)
    draw = ImageDraw.Draw(image)
    if abs(letter_spacing_pixels) < LETTER_SPACING_EPSILON or len(text) < MIN_TRACKED_TEXT_LENGTH:
        anchor_box = font.getbbox(text, anchor="ls")
        draw.text(
            (origin_x_pixels - anchor_box[0], baseline_pixels),
            text,
            anchor="ls",
            fill=color,
            font=font,
        )
    else:
        cursor = origin_x_pixels
        for character in text:
            draw.text((cursor, baseline_pixels), character, anchor="ls", fill=color, font=font)
            cursor += float(font.getlength(character)) + letter_spacing_pixels
    return np.asarray(image).copy()


def _png_bytes(rgb: np.ndarray) -> bytes:
    buffer = io.BytesIO()
    Image.fromarray(rgb).save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def _require_rgb(rgb: np.ndarray) -> None:
    if rgb.ndim != RGB_DIMENSIONS or rgb.shape[2] != RGB_CHANNELS or rgb.dtype != np.uint8:
        raise TypeError("Scan patch image must be an 8-bit RGB array")
