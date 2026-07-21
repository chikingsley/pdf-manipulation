from __future__ import annotations

import math
import statistics
import unicodedata
from dataclasses import dataclass
from typing import Any

import pymupdf

BULLET_MARKERS = {"\u2022", "\u25e6", "\u25aa", "\u2023", "\u2043", "-", "\u2013"}
LINE_ALIGNMENT_TOLERANCE = 2.0
BASELINE_TOLERANCE = 1.0
OUTLINE_MIN_PATHS = 4
OUTLINE_MAX_HEIGHT = 72.0
OUTLINE_MIN_HEIGHT = 2.0
OUTLINE_MAX_ASPECT = 4.0
OUTLINE_TEXT_OVERLAP = 0.1
HEADING_UPPERCASE_RATIO = 0.75
LABEL_LEFT_MIN = 300.0
FORM_ENTRY_FIELD_COUNT = 4
DIRECTION_TOLERANCE = 1e-3
COLUMN_START_TOLERANCE = 28.0
COLUMN_GAP_MIN_RATIO = 0.14
COLUMN_GUTTER_POINTS = 12.0
COLUMN_MIN_LINES = 2
BODY_TOP_RATIO = 0.12
BODY_BOTTOM_RATIO = 0.97


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    alpha: int
    ascender: float
    bbox: pymupdf.Rect
    block_index: int
    color: int
    descender: float
    direction: tuple[float, float]
    flags: int
    font: str
    id: str
    line_index: int
    origin: pymupdf.Point
    page_index: int
    size: float
    span_index: int
    text: str
    wmode: int

    def contract(self, page_height: float) -> dict[str, Any]:
        return {
            "bounds": contract_rect(page_height, self.bbox),
            "color": color(self.color, self.alpha),
            "fontFamily": self.font,
            "fontName": self.font,
            "fontSize": self.size,
            "id": self.id,
            "matrix": {
                "a": self.direction[0],
                "b": self.direction[1],
                "c": -self.direction[1],
                "d": self.direction[0],
                "e": self.origin.x,
                "f": page_height - self.origin.y,
            },
            "pageIndex": self.page_index,
            "text": self.text,
        }


@dataclass(frozen=True, slots=True)
class LineSnapshot:
    bbox: pymupdf.Rect
    block_index: int
    direction: tuple[float, float]
    flags: tuple[int, ...]
    font_size: float
    id: str
    line_index: int
    origin: pymupdf.Point
    page_index: int
    run_ids: tuple[str, ...]
    text: str
    wmode: int


@dataclass(frozen=True, slots=True)
class ColumnSnapshot:
    bounds: pymupdf.Rect
    confidence: float
    index: int
    line_ids: tuple[str, ...]


