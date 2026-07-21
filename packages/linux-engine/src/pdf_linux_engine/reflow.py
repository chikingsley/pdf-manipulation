from __future__ import annotations

import hashlib
import html
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import Any, Literal

import pymupdf

from pdf_linux_engine.fonts import BASE14_ALIASES, FallbackPolicy, ResolvedFont, resolve_font
from pdf_linux_engine.layout import (
    ColumnSnapshot,
    RunSnapshot,
    collect_page_runs,
    contract_rect,
    infer_columns,
    page_rect,
    union_rect,
)
from pdf_linux_engine.shaping import (
    ShapeMetrics,
    contains_rtl,
    grapheme_clusters,
    shape_text,
    text_direction,
    wrap_text,
)

FitPolicy = Literal[
    "adjust-tracking",
    "allow-overflow",
    "expand-frame",
    "preserve-size",
    "reduce-size",
    "wrap-frame",
]
TextAlignment = Literal["center", "left", "right"]

RUN_ID_PATTERN = re.compile(r"^p(?P<page>\d+):b(?P<block>\d+):l(?P<line>\d+):s(?P<span>\d+)$")
FRAME_GAP_POINTS = 10.0
MIN_PAGE_BOTTOM_MARGIN = 18.0
DEFAULT_MAX_TRACKING_REDUCTION = 0.5
DEFAULT_MIN_FONT_SCALE = 0.8
GEOMETRY_TOLERANCE = 0.1
DIRECTION_TOLERANCE = 1e-3
ANCHOR_ALIGNMENT_TOLERANCE = 2.0
REDACT_IMAGE_NONE = 0
REDACT_LINE_ART_NONE = 0
REDACT_TEXT_REMOVE = 0
TRANSPARENT_REDACTION_FILL: Any = False
BASE14_RESOURCE_NAMES = frozenset(BASE14_ALIASES.values())


@dataclass(frozen=True, slots=True)
class ReflowPlan:
    alignment: TextAlignment
    anchors: tuple[RunSnapshot, ...]
    confidence: float
    dependency_column: ColumnSnapshot | None
    dependencies: tuple[RunSnapshot, ...]
    font: ResolvedFont
    font_size: float
    frame: pymupdf.Rect
    line_height: float
    lines: tuple[str, ...]
    page_index: int
    policy: FitPolicy
    shape: ShapeMetrics
    shift: float
    target: RunSnapshot
    tracking: float
    warnings: tuple[dict[str, Any], ...]


