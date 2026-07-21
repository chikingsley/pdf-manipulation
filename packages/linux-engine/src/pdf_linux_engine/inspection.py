from __future__ import annotations

from collections import defaultdict
from typing import Any

import pymupdf

from pdf_linux_engine.accessibility import inspect_accessibility


def _rect(page_height: float, value: pymupdf.Rect) -> dict[str, float]:
    return {
        "bottom": page_height - float(value.y1),
        "left": float(value.x0),
        "right": float(value.x1),
        "top": page_height - float(value.y0),
    }


def _catalog_key(document: pymupdf.Document, name: str) -> dict[str, Any]:
    kind, value = document.xref_get_key(document.pdf_catalog(), name)
    return {"kind": kind, "present": kind not in {"null", "none"}, "value": value}


def _bookmark(entry: list[Any], document: pymupdf.Document) -> dict[str, Any]:
    level, title, page_number, *remainder = entry
    result: dict[str, Any] = {
        "level": int(level),
        "pageNumber": int(page_number),
        "title": str(title),
    }
    if remainder and isinstance(remainder[0], dict):
        destination = remainder[0]
        result["destination"] = {
            key: destination[key]
            for key in ("collapse", "kind", "page", "xref", "zoom")
            if key in destination and isinstance(destination[key], (bool, float, int, str))
        }
        point = destination.get("to")
        if point is not None and hasattr(point, "x") and hasattr(point, "y"):
            target_page = int(destination.get("page", page_number - 1))
            page_height = document[target_page].rect.height if 0 <= target_page < document.page_count else 0
            result["destination"]["point"] = {
                "x": float(point.x),
                "y": page_height - float(point.y),
            }
    return result