def collect_page_runs(page: pymupdf.Page, page_index: int) -> tuple[list[RunSnapshot], list[LineSnapshot]]:
    raw = page.get_text("rawdict")
    runs: list[RunSnapshot] = []
    lines: list[LineSnapshot] = []
    for block_index, block in enumerate(raw.get("blocks", [])):
        if block.get("type", 0) != 0:
            continue
        for line_index, line in enumerate(block.get("lines", [])):
            direction_raw = line.get("dir", (1.0, 0.0))
            direction = (float(direction_raw[0]), float(direction_raw[1]))
            line_runs: list[RunSnapshot] = []
            for span_index, span in enumerate(line.get("spans", [])):
                text = span_text(span)
                if not text:
                    continue
                origin_raw = span.get("origin", (span["bbox"][0], span["bbox"][3]))
                snapshot = RunSnapshot(
                    alpha=int(span.get("alpha", 255)),
                    ascender=float(span.get("ascender", 1.0)),
                    bbox=pymupdf.Rect(span["bbox"]),
                    block_index=block_index,
                    color=int(span.get("color", 0)),
                    descender=float(span.get("descender", 0.0)),
                    direction=direction,
                    flags=int(span.get("flags", 0)),
                    font=str(span.get("font", "")),
                    id=f"p{page_index}:b{block_index}:l{line_index}:s{span_index}",
                    line_index=line_index,
                    origin=pymupdf.Point(float(origin_raw[0]), float(origin_raw[1])),
                    page_index=page_index,
                    size=float(span.get("size", 0.0)),
                    span_index=span_index,
                    text=text,
                    wmode=int(line.get("wmode", 0)),
                )
                runs.append(snapshot)
                line_runs.append(snapshot)
            if not line_runs:
                continue
            first = line_runs[0]
            lines.append(
                LineSnapshot(
                    bbox=union_rect(run.bbox for run in line_runs),
                    block_index=block_index,
                    direction=direction,
                    flags=tuple(run.flags for run in line_runs),
                    font_size=statistics.median(run.size for run in line_runs),
                    id=f"p{page_index}:b{block_index}:l{line_index}",
                    line_index=line_index,
                    origin=first.origin,
                    page_index=page_index,
                    run_ids=tuple(run.id for run in line_runs),
                    text="".join(run.text for run in line_runs),
                    wmode=int(line.get("wmode", 0)),
                )
            )
    return runs, lines


def build_document_model(
    document: pymupdf.Document,
    document_description: dict[str, Any],
    *,
    contract_version: str,
    page_indexes: list[int] | None = None,
) -> dict[str, Any]:
    indexes = list(range(document.page_count)) if page_indexes is None else sorted(set(page_indexes))
    for page_index in indexes:
        if page_index < 0 or page_index >= document.page_count:
            message = f"Page {page_index + 1} is outside this {document.page_count}-page document"
            raise ValueError(message)
    model: dict[str, Any] = {
        "contractVersion": contract_version,
        "document": document_description,
        "lines": [],
        "objects": [],
        "paragraphs": [],
        "regions": [],
        "textRuns": [],
        "warnings": [],
    }
    for page_index in indexes:
        page = document[page_index]
        runs, lines = collect_page_runs(page, page_index)
        columns = infer_columns(page, lines)
        traces = page.get_texttrace()
        forms = _form_objects(page, page_index)
        text_object_ids: list[str] = []
        for run in runs:
            object_id = f"object:{run.id}"
            text_object_ids.append(object_id)
            trace = _nearest_trace(run, traces)
            containers = _containing_form_xrefs(run.bbox, forms, page.rect.height)
            source: dict[str, Any] = {}
            if trace is not None:
                source["contentSequence"] = int(trace["seqno"])
            if containers:
                source["containerXrefs"] = containers
            model["objects"].append(
                {
                    "bounds": contract_rect(page.rect.height, run.bbox),
                    "confidence": 0.99,
                    "editability": "direct",
                    "id": object_id,
                    "kind": "text",
                    "pageIndex": page_index,
                    **({"source": source} if source else {}),
                }
            )
            model["textRuns"].append(run.contract(page.rect.height))
        model["objects"].extend(forms)
        model["objects"].extend(_image_objects(page, page_index))
        model["objects"].extend(_path_objects(page, page_index))
        model["lines"].extend(_contract_lines(page, lines))
        header_id, body_id, footer_id = _regions(page, page_index, runs, text_object_ids, model["regions"])
        column_ids = _column_regions(
            page,
            page_index,
            columns,
            runs,
            text_object_ids,
            body_id,
            model["regions"],
        )
        model["paragraphs"].extend(
            _paragraphs(
                page,
                lines,
                runs,
                header_id=header_id,
                body_id=body_id,
                columns=tuple(zip(columns, column_ids, strict=True)),
                footer_id=footer_id,
            )
        )
        outline_candidates = _outline_candidates(page, [run.bbox for run in runs])
        for candidate_index, candidate in enumerate(outline_candidates):
            object_id = f"p{page_index}:outline-candidate:{candidate_index}"
            model["objects"].append(
                {
                    "bounds": contract_rect(page.rect.height, candidate),
                    "confidence": 0.72,
                    "editability": "reconstruct",
                    "id": object_id,
                    "kind": "path",
                    "pageIndex": page_index,
                }
            )
            model["warnings"].append(
                {
                    "code": "outline_text_candidate",
                    "details": {"pathCountMinimum": OUTLINE_MIN_PATHS},
                    "message": (
                        "Aligned glyph-sized vector paths may represent outlined text; reconstruction is required."
                    ),
                    "objectId": object_id,
                    "pageIndex": page_index,
                    "severity": "warning",
                }
            )
    return model