def reflow_text(
    document: pymupdf.Document,
    run_id: str,
    text: str,
    *,
    fallback_policy: FallbackPolicy,
    fit_policy: FitPolicy,
    frame: dict[str, float] | None = None,
    max_tracking_reduction: float | None = None,
    min_font_size: float | None = None,
) -> dict[str, Any]:
    plan = plan_reflow(
        document,
        run_id,
        text,
        fallback_policy=fallback_policy,
        fit_policy=fit_policy,
        frame=frame,
        max_tracking_reduction=max_tracking_reduction,
        min_font_size=min_font_size,
    )
    _apply_plan(document, plan)
    page = document[plan.page_index]
    change_bounds = union_rect(
        [
            plan.target.bbox,
            pymupdf.Rect(plan.frame.x0, plan.frame.y0, plan.frame.x1, plan.frame.y1),
            *(dependency.bbox for dependency in plan.dependencies),
            *(_shifted_rect(dependency.bbox, plan.shift) for dependency in plan.dependencies),
        ]
    )
    return {
        "_warnings": list(plan.warnings),
        "reflow": {
            "affectedRunIds": [plan.target.id, *(dependency.id for dependency in plan.dependencies)],
            "alignment": plan.alignment,
            "anchors": [
                {
                    "bounds": contract_rect(page.rect.height, anchor.bbox),
                    "runId": anchor.id,
                    "text": anchor.text,
                }
                for anchor in plan.anchors
            ],
            "changeBounds": contract_rect(page.rect.height, change_bounds),
            "confidence": plan.confidence,
            "dependencyGraph": {
                "columnBounds": (
                    contract_rect(page.rect.height, plan.dependency_column.bounds)
                    if plan.dependency_column is not None
                    else None
                ),
                "columnIndex": plan.dependency_column.index if plan.dependency_column is not None else None,
                "confidence": plan.dependency_column.confidence if plan.dependency_column is not None else 1.0,
                "movedRunIds": [dependency.id for dependency in plan.dependencies],
            },
            "fallback": {
                "family": plan.font.family,
                "licenseSpdx": plan.font.license_spdx,
                "path": str(plan.font.path) if plan.font.path is not None else None,
                "reason": plan.font.reason,
                "sha256": plan.font.sha256,
                "source": plan.font.source,
                "style": plan.font.style,
                "version": plan.font.version,
            },
            "fitPolicy": plan.policy,
            "fontSize": plan.font_size,
            "frame": contract_rect(page.rect.height, plan.frame),
            "lineHeight": plan.line_height,
            "renderedLines": list(plan.lines),
            "shape": {
                "clusterCount": plan.shape.cluster_count,
                "direction": plan.shape.direction,
                "glyphCount": plan.shape.glyph_count,
                "requiresComplexRenderer": plan.shape.requires_complex_renderer,
                "unsafeBreakClusters": list(plan.shape.unsafe_break_clusters),
                "width": plan.shape.width,
            },
            "shiftedByPoints": plan.shift,
            "tracking": plan.tracking,
            "warnings": [warning["message"] for warning in plan.warnings],
        },
    }


