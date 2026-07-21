from __future__ import annotations

import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pikepdf
import pymupdf

PDF_EXTENSION = ".pdf"
DEFAULT_BLANK_INK_FRACTION = 0.002
DEFAULT_BLANK_WHITE_LEVEL = 245
BLANK_RENDER_DPI = 36
MIN_OUTPUT_BYTES = 1024
MAX_CHANNEL_VALUE = 255
SAFE_NAME_PATTERN = re.compile(r"[^\w.-]+", re.UNICODE)

SplitStrategy = Literal["blank-pages", "bookmarks", "file-size", "ranges", "selected-pages"]
ResizeMode = Literal["fit", "stretch"]


@dataclass(frozen=True, slots=True)
class StructuralSource:
    document_id: str
    name: str
    pdf_bytes: bytes
    page_indexes: tuple[int, ...] | None = None


@dataclass(frozen=True, slots=True)
class StructuralOutput:
    name: str
    page_indexes: tuple[int, ...]
    pdf_bytes: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.pdf_bytes).hexdigest()


def merge_documents(sources: list[StructuralSource], *, output_name: str) -> tuple[dict[str, Any], bytes]:
    if sources == []:
        raise ValueError("Merge requires at least one source document")
    output, selected = _assemble_pdf(sources, wrap_source_bookmarks=len(sources) > 1)
    return (
        {
            "manifest": _manifest(
                "document.merge",
                sources,
                [
                    StructuralOutput(
                        name=_pdf_name(output_name), page_indexes=tuple(range(len(selected))), pdf_bytes=output
                    )
                ],
            ),
            "pageCount": len(selected),
            "sourceCount": len(sources),
        },
        output,
    )


def insert_document(
    target: StructuralSource,
    inserted: StructuralSource,
    *,
    destination_index: int,
) -> tuple[dict[str, Any], bytes]:
    target_count = _page_count(target.pdf_bytes)
    if not 0 <= destination_index <= target_count:
        message = f"Insert destination {destination_index + 1} is outside this {target_count}-page document"
        raise ValueError(message)
    target_indexes = tuple(range(target_count))
    inserted_indexes = _validated_page_indexes(inserted.pdf_bytes, inserted.page_indexes)
    sources = [
        StructuralSource(target.document_id, target.name, target.pdf_bytes, target_indexes[:destination_index]),
        StructuralSource(inserted.document_id, inserted.name, inserted.pdf_bytes, inserted_indexes),
        StructuralSource(target.document_id, target.name, target.pdf_bytes, target_indexes[destination_index:]),
    ]
    output, selected = _assemble_pdf([source for source in sources if source.page_indexes], wrap_source_bookmarks=False)
    return (
        {
            "destinationIndex": destination_index,
            "insertedPageCount": len(inserted_indexes),
            "manifest": _manifest("page.insert", [target, inserted], [StructuralOutput(target.name, selected, output)]),
            "pageCount": len(selected),
        },
        output,
    )


def rebuild_page_order(
    source: StructuralSource,
    page_indexes: tuple[int, ...],
    *,
    operation: str,
) -> tuple[dict[str, Any], bytes]:
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes, allow_duplicates=True)
    output, _selected = _assemble_pdf(
        [StructuralSource(source.document_id, source.name, source.pdf_bytes, selected)],
        wrap_source_bookmarks=False,
    )
    return (
        {
            "manifest": _manifest(operation, [source], [StructuralOutput(source.name, selected, output)]),
            "pageCount": len(selected),
            "pageIndexes": list(selected),
        },
        output,
    )


def crop_pages(
    source: StructuralSource,
    *,
    page_indexes: tuple[int, ...],
    rect: dict[str, float],
) -> tuple[dict[str, Any], bytes]:
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes)
    with pikepdf.open(io.BytesIO(source.pdf_bytes)) as document:
        for page_index in selected:
            page = document.pages[page_index]
            rotation = int(page.obj.get(pikepdf.Name.Rotate, 0)) % 360
            if rotation != 0:
                raise ValueError("Crop currently requires a page with normalized rotation")
            media_values = [float(value) for value in page.mediabox]
            media = (media_values[0], media_values[1], media_values[2], media_values[3])
            crop = (float(rect["left"]), float(rect["bottom"]), float(rect["right"]), float(rect["top"]))
            _require_valid_box(crop, media)
            page.obj[pikepdf.Name.CropBox] = pikepdf.Array(crop)
        output = _save_pikepdf(document)
    return (
        {
            "manifest": _manifest("page.crop", [source], [StructuralOutput(source.name, selected, output)]),
            "pageIndexes": list(selected),
            "rect": {key: float(rect[key]) for key in ("bottom", "left", "right", "top")},
        },
        output,
    )