def contract_rect(page_height: float, bbox: pymupdf.Rect | tuple[float, ...] | list[float]) -> dict[str, float]:
    rect = pymupdf.Rect(bbox)
    return {
        "bottom": page_height - rect.y1,
        "left": rect.x0,
        "right": rect.x1,
        "top": page_height - rect.y0,
    }


def page_rect(page_height: float, value: dict[str, float]) -> pymupdf.Rect:
    return pymupdf.Rect(
        float(value["left"]),
        page_height - float(value["top"]),
        float(value["right"]),
        page_height - float(value["bottom"]),
    )


def color(value: int, alpha: int = 255) -> dict[str, int]:
    return {
        "alpha": alpha,
        "blue": value & 255,
        "green": (value >> 8) & 255,
        "red": (value >> 16) & 255,
    }


def span_text(span: dict[str, Any]) -> str:
    chars = span.get("chars")
    if isinstance(chars, list):
        return "".join(str(character.get("c", "")) for character in chars if isinstance(character, dict))
    return str(span.get("text", ""))


def union_rect(rectangles: Any) -> pymupdf.Rect:  # noqa: ANN401 - accepts any one-pass rectangle iterable.
    iterator = iter(rectangles)
    try:
        result = pymupdf.Rect(next(iterator))
    except StopIteration:
        return pymupdf.Rect()
    for rectangle in iterator:
        result.include_rect(rectangle)
    return result


