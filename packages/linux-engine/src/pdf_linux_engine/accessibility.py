from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

import pymupdf
from defusedxml import ElementTree as DefusedET

_XREF_PATTERN = re.compile(r"(?P<xref>\d+)\s+\d+\s+R")
_LANGUAGE_PATTERN = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")
_RDF_NAMESPACE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_DC_NAMESPACE = "http://purl.org/dc/elements/1.1/"
_XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"
_XMPMETA_NAMESPACE = "adobe:ns:meta/"


def inspect_accessibility(  # noqa: C901 - Tagged-PDF warnings are clearest as one linear audit.
    document: pymupdf.Document,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Inspect machine-readable tagged-PDF structure without claiming semantic correctness."""
    catalog_xref = document.pdf_catalog()
    struct_kind, struct_value = document.xref_get_key(catalog_xref, "StructTreeRoot")
    root_xref = _xref_value(struct_kind, struct_value)
    mark_info = _dictionary_flags(document, catalog_xref, "MarkInfo", ("Marked", "Suspects"))
    viewer_preferences = _dictionary_flags(
        document,
        catalog_xref,
        "ViewerPreferences",
        ("DisplayDocTitle",),
    )
    language = _string_key(document, catalog_xref, "Lang")
    metadata_title = str((document.metadata or {}).get("title") or "")
    page_indexes = {int(document[index].xref): index for index in range(document.page_count)}
    structure_elements: list[dict[str, Any]] = []
    reading_order: list[dict[str, Any]] = []

    if root_xref is not None:
        visited: set[int] = set()
        pending = [root_xref]
        while pending:
            parent_xref = pending.pop(0)
            if parent_xref in visited:
                continue
            visited.add(parent_xref)
            parent_type = _name_key(document, parent_xref, "Type")
            parent_role = (
                "StructTreeRoot"
                if parent_type == "StructTreeRoot"
                else _name_key(document, parent_xref, "S") or "Unknown"
            )
            child_xrefs, unparsed_kids = _structure_kids(document, parent_xref)
            if child_xrefs:
                parent_links_match = all(
                    _xref_key(document, child_xref, "P") == parent_xref for child_xref in child_xrefs
                )
                reading_order.append(
                    {
                        "childXrefs": child_xrefs,
                        "editable": unparsed_kids == 0 and parent_links_match,
                        "parentRole": parent_role,
                        "parentXref": parent_xref,
                        "unparsedKidCount": unparsed_kids,
                    }
                )
                pending.extend(child_xrefs)
            if parent_type != "StructElem":
                continue
            page_xref = _xref_key(document, parent_xref, "Pg")
            structure_elements.append(
                {
                    "actualText": _string_key(document, parent_xref, "ActualText"),
                    "alternateText": _string_key(document, parent_xref, "Alt"),
                    "childXrefs": child_xrefs,
                    "language": _string_key(document, parent_xref, "Lang"),
                    "pageIndex": None if page_xref is None else page_indexes.get(page_xref),
                    "parentXref": _xref_key(document, parent_xref, "P"),
                    "role": _name_key(document, parent_xref, "S") or "Unknown",
                    "title": _string_key(document, parent_xref, "T"),
                    "xref": parent_xref,
                }
            )

    tagged = root_xref is not None
    warnings: list[dict[str, Any]] = []
    if tagged and not mark_info["Marked"]:
        warnings.append(
            {
                "code": "tag_tree_not_marked",
                "message": "A structure tree exists, but MarkInfo/Marked is not true",
                "severity": "warning",
            }
        )
    if tagged and not language:
        warnings.append(
            {
                "code": "tagged_document_language_missing",
                "message": "The tagged PDF does not declare a document language",
                "severity": "warning",
            }
        )
    if tagged and not metadata_title:
        warnings.append(
            {
                "code": "tagged_document_title_missing",
                "message": "The tagged PDF does not provide a metadata title",
                "severity": "warning",
            }
        )
    if tagged and mark_info["Suspects"]:
        warnings.append(
            {
                "code": "tagged_document_suspects",
                "message": "MarkInfo/Suspects is true; the tag structure requires human review",
                "severity": "warning",
            }
        )
    if any(not group["editable"] for group in reading_order):
        warnings.append(
            {
                "code": "reading_order_mixed_kids",
                "message": (
                    "At least one structure parent mixes element references with marked-content kids; "
                    "automatic reordering is disabled for that parent"
                ),
                "severity": "info",
            }
        )
    if tagged:
        warnings.append(
            {
                "code": "tagged_semantics_require_review",
                "message": (
                    "Tag roles and reading order are author intent; structural inspection cannot prove "
                    "semantic accessibility"
                ),
                "severity": "info",
            }
        )

    return (
        {
            "displayDocumentTitle": viewer_preferences["DisplayDocTitle"],
            "language": language,
            "markInfoMarked": mark_info["Marked"],
            "markInfoSuspects": mark_info["Suspects"],
            "metadataTitle": metadata_title,
            "readingOrder": reading_order,
            "rootXref": root_xref,
            "structureElements": structure_elements,
            "tagged": tagged,
        },
        warnings,
    )


def update_accessibility_metadata(  # noqa: C901 - Each optional metadata field has an explicit safety gate.
    document: pymupdf.Document,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Update safe document-level accessibility metadata without inventing tags."""
    if not fields:
        raise ValueError("Accessibility metadata fields must not be empty")
    unknown = set(fields) - {"displayDocumentTitle", "language", "title"}
    if unknown:
        message = f"Unknown accessibility metadata fields: {', '.join(sorted(unknown))}"
        raise ValueError(message)

    catalog_xref = document.pdf_catalog()
    language = fields.get("language")
    if language is not None:
        language = str(language).strip()
        if not _LANGUAGE_PATTERN.fullmatch(language):
            raise ValueError("Document language must be a BCP 47-style language tag such as en-US")
        document.xref_set_key(catalog_xref, "Lang", pymupdf.get_pdf_str(language))

    title = fields.get("title")
    if title is not None:
        title = str(title).strip()
        if not title:
            raise ValueError("Accessibility metadata title must not be blank")
        metadata = dict(document.metadata or {})
        metadata["title"] = title
        document.set_metadata(metadata)
        document.set_xml_metadata(_xmp_with_title(document.get_xml_metadata(), title))

    if "displayDocumentTitle" in fields:
        display_document_title = fields["displayDocumentTitle"]
        if not isinstance(display_document_title, bool):
            raise TypeError("displayDocumentTitle must be true or false")
        effective_title = title or str((document.metadata or {}).get("title") or "").strip()
        if display_document_title and not effective_title:
            raise ValueError("DisplayDocumentTitle requires a nonempty document title")
        document.xref_set_key(
            catalog_xref,
            "ViewerPreferences/DisplayDocTitle",
            "true" if display_document_title else "false",
        )

    struct_kind, struct_value = document.xref_get_key(catalog_xref, "StructTreeRoot")
    if _xref_value(struct_kind, struct_value) is not None:
        document.xref_set_key(catalog_xref, "MarkInfo/Marked", "true")
    accessibility, _warnings = inspect_accessibility(document)
    return accessibility


def set_structure_reading_order(
    document: pymupdf.Document,
    *,
    child_xrefs: list[int],
    parent_xref: int,
) -> dict[str, Any]:
    """Reorder one pure structure-element sibling list after exact-reference validation."""
    if parent_xref <= 0 or parent_xref >= document.xref_length():
        message = f"Structure parent xref {parent_xref} is outside this PDF"
        raise ValueError(message)
    if not child_xrefs or any(xref <= 0 for xref in child_xrefs):
        raise ValueError("Reading order requires one or more positive child xrefs")
    if len(set(child_xrefs)) != len(child_xrefs):
        raise ValueError("Reading order child xrefs must be unique")
    parent_type = _name_key(document, parent_xref, "Type")
    if parent_type not in {"StructElem", "StructTreeRoot"}:
        message = f"Object {parent_xref} is not a structure-tree parent"
        raise ValueError(message)

    current_xrefs, unparsed_kids = _structure_kids(document, parent_xref)
    if unparsed_kids:
        raise ValueError(
            "This structure parent mixes element references with marked-content kids; "
            "reorder it in a dedicated tag editor"
        )
    if sorted(current_xrefs) != sorted(child_xrefs):
        raise ValueError("Reading order must contain exactly the parent's existing structure children")
    for child_xref in child_xrefs:
        if _xref_key(document, child_xref, "P") != parent_xref:
            message = f"Structure child {child_xref} does not point back to parent {parent_xref}"
            raise ValueError(message)
    if current_xrefs == child_xrefs:
        raise ValueError("The requested reading order is already active")

    value = "[" + " ".join(f"{xref} 0 R" for xref in child_xrefs) + "]"
    document.xref_set_key(parent_xref, "K", value)
    return {
        "after": child_xrefs,
        "before": current_xrefs,
        "parentXref": parent_xref,
    }


def _structure_kids(document: pymupdf.Document, parent_xref: int) -> tuple[list[int], int]:
    kind, value = document.xref_get_key(parent_xref, "K")
    if kind in {"null", "none"}:
        return [], 0
    source = str(value)
    child_xrefs = [int(match.group("xref")) for match in _XREF_PATTERN.finditer(source)]
    remainder = _XREF_PATTERN.sub("", source)
    remainder = remainder.replace("[", "").replace("]", "").strip()
    if kind == "xref":
        return child_xrefs, 0 if len(child_xrefs) == 1 else 1
    if kind == "array":
        unparsed = len(remainder.split()) if remainder else 0
        return child_xrefs, unparsed
    return child_xrefs, 1


def _dictionary_flags(
    document: pymupdf.Document,
    xref: int,
    name: str,
    keys: tuple[str, ...],
) -> dict[str, bool]:
    return {key: document.xref_get_key(xref, f"{name}/{key}")[1] == "true" for key in keys}


def _name_key(document: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = document.xref_get_key(xref, key)
    return str(value).removeprefix("/") if kind == "name" else ""


def _string_key(document: pymupdf.Document, xref: int, key: str) -> str:
    kind, value = document.xref_get_key(xref, key)
    return str(value) if kind == "string" else ""


def _xref_key(document: pymupdf.Document, xref: int, key: str) -> int | None:
    kind, value = document.xref_get_key(xref, key)
    return _xref_value(kind, value)


def _xref_value(kind: str, value: object) -> int | None:
    if kind != "xref":
        return None
    match = _XREF_PATTERN.search(str(value))
    return None if match is None else int(match.group("xref"))


def _xmp_with_title(source: str, title: str) -> str:
    ET.register_namespace("x", _XMPMETA_NAMESPACE)
    ET.register_namespace("rdf", _RDF_NAMESPACE)
    ET.register_namespace("dc", _DC_NAMESPACE)
    try:
        root = DefusedET.fromstring(source.strip()) if source.strip() else _new_xmp_root()
    except ET.ParseError:
        root = _new_xmp_root()
    rdf = root.find(f".//{{{_RDF_NAMESPACE}}}RDF")
    if rdf is None:
        rdf = ET.SubElement(root, f"{{{_RDF_NAMESPACE}}}RDF")
    description = rdf.find(f"{{{_RDF_NAMESPACE}}}Description")
    if description is None:
        description = ET.SubElement(rdf, f"{{{_RDF_NAMESPACE}}}Description")
        description.set(f"{{{_RDF_NAMESPACE}}}about", "")
    title_element = description.find(f"{{{_DC_NAMESPACE}}}title")
    if title_element is None:
        title_element = ET.SubElement(description, f"{{{_DC_NAMESPACE}}}title")
    for child in list(title_element):
        title_element.remove(child)
    alternate = ET.SubElement(title_element, f"{{{_RDF_NAMESPACE}}}Alt")
    item = ET.SubElement(alternate, f"{{{_RDF_NAMESPACE}}}li")
    item.set(f"{{{_XML_NAMESPACE}}}lang", "x-default")
    item.text = title
    body = ET.tostring(root, encoding="unicode")
    return f'<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?>\n{body}\n<?xpacket end="w"?>'


def _new_xmp_root() -> ET.Element:
    root = ET.Element(f"{{{_XMPMETA_NAMESPACE}}}xmpmeta")
    ET.SubElement(root, f"{{{_RDF_NAMESPACE}}}RDF")
    return root