def normalize_page_boxes(
    source: StructuralSource,
    *,
    page_indexes: tuple[int, ...],
    reference: Literal["crop", "media"],
) -> tuple[dict[str, Any], bytes]:
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes)
    with pikepdf.open(io.BytesIO(source.pdf_bytes)) as document:
        for page_index in selected:
            page = document.pages[page_index]
            box = tuple(float(value) for value in (page.cropbox if reference == "crop" else page.mediabox))
            if reference == "crop":
                page.obj[pikepdf.Name.MediaBox] = pikepdf.Array(box)
            for name in (pikepdf.Name.CropBox, pikepdf.Name.BleedBox, pikepdf.Name.TrimBox, pikepdf.Name.ArtBox):
                page.obj[name] = pikepdf.Array(box)
        output = _save_pikepdf(document)
    return (
        {
            "manifest": _manifest(
                "page.boxes.normalize",
                [source],
                [StructuralOutput(source.name, selected, output)],
            ),
            "pageIndexes": list(selected),
            "reference": reference,
        },
        output,
    )


def resize_pages(
    source: StructuralSource,
    *,
    height: float,
    mode: ResizeMode,
    page_indexes: tuple[int, ...],
    width: float,
) -> tuple[dict[str, Any], bytes]:
    if width <= 0 or height <= 0:
        raise ValueError("Resize width and height must be positive")
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes)
    targets = set(selected)

    def placement(page: pymupdf.Page) -> pymupdf.Rect:
        if mode == "stretch":
            return pymupdf.Rect(0, 0, width, height)
        scale = min(width / page.rect.width, height / page.rect.height)
        content_width = page.rect.width * scale
        content_height = page.rect.height * scale
        left = (width - content_width) / 2
        top = (height - content_height) / 2
        return pymupdf.Rect(left, top, left + content_width, top + content_height)

    output = _recompose_pages(source.pdf_bytes, targets, lambda page: (width, height, placement(page)), mode=mode)
    return (
        {
            "height": height,
            "manifest": _manifest("page.resize", [source], [StructuralOutput(source.name, selected, output)]),
            "mode": mode,
            "pageIndexes": list(selected),
            "width": width,
        },
        output,
    )


def add_page_margins(
    source: StructuralSource,
    *,
    bottom: float,
    left: float,
    page_indexes: tuple[int, ...],
    right: float,
    top: float,
) -> tuple[dict[str, Any], bytes]:
    margins = (top, right, bottom, left)
    if any(value < 0 for value in margins) or all(value == 0 for value in margins):
        raise ValueError("Margins must be nonnegative and at least one margin must be positive")
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes)
    targets = set(selected)

    def placement(page: pymupdf.Page) -> tuple[float, float, pymupdf.Rect]:
        width = page.rect.width + left + right
        height = page.rect.height + top + bottom
        return width, height, pymupdf.Rect(left, top, left + page.rect.width, top + page.rect.height)

    output = _recompose_pages(source.pdf_bytes, targets, placement, mode="fit")
    return (
        {
            "manifest": _manifest("page.margins.add", [source], [StructuralOutput(source.name, selected, output)]),
            "margins": {"bottom": bottom, "left": left, "right": right, "top": top},
            "pageIndexes": list(selected),
        },
        output,
    )


def extract_pages(source: StructuralSource, page_indexes: tuple[int, ...]) -> StructuralOutput:
    selected = _validated_page_indexes(source.pdf_bytes, page_indexes)
    output, _selected = _assemble_pdf(
        [StructuralSource(source.document_id, source.name, source.pdf_bytes, selected)],
        wrap_source_bookmarks=False,
    )
    label = _page_label(selected)
    return StructuralOutput(name=f"{_stem(source.name)}.{label}.pdf", page_indexes=selected, pdf_bytes=output)


def split_document(source: StructuralSource, *, options: dict[str, Any]) -> list[StructuralOutput]:
    strategy = str(options["strategy"])
    groups = _split_groups(source.pdf_bytes, strategy, options)
    outputs: list[StructuralOutput] = []
    for part_index, (page_indexes, label) in enumerate(groups, start=1):
        output, _selected = _assemble_pdf(
            [StructuralSource(source.document_id, source.name, source.pdf_bytes, page_indexes)],
            wrap_source_bookmarks=False,
        )
        safe_label = _safe_component(label or _page_label(page_indexes))
        name = f"{_stem(source.name)}.part-{part_index:03d}.{safe_label}.pdf"
        outputs.append(StructuralOutput(name=name, page_indexes=page_indexes, pdf_bytes=output))
    if outputs == []:
        raise ValueError("Split rules produced no documents")
    return outputs