def infer_columns(page: pymupdf.Page, lines: list[LineSnapshot]) -> list[ColumnSnapshot]:
    body_top = page.rect.height * BODY_TOP_RATIO
    body_bottom = page.rect.height * BODY_BOTTOM_RATIO
    body_lines = [
        line
        for line in lines
        if line.wmode == 0
        and _axis_aligned(line.direction)
        and (line.bbox.y0 + line.bbox.y1) / 2 >= body_top
        and (line.bbox.y0 + line.bbox.y1) / 2 < body_bottom
    ]
    if not body_lines:
        return []
    body_right = _body_right(page, body_lines)
    candidates = [
        line
        for line in body_lines
        if line.text.strip() not in BULLET_MARKERS
        and not (
            line.bbox.x0 > page.rect.width * 0.6
            and line.bbox.width < page.rect.width * 0.35
            and abs(line.bbox.x1 - body_right) <= LINE_ALIGNMENT_TOLERANCE * 2
        )
    ]
    if not candidates:
        candidates = body_lines
    start_groups: list[list[LineSnapshot]] = []
    for line in sorted(candidates, key=lambda item: item.bbox.x0):
        group = next(
            (
                item
                for item in start_groups
                if abs(line.bbox.x0 - statistics.median(member.bbox.x0 for member in item)) <= COLUMN_START_TOLERANCE
            ),
            None,
        )
        if group is None:
            start_groups.append([line])
        else:
            group.append(line)
    start_groups.sort(key=lambda group: statistics.median(line.bbox.x0 for line in group))
    centers = [statistics.median(line.bbox.x0 for line in group) for group in start_groups]
    split_indexes = [
        index
        for index in range(len(centers) - 1)
        if centers[index + 1] - centers[index] >= page.rect.width * COLUMN_GAP_MIN_RATIO
        and sum(len(group) for group in start_groups[: index + 1]) >= COLUMN_MIN_LINES
        and sum(len(group) for group in start_groups[index + 1 :]) >= COLUMN_MIN_LINES
    ]
    if not split_indexes:
        bounds = union_rect(line.bbox for line in body_lines)
        return [
            ColumnSnapshot(
                bounds=pymupdf.Rect(bounds.x0, bounds.y0, body_right, bounds.y1),
                confidence=0.9,
                index=0,
                line_ids=tuple(line.id for line in body_lines),
            )
        ]

    grouped_starts: list[list[list[LineSnapshot]]] = []
    group_start = 0
    for split_index in split_indexes:
        grouped_starts.append(start_groups[group_start : split_index + 1])
        group_start = split_index + 1
    grouped_starts.append(start_groups[group_start:])
    column_starts = [statistics.median(line.bbox.x0 for group in groups for line in group) for groups in grouped_starts]
    assignments: list[list[LineSnapshot]] = [[] for _value in column_starts]
    for line in body_lines:
        column_index = min(range(len(column_starts)), key=lambda index: abs(line.bbox.x0 - column_starts[index]))
        assignments[column_index].append(line)
    columns: list[ColumnSnapshot] = []
    for column_index, members in enumerate(assignments):
        if not members:
            continue
        content_bounds = union_rect(line.bbox for line in members)
        right = (
            column_starts[column_index + 1] - COLUMN_GUTTER_POINTS
            if column_index + 1 < len(column_starts)
            else body_right
        )
        columns.append(
            ColumnSnapshot(
                bounds=pymupdf.Rect(
                    min(content_bounds.x0, column_starts[column_index]),
                    content_bounds.y0,
                    right,
                    content_bounds.y1,
                ),
                confidence=0.94,
                index=column_index,
                line_ids=tuple(line.id for line in members),
            )
        )
    return columns


def _contract_lines(page: pymupdf.Page, lines: list[LineSnapshot]) -> list[dict[str, Any]]:
    body_right = _body_right(page, lines)
    return [
        {
            "alignment": _alignment(page, line, body_right),
            "baseline": {"x": line.origin.x, "y": page.rect.height - line.origin.y},
            "bounds": contract_rect(page.rect.height, line.bbox),
            "confidence": 0.98 if line.wmode == 0 and _axis_aligned(line.direction) else 0.9,
            "direction": _direction(line.text, line.wmode),
            "id": line.id,
            "pageIndex": line.page_index,
            "runIds": list(line.run_ids),
            "text": line.text,
            "writingMode": _writing_mode(line),
        }
        for line in lines
    ]


