from __future__ import annotations

import hashlib
from difflib import SequenceMatcher
from typing import Any

import numpy as np
import pymupdf

STAMP_INDEXES = {
    "Approved": 0,
    "AsIs": 1,
    "Confidential": 2,
    "Departmental": 3,
    "Experimental": 4,
    "Expired": 5,
    "Final": 6,
    "ForComment": 7,
    "ForPublicRelease": 8,
    "NotApproved": 9,
    "NotForPublicRelease": 10,
    "Sold": 11,
    "TopSecret": 12,
    "Draft": 13,
}
ALIGNMENTS = {"left": 0, "center": 1, "right": 2}
METADATA_KEYS = {
    "author",
    "creationDate",
    "creator",
    "keywords",
    "modDate",
    "producer",
    "subject",
    "title",
    "trapped",
}


def add_annotation(  # noqa: C901 - annotation variants share one normalized result and metadata path.
    document: pymupdf.Document,
    *,
    page_index: int,
    annotation: dict[str, Any],
    attachment: bytes | None = None,
) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unrotated(page, "Annotation placement")
    kind = str(annotation["kind"])
    opacity = float(annotation.get("opacity", 1))
    if kind in {"highlight", "strikeout", "underline"}:
        quads = [_rect(page, value).quad for value in annotation["rects"]]
        method = {
            "highlight": page.add_highlight_annot,
            "strikeout": page.add_strikeout_annot,
            "underline": page.add_underline_annot,
        }[kind]
        created = method(quads)
        created.set_colors(stroke=_rgb(annotation.get("color"), (1, 1, 0)))
    elif kind == "free-text":
        created = page.add_freetext_annot(
            _rect(page, annotation["rect"]),
            str(annotation["text"]),
            align=ALIGNMENTS[str(annotation.get("align", "left"))],
            border_color=_optional_rgb(annotation.get("borderColor")),
            border_width=float(annotation.get("borderWidth", 0)),
            fill_color=_optional_rgb(annotation.get("fillColor")),
            fontsize=float(annotation.get("fontSize", 11)),
            opacity=opacity,
            rotate=int(annotation.get("rotate", 0)),
            text_color=_rgb(annotation.get("textColor"), (0, 0, 0)),
        )
    elif kind == "shape":
        rect = _rect(page, annotation["rect"])
        shape = str(annotation["shape"])
        if shape == "rectangle":
            created = page.add_rect_annot(rect)
        elif shape == "ellipse":
            created = page.add_circle_annot(rect)
        else:
            created = page.add_line_annot(rect.bottom_left, rect.top_right)
        created.set_colors(
            fill=_optional_rgb(annotation.get("fillColor")),
            stroke=_rgb(annotation.get("strokeColor"), (0, 0, 0)),
        )
        created.set_border(width=float(annotation.get("width", 1)))
    elif kind == "stamp":
        created = page.add_stamp_annot(
            _rect(page, annotation["rect"]),
            stamp=STAMP_INDEXES[str(annotation["stamp"])],
        )
    elif kind == "comment":
        created = page.add_text_annot(
            _point(page, annotation["point"]),
            str(annotation["text"]),
            icon=str(annotation.get("icon", "Note")),
        )
    elif kind == "attachment":
        if attachment is None:
            raise ValueError("Attachment annotation requires uploaded file bytes")
        created = page.add_file_annot(
            _point(page, annotation["point"]),
            attachment,
            str(annotation["fileName"]),
            desc=annotation.get("description"),
            icon=str(annotation.get("icon", "PushPin")),
        )
    else:
        message = f"Unsupported annotation kind: {kind}"
        raise ValueError(message)

    created.set_info(
        content=annotation.get("content"),
        subject=annotation.get("subject"),
        title=annotation.get("title"),
    )
    if kind != "free-text":
        created.set_opacity(opacity)
        created.update()
    return {
        "id": str(created.info.get("id", "")),
        "pageIndex": page_index,
        "type": str(created.type[1]),
        "xref": int(created.xref),
    }


def delete_annotation(document: pymupdf.Document, *, page_index: int, xref: int) -> dict[str, Any]:
    page = _page(document, page_index)
    annotation = next((item for item in page.annots() or [] if int(item.xref) == xref), None)
    if annotation is None:
        message = f"Page {page_index + 1} has no annotation with xref {xref}"
        raise ValueError(message)
    annotation_type = str(annotation.type[1])
    page.delete_annot(annotation)
    return {"pageIndex": page_index, "type": annotation_type, "xref": xref}