def output_manifest(operation: str, source: StructuralSource, outputs: list[StructuralOutput]) -> dict[str, Any]:
    return _manifest(operation, [source], outputs)


def _assemble_pdf(
    sources: list[StructuralSource],
    *,
    wrap_source_bookmarks: bool,
) -> tuple[bytes, tuple[int, ...]]:
    selected_flat: list[int] = []
    outline_entries: list[tuple[int, str, int]] = []
    output_page_offset = 0
    with pikepdf.new() as output:
        first_source = True
        for source in sources:
            indexes = _validated_page_indexes(source.pdf_bytes, source.page_indexes, allow_duplicates=True)
            if indexes == ():
                continue
            with pikepdf.open(io.BytesIO(source.pdf_bytes)) as opened:
                if first_source:
                    _copy_docinfo(opened, output)
                    first_source = False
                for page_index in indexes:
                    output.pages.append(opened.pages[page_index])
            source_toc = _selected_toc(source.pdf_bytes, indexes)
            if wrap_source_bookmarks:
                outline_entries.append((1, _stem(source.name), output_page_offset))
                outline_entries.extend(
                    (level + 1, title, output_page_offset + page_index) for level, title, page_index in source_toc
                )
            else:
                outline_entries.extend(
                    (level, title, output_page_offset + page_index) for level, title, page_index in source_toc
                )
            output_page_offset += len(indexes)
            selected_flat.extend(indexes)
        if len(output.pages) == 0:
            raise ValueError("The structural operation selected no pages")
        _write_outline(output, outline_entries)
        return _save_pikepdf(output), tuple(selected_flat)


def _recompose_pages(
    source_bytes: bytes,
    target_indexes: set[int],
    placement: Callable[[pymupdf.Page], tuple[float, float, pymupdf.Rect]],
    *,
    mode: ResizeMode,
) -> bytes:
    with pymupdf.open(stream=source_bytes, filetype="pdf") as source, pymupdf.open() as output:
        for page_index, source_page in enumerate(source):
            if page_index not in target_indexes:
                output.insert_pdf(source, from_page=page_index, to_page=page_index)
                continue
            _require_recomposable(source_page)
            width, height, target_rect = placement(source_page)
            target_page = output.new_page(width=width, height=height)
            target_page.show_pdf_page(
                target_rect,
                source,
                page_index,
                keep_proportion=mode == "fit",
            )
            _copy_links(source_page, target_page, target_rect)
        output.set_metadata(source.metadata)
        toc = source.get_toc(simple=True)
        if toc:
            output.set_toc(toc)
        return bytes(output.tobytes(garbage=4, deflate=True, no_new_id=True))


def _copy_links(source: pymupdf.Page, target: pymupdf.Page, target_rect: pymupdf.Rect) -> None:
    scale_x = target_rect.width / source.rect.width
    scale_y = target_rect.height / source.rect.height

    def point(value: pymupdf.Point) -> pymupdf.Point:
        return pymupdf.Point(target_rect.x0 + value.x * scale_x, target_rect.y0 + value.y * scale_y)

    def rect(value: pymupdf.Rect) -> pymupdf.Rect:
        top_left = point(value.top_left)
        bottom_right = point(value.bottom_right)
        return pymupdf.Rect(top_left, bottom_right)

    for link in source.get_links():
        copied = {key: value for key, value in link.items() if key not in {"from", "id", "xref"}}
        copied["from"] = rect(pymupdf.Rect(link["from"]))
        if isinstance(copied.get("to"), pymupdf.Point):
            copied["to"] = point(copied["to"])
        target.insert_link(copied)


def _require_recomposable(page: pymupdf.Page) -> None:
    if page.rotation % 360 != 0:
        raise ValueError("Resize and margin operations currently require normalized page rotation")
    if list(page.annots() or []):
        raise ValueError("Resize and margin operations require annotation movement before this page can be transformed")
    if list(page.widgets() or []):
        raise ValueError("Resize and margin operations require form-field movement before this page can be transformed")


