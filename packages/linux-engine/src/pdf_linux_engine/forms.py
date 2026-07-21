from __future__ import annotations

from typing import Any

import pymupdf

COMMON_FLAGS = {
    "noExport": pymupdf.PDF_FIELD_IS_NO_EXPORT,
    "readOnly": pymupdf.PDF_FIELD_IS_READ_ONLY,
    "required": pymupdf.PDF_FIELD_IS_REQUIRED,
}
FIELD_TYPES = {
    "checkbox": pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
    "combobox": pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
    "listbox": pymupdf.PDF_WIDGET_TYPE_LISTBOX,
    "text": pymupdf.PDF_WIDGET_TYPE_TEXT,
}
MIN_CHOICE_COUNT = 2


def fill_form_field(
    document: pymupdf.Document,
    *,
    page_index: int,
    value: bool | str,
    xref: int,
) -> dict[str, Any]:
    """Set one AcroForm value and regenerate its appearance stream."""
    _require_acroform(document)
    page, widget = _widget(document, page_index, xref)
    if widget.field_type == pymupdf.PDF_WIDGET_TYPE_SIGNATURE:
        raise ValueError("Signature fields are read-only; signing is a separate security operation")
    if int(widget.field_flags) & pymupdf.PDF_FIELD_IS_READ_ONLY:
        message = f"Form field {widget.field_name!r} is read-only"
        raise ValueError(message)
    normalized = _normalized_value(widget, value=value)
    widget.field_value = normalized
    widget.update()
    page = document.reload_page(page)
    updated = _widget_on_page(page, xref)
    return {
        "fieldName": str(updated.field_name or ""),
        "fieldType": str(updated.field_type_string or "Unknown"),
        "pageIndex": page_index,
        "value": _json_value(updated.field_value),
        "xref": xref,
    }


def create_form_field(
    document: pymupdf.Document,
    *,
    field: dict[str, Any],
    page_index: int,
) -> dict[str, Any]:
    """Create one supported AcroForm widget with explicit field semantics."""
    _require_acroform(document, allow_missing=True)
    page = _page(document, page_index)
    if page.rotation != 0:
        raise ValueError("Form field creation currently requires normalized page rotation")
    name = str(field["name"]).strip()
    if not name:
        raise ValueError("Form field name must be nonempty")
    if _field_name_exists(document, name):
        message = f"Form field name {name!r} already exists"
        raise ValueError(message)
    kind = str(field["kind"])
    try:
        field_type = FIELD_TYPES[kind]
    except KeyError as error:
        raise ValueError(
            "Form creation supports text, checkbox, combobox, and listbox fields; "
            "radio groups and signatures require a separate implementation"
        ) from error

    widget = pymupdf.Widget()
    widget.field_type = field_type
    widget.field_name = name
    widget.field_label = str(field.get("label") or name)
    widget.rect = _rect(page, field["rect"])
    widget.field_flags = _field_flags(kind, field)
    widget.border_color = [0.35, 0.38, 0.45]
    widget.border_width = 1
    widget.fill_color = [1, 1, 1]
    if kind in {"combobox", "listbox"}:
        choices = _choice_values(field)
        widget.choice_values = choices
        widget.field_value = str(field.get("value") or choices[0])
    elif kind == "checkbox":
        widget.field_value = bool(field.get("value", False))
        widget.text_font = "ZaDb"
        widget.text_fontsize = 0
    else:
        value = str(field.get("value") or "")
        maximum = int(field.get("maxLength", 0))
        if maximum < 0:
            raise ValueError("Form field maxLength cannot be negative")
        if maximum and len(value) > maximum:
            raise ValueError("Initial form value exceeds maxLength")
        widget.field_value = value
        widget.text_font = "Helv"
        widget.text_fontsize = float(field.get("fontSize", 0))
        widget.text_maxlen = maximum

    created = page.add_widget(widget)
    page = document.reload_page(page)
    added = _widget_on_page(page, int(created.xref))
    return {
        "fieldName": str(added.field_name or ""),
        "fieldType": str(added.field_type_string or "Unknown"),
        "pageIndex": page_index,
        "value": _json_value(added.field_value),
        "xref": int(added.xref),
    }


def flatten_form_fields(document: pymupdf.Document) -> dict[str, Any]:
    """Bake widgets into vector page content without flattening annotations."""
    _require_acroform(document)
    fields_before = sum(len(list(page.widgets() or [])) for page in document)
    if fields_before == 0:
        raise ValueError("This PDF has no AcroForm fields to flatten")
    document.bake(annots=False, widgets=True)
    fields_after = sum(len(list(page.widgets() or [])) for page in document)
    if fields_after != 0:
        raise RuntimeError("Form flattening left interactive fields in the PDF")
    return {"fieldsAfter": fields_after, "fieldsBefore": fields_before}