def inspect_document(  # noqa: C901, PLR0915
    document: pymupdf.Document,
    *,
    authentication: str = "none",
    encrypted: bool | None = None,
) -> dict[str, Any]:
    """Return a JSON-safe structural inventory from the active PDF revision."""
    catalog = {
        name: _catalog_key(document, name)
        for name in ("AcroForm", "MarkInfo", "Metadata", "Names", "Outlines", "StructTreeRoot")
    }
    fonts: dict[int, dict[str, Any]] = {}
    images: dict[int, dict[str, Any]] = {}
    font_pages: defaultdict[int, set[int]] = defaultdict(set)
    image_pages: defaultdict[int, set[int]] = defaultdict(set)
    image_occurrences: defaultdict[int, list[dict[str, Any]]] = defaultdict(list)
    inline_image_count = 0
    forms: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    links: list[dict[str, Any]] = []
    pages: list[dict[str, Any]] = []
    has_xfa = _has_xfa(document, catalog["AcroForm"])

    for page_index in range(document.page_count):
        page = document[page_index]
        page_fonts = page.get_fonts(full=True)
        page_image_resources = {int(image[0]): image for image in page.get_images(full=True)}
        page_image_infos = page.get_image_info(xrefs=True)
        page_annotations = list(page.annots() or [])
        page_widgets = list(page.widgets() or [])
        page_links = page.get_links()
        for font in page_fonts:
            xref = int(font[0])
            extension = str(font[1])
            font_pages[xref].add(page_index)
            fonts.setdefault(
                xref,
                {
                    "baseFont": str(font[3]),
                    "embedded": extension.lower() not in {"", "n/a", "none"},
                    "encoding": str(font[5]),
                    "extension": extension,
                    "name": str(font[4]),
                    "subset": "+" in str(font[3]),
                    "type": str(font[2]),
                    "xref": xref,
                },
            )
        visible_image_count = 0
        for image in page_image_infos:
            xref = int(image.get("xref", 0))
            if xref <= 0:
                inline_image_count += 1
                visible_image_count += 1
                continue
            if _is_deleted_image_placeholder(image):
                continue
            visible_image_count += 1
            resource = page_image_resources.get(xref)
            image_pages[xref].add(page_index)
            image_occurrences[xref].append(
                {
                    "pageIndex": page_index,
                    "rect": _rect(page.rect.height, pymupdf.Rect(image["bbox"])),
                }
            )
            images.setdefault(
                xref,
                {
                    "bitsPerComponent": int(image.get("bpc", 0)),
                    "colorSpace": str(image.get("cs-name", "")),
                    "filter": "" if resource is None else str(resource[8]),
                    "height": int(image["height"]),
                    "name": "" if resource is None else str(resource[7]),
                    "softMaskXref": 0 if resource is None else int(resource[1]),
                    "width": int(image["width"]),
                    "xref": xref,
                },
            )
        for annotation in page_annotations:
            annotation_type = annotation.type
            annotations.append(
                {
                    "content": str(annotation.info.get("content", "")),
                    "flags": int(annotation.flags),
                    "id": annotation.info.get("id", ""),
                    "opacity": 1.0 if annotation.opacity < 0 else float(annotation.opacity),
                    "pageIndex": page_index,
                    "rect": _rect(page.rect.height, annotation.rect),
                    "subject": str(annotation.info.get("subject", "")),
                    "title": str(annotation.info.get("title", "")),
                    "type": str(annotation_type[1]),
                    "typeCode": int(annotation_type[0]),
                    "xref": int(annotation.xref),
                }
            )
        links.extend(
            {
                "kind": int(link.get("kind", 0)),
                "pageIndex": page_index,
                "rect": _rect(page.rect.height, pymupdf.Rect(link["from"])),
                **(
                    {"targetPageIndex": int(link["page"])}
                    if isinstance(link.get("page"), int) and int(link["page"]) >= 0
                    else {}
                ),
                **({"uri": str(link["uri"])} if link.get("uri") else {}),
                "xref": int(link.get("xref", 0)),
            }
            for link in page_links
        )
        forms.extend(_form_field(widget, page_index, page.rect.height, has_xfa=has_xfa) for widget in page_widgets)
        pages.append(
            {
                "annotationCount": len(page_annotations),
                "boxes": {
                    "art": _rect(page.rect.height, page.artbox),
                    "bleed": _rect(page.rect.height, page.bleedbox),
                    "crop": _rect(page.rect.height, page.cropbox),
                    "media": _rect(page.rect.height, page.mediabox),
                    "trim": _rect(page.rect.height, page.trimbox),
                },
                "drawingCount": len(page.get_drawings()),
                "fontCount": len(page_fonts),
                "imageCount": visible_image_count,
                "index": page_index,
                "linkCount": len(page_links),
                "rotation": int(page.rotation),
                "widgetCount": len(page_widgets),
                "xref": int(page.xref),
            }
        )

    for xref, value in fonts.items():
        value["pageIndexes"] = sorted(font_pages[xref])
    for xref, value in images.items():
        value["pageIndexes"] = sorted(image_pages[xref])
        value["occurrences"] = image_occurrences[xref]
        value["editable"] = len(image_occurrences[xref]) == 1

    metadata = {key: value for key, value in (document.metadata or {}).items() if value not in {None, ""}}
    signature_fields = [field for field in forms if field["isSignature"]]
    signatures = [field for field in signature_fields if field["signed"]]
    accessibility, accessibility_warnings = inspect_accessibility(document)
    warnings: list[dict[str, Any]] = []
    if inline_image_count:
        warnings.append(
            {
                "code": "inline_images_read_only",
                "details": {"count": inline_image_count},
                "message": "Inline PDF images are visible but are not individually editable",
                "severity": "info",
            }
        )
    if has_xfa:
        warnings.append(
            {
                "code": "xfa_unsupported",
                "message": "XFA form content was detected and is inspect-only; AcroForm tools will not alter it",
                "severity": "warning",
            }
        )
    if signatures:
        warnings.append(
            {
                "code": "signed_document",
                "details": {"count": len(signatures)},
                "message": (
                    "This revision contains a digital signature; content changes require explicit invalidation consent"
                ),
                "severity": "warning",
            }
        )
    warnings.extend(accessibility_warnings)
    return {
        "accessibility": accessibility,
        "annotations": annotations,
        "bookmarks": [_bookmark(entry, document) for entry in document.get_toc(simple=False)],
        "catalog": catalog,
        "depth": "deep",
        "document": {
            "authentication": authentication,
            "encrypted": encrypted if encrypted is not None else bool(document.is_encrypted or document.needs_pass),
            "fastWebAccess": bool(document.is_fast_webaccess),
            "formFieldCount": len(forms),
            "format": metadata.get("format", "PDF"),
            "metadata": metadata,
            "needsPassword": bool(document.is_encrypted),
            "pageCount": int(document.page_count),
            "permissions": int(document.permissions),
            "producer": metadata.get("producer", ""),
            "signatureCount": len(signatures),
            "signatureFieldCount": len(signature_fields),
            "signatureFlags": int(document.get_sigflags()),
            "tagged": catalog["StructTreeRoot"]["present"],
            "versionCount": int(document.version_count),
            "xfa": has_xfa,
        },
        "fonts": sorted(fonts.values(), key=lambda item: item["xref"]),
        "forms": forms,
        "images": sorted(images.values(), key=lambda item: item["xref"]),
        "links": links,
        "pages": pages,
        "signatures": signatures,
        "warnings": warnings,
    }