def add_link(document: pymupdf.Document, data: dict[str, Any]) -> dict[str, Any]:
    page_index = int(data["pageIndex"])
    page = _page(document, page_index)
    _require_unrotated(page, "Link placement")
    link: dict[str, Any] = {"from": _rect(page, data["rect"])}
    if data["kind"] == "uri":
        link.update({"kind": pymupdf.LINK_URI, "uri": str(data["uri"])})
    else:
        target_page_index = int(data["targetPageIndex"])
        target = _page(document, target_page_index)
        point = data.get("point", {"x": 0, "y": target.rect.height})
        link.update(
            {
                "kind": pymupdf.LINK_GOTO,
                "page": target_page_index,
                "to": _point(target, point),
            }
        )
    page.insert_link(link)
    page = document.reload_page(page)
    created = page.get_links()[-1]
    return {
        "kind": str(data["kind"]),
        "pageIndex": page_index,
        "xref": int(created.get("xref", 0)),
    }


def delete_link(document: pymupdf.Document, *, page_index: int, xref: int) -> dict[str, Any]:
    page = _page(document, page_index)
    link = next((item for item in page.get_links() if int(item.get("xref", 0)) == xref), None)
    if link is None:
        message = f"Page {page_index + 1} has no link with xref {xref}"
        raise ValueError(message)
    page.delete_link(link)
    return {"pageIndex": page_index, "xref": xref}


def insert_image(
    document: pymupdf.Document,
    *,
    asset: bytes,
    keep_proportion: bool,
    page_index: int,
    rect: dict[str, float],
    rotate: int,
) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unrotated(page, "Image placement")
    xref = page.insert_image(
        _rect(page, rect),
        keep_proportion=keep_proportion,
        rotate=rotate,
        stream=asset,
    )
    return {"pageIndex": page_index, "xref": int(xref)}


def replace_image(
    document: pymupdf.Document,
    *,
    asset: bytes,
    page_index: int,
    xref: int,
) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unique_image_occurrence(document, page_index=page_index, xref=xref)
    page.replace_image(xref, stream=asset)
    return {"pageIndex": page_index, "xref": xref}


def transform_image(
    document: pymupdf.Document,
    *,
    keep_proportion: bool,
    page_index: int,
    rect: dict[str, float],
    rotate: int,
    xref: int,
) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unrotated(page, "Image transformation")
    _require_unique_image_occurrence(document, page_index=page_index, xref=xref)
    extracted = document.extract_image(xref)
    image = extracted.get("image")
    if not image:
        message = f"Image xref {xref} has no extractable bytes"
        raise ValueError(message)
    page.delete_image(xref)
    new_xref = page.insert_image(
        _rect(page, rect),
        keep_proportion=keep_proportion,
        rotate=rotate,
        stream=image,
    )
    return {"newXref": int(new_xref), "pageIndex": page_index, "previousXref": xref}


def delete_image(document: pymupdf.Document, *, page_index: int, xref: int) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unique_image_occurrence(document, page_index=page_index, xref=xref)
    page.delete_image(xref)
    return {"pageIndex": page_index, "xref": xref}


def update_metadata(document: pymupdf.Document, fields: dict[str, str | None]) -> dict[str, Any]:
    unknown = set(fields) - METADATA_KEYS
    if unknown:
        message = f"Unsupported metadata fields: {', '.join(sorted(unknown))}"
        raise ValueError(message)
    current = {key: str((document.metadata or {}).get(key, "") or "") for key in METADATA_KEYS}
    current.update({key: "" if value is None else str(value) for key, value in fields.items()})
    document.set_metadata(current)
    return {"metadata": current}


def set_outline(document: pymupdf.Document, items: list[dict[str, Any]]) -> dict[str, Any]:
    previous_level = 0
    toc: list[list[Any]] = []
    for index, item in enumerate(items):
        level = int(item["level"])
        page_index = int(item["pageIndex"])
        page = _page(document, page_index)
        if index == 0 and level != 1:
            raise ValueError("The first bookmark must use level 1")
        if level > previous_level + 1:
            raise ValueError("Bookmark levels may increase by only one level at a time")
        entry: list[Any] = [level, str(item["title"]), page_index + 1]
        if item.get("point") is not None:
            entry.append(
                {
                    "kind": pymupdf.LINK_GOTO,
                    "page": page_index,
                    "to": _point(page, item["point"]),
                    "zoom": 0.0,
                }
            )
        toc.append(entry)
        previous_level = level
    document.set_toc(toc)
    return {"itemCount": len(toc), "items": items}


