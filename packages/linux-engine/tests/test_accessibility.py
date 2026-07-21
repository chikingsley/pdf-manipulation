from __future__ import annotations

import hashlib
import io
import itertools
from typing import Any

import pikepdf
import pymupdf
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService


def _tagged_pdf(*, mixed_kids: bool = False) -> bytes:
    base = pymupdf.open()
    page = base.new_page(width=612, height=792)
    page.insert_text((72, 100), "Accessible document title", fontsize=20)
    page.insert_text((72, 150), "First paragraph in visual order.", fontsize=12)
    source = base.tobytes()
    base.close()

    document = pikepdf.Pdf.open(io.BytesIO(source))
    root = document.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name("/StructTreeRoot"), K=pikepdf.Array()))
    document_element = document.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name("/StructElem"),
            S=pikepdf.Name("/Document"),
            P=root,
            K=pikepdf.Array(),
        )
    )
    heading = document.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name("/StructElem"),
            S=pikepdf.Name("/H1"),
            P=document_element,
            Pg=document.pages[0].obj,
            T=pikepdf.String("Accessible document title"),
        )
    )
    paragraph = document.make_indirect(
        pikepdf.Dictionary(
            Type=pikepdf.Name("/StructElem"),
            S=pikepdf.Name("/P"),
            P=document_element,
            Pg=document.pages[0].obj,
            ActualText=pikepdf.String("First paragraph in visual order."),
        )
    )
    children = [paragraph, heading]
    if mixed_kids:
        children.insert(1, 0)
    document_element.K = pikepdf.Array(children)
    root.K = pikepdf.Array([document_element])
    document.Root.StructTreeRoot = root
    document.Root.MarkInfo = pikepdf.Dictionary(Marked=False, Suspects=False)
    document.Root.ViewerPreferences = pikepdf.Dictionary(DisplayDocTitle=False)
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


def _render_hash(source: bytes) -> str:
    document = pymupdf.open(stream=source, filetype="pdf")
    try:
        return hashlib.sha256(document[0].get_pixmap(alpha=False).samples).hexdigest()
    finally:
        document.close()


class Harness:
    def __init__(self, source: bytes) -> None:
        self.service = LinuxEngineService()
        self.document = self.service.create_document(source, "tagged-control.pdf", document_id="tagged-control")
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
                "requestId": f"accessibility-{next(self._requests)}",
                "sourceSha256": self.document["sourceSha256"],
            }
        )


def _roles(inspection: dict[str, Any], child_xrefs: list[int]) -> list[str]:
    roles = {item["xref"]: item["role"] for item in inspection["accessibility"]["structureElements"]}
    return [str(roles[xref]) for xref in child_xrefs]


def test_tagged_inspection_reports_structure_and_honest_review_boundaries() -> None:
    harness = Harness(_tagged_pdf())
    try:
        inspection = harness.service.inspect_document(harness.document_id)
        accessibility = inspection["accessibility"]
        assert inspection["document"]["tagged"] is True
        assert accessibility["tagged"] is True
        assert accessibility["markInfoMarked"] is False
        assert accessibility["language"] == ""
        assert accessibility["metadataTitle"] == ""
        assert accessibility["displayDocumentTitle"] is False
        document_order = next(group for group in accessibility["readingOrder"] if group["parentRole"] == "Document")
        assert document_order["editable"] is True
        assert _roles(inspection, document_order["childXrefs"]) == ["P", "H1"]
        warning_codes = {warning["code"] for warning in inspection["warnings"]}
        assert {
            "tag_tree_not_marked",
            "tagged_document_language_missing",
            "tagged_document_title_missing",
            "tagged_semantics_require_review",
        } <= warning_codes
    finally:
        harness.close()


def test_accessibility_metadata_and_reading_order_repair_without_visual_change() -> None:
    source = _tagged_pdf()
    harness = Harness(source)
    try:
        before = harness.service.inspect_document(harness.document_id)
        group = next(item for item in before["accessibility"]["readingOrder"] if item["parentRole"] == "Document")
        reordered = list(reversed(group["childXrefs"]))
        order_job = harness.submit(
            "accessibility.reading-order.set",
            {"childXrefs": reordered, "parentXref": group["parentXref"]},
        )
        assert order_job["status"] == "succeeded", order_job.get("error")

        metadata_job = harness.submit(
            "accessibility.metadata.update",
            {
                "fields": {
                    "displayDocumentTitle": True,
                    "language": "en-US",
                    "title": "Accessible control document",
                }
            },
        )
        assert metadata_job["status"] == "succeeded", metadata_job.get("error")
        output = harness.service.save_document(harness.document_id)
        after = harness.service.inspect_document(harness.document_id)
        accessibility = after["accessibility"]
        updated_group = next(item for item in accessibility["readingOrder"] if item["parentRole"] == "Document")
        assert updated_group["childXrefs"] == reordered
        assert _roles(after, reordered) == ["H1", "P"]
        assert accessibility["language"] == "en-US"
        assert accessibility["metadataTitle"] == "Accessible control document"
        assert accessibility["displayDocumentTitle"] is True
        assert accessibility["markInfoMarked"] is True
        assert _render_hash(output) == _render_hash(source)

        reopened = pymupdf.open(stream=output, filetype="pdf")
        try:
            metadata = reopened.metadata
            assert metadata is not None
            assert metadata["title"] == "Accessible control document"
            assert "Accessible control document" in reopened.get_xml_metadata()
            catalog = reopened.pdf_catalog()
            assert reopened.xref_get_key(catalog, "Lang") == ("string", "en-US")
            assert reopened.xref_get_key(catalog, "ViewerPreferences/DisplayDocTitle") == (
                "bool",
                "true",
            )
        finally:
            reopened.close()
        verification = metadata_job["result"]["data"]["verification"]
        assert verification["ok"] is True
        assert {check["name"] for check in verification["checks"]} == {
            "pdfium-reopen-render",
            "pikepdf-reopen",
            "poppler-reopen-extract",
            "pymupdf-reopen",
            "qpdf-syntax",
        }
    finally:
        harness.close()


def test_mixed_marked_content_and_invalid_language_are_rejected_atomically() -> None:
    source = _tagged_pdf(mixed_kids=True)
    harness = Harness(source)
    try:
        inspection = harness.service.inspect_document(harness.document_id)
        group = next(item for item in inspection["accessibility"]["readingOrder"] if item["parentRole"] == "Document")
        assert group["editable"] is False
        before = harness.service.save_document(harness.document_id)
        order_job = harness.submit(
            "accessibility.reading-order.set",
            {
                "childXrefs": list(reversed(group["childXrefs"])),
                "parentXref": group["parentXref"],
            },
        )
        assert order_job["status"] == "failed"
        assert "mixes element references" in order_job["error"]["message"]
        assert harness.service.save_document(harness.document_id) == before

        with pytest.raises(ValueError, match="BCP 47"):
            harness.submit(
                "accessibility.metadata.update",
                {"fields": {"language": "not a language"}},
            )
        assert harness.service.save_document(harness.document_id) == before
    finally:
        harness.close()