def _paragraphs(
    page: pymupdf.Page,
    lines: list[LineSnapshot],
    runs: list[RunSnapshot],
    *,
    body_id: str,
    columns: tuple[tuple[ColumnSnapshot, str], ...],
    footer_id: str,
    header_id: str,
) -> list[dict[str, Any]]:
    if not lines:
        return []
    run_by_id = {run.id: run for run in runs}
    consumed: set[str] = set()
    groups: list[tuple[list[LineSnapshot], str, float]] = []
    markers = sorted(
        (line for line in lines if line.text.strip() in BULLET_MARKERS),
        key=lambda line: (line.bbox.y0, line.bbox.x0),
    )
    for marker_index, marker in enumerate(markers):
        body_line = min(
            (
                line
                for line in lines
                if line.id not in consumed
                and line.bbox.x0 >= marker.bbox.x1 - LINE_ALIGNMENT_TOLERANCE
                and abs(line.origin.y - marker.origin.y) <= BASELINE_TOLERANCE
                and line.id != marker.id
            ),
            key=lambda line: line.bbox.x0,
            default=None,
        )
        if body_line is None:
            continue
        next_baseline = (
            markers[marker_index + 1].origin.y - BASELINE_TOLERANCE if marker_index + 1 < len(markers) else math.inf
        )
        body_lines = [
            line
            for line in lines
            if line.block_index == body_line.block_index
            and marker.origin.y - BASELINE_TOLERANCE <= line.origin.y < next_baseline
        ]
        group = [marker, *body_lines]
        consumed.update(line.id for line in group)
        groups.append((group, "list-item", 0.94))

    for block_index in sorted({line.block_index for line in lines}):
        available = sorted(
            (line for line in lines if line.block_index == block_index and line.id not in consumed),
            key=lambda line: (line.origin.y, line.bbox.x0),
        )
        current: list[LineSnapshot] = []
        for line in available:
            if not current or _same_paragraph(current[-1], line):
                current.append(line)
                continue
            groups.append((current, _paragraph_kind(current, run_by_id), 0.82))
            current = [line]
        if current:
            groups.append((current, _paragraph_kind(current, run_by_id), 0.82))

    body_right = _body_right(page, lines)
    paragraphs: list[dict[str, Any]] = []
    for paragraph_index, (group, kind, confidence) in enumerate(
        sorted(groups, key=lambda item: (min(line.bbox.y0 for line in item[0]), min(line.bbox.x0 for line in item[0])))
    ):
        bounds = union_rect(line.bbox for line in group)
        region_id = (
            header_id
            if bounds.y1 <= page.rect.height * BODY_TOP_RATIO
            else footer_id
            if bounds.y0 >= page.rect.height * BODY_BOTTOM_RATIO
            else _paragraph_column_id(group[0], columns, body_id)
        )
        paragraphs.append(
            {
                "alignment": _alignment(page, group[0], body_right),
                "bounds": contract_rect(page.rect.height, bounds),
                "confidence": confidence,
                "direction": _direction(" ".join(line.text for line in group), group[0].wmode),
                "id": f"p{group[0].page_index}:paragraph:{paragraph_index}",
                "kind": kind,
                "lineIds": [line.id for line in group],
                "pageIndex": group[0].page_index,
                "regionId": region_id,
                "text": "\n".join(line.text for line in group),
            }
        )
    return paragraphs


def _same_paragraph(previous: LineSnapshot, current: LineSnapshot) -> bool:
    if previous.flags != current.flags:
        return False
    gap = current.origin.y - previous.origin.y
    return 0 < gap <= max(previous.font_size, current.font_size) * 1.3


def _paragraph_kind(group: list[LineSnapshot], runs: dict[str, RunSnapshot]) -> str:
    text = " ".join(line.text for line in group).strip()
    letters = [character for character in text if character.isalpha()]
    uppercase_ratio = sum(character.isupper() for character in letters) / max(len(letters), 1)
    bold = any(runs[run_id].flags & pymupdf.TEXT_FONT_BOLD for line in group for run_id in line.run_ids)
    if uppercase_ratio > HEADING_UPPERCASE_RATIO or bold:
        return "heading"
    if all(any(character.isdigit() for character in line.text) for line in group) and group[0].bbox.x0 > LABEL_LEFT_MIN:
        return "label"
    return "body"


def _regions(
    page: pymupdf.Page,
    page_index: int,
    runs: list[RunSnapshot],
    object_ids: list[str],
    destination: list[dict[str, Any]],
) -> tuple[str, str, str]:
    header_id = f"p{page_index}:region:header"
    body_id = f"p{page_index}:region:body"
    footer_id = f"p{page_index}:region:footer"
    indexed = list(zip(runs, object_ids, strict=True))
    bands = (
        (header_id, "header", 0.0, page.rect.height * BODY_TOP_RATIO),
        (body_id, "body", page.rect.height * BODY_TOP_RATIO, page.rect.height * BODY_BOTTOM_RATIO),
        (footer_id, "footer", page.rect.height * BODY_BOTTOM_RATIO, page.rect.height),
    )
    for region_id, kind, top, bottom in bands:
        members = [(run, object_id) for run, object_id in indexed if top <= (run.bbox.y0 + run.bbox.y1) / 2 < bottom]
        bounds = (
            union_rect(run.bbox for run, _object_id in members)
            if members
            else pymupdf.Rect(0, top, page.rect.width, bottom)
        )
        destination.append(
            {
                "alignment": "left",
                "bounds": contract_rect(page.rect.height, bounds),
                "confidence": 0.8,
                "id": region_id,
                "kind": kind,
                "objectIds": [object_id for _run, object_id in members],
                "pageIndex": page_index,
            }
        )
    return header_id, body_id, footer_id