def add_header_footer(
    document: pymupdf.Document,
    *,
    align: str,
    color: dict[str, int] | None,
    font_size: float,
    margin: float,
    page_indexes: list[int],
    position: str,
    text: str,
) -> dict[str, Any]:
    _require_page_indexes(document, page_indexes)
    for page_index in page_indexes:
        page = document[page_index]
        _require_unrotated(page, "Header and footer placement")
        rendered = _format_repeated_text(text, page_index=page_index, page_count=document.page_count)
        rect = _repeated_text_rect(page, position=position, margin=margin, font_size=font_size)
        remaining = page.insert_textbox(
            rect,
            rendered,
            align=ALIGNMENTS[align],
            color=_rgb(color, (0, 0, 0)),
            fill_opacity=_alpha(color),
            fontname="helv",
            fontsize=font_size,
            overlay=True,
        )
        if remaining < 0:
            message = f"{position.title()} text does not fit on page {page_index + 1}"
            raise ValueError(message)
    return {"pageIndexes": page_indexes, "position": position, "text": text}


def add_page_numbers(
    document: pymupdf.Document,
    *,
    align: str,
    color: dict[str, int] | None,
    font_size: float,
    format_text: str,
    margin: float,
    page_indexes: list[int],
    position: str,
    start_at: int,
) -> dict[str, Any]:
    _require_page_indexes(document, page_indexes)
    vertical, horizontal = position.split("-", maxsplit=1)
    for offset, page_index in enumerate(page_indexes):
        page = document[page_index]
        _require_unrotated(page, "Page-number placement")
        text = format_text.replace("{page}", str(start_at + offset)).replace("{pages}", str(len(page_indexes)))
        rect = _repeated_text_rect(
            page, position="header" if vertical == "top" else "footer", margin=margin, font_size=font_size
        )
        remaining = page.insert_textbox(
            rect,
            text,
            align=ALIGNMENTS[horizontal if align == "center" else align],
            color=_rgb(color, (0, 0, 0)),
            fill_opacity=_alpha(color),
            fontname="helv",
            fontsize=font_size,
            overlay=True,
        )
        if remaining < 0:
            message = f"Page number does not fit on page {page_index + 1}"
            raise ValueError(message)
    return {"format": format_text, "pageIndexes": page_indexes, "position": position, "startAt": start_at}


def add_watermark(
    document: pymupdf.Document,
    *,
    color: dict[str, int] | None,
    font_size: float,
    opacity: float,
    page_indexes: list[int],
    rotation: float,
    text: str,
) -> dict[str, Any]:
    _require_page_indexes(document, page_indexes)
    for page_index in page_indexes:
        page = document[page_index]
        _require_unrotated(page, "Watermark placement")
        width = pymupdf.get_text_length(text, fontname="helv", fontsize=font_size)
        center = page.rect.tl + (page.rect.br - page.rect.tl) * 0.5
        origin = pymupdf.Point(center.x - width / 2, center.y + font_size / 3)
        page.insert_text(
            origin,
            text,
            color=_rgb(color, (0.5, 0.5, 0.5)),
            fill_opacity=opacity * _alpha(color),
            fontname="helv",
            fontsize=font_size,
            morph=(center, pymupdf.Matrix(1, 1).prerotate(rotation)),
            overlay=True,
        )
    return {"pageIndexes": page_indexes, "rotation": rotation, "text": text}


def apply_redactions(
    document: pymupdf.Document,
    *,
    expected_text: str | None,
    fill_color: dict[str, int] | None,
    page_index: int,
    rects: list[dict[str, float]],
) -> dict[str, Any]:
    page = _page(document, page_index)
    _require_unrotated(page, "Redaction")
    before_text = page.get_text()
    if expected_text is not None and expected_text not in before_text:
        raise ValueError("The expected redaction text is not present on the selected page")
    fill = _rgb(fill_color, (0, 0, 0))
    for value in rects:
        page.add_redact_annot(_rect(page, value), fill=fill, cross_out=False)
    if not page.apply_redactions(images=2, graphics=2, text=0):
        raise RuntimeError("The PDF library did not apply the redaction annotations")
    return {
        "expectedText": expected_text,
        "pageIndex": page_index,
        "rectCount": len(rects),
    }


