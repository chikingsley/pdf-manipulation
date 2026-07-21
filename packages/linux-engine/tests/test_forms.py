from __future__ import annotations

import itertools
from typing import Any

import numpy as np
import pymupdf
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService


def _rect(left: float, bottom: float, right: float, top: float) -> dict[str, float]:
    return {"bottom": bottom, "left": left, "right": right, "top": top}


def _acroform_pdf(*, xfa: bool = False) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_text((72, 72), "Controlled AcroForm", fontsize=18)
    annotation = page.add_text_annot((420, 100), "Keep this review note")
    annotation.update()

    fields: list[dict[str, Any]] = [
        {
            "flags": pymupdf.PDF_FIELD_IS_REQUIRED,
            "label": "Full name",
            "name": "full_name",
            "rect": pymupdf.Rect(72, 100, 300, 128),
            "type": pymupdf.PDF_WIDGET_TYPE_TEXT,
            "value": "Ada Lovelace",
        },
        {
            "flags": 0,
            "label": "Approved",
            "name": "approved",
            "rect": pymupdf.Rect(72, 150, 92, 170),
            "type": pymupdf.PDF_WIDGET_TYPE_CHECKBOX,
            "value": True,
        },
        {
            "choices": ["Canada", "France", "Japan"],
            "flags": pymupdf.PDF_CH_FIELD_IS_COMBO,
            "label": "Country",
            "name": "country",
            "rect": pymupdf.Rect(72, 190, 250, 220),
            "type": pymupdf.PDF_WIDGET_TYPE_COMBOBOX,
            "value": "France",
        },
        {
            "flags": pymupdf.PDF_FIELD_IS_READ_ONLY,
            "label": "Locked",
            "name": "locked",
            "rect": pymupdf.Rect(72, 240, 250, 270),
            "type": pymupdf.PDF_WIDGET_TYPE_TEXT,
            "value": "Do not change",
        },
    ]
    for field in fields:
        widget = pymupdf.Widget()
        widget.field_type = field["type"]
        widget.field_name = field["name"]
        widget.field_label = field["label"]
        widget.field_flags = field["flags"]
        widget.field_value = field["value"]
        widget.rect = field["rect"]
        if choices := field.get("choices"):
            widget.choice_values = choices
        page.add_widget(widget)

    if xfa:
        kind, value = document.xref_get_key(document.pdf_catalog(), "AcroForm")
        assert kind == "dict"
        xfa_xref = document.get_new_xref()
        document.update_object(xfa_xref, "<<>>")
        document.update_stream(xfa_xref, b"<template xmlns='http://www.xfa.org/schema/xfa-template/3.3/'/>")
        acroform = str(value).removesuffix(">>") + f" /XFA {xfa_xref} 0 R >>"
        document.xref_set_key(document.pdf_catalog(), "AcroForm", acroform)
    output = document.tobytes()
    document.close()
    return output


class Harness:
    def __init__(self, source: bytes, *, document_id: str = "form-control") -> None:
        self.service = LinuxEngineService()
        self.document = self.service.create_document(source, "form-control.pdf", document_id=document_id)
        self._requests = itertools.count()

    @property
    def document_id(self) -> str:
        return str(self.document["id"])

    def close(self) -> None:
        self.service.shutdown()

    def submit(self, capability: str, data: dict[str, Any]) -> dict[str, Any]:
        return self.service.submit(
            {
                "capability": capability,
                "contractVersion": CONTRACT_VERSION,
                "documentId": self.document_id,
                "expectedArtifacts": ["document"],
                "input": data,
                "quality": "reference",
                "requestId": f"forms-{next(self._requests)}",
                "sourceSha256": self.document["sourceSha256"],
            }
        )