def _split_groups(
    source_bytes: bytes,
    strategy: str,
    options: dict[str, Any],
) -> list[tuple[tuple[int, ...], str]]:
    if strategy == "ranges":
        return [
            (
                tuple(range(int(item["startPageIndex"]), int(item["endPageIndex"]) + 1)),
                str(item.get("name", "")),
            )
            for item in options["ranges"]
        ]
    if strategy == "selected-pages":
        return [
            (tuple(int(value) for value in item["pageIndexes"]), str(item.get("name", "")))
            for item in options["groups"]
        ]
    if strategy == "bookmarks":
        return _bookmark_groups(source_bytes, int(options.get("level", 1)))
    if strategy == "blank-pages":
        return _blank_groups(
            source_bytes,
            ink_fraction=float(options.get("maxInkFraction", DEFAULT_BLANK_INK_FRACTION)),
            keep_blank=bool(options.get("keepBlankPages", False)),
            white_level=int(options.get("whiteLevel", DEFAULT_BLANK_WHITE_LEVEL)),
        )
    if strategy == "file-size":
        max_bytes = int(options["maxBytes"])
        if max_bytes < MIN_OUTPUT_BYTES:
            message = f"Split maxBytes must be at least {MIN_OUTPUT_BYTES}"
            raise ValueError(message)
        return _size_groups(source_bytes, max_bytes)
    message = f"Unknown split strategy: {strategy!r}"
    raise ValueError(message)


def _bookmark_groups(source_bytes: bytes, level: int) -> list[tuple[tuple[int, ...], str]]:
    if level < 1:
        raise ValueError("Bookmark split level must be positive")
    with pymupdf.open(stream=source_bytes, filetype="pdf") as document:
        page_count = document.page_count
        boundaries = [
            (int(page_number) - 1, str(title))
            for entry_level, title, page_number, *_rest in document.get_toc(simple=True)
            if int(entry_level) == level and 1 <= int(page_number) <= page_count
        ]
    if boundaries == []:
        message = f"The PDF has no level-{level} page bookmarks"
        raise ValueError(message)
    boundaries = sorted(dict(boundaries).items())
    groups: list[tuple[tuple[int, ...], str]] = []
    if boundaries[0][0] > 0:
        groups.append((tuple(range(boundaries[0][0])), "front-matter"))
    for index, (start, title) in enumerate(boundaries):
        end = boundaries[index + 1][0] if index + 1 < len(boundaries) else page_count
        groups.append((tuple(range(start, end)), title))
    return groups


def _blank_groups(
    source_bytes: bytes,
    *,
    ink_fraction: float,
    keep_blank: bool,
    white_level: int,
) -> list[tuple[tuple[int, ...], str]]:
    if not 0 <= ink_fraction <= 1:
        raise ValueError("Blank-page maxInkFraction must be between zero and one")
    if not 0 <= white_level <= MAX_CHANNEL_VALUE:
        raise ValueError("Blank-page whiteLevel must be between zero and 255")
    groups: list[tuple[tuple[int, ...], str]] = []
    current: list[int] = []
    with pymupdf.open(stream=source_bytes, filetype="pdf") as document:
        for page_index, page in enumerate(document):
            if _is_blank(page, ink_fraction=ink_fraction, white_level=white_level):
                if keep_blank:
                    current.append(page_index)
                if current:
                    groups.append((tuple(current), ""))
                    current = []
                continue
            current.append(page_index)
    if current:
        groups.append((tuple(current), ""))
    return groups