def _column_regions(
    page: pymupdf.Page,
    page_index: int,
    columns: list[ColumnSnapshot],
    runs: list[RunSnapshot],
    object_ids: list[str],
    body_id: str,
    destination: list[dict[str, Any]],
) -> list[str]:
    run_objects = list(zip(runs, object_ids, strict=True))
    column_ids: list[str] = []
    for column in columns:
        column_id = f"p{page_index}:region:column:{column.index}"
        column_ids.append(column_id)
        line_ids = set(column.line_ids)
        members = [
            (run, object_id)
            for run, object_id in run_objects
            if f"p{page_index}:b{run.block_index}:l{run.line_index}" in line_ids
        ]
        bounds = (
            pymupdf.Rect(
                column.bounds.x0,
                min(run.bbox.y0 for run, _object_id in members),
                column.bounds.x1,
                max(run.bbox.y1 for run, _object_id in members),
            )
            if members
            else column.bounds
        )
        destination.append(
            {
                "alignment": "left",
                "bounds": contract_rect(page.rect.height, bounds),
                "confidence": column.confidence,
                "id": column_id,
                "kind": "column",
                "objectIds": [object_id for _run, object_id in members],
                "pageIndex": page_index,
                "parentId": body_id,
            }
        )
    return column_ids


def _paragraph_column_id(
    line: LineSnapshot,
    columns: tuple[tuple[ColumnSnapshot, str], ...],
    body_id: str,
) -> str:
    return next((column_id for column, column_id in columns if line.id in column.line_ids), body_id)


def _form_objects(page: pymupdf.Page, page_index: int) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for form_index, entry in enumerate(page.get_xobjects()):
        if len(entry) < FORM_ENTRY_FIELD_COUNT:
            continue
        xref = int(entry[0])
        bounds = pymupdf.Rect(entry[3])
        objects.append(
            {
                "bounds": contract_rect(page.rect.height, bounds),
                "confidence": 1.0,
                "editability": "structural",
                "id": f"p{page_index}:form:{form_index}:xref:{xref}",
                "kind": "form",
                "pageIndex": page_index,
                "source": {"xref": xref},
            }
        )
    return objects


def _image_objects(page: pymupdf.Page, page_index: int) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for image_index, image in enumerate(page.get_images(full=True)):
        xref = int(image[0])
        for occurrence, bounds in enumerate(page.get_image_rects(xref)):
            objects.append(
                {
                    "bounds": contract_rect(page.rect.height, bounds),
                    "confidence": 1.0,
                    "editability": "structural",
                    "id": f"p{page_index}:image:{image_index}:{occurrence}:xref:{xref}",
                    "kind": "image",
                    "pageIndex": page_index,
                    "source": {"xref": xref},
                }
            )
    return objects


def _path_objects(page: pymupdf.Page, page_index: int) -> list[dict[str, Any]]:
    return [
        {
            "bounds": contract_rect(page.rect.height, drawing["rect"]),
            "confidence": 1.0,
            "editability": "structural",
            "id": f"p{page_index}:path:{path_index}",
            "kind": "path",
            "pageIndex": page_index,
            **({"source": {"contentSequence": int(drawing["seqno"])}} if drawing.get("seqno") is not None else {}),
        }
        for path_index, drawing in enumerate(page.get_drawings())
    ]