def plan_reflow(  # noqa: C901, PLR0912, PLR0915 - each explicit fit policy has different safety checks.
    document: pymupdf.Document,
    run_id: str,
    text: str,
    *,
    fallback_policy: FallbackPolicy,
    fit_policy: FitPolicy,
    frame: dict[str, float] | None,
    max_tracking_reduction: float | None,
    min_font_size: float | None,
) -> ReflowPlan:
    match = RUN_ID_PATTERN.fullmatch(run_id)
    if match is None:
        message = f"Invalid text run id: {run_id}"
        raise ValueError(message)
    page_index = int(match.group("page"))
    if page_index < 0 or page_index >= document.page_count:
        message = f"Page {page_index + 1} is outside this {document.page_count}-page document"
        raise ValueError(message)
    page = document[page_index]
    runs, lines = collect_page_runs(page, page_index)
    target = next((run for run in runs if run.id == run_id), None)
    if target is None:
        message = f"Text run {run_id} no longer exists"
        raise ValueError(message)
    if target.wmode == 1:
        raise ValueError("Vertical-writing reflow requires the reconstruction lane; direct PDF text mutation is unsafe")
    if not _horizontal(target.direction):
        raise ValueError("Arbitrarily rotated text is measured but direct reflow is not yet safe; use reconstruction")
    anchors = tuple(_same_baseline_anchors(target, runs))
    alignment = _target_alignment(page, target, runs)
    inferred_frame = (
        page_rect(page.rect.height, frame)
        if frame is not None
        else _infer_frame(page, target, runs, lines, anchors, alignment)
    )
    if inferred_frame.width <= 0:
        raise ValueError("The inferred text frame has no horizontal space")
    font = resolve_font(
        document,
        page,
        target.font,
        text,
        fallback_policy=fallback_policy,
    )
    direction = text_direction(text)
    base_shape = _shape_with_writer_metrics(text, font, target.size, direction)
    line_height = _line_height(target, lines)
    tracking = 0.0
    font_size = target.size
    warnings: list[dict[str, Any]] = []
    if contains_rtl(text) and any(unicodedata.bidirectional(character) == "L" for character in text):
        warnings.append(
            _warning(
                "mixed_bidi_extraction_order",
                (
                    "The shaped mixed-direction text is preserved visually and by directional extraction mappings, "
                    "but some PDF readers may return its directional runs in visual order."
                ),
                page_index,
                run_id,
            )
        )

    if fit_policy == "preserve-size":
        if base_shape.width > inferred_frame.width + GEOMETRY_TOLERANCE:
            message = (
                f"Replacement width {base_shape.width:.2f} pt exceeds the {inferred_frame.width:.2f} pt frame; "
                "choose adjust-tracking, reduce-size, wrap-frame, or allow-overflow"
            )
            raise ValueError(message)
        rendered_lines = [text]
    elif fit_policy == "adjust-tracking":
        rendered_lines = [text]
        if base_shape.width > inferred_frame.width + GEOMETRY_TOLERANCE:
            gaps = max(base_shape.cluster_count - 1, 1)
            tracking = (inferred_frame.width - base_shape.width) / gaps
            limit = DEFAULT_MAX_TRACKING_REDUCTION if max_tracking_reduction is None else max_tracking_reduction
            if tracking < -limit:
                message = f"The edit needs {tracking:.3f} pt tracking, beyond the configured -{limit:.3f} pt limit"
                raise ValueError(message)
    elif fit_policy == "reduce-size":
        rendered_lines = [text]
        if base_shape.width > inferred_frame.width + GEOMETRY_TOLERANCE:
            floor = target.size * DEFAULT_MIN_FONT_SCALE if min_font_size is None else min_font_size
            font_size = max(floor, target.size * inferred_frame.width / base_shape.width)
            reduced = _shape_with_writer_metrics(text, font, font_size, direction)
            if reduced.width > inferred_frame.width + GEOMETRY_TOLERANCE:
                message = f"The replacement still needs {reduced.width:.2f} pt at the {font_size:.2f} pt minimum size"
                raise ValueError(message)
    elif fit_policy == "wrap-frame":
        rendered_lines = wrap_text(
            text,
            font.buffer,
            target.size,
            inferred_frame.width,
            direction=direction,
            measure=lambda value: _shape_with_writer_metrics(value, font, target.size, direction).width,
        )
    elif fit_policy == "expand-frame":
        if anchors:
            raise ValueError("Expanding the frame would cross a same-line alignment anchor; choose wrap-frame")
        expanded = pymupdf.Rect(inferred_frame.x0, inferred_frame.y0, _body_right(page, runs), inferred_frame.y1)
        if base_shape.width > expanded.width + GEOMETRY_TOLERANCE:
            message = f"Replacement width {base_shape.width:.2f} pt exceeds the expanded {expanded.width:.2f} pt frame"
            raise ValueError(message)
        inferred_frame = expanded
        rendered_lines = [text]
    elif fit_policy == "allow-overflow":
        rendered_lines = [text]
        if base_shape.width > inferred_frame.width + GEOMETRY_TOLERANCE:
            warnings.append(
                _warning(
                    "text_overflow_allowed",
                    (
                        f"Replacement exceeds the frame by {base_shape.width - inferred_frame.width:.2f} pt; "
                        "the requested overflow policy leaves collisions possible."
                    ),
                    page_index,
                    run_id,
                )
            )
    else:
        message = f"Unknown fit policy: {fit_policy}"
        raise ValueError(message)

    shift = max(0, len(rendered_lines) - 1) * line_height
    dependencies: tuple[RunSnapshot, ...] = ()
    dependency_column: ColumnSnapshot | None = None
    if shift:
        dependencies, dependency_column = _dependency_runs(page, target, runs, lines)
    if any(not _horizontal(run.direction) or run.wmode != 0 for run in dependencies) and shift:
        raise ValueError("The dependency region contains rotated or vertical text; direct movement is unsafe")
    if shift:
        _require_structural_clearance(page, target, shift, dependency_column)
        max_bottom = max((run.bbox.y1 + shift for run in dependencies), default=target.bbox.y1 + shift)
        if max_bottom > page.rect.y1 - MIN_PAGE_BOTTOM_MARGIN:
            message = f"Reflow would end at {max_bottom:.2f} pt on a {page.rect.y1:.2f} pt page; pagination is required"
            raise ValueError(message)
    planned_frame = pymupdf.Rect(
        inferred_frame.x0,
        inferred_frame.y0,
        inferred_frame.x1,
        target.bbox.y1 + shift,
    )
    confidence = 0.98 if anchors else 0.92
    if dependency_column is not None:
        confidence = min(confidence, dependency_column.confidence)
    if frame is not None:
        confidence = min(1.0, confidence + 0.01)
    return ReflowPlan(
        alignment=alignment,
        anchors=anchors,
        confidence=confidence,
        dependency_column=dependency_column,
        dependencies=dependencies,
        font=font,
        font_size=font_size,
        frame=planned_frame,
        line_height=line_height,
        lines=tuple(rendered_lines),
        page_index=page_index,
        policy=fit_policy,
        shape=base_shape,
        shift=shift,
        target=target,
        tracking=tracking,
        warnings=tuple(warnings),
    )