def _is_blank(page: pymupdf.Page, *, ink_fraction: float, white_level: int) -> bool:
    if page.get_text().strip() or page.get_links() or list(page.annots() or []) or list(page.widgets() or []):
        return False
    pixmap = page.get_pixmap(dpi=BLANK_RENDER_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    pixels = np.frombuffer(pixmap.samples, dtype=np.uint8)
    return float(np.count_nonzero(pixels < white_level) / max(pixels.size, 1)) <= ink_fraction


def _size_groups(source_bytes: bytes, max_bytes: int) -> list[tuple[tuple[int, ...], str]]:
    page_count = _page_count(source_bytes)
    source = StructuralSource("size-probe", "document.pdf", source_bytes)
    groups: list[tuple[tuple[int, ...], str]] = []
    current: tuple[int, ...] = ()
    for page_index in range(page_count):
        candidate = (*current, page_index)
        candidate_output = extract_pages(source, candidate)
        if current and len(candidate_output.pdf_bytes) > max_bytes:
            groups.append((current, ""))
            current = (page_index,)
        else:
            current = candidate
    if current:
        groups.append((current, ""))
    return groups


def _validated_page_indexes(
    pdf_bytes: bytes,
    page_indexes: tuple[int, ...] | None,
    *,
    allow_duplicates: bool = False,
) -> tuple[int, ...]:
    page_count = _page_count(pdf_bytes)
    selected = tuple(range(page_count)) if page_indexes is None else tuple(page_indexes)
    if selected == ():
        return ()
    if any(isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < page_count for index in selected):
        message = f"Every page index must be within this {page_count}-page document"
        raise ValueError(message)
    if not allow_duplicates and len(set(selected)) != len(selected):
        raise ValueError("Page indexes must be unique for this operation")
    return selected


def _page_count(pdf_bytes: bytes) -> int:
    with pikepdf.open(io.BytesIO(pdf_bytes)) as document:
        return len(document.pages)


def _selected_toc(pdf_bytes: bytes, indexes: tuple[int, ...]) -> list[tuple[int, str, int]]:
    first_output_index: dict[int, int] = {}
    for output_index, source_index in enumerate(indexes):
        first_output_index.setdefault(source_index, output_index)
    selected: list[tuple[int, str, int]] = []
    previous_level = 0
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        for level, title, page_number, *_rest in document.get_toc(simple=True):
            output_index = first_output_index.get(int(page_number) - 1)
            if output_index is None:
                continue
            normalized_level = 1 if previous_level == 0 else min(int(level), previous_level + 1)
            selected.append((normalized_level, str(title), output_index))
            previous_level = normalized_level
    return selected


def _write_outline(document: pikepdf.Pdf, entries: list[tuple[int, str, int]]) -> None:
    if entries == []:
        return
    with document.open_outline() as outline:
        outline.root.clear()
        parents: list[list[pikepdf.OutlineItem]] = [outline.root]
        for level, title, page_index in entries:
            normalized_level = max(1, min(level, len(parents)))
            item = pikepdf.OutlineItem(title, page_index)
            parents[normalized_level - 1].append(item)
            parents = parents[:normalized_level]
            parents.append(item.children)


def _copy_docinfo(source: pikepdf.Pdf, target: pikepdf.Pdf) -> None:
    for key, value in source.docinfo.items():
        text = str(value)
        target.docinfo[key] = pikepdf.Name(text) if key == "/Trapped" and text.startswith("/") else pikepdf.String(text)


def _save_pikepdf(document: pikepdf.Pdf) -> bytes:
    stream = io.BytesIO()
    document.save(
        stream,
        compress_streams=False,
        deterministic_id=True,
        recompress_flate=False,
    )
    return stream.getvalue()


def _require_valid_box(box: tuple[float, float, float, float], media: tuple[float, float, float, float]) -> None:
    left, bottom, right, top = box
    media_left, media_bottom, media_right, media_top = media
    if right <= left or top <= bottom:
        raise ValueError("Page box right/top must be greater than left/bottom")
    if left < media_left or bottom < media_bottom or right > media_right or top > media_top:
        raise ValueError("Crop rectangle must stay inside the page media box")


def _manifest(
    operation: str,
    sources: list[StructuralSource],
    outputs: list[StructuralOutput],
) -> dict[str, Any]:
    return {
        "operation": operation,
        "outputs": [
            {
                "name": output.name,
                "pageIndexes": list(output.page_indexes),
                "sha256": output.sha256,
                "sizeBytes": len(output.pdf_bytes),
            }
            for output in outputs
        ],
        "sources": [
            {
                "documentId": source.document_id,
                "name": source.name,
                "pageIndexes": list(
                    _validated_page_indexes(source.pdf_bytes, source.page_indexes, allow_duplicates=True)
                ),
                "sha256": hashlib.sha256(source.pdf_bytes).hexdigest(),
                "sizeBytes": len(source.pdf_bytes),
            }
            for source in sources
        ],
    }


def _page_label(page_indexes: tuple[int, ...]) -> str:
    if len(page_indexes) == 1:
        return f"page-{page_indexes[0] + 1}"
    contiguous = all(right == left + 1 for left, right in pairwise(page_indexes))
    if contiguous:
        return f"pages-{page_indexes[0] + 1}-{page_indexes[-1] + 1}"
    return "pages-" + "_".join(str(index + 1) for index in page_indexes)


def _safe_component(value: str) -> str:
    cleaned = SAFE_NAME_PATTERN.sub("-", value.strip()).strip("-._")
    return cleaned[:80] or "pages"


def _stem(name: str) -> str:
    return _safe_component(Path(name).stem)


def _pdf_name(name: str) -> str:
    return name if name.lower().endswith(PDF_EXTENSION) else f"{name}{PDF_EXTENSION}"