def _form_field(
    widget: pymupdf.Widget,
    page_index: int,
    page_height: float,
    *,
    has_xfa: bool,
) -> dict[str, Any]:
    flags = int(widget.field_flags)
    field_type = int(widget.field_type)
    button_states = widget.button_states() or {}
    on_state = widget.on_state()
    scripts = (
        widget.script,
        widget.script_calc,
        widget.script_change,
        widget.script_format,
        widget.script_stroke,
    )
    is_signature = field_type == getattr(pymupdf, "PDF_WIDGET_TYPE_SIGNATURE", 6)
    value = widget.field_value
    is_password = bool(flags & pymupdf.PDF_TX_FIELD_IS_PASSWORD)
    widget_rect = widget.rect
    if widget_rect is None:
        raise ValueError("A form field is missing its page rectangle")
    return {
        "buttonStates": sorted({str(item) for items in button_states.values() if items for item in items}),
        "checked": bool(on_state is not None and value == on_state),
        "choiceValues": [str(item) for item in widget.choice_values or []],
        "cryptographicStatus": "not-verified" if is_signature and bool(widget.is_signed) else "not-signed",
        "editable": not has_xfa and not is_signature and not bool(flags & pymupdf.PDF_FIELD_IS_READ_ONLY),
        "fieldFlags": flags,
        "fieldLabel": str(widget.field_label or widget.field_name or ""),
        "fieldName": str(widget.field_name or ""),
        "fieldType": str(widget.field_type_string or "Unknown"),
        "fieldTypeCode": field_type,
        "hasJavaScript": any(bool(script) for script in scripts),
        "isSignature": is_signature,
        "maxLength": int(widget.text_maxlen or 0),
        "multiline": bool(flags & pymupdf.PDF_TX_FIELD_IS_MULTILINE),
        "noExport": bool(flags & pymupdf.PDF_FIELD_IS_NO_EXPORT),
        "onState": None if on_state is None else str(on_state),
        "pageIndex": page_index,
        "password": is_password,
        "readOnly": bool(flags & pymupdf.PDF_FIELD_IS_READ_ONLY),
        "rect": _rect(page_height, widget_rect),
        "required": bool(flags & pymupdf.PDF_FIELD_IS_REQUIRED),
        "signed": bool(widget.is_signed) if is_signature else False,
        "value": "" if is_password or value is None or value is False else str(value),
        "valuePresent": value is not None and value is not False and str(value) != "",
        "xref": int(widget.xref),
    }


def _is_deleted_image_placeholder(image: dict[str, Any]) -> bool:
    return int(image.get("width", 0)) == 1 and int(image.get("height", 0)) == 1 and bool(image.get("has-mask"))


def _has_xfa(document: pymupdf.Document, acroform: dict[str, Any]) -> bool:
    if acroform["kind"] == "dict":
        return "/XFA" in str(acroform["value"])
    if acroform["kind"] != "xref":
        return False
    xref_text = str(acroform["value"]).split(" ", maxsplit=1)[0]
    try:
        xref = int(xref_text)
    except ValueError:
        return False
    kind, _value = document.xref_get_key(xref, "XFA")
    return kind not in {"null", "none"}