def _apply_plan(document: pymupdf.Document, plan: ReflowPlan) -> None:
    page = document[plan.page_index]
    resource_names = _resource_names(page)
    page.add_redact_annot(plan.target.bbox, fill=TRANSPARENT_REDACTION_FILL)
    for dependency in plan.dependencies:
        page.add_redact_annot(dependency.bbox, fill=TRANSPARENT_REDACTION_FILL)
    page.apply_redactions(
        images=REDACT_IMAGE_NONE,
        graphics=REDACT_LINE_ART_NONE,
        text=REDACT_TEXT_REMOVE,
    )
    target_font_name = plan.font.insert_resource_name
    if target_font_name is None:
        target_font_name = f"Workbench{hashlib.sha256(plan.font.buffer).hexdigest()[:12]}"
        page.insert_font(fontname=target_font_name, fontbuffer=plan.font.buffer)
    else:
        page.insert_font(fontname=target_font_name)
    if plan.shape.requires_complex_renderer or plan.tracking:
        _insert_story(page, plan, target_font_name)
    else:
        rgb = _rgb(plan.target.color)
        for line_index, line in enumerate(plan.lines):
            page.insert_text(
                (_line_origin_x(plan, line), plan.target.origin.y + line_index * plan.line_height),
                line,
                color=rgb,
                fontname=target_font_name,
                fontsize=plan.font_size,
            )
    for dependency in plan.dependencies:
        resource_name = resource_names.get(dependency.font.rpartition("+")[2])
        if resource_name is None:
            message = f"Could not reuse the PDF font resource for {dependency.font!r}"
            raise ValueError(message)
        page.insert_font(fontname=resource_name)
        page.insert_text(
            (dependency.origin.x, dependency.origin.y + plan.shift),
            dependency.text,
            color=_rgb(dependency.color),
            fontname=resource_name,
            fontsize=dependency.size,
        )


def _insert_story(page: pymupdf.Page, plan: ReflowPlan, font_name: str) -> None:
    del font_name  # Story resolves its own explicitly archived font.
    existing_xobjects = {int(entry[0]) for entry in page.get_xobjects()}
    archive_name = "workbench-font.ttf"
    archive = pymupdf.Archive(plan.font.buffer, archive_name)
    direction = "rtl" if plan.shape.direction == "rtl" else "ltr"
    text_align = "right" if direction == "rtl" else plan.alignment
    escaped = "<br>".join(html.escape(line) for line in plan.lines)
    css = (
        f"@font-face {{font-family: Workbench; src: url('{archive_name}');}} "
        "body {margin: 0;} "
        f"div {{color: {_css_color(plan.target.color)}; direction: {direction}; font-family: Workbench; "
        f"font-size: {plan.font_size}pt; letter-spacing: {plan.tracking}pt; line-height: {plan.line_height}pt; "
        f"margin: 0; padding: 0; text-align: {text_align};}}"
    )
    height = max(plan.line_height * len(plan.lines) + plan.font_size, plan.frame.height + plan.font_size)
    box = pymupdf.Rect(plan.frame.x0, plan.frame.y0, plan.frame.x1, plan.frame.y0 + height)
    spare_height, scale = page.insert_htmlbox(
        box,
        f"<div>{escaped}</div>",
        archive=archive,
        css=css,
        scale_low=1,
    )
    if spare_height < 0 or not math.isclose(scale, 1.0, abs_tol=1e-6):
        raise RuntimeError("HarfBuzz Story could not place the shaped replacement at the requested size")
    _attach_actual_text(page, plan, existing_xobjects)