def test_inspection_and_fill_cover_text_checkbox_choice_and_read_only_fields() -> None:
    harness = Harness(_acroform_pdf())
    try:
        inspection = harness.service.inspect_document(harness.document_id)
        assert inspection["document"]["formFieldCount"] == 4
        assert inspection["document"]["xfa"] is False
        fields = {field["fieldName"]: field for field in inspection["forms"]}
        assert fields["full_name"]["fieldLabel"] == "Full name"
        assert fields["full_name"]["required"] is True
        assert fields["full_name"]["editable"] is True
        assert fields["full_name"]["value"] == "Ada Lovelace"
        assert fields["approved"]["checked"] is True
        assert fields["approved"]["onState"] == "Yes"
        assert fields["country"]["choiceValues"] == ["Canada", "France", "Japan"]
        assert fields["locked"]["readOnly"] is True
        assert fields["locked"]["editable"] is False

        for name, value in (("full_name", "Grace Hopper"), ("approved", False), ("country", "Japan")):
            current = harness.service.inspect_document(harness.document_id)
            field = next(item for item in current["forms"] if item["fieldName"] == name)
            job = harness.submit(
                "form.fill",
                {"pageIndex": field["pageIndex"], "value": value, "xref": field["xref"]},
            )
            assert job["status"] == "succeeded", job.get("error")

        updated = {
            field["fieldName"]: field for field in harness.service.inspect_document(harness.document_id)["forms"]
        }
        assert updated["full_name"]["value"] == "Grace Hopper"
        assert updated["approved"]["checked"] is False
        assert updated["country"]["value"] == "Japan"

        before = harness.service.get_document(harness.document_id)
        locked = updated["locked"]
        rejected = harness.submit(
            "form.fill",
            {"pageIndex": locked["pageIndex"], "value": "Changed", "xref": locked["xref"]},
        )
        after = harness.service.get_document(harness.document_id)
        assert rejected["status"] == "failed"
        assert "read-only" in rejected["error"]["message"]
        assert after["currentSha256"] == before["currentSha256"]
        assert after["revision"] == before["revision"]
    finally:
        harness.close()


def test_create_and_flatten_are_explicit_verified_operations() -> None:
    harness = Harness(_acroform_pdf())
    try:
        initial = harness.service.inspect_document(harness.document_id)
        country = next(field for field in initial["forms"] if field["fieldName"] == "country")
        filled = harness.submit(
            "form.fill",
            {"pageIndex": 0, "value": "Japan", "xref": country["xref"]},
        )
        assert filled["status"] == "succeeded", filled.get("error")

        created = harness.submit(
            "form.create",
            {
                "field": {
                    "kind": "listbox",
                    "name": "priority",
                    "label": "Priority",
                    "choices": ["Low", "Normal", "High"],
                    "rect": _rect(320, 520, 500, 600),
                    "value": "High",
                },
                "pageIndex": 0,
            },
        )
        assert created["status"] == "succeeded", created.get("error")
        inspection = harness.service.inspect_document(harness.document_id)
        priority = next(field for field in inspection["forms"] if field["fieldName"] == "priority")
        assert priority["choiceValues"] == ["Low", "Normal", "High"]
        assert priority["value"] == "High"

        before_rgba, width, height = harness.service.render_page(harness.document_id, 0, 1)
        flattened = harness.submit("form.flatten", {})
        assert flattened["status"] == "succeeded", flattened.get("error")
        assert flattened["result"]["data"]["forms"] == {"fieldsAfter": 0, "fieldsBefore": 5}
        final = harness.service.inspect_document(harness.document_id)
        assert final["forms"] == []
        assert final["document"]["formFieldCount"] == 0
        assert len(final["annotations"]) == 1
        exported = harness.service.save_document(harness.document_id)
        reopened = pymupdf.open(stream=exported, filetype="pdf")
        flattened_text = reopened[0].get_text()
        reopened.close()
        assert "Japan" in flattened_text
        assert "France" not in flattened_text
        after_rgba, after_width, after_height = harness.service.render_page(harness.document_id, 0, 1)
        assert (after_width, after_height) == (width, height)
        before = np.frombuffer(before_rgba, dtype=np.uint8).reshape((height, width, 4))
        after = np.frombuffer(after_rgba, dtype=np.uint8).reshape((height, width, 4))
        changed_pixels = np.any(before != after, axis=2)
        assert float(changed_pixels.mean()) < 0.01
    finally:
        harness.close()


def test_xfa_is_reported_and_never_silently_mutated() -> None:
    harness = Harness(_acroform_pdf(xfa=True), document_id="xfa-control")
    try:
        inspection = harness.service.inspect_document(harness.document_id)
        assert inspection["document"]["xfa"] is True
        assert any(warning["code"] == "xfa_unsupported" for warning in inspection["warnings"])
        field = inspection["forms"][0]
        before = harness.service.get_document(harness.document_id)
        job = harness.submit(
            "form.fill",
            {"pageIndex": field["pageIndex"], "value": "Blocked", "xref": field["xref"]},
        )
        after = harness.service.get_document(harness.document_id)
        assert job["status"] == "failed"
        assert "XFA forms are detected but unsupported" in job["error"]["message"]
        assert after["currentSha256"] == before["currentSha256"]
    finally:
        harness.close()
