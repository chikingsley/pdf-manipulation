from __future__ import annotations

from itertools import pairwise
from typing import Any, Literal

import pymupdf

MIN_VISIBLE_TEXT_CHARACTERS = 20
FULL_PAGE_IMAGE_COVERAGE = 0.75
TEXT_RENDER_MODE_INVISIBLE = 3

PageLane = Literal["digital", "mixed", "scan"]


def classify_page(page: pymupdf.Page) -> dict[str, Any]:
    """Classify one page from visible text, hidden text, and raster coverage evidence."""
    visible_characters = 0
    hidden_characters = 0
    visible_text_objects = 0
    hidden_text_objects = 0
    for span in page.get_texttrace():
        characters = _character_count(span.get("chars"))
        invisible = int(span.get("type", 0)) == TEXT_RENDER_MODE_INVISIBLE or float(span.get("opacity", 1.0)) <= 0
        if invisible:
            hidden_characters += characters
            hidden_text_objects += 1
        else:
            visible_characters += characters
            visible_text_objects += 1

    image_rectangles = _image_rectangles(page)
    page_area = max(float(page.rect.width * page.rect.height), 1.0)
    image_coverage = min(_rectangle_union_area(image_rectangles) / page_area, 1.0)
    full_page_images = sum(float(rect.get_area()) / page_area >= FULL_PAGE_IMAGE_COVERAGE for rect in image_rectangles)
    lane, confidence, reasons = _classify(
        full_page_images=full_page_images,
        hidden_characters=hidden_characters,
        image_coverage=image_coverage,
        image_count=len(image_rectangles),
        visible_characters=visible_characters,
    )
    return {
        "classification": {
            "confidence": confidence,
            "evidence": {
                "fullPageImageCount": full_page_images,
                "hiddenTextCharacterCount": hidden_characters,
                "hiddenTextObjectCount": hidden_text_objects,
                "imageCoverage": image_coverage,
                "imageObjectCount": len(image_rectangles),
                "visibleTextCharacterCount": visible_characters,
                "visibleTextObjectCount": visible_text_objects,
            },
            "reasons": reasons,
        },
        "imageCoverage": image_coverage,
        "imageObjectCount": len(image_rectangles),
        "lane": lane,
        "textCharacterCount": visible_characters + hidden_characters,
        "textObjectCount": visible_text_objects + hidden_text_objects,
    }


def classify_document(page_lanes: list[PageLane]) -> PageLane:
    if page_lanes == []:
        raise ValueError("A document must contain at least one page classification")
    unique = set(page_lanes)
    if unique == {"digital"}:
        return "digital"
    if unique == {"scan"}:
        return "scan"
    return "mixed"


def _classify(
    *,
    full_page_images: int,
    hidden_characters: int,
    image_coverage: float,
    image_count: int,
    visible_characters: int,
) -> tuple[PageLane, float, list[str]]:
    has_visible_text = visible_characters >= MIN_VISIBLE_TEXT_CHARACTERS
    has_full_page_raster = full_page_images > 0 or image_coverage >= FULL_PAGE_IMAGE_COVERAGE
    if has_full_page_raster and has_visible_text:
        return (
            "mixed",
            min(0.99, 0.8 + min(visible_characters / 1000, 0.1) + min(image_coverage - 0.75, 0.09)),
            ["full_page_raster", "visible_digital_text"],
        )
    if has_full_page_raster:
        reasons = ["full_page_raster", "insufficient_visible_text"]
        if hidden_characters >= MIN_VISIBLE_TEXT_CHARACTERS:
            reasons.append("hidden_searchable_text")
        return "scan", min(0.99, 0.86 + max(image_coverage - 0.75, 0) * 0.4), reasons
    if has_visible_text:
        reasons = ["visible_digital_text"]
        if image_count:
            reasons.append("partial_raster_content")
        return "digital", min(0.99, 0.82 + min(visible_characters / 1000, 0.17)), reasons
    if image_count:
        return "scan", min(0.79, 0.45 + image_coverage * 0.4), ["raster_content", "insufficient_visible_text"]
    return "scan", 0.25, ["blank_or_unrecognized_page"]


def _character_count(value: object) -> int:
    if not isinstance(value, tuple | list):
        return 0
    return sum(
        1
        for item in value
        if isinstance(item, tuple | list) and item and isinstance(item[0], int) and not chr(item[0]).isspace()
    )


def _image_rectangles(page: pymupdf.Page) -> list[pymupdf.Rect]:
    rectangles: dict[tuple[float, float, float, float], pymupdf.Rect] = {}
    page_rect = page.rect
    for image in page.get_images(full=True):
        for rectangle in page.get_image_rects(image[0]):
            clipped = rectangle & page_rect
            if clipped.is_empty or clipped.is_infinite:
                continue
            key = (
                round(float(clipped.x0), 6),
                round(float(clipped.y0), 6),
                round(float(clipped.x1), 6),
                round(float(clipped.y1), 6),
            )
            rectangles[key] = clipped
    return list(rectangles.values())


def _rectangle_union_area(rectangles: list[pymupdf.Rect]) -> float:
    if rectangles == []:
        return 0
    x_values = sorted({float(rect.x0) for rect in rectangles} | {float(rect.x1) for rect in rectangles})
    area = 0.0
    for left, right in pairwise(x_values):
        if right <= left:
            continue
        intervals = sorted(
            (float(rect.y0), float(rect.y1)) for rect in rectangles if float(rect.x0) < right and float(rect.x1) > left
        )
        covered_y = 0.0
        if intervals:
            start, end = intervals[0]
            for next_start, next_end in intervals[1:]:
                if next_start > end:
                    covered_y += end - start
                    start, end = next_start, next_end
                else:
                    end = max(end, next_end)
            covered_y += end - start
        area += (right - left) * covered_y
    return area