def _attach_actual_text(page: pymupdf.Page, plan: ReflowPlan, existing_xobjects: set[int]) -> None:
    """Give shaped glyphs a logical extraction value independent of visual glyph order."""
    document = page.parent
    if document is None:
        raise RuntimeError("The shaped page is detached from its PDF document")
    candidates: list[tuple[int, bytes]] = []
    for entry in page.get_xobjects():
        xref = int(entry[0])
        if xref in existing_xobjects or not document.xref_is_stream(xref):
            continue
        stream = document.xref_stream(xref)
        if re.search(rb"(?m)^BT$", stream) and re.search(rb"(?m)^ET$", stream):
            candidates.append((xref, stream))
    if len(candidates) != 1:
        raise RuntimeError("Could not identify the shaped text stream for semantic extraction")
    xref, stream = candidates[0]
    segments = [segment for line in plan.lines for segment in _directional_segments(line, plan.shape.direction)]
    matrix_pattern = re.compile(rb"(?m)^1 0 0 -1 -?(?:\d+(?:\.\d*)?|\.\d+) -?(?:\d+(?:\.\d*)?|\.\d+) Tm$")
    matrix_matches = list(matrix_pattern.finditer(stream))
    text_end = stream.rfind(b"\nET")
    if text_end < 0 or len(matrix_matches) != len(segments):
        raise RuntimeError("The shaped text stream does not match its directional text segments")
    boundaries = [match.start() for match in matrix_matches]
    marked_parts: list[bytes] = [stream[: boundaries[0]]]
    for index, (actual_text, direction) in enumerate(segments):
        end = boundaries[index + 1] if index + 1 < len(boundaries) else text_end
        extraction_text = actual_text
        if direction == "rtl":
            extraction_text = "".join(reversed(grapheme_clusters(actual_text)))
        encoded = (b"\xfe\xff" + extraction_text.encode("utf-16-be")).hex().upper().encode()
        marked_parts.extend(
            (
                b"/Span << /ActualText <" + encoded + b"> >> BDC\n",
                stream[boundaries[index] : end],
                b"\nEMC\n",
            )
        )
    marked_parts.append(stream[text_end:])
    marked = b"".join(marked_parts)
    document.update_stream(xref, marked)


def _directional_segments(text: str, base_direction: str) -> list[tuple[str, str]]:
    if not text:
        return [("", base_direction)]
    segments: list[tuple[str, str]] = []
    current_direction = base_direction
    current: list[str] = []
    has_strong = False
    for cluster in grapheme_clusters(text):
        cluster_direction = _strong_direction(cluster)
        if cluster_direction is not None and has_strong and cluster_direction != current_direction:
            segments.append(("".join(current), current_direction))
            current = []
            has_strong = False
        if cluster_direction is not None:
            current_direction = cluster_direction
            has_strong = True
        current.append(cluster)
    if current:
        segments.append(("".join(current), current_direction))
    return segments


def _strong_direction(text: str) -> str | None:
    for character in text:
        bidi = unicodedata.bidirectional(character)
        if bidi == "L":
            return "ltr"
        if bidi in {"R", "AL"}:
            return "rtl"
    return None


