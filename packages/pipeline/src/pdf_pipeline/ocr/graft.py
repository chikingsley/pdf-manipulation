from __future__ import annotations

from pathlib import Path

import pikepdf

OCR_FORM_PREFIX = "/OCR-"


def graft_ocr_text_layer(
    source_pdf: Path,
    ocr_pdf: Path,
    output_pdf: Path,
    *,
    required_page_numbers: frozenset[int] = frozenset(),
    copy_page_rotation: bool = False,
) -> int:
    """Copy only OCR text forms onto the source PDF without rewriting image streams."""
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    grafted_pages = 0
    with pikepdf.open(source_pdf) as destination, pikepdf.open(ocr_pdf) as generated:
        if len(destination.pages) != len(generated.pages):
            message = (
                "OCR text-layer graft requires matching page counts: "
                f"source={len(destination.pages)} generated={len(generated.pages)}"
            )
            raise ValueError(message)
        for page_index, (destination_page, generated_page) in enumerate(
            zip(destination.pages, generated.pages, strict=True),
            start=1,
        ):
            forms = _ocr_forms(generated_page)
            if page_index in required_page_numbers and forms == []:
                message = f"OCR output page {page_index} has recognized text but no OCR text form"
                raise ValueError(message)
            invocations: list[str] = []
            for form_index, form in enumerate(forms, start=1):
                preferred_name = pikepdf.Name(f"/OCRWorkbench{page_index}_{form_index}")
                resource_name = destination_page.add_resource(
                    destination.copy_foreign(form),
                    pikepdf.Name.XObject,
                    name=preferred_name,
                    replace_existing=False,
                )
                invocations.append(f"q\n{resource_name} Do\nQ\n")
            if invocations:
                destination_page.contents_add("".join(invocations).encode(), prepend=True)
                grafted_pages += 1
            if copy_page_rotation:
                destination_page.obj[pikepdf.Name.Rotate] = _effective_rotation(generated_page)
        destination.save(
            output_pdf,
            compress_streams=False,
            recompress_flate=False,
        )
    return grafted_pages


def _ocr_forms(page: pikepdf.Page) -> list[pikepdf.Object]:
    xobjects = page.resources.get(pikepdf.Name.XObject)
    if xobjects is None:
        return []
    return [
        value
        for name, value in xobjects.items()
        if str(name).startswith(OCR_FORM_PREFIX) and value.get(pikepdf.Name.Subtype) == pikepdf.Name.Form
    ]


def _effective_rotation(page: pikepdf.Page) -> int:
    node = page.obj
    while node is not None:
        value = node.get(pikepdf.Name.Rotate)
        if value is not None:
            return int(value) % 360
        node = node.get(pikepdf.Name.Parent)
    return 0