def verify_redaction(
    pdf_bytes: bytes,
    expected_text: str | None,
    *,
    password: str | None = None,
) -> dict[str, bool]:
    if expected_text is None:
        return {"contentStreamsClear": True, "extractedTextClear": True, "rawBytesClear": True}
    encoded_values = {
        expected_text.encode("utf-8"),
        expected_text.encode("utf-16-be"),
        expected_text.encode("utf-16-le"),
    }
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        if document.needs_pass and document.authenticate(password or "") <= 0:
            raise ValueError("Redaction verification could not authenticate the encrypted PDF")
        extracted_text_clear = expected_text not in "\n".join(page.get_text() for page in document)
        stream_values: list[bytes] = []
        for xref in range(1, document.xref_length()):
            if document.xref_is_stream(xref):
                stream_values.append(document.xref_stream(xref) or b"")
            stream_values.append(document.xref_object(xref, compressed=False).encode(errors="ignore"))
    return {
        "contentStreamsClear": all(encoded not in stream for encoded in encoded_values for stream in stream_values),
        "extractedTextClear": extracted_text_clear,
        "rawBytesClear": all(encoded not in pdf_bytes for encoded in encoded_values),
    }


def compare_documents(source: bytes, target: bytes, *, render_scale: float) -> dict[str, Any]:
    if render_scale <= 0:
        raise ValueError("Comparison render scale must be positive")
    with (
        pymupdf.open(stream=source, filetype="pdf") as source_document,
        pymupdf.open(stream=target, filetype="pdf") as target_document,
    ):
        page_results: list[dict[str, Any]] = []
        page_count = max(source_document.page_count, target_document.page_count)
        for page_index in range(page_count):
            if page_index >= source_document.page_count or page_index >= target_document.page_count:
                existing = (
                    source_document[page_index]
                    if page_index < source_document.page_count
                    else target_document[page_index]
                )
                pixmap = existing.get_pixmap(matrix=pymupdf.Matrix(render_scale, render_scale), alpha=False)
                page_results.append(
                    {
                        "changedPixelBounds": _full_contract_rect(existing),
                        "changedPixelCount": pixmap.width * pixmap.height,
                        "changedPixelRatio": 1,
                        "dimensionsMatch": False,
                        "pageIndex": page_index,
                        "textSimilarity": 0,
                    }
                )
                continue
            source_page = source_document[page_index]
            target_page = target_document[page_index]
            source_text = source_page.get_text()
            target_text = target_page.get_text()
            similarity = SequenceMatcher(a=source_text, b=target_text, autojunk=False).ratio()
            source_pixmap = source_page.get_pixmap(matrix=pymupdf.Matrix(render_scale, render_scale), alpha=False)
            target_pixmap = target_page.get_pixmap(matrix=pymupdf.Matrix(render_scale, render_scale), alpha=False)
            dimensions_match = (
                source_pixmap.width == target_pixmap.width and source_pixmap.height == target_pixmap.height
            )
            if not dimensions_match:
                changed_count = max(
                    source_pixmap.width * source_pixmap.height,
                    target_pixmap.width * target_pixmap.height,
                )
                changed_ratio = 1.0
                bounds = _full_contract_rect(source_page)
            else:
                source_pixels = np.frombuffer(source_pixmap.samples, dtype=np.uint8).reshape(
                    source_pixmap.height, source_pixmap.width, source_pixmap.n
                )
                target_pixels = np.frombuffer(target_pixmap.samples, dtype=np.uint8).reshape(
                    target_pixmap.height, target_pixmap.width, target_pixmap.n
                )
                changed = np.any(source_pixels != target_pixels, axis=2)
                changed_count = int(np.count_nonzero(changed))
                changed_ratio = changed_count / max(changed.size, 1)
                bounds = _changed_bounds(source_page, changed, render_scale)
            page_results.append(
                {
                    "changedPixelBounds": bounds,
                    "changedPixelCount": changed_count,
                    "changedPixelRatio": changed_ratio,
                    "dimensionsMatch": dimensions_match,
                    "pageIndex": page_index,
                    "textSimilarity": similarity,
                }
            )
        similarities = [float(page["textSimilarity"]) for page in page_results]
        return {
            "pages": page_results,
            "source": {"pageCount": source_document.page_count, "sha256": hashlib.sha256(source).hexdigest()},
            "summary": {
                "changedPages": sum(
                    page["changedPixelRatio"] > 0 or page["textSimilarity"] < 1 for page in page_results
                ),
                "meanTextSimilarity": sum(similarities) / max(len(similarities), 1),
                "pageCountDelta": target_document.page_count - source_document.page_count,
            },
            "target": {"pageCount": target_document.page_count, "sha256": hashlib.sha256(target).hexdigest()},
        }