def _same_baseline_anchors(target: RunSnapshot, runs: list[RunSnapshot]) -> list[RunSnapshot]:
    return sorted(
        (
            run
            for run in runs
            if run.id != target.id and run.bbox.x0 > target.bbox.x1 and abs(run.origin.y - target.origin.y) <= 1.0
        ),
        key=lambda run: run.bbox.x0,
    )


def _infer_frame(
    page: pymupdf.Page,
    target: RunSnapshot,
    runs: list[RunSnapshot],
    lines: list[Any],
    anchors: tuple[RunSnapshot, ...],
    alignment: TextAlignment,
) -> pymupdf.Rect:
    columns = infer_columns(page, lines)
    target_line_id = f"p{target.page_index}:b{target.block_index}:l{target.line_index}"
    target_column = next((column for column in columns if target_line_id in column.line_ids), None)
    body_left = target_column.bounds.x0 if target_column is not None else _body_left(page, runs)
    body_right = target_column.bounds.x1 if target_column is not None else _body_right(page, runs)
    left = target.bbox.x0
    right = body_right
    if alignment == "center":
        left = body_left
    elif alignment == "right":
        left = body_left
        right = target.bbox.x1
    if anchors and alignment == "left":
        right = min(right, anchors[0].bbox.x0 - FRAME_GAP_POINTS)
    return pymupdf.Rect(left, target.bbox.y0, right, target.bbox.y1)


def _dependency_runs(
    page: pymupdf.Page,
    target: RunSnapshot,
    runs: list[RunSnapshot],
    lines: list[Any],
) -> tuple[tuple[RunSnapshot, ...], ColumnSnapshot]:
    columns = infer_columns(page, lines)
    target_line_id = f"p{target.page_index}:b{target.block_index}:l{target.line_index}"
    column = next((item for item in columns if target_line_id in item.line_ids), None)
    if column is None:
        raise ValueError("The edited text is outside a confidently detected body flow; direct reflow is ambiguous")
    column_line_ids = set(column.line_ids)
    selected = {
        run.id: run
        for run in runs
        if run.id != target.id
        and run.bbox.y0 > target.bbox.y1 + GEOMETRY_TOLERANCE
        and f"p{run.page_index}:b{run.block_index}:l{run.line_index}" in column_line_ids
    }
    body_right = _body_right(page, runs)
    for dependency in tuple(selected.values()):
        for candidate in runs:
            if (
                candidate.id != target.id
                and candidate.bbox.y0 > target.bbox.y1 + GEOMETRY_TOLERANCE
                and abs(candidate.origin.y - dependency.origin.y) <= 1.0
                and candidate.bbox.x0 > page.rect.width * 0.6
                and candidate.bbox.width < page.rect.width * 0.35
                and abs(candidate.bbox.x1 - body_right) <= ANCHOR_ALIGNMENT_TOLERANCE
            ):
                selected[candidate.id] = candidate
    return tuple(run for run in runs if run.id in selected), column


def _body_right(page: pymupdf.Page, runs: list[RunSnapshot]) -> float:
    rights = sorted(run.bbox.x1 for run in runs)
    if not rights:
        return page.rect.x1
    return rights[min(round(len(rights) * 0.95), len(rights) - 1)]


def _body_left(page: pymupdf.Page, runs: list[RunSnapshot]) -> float:
    lefts = sorted(run.bbox.x0 for run in runs)
    if not lefts:
        return page.rect.x0
    return lefts[min(round(len(lefts) * 0.05), len(lefts) - 1)]


def _target_alignment(page: pymupdf.Page, target: RunSnapshot, runs: list[RunSnapshot]) -> TextAlignment:
    center = (target.bbox.x0 + target.bbox.x1) / 2
    if abs(center - page.rect.width / 2) <= ANCHOR_ALIGNMENT_TOLERANCE:
        return "center"
    if (
        target.bbox.x0 > page.rect.width / 2
        and abs(target.bbox.x1 - _body_right(page, runs)) <= ANCHOR_ALIGNMENT_TOLERANCE
    ):
        return "right"
    return "left"