def _outline_candidates(  # noqa: C901 - conservative path grouping keeps every rejection test visible.
    page: pymupdf.Page,
    text_rects: list[pymupdf.Rect],
) -> list[pymupdf.Rect]:
    candidates = []
    for entry in page.get_bboxlog():
        if not str(entry[0]).endswith("path"):
            continue
        rect = pymupdf.Rect(entry[1])
        if not OUTLINE_MIN_HEIGHT <= rect.height <= OUTLINE_MAX_HEIGHT:
            continue
        if rect.width > rect.height * OUTLINE_MAX_ASPECT:
            continue
        if any(_intersection_ratio(rect, text_rect) > OUTLINE_TEXT_OVERLAP for text_rect in text_rects):
            continue
        candidates.append(rect)
    groups: list[list[pymupdf.Rect]] = []
    for rect in sorted(candidates, key=lambda value: (value.y0, value.x0)):
        center = (rect.y0 + rect.y1) / 2
        group = next(
            (
                value
                for value in groups
                if abs(center - statistics.median((item.y0 + item.y1) / 2 for item in value))
                <= max(2.0, statistics.median(item.height for item in value) * 0.25)
            ),
            None,
        )
        if group is None:
            groups.append([rect])
        else:
            group.append(rect)
    results: list[pymupdf.Rect] = []
    for group in groups:
        if len(group) < OUTLINE_MIN_PATHS:
            continue
        bounds = union_rect(group)
        if bounds.width > statistics.median(rect.height for rect in group) * 2:
            results.append(bounds)
    return results


def _nearest_trace(run: RunSnapshot, traces: list[dict[str, Any]]) -> dict[str, Any] | None:
    same_font = [trace for trace in traces if str(trace.get("font", "")) == run.font]
    if not same_font:
        return None
    return max(same_font, key=lambda trace: _intersection_ratio(run.bbox, pymupdf.Rect(trace["bbox"])))


def _containing_form_xrefs(
    bounds: pymupdf.Rect,
    forms: list[dict[str, Any]],
    page_height: float,
) -> list[int]:
    center = (bounds.tl + bounds.br) / 2
    return [int(form["source"]["xref"]) for form in forms if page_rect(page_height, form["bounds"]).contains(center)]


def _intersection_ratio(first: pymupdf.Rect, second: pymupdf.Rect) -> float:
    intersection = first & second
    return intersection.get_area() / max(first.get_area(), 1e-6)


def _alignment(page: pymupdf.Page, line: LineSnapshot, body_right: float) -> str:
    if abs(line.bbox.x1 - body_right) <= LINE_ALIGNMENT_TOLERANCE and line.bbox.x0 > page.rect.width / 2:
        return "right"
    center = (line.bbox.x0 + line.bbox.x1) / 2
    if abs(center - page.rect.width / 2) <= LINE_ALIGNMENT_TOLERANCE:
        return "center"
    return "left"


def _body_right(page: pymupdf.Page, lines: list[LineSnapshot]) -> float:
    if not lines:
        return page.rect.x1
    rights = sorted(line.bbox.x1 for line in lines)
    return rights[min(round(len(rights) * 0.95), len(rights) - 1)]


def _direction(text: str, wmode: int) -> str:
    if wmode == 1:
        return "ttb"
    for character in text:
        bidi = unicodedata.bidirectional(character)
        if bidi in {"R", "AL"}:
            return "rtl"
        if bidi == "L":
            return "ltr"
    return "unknown"


def _writing_mode(line: LineSnapshot) -> str:
    if line.wmode == 1:
        return "vertical"
    return "horizontal" if _axis_aligned(line.direction) else "rotated"


def _axis_aligned(direction: tuple[float, float]) -> bool:
    return abs(direction[0] - 1.0) <= DIRECTION_TOLERANCE and abs(direction[1]) <= DIRECTION_TOLERANCE