def _normalized_value(widget: pymupdf.Widget, *, value: bool | str) -> bool | str:
    field_type = int(widget.field_type)
    if field_type in {pymupdf.PDF_WIDGET_TYPE_CHECKBOX, pymupdf.PDF_WIDGET_TYPE_RADIOBUTTON}:
        if isinstance(value, bool):
            return widget.on_state() if value else False
        states = widget.button_states() or {}
        allowed = {str(item) for items in states.values() if items for item in items}
        if value not in allowed:
            message = f"Button field value must be one of {sorted(allowed)}"
            raise ValueError(message)
        return value
    if not isinstance(value, str):
        raise TypeError("Text and choice form values must be strings")
    if field_type == pymupdf.PDF_WIDGET_TYPE_TEXT:
        maximum = int(widget.text_maxlen or 0)
        if maximum and len(value) > maximum:
            message = f"Form field value exceeds its {maximum}-character limit"
            raise ValueError(message)
    if field_type in {pymupdf.PDF_WIDGET_TYPE_COMBOBOX, pymupdf.PDF_WIDGET_TYPE_LISTBOX}:
        choices = [str(item) for item in widget.choice_values or []]
        editable_combo = field_type == pymupdf.PDF_WIDGET_TYPE_COMBOBOX and bool(
            int(widget.field_flags) & pymupdf.PDF_CH_FIELD_IS_EDIT
        )
        if value not in choices and not editable_combo:
            message = f"Choice field value must be one of {choices}"
            raise ValueError(message)
    return value


def _field_flags(kind: str, field: dict[str, Any]) -> int:
    flags = sum(value for name, value in COMMON_FLAGS.items() if bool(field.get(name, False)))
    if kind == "text":
        if bool(field.get("multiline", False)):
            flags |= pymupdf.PDF_TX_FIELD_IS_MULTILINE
        if bool(field.get("password", False)):
            flags |= pymupdf.PDF_TX_FIELD_IS_PASSWORD
    elif kind == "combobox":
        flags |= pymupdf.PDF_CH_FIELD_IS_COMBO
        if bool(field.get("editableChoice", False)):
            flags |= pymupdf.PDF_CH_FIELD_IS_EDIT
    return flags


def _choice_values(field: dict[str, Any]) -> list[str]:
    raw = field.get("choices")
    if not isinstance(raw, list):
        raise TypeError("Choice fields require a choices array")
    choices = [str(item) for item in raw]
    if len(choices) < MIN_CHOICE_COUNT or len(set(choices)) != len(choices) or any(not item for item in choices):
        raise ValueError("Choice fields require at least two unique nonempty choices")
    value = str(field.get("value") or choices[0])
    if value not in choices and not (field["kind"] == "combobox" and bool(field.get("editableChoice", False))):
        raise ValueError("Initial choice value must be listed in choices")
    return choices


def _require_acroform(document: pymupdf.Document, *, allow_missing: bool = False) -> None:
    catalog = document.pdf_catalog()
    kind, value = document.xref_get_key(catalog, "AcroForm")
    if kind == "xref":
        xref = int(str(value).split(" ", maxsplit=1)[0])
        xfa_kind, _xfa_value = document.xref_get_key(xref, "XFA")
        if xfa_kind not in {"null", "none"}:
            raise ValueError("XFA forms are detected but unsupported; no AcroForm mutation was attempted")
        return
    if kind == "dict":
        if "/XFA" in str(value):
            raise ValueError("XFA forms are detected but unsupported; no AcroForm mutation was attempted")
        return
    if not allow_missing:
        raise ValueError("This PDF has no AcroForm dictionary")


def _field_name_exists(document: pymupdf.Document, name: str) -> bool:
    return any(str(widget.field_name or "") == name for page in document for widget in page.widgets() or [])


def _widget(document: pymupdf.Document, page_index: int, xref: int) -> tuple[pymupdf.Page, pymupdf.Widget]:
    page = _page(document, page_index)
    return page, _widget_on_page(page, xref)


def _widget_on_page(page: pymupdf.Page, xref: int) -> pymupdf.Widget:
    widget = next((item for item in page.widgets() or [] if int(item.xref) == xref), None)
    if widget is None:
        page_number = page.number
        if page_number is None:
            raise ValueError("The detached page has no form fields")
        message = f"Page {page_number + 1} has no form field with xref {xref}"
        raise ValueError(message)
    return widget


def _page(document: pymupdf.Document, page_index: int) -> pymupdf.Page:
    if page_index < 0 or page_index >= document.page_count:
        message = f"Page {page_index + 1} is outside this {document.page_count}-page document"
        raise ValueError(message)
    return document[page_index]


def _rect(page: pymupdf.Page, value: dict[str, float]) -> pymupdf.Rect:
    rect = pymupdf.Rect(
        float(value["left"]),
        page.rect.height - float(value["top"]),
        float(value["right"]),
        page.rect.height - float(value["bottom"]),
    )
    if rect.is_empty or rect.is_infinite or not page.rect.contains(rect):
        raise ValueError("The form rectangle must have positive area inside the page")
    return rect


def _json_value(value: object) -> str:
    if value is None or value is False:
        return ""
    if isinstance(value, list):
        return ", ".join(str(item) for item in value)
    return str(value)