def _line_origin_x(plan: ReflowPlan, line: str) -> float:
    if plan.alignment == "left":
        return plan.target.origin.x
    direction = text_direction(line)
    metrics = _shape_with_writer_metrics(line, plan.font, plan.font_size, direction)
    width = metrics.width + plan.tracking * max(metrics.cluster_count - 1, 0)
    if plan.alignment == "center":
        return (plan.frame.x0 + plan.frame.x1 - width) / 2
    return plan.frame.x1 - width


def _shape_with_writer_metrics(
    text: str,
    font: ResolvedFont,
    font_size: float,
    direction: Literal["ltr", "rtl", "ttb"],
) -> ShapeMetrics:
    metrics = shape_text(text, font.buffer, font_size, direction=direction)
    if font.insert_resource_name not in BASE14_RESOURCE_NAMES or direction == "ttb":
        return metrics
    width = pymupdf.get_text_length(text, fontname=font.insert_resource_name, fontsize=font_size)
    return replace(metrics, width=width)


def _line_height(target: RunSnapshot, lines: list[Any]) -> float:
    gaps: list[float] = []
    by_block: dict[int, list[Any]] = {}
    for line in lines:
        by_block.setdefault(line.block_index, []).append(line)
    for block_lines in by_block.values():
        ordered = sorted(block_lines, key=lambda line: line.origin.y)
        for previous, current in pairwise(ordered):
            gap = current.origin.y - previous.origin.y
            size = statistics.median((previous.font_size, current.font_size))
            if size * 1.05 <= gap <= size * 1.35:
                gaps.append(gap)
    return statistics.median(gaps) if gaps else target.size * 1.18


def _require_structural_clearance(
    page: pymupdf.Page,
    target: RunSnapshot,
    shift: float,
    column: ColumnSnapshot | None,
) -> None:
    structural: list[str] = []
    for drawing in page.get_drawings():
        bounds = pymupdf.Rect(drawing["rect"])
        if bounds.y0 > target.bbox.y1 + GEOMETRY_TOLERANCE and _inside_flow_column(bounds, column):
            structural.append("vector path")
            break
    for image in page.get_images(full=True):
        if any(
            bounds.y0 > target.bbox.y1 + GEOMETRY_TOLERANCE and _inside_flow_column(bounds, column)
            for bounds in page.get_image_rects(image[0])
        ):
            structural.append("image")
            break
    if structural and shift:
        kinds = " and ".join(structural)
        message = f"The dependency region contains a downstream {kinds}; object movement is required"
        raise ValueError(message)


def _inside_flow_column(bounds: pymupdf.Rect, column: ColumnSnapshot | None) -> bool:
    return column is None or min(bounds.x1, column.bounds.x1) > max(bounds.x0, column.bounds.x0)


def _resource_names(page: pymupdf.Page) -> dict[str, str]:
    return {str(entry[3]).rpartition("+")[2]: str(entry[4]) for entry in page.get_fonts(full=True)}


def _horizontal(direction: tuple[float, float]) -> bool:
    return abs(direction[0] - 1.0) <= DIRECTION_TOLERANCE and abs(direction[1]) <= DIRECTION_TOLERANCE


def _shifted_rect(rect: pymupdf.Rect, delta_y: float) -> pymupdf.Rect:
    return pymupdf.Rect(rect.x0, rect.y0 + delta_y, rect.x1, rect.y1 + delta_y)


def _rgb(value: int) -> tuple[float, float, float]:
    return ((value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255)


def _css_color(value: int) -> str:
    return f"#{value & 0xFFFFFF:06x}"


def _warning(code: str, message: str, page_index: int, object_id: str) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "objectId": object_id,
        "pageIndex": page_index,
        "severity": "warning",
    }