def _page(document: pymupdf.Document, page_index: int) -> pymupdf.Page:
    if not 0 <= page_index < document.page_count:
        message = f"Page {page_index + 1} is outside this {document.page_count}-page document"
        raise ValueError(message)
    return document[page_index]


def _require_unrotated(page: pymupdf.Page, operation: str) -> None:
    if page.rotation % 360 != 0:
        message = f"{operation} currently requires normalized page rotation"
        raise ValueError(message)


def _rect(page: pymupdf.Page, value: dict[str, float]) -> pymupdf.Rect:
    rect = pymupdf.Rect(
        float(value["left"]),
        page.rect.height - float(value["top"]),
        float(value["right"]),
        page.rect.height - float(value["bottom"]),
    )
    if rect.is_empty or rect.is_infinite or not page.rect.contains(rect):
        raise ValueError("The requested rectangle must have positive area inside the page")
    return rect


def _point(page: pymupdf.Page, value: dict[str, float]) -> pymupdf.Point:
    point = pymupdf.Point(float(value["x"]), page.rect.height - float(value["y"]))
    if point not in page.rect:
        raise ValueError("The requested point must be inside the page")
    return point


def _rgb(value: dict[str, int] | None, default: tuple[float, float, float]) -> tuple[float, float, float]:
    if value is None:
        return default
    return (float(value["red"]) / 255, float(value["green"]) / 255, float(value["blue"]) / 255)


def _optional_rgb(value: dict[str, int] | None) -> tuple[float, float, float] | None:
    return None if value is None else _rgb(value, (0, 0, 0))


def _alpha(value: dict[str, int] | None) -> float:
    return 1 if value is None else float(value["alpha"]) / 255


def _image_occurrences(document: pymupdf.Document, xref: int) -> list[tuple[int, dict[str, Any]]]:
    occurrences: list[tuple[int, dict[str, Any]]] = []
    for page_index in range(document.page_count):
        page = document.load_page(page_index)
        occurrences.extend(
            (page_index, info)
            for info in page.get_image_info(xrefs=True)
            if int(info.get("xref", 0)) == xref and not _is_deleted_image_placeholder(info)
        )
    return occurrences


def _is_deleted_image_placeholder(image: dict[str, Any]) -> bool:
    return int(image.get("width", 0)) == 1 and int(image.get("height", 0)) == 1 and bool(image.get("has-mask"))


def _require_unique_image_occurrence(document: pymupdf.Document, *, page_index: int, xref: int) -> None:
    occurrences = _image_occurrences(document, xref)
    if occurrences == []:
        message = f"The PDF has no placed image with xref {xref}"
        raise ValueError(message)
    if len(occurrences) != 1 or occurrences[0][0] != page_index:
        raise ValueError("Image movement, replacement, and deletion require one unique page occurrence")


def _require_page_indexes(document: pymupdf.Document, page_indexes: list[int]) -> None:
    if page_indexes == [] or len(set(page_indexes)) != len(page_indexes):
        raise ValueError("Page selection must contain unique page indexes")
    for page_index in page_indexes:
        _page(document, page_index)


def _repeated_text_rect(
    page: pymupdf.Page,
    *,
    position: str,
    margin: float,
    font_size: float,
) -> pymupdf.Rect:
    band_height = max(font_size * 2.2, 22)
    if position == "header":
        return pymupdf.Rect(margin, margin, page.rect.width - margin, margin + band_height)
    return pymupdf.Rect(
        margin,
        page.rect.height - margin - band_height,
        page.rect.width - margin,
        page.rect.height - margin,
    )


def _format_repeated_text(value: str, *, page_index: int, page_count: int) -> str:
    return value.replace("{page}", str(page_index + 1)).replace("{pages}", str(page_count))


def _full_contract_rect(page: pymupdf.Page) -> dict[str, float]:
    return {"bottom": 0.0, "left": 0.0, "right": float(page.rect.width), "top": float(page.rect.height)}


def _changed_bounds(
    page: pymupdf.Page,
    changed: np.ndarray[Any, np.dtype[np.bool_]],
    render_scale: float,
) -> dict[str, float] | None:
    rows, columns = np.nonzero(changed)
    if rows.size == 0:
        return None
    left = float(columns.min()) / render_scale
    right = float(columns.max() + 1) / render_scale
    top_from_page = float(rows.min()) / render_scale
    bottom_from_page = float(rows.max() + 1) / render_scale
    return {
        "bottom": page.rect.height - bottom_from_page,
        "left": left,
        "right": right,
        "top": page.rect.height - top_from_page,
    }
