from __future__ import annotations

import hashlib
import itertools
from typing import Any

import pymupdf
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService


def _contract_rect(page_height: float, rect: pymupdf.Rect) -> dict[str, float]:
    return {
        "bottom": page_height - rect.y1,
        "left": rect.x0,
        "right": rect.x1,
        "top": page_height - rect.y0,
    }


def _rect(left: float, bottom: float, right: float, top: float) -> dict[str, float]:
    return {"bottom": bottom, "left": left, "right": right, "top": top}


def _source_pdf(*, repeat_image: bool = False) -> bytes:
    document = pymupdf.open()
    first = document.new_page(width=612, height=792)
    first.insert_text((72, 100), "SECRET ALPHA control text", fontsize=14)
    second = document.new_page(width=612, height=792)
    second.insert_text((72, 100), "Second controlled page", fontsize=14)
    if repeat_image:
        first = document[0]
        second = document[1]
        pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20), 0)
        pixmap.clear_with(0xFF0000)
        image = pixmap.tobytes("png")
        xref = first.insert_image(pymupdf.Rect(450, 92, 550, 192), stream=image)
        second.insert_image(pymupdf.Rect(450, 92, 550, 192), xref=xref)
    source = document.tobytes()
    document.close()
    return source


def _png(color: int, *, height: int = 20, width: int = 20) -> bytes:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, height), 0)
    pixmap.clear_with(color)
    return pixmap.tobytes("png")


class Harness:
    def __init__(self, source: bytes, *, document_id: str = "content-control") -> None:
        self.service = LinuxEngineService()
        self.document = self.service.create_document(source, "content-control.pdf", document_id=document_id)
        self._requests = itertools.count()

    @property
    def document_id(self) -> str:
        return str(self.document["id"])

    def close(self) -> None:
        self.service.shutdown()

    def submit(self, capability: str, data: dict[str, Any]) -> dict[str, Any]:
        expected_artifacts = ["report"] if capability == "document.compare" else ["document"]
        return self.service.submit(
            {
                "capability": capability,
                "contractVersion": CONTRACT_VERSION,
                "documentId": self.document_id,
                "expectedArtifacts": expected_artifacts,
                "input": data,
                "quality": "reference",
                "requestId": f"content-{next(self._requests)}",
                "sourceSha256": self.document["sourceSha256"],
            }
        )


def test_annotations_and_links_round_trip_through_inspection_and_delete() -> None:
    harness = Harness(_source_pdf())
    try:
        markup_rect = _rect(70, 680, 280, 710)
        annotations: list[dict[str, Any]] = [
            {"kind": kind, "rects": [markup_rect]} for kind in ("highlight", "strikeout", "underline")
        ]
        annotations.append({"kind": "free-text", "rect": _rect(72, 600, 250, 640), "text": "Review me"})
        annotations.extend(
            {
                "kind": "shape",
                "rect": _rect(300, 600, 400, 650),
                "shape": shape,
            }
            for shape in ("ellipse", "line", "rectangle")
        )
        annotations.extend(
            [
                {"kind": "stamp", "rect": _rect(300, 500, 450, 550), "stamp": "Draft"},
                {"kind": "comment", "point": {"x": 100, "y": 500}, "text": "Review this paragraph"},
            ]
        )
        attachment = harness.service.create_asset(b"review evidence", "evidence.txt", "text/plain")
        annotations.append(
            {
                "assetId": attachment["id"],
                "fileName": "evidence.txt",
                "kind": "attachment",
                "point": {"x": 125, "y": 500},
            }
        )

        for annotation in annotations:
            job = harness.submit("annotation.add", {"annotation": annotation, "pageIndex": 0})
            assert job["status"] == "succeeded", job.get("error")
            assert job["result"]["data"]["annotation"]["xref"] > 0
        harness.service.close_asset(str(attachment["id"]))

        inspection = harness.service.inspect_document(harness.document_id)
        assert len(inspection["annotations"]) == len(annotations)
        assert {item["type"] for item in inspection["annotations"]} >= {
            "Circle",
            "FileAttachment",
            "FreeText",
            "Highlight",
            "Line",
            "Square",
            "Stamp",
            "StrikeOut",
            "Text",
            "Underline",
        }

        link_job = harness.submit(
            "link.add",
            {
                "kind": "uri",
                "pageIndex": 0,
                "rect": markup_rect,
                "uri": "https://example.com/review",
            },
        )
        assert link_job["status"] == "succeeded", link_job.get("error")
        page_link_job = harness.submit(
            "link.add",
            {
                "kind": "page",
                "pageIndex": 0,
                "rect": _rect(300, 680, 500, 710),
                "targetPageIndex": 1,
            },
        )
        assert page_link_job["status"] == "succeeded", page_link_job.get("error")
        inspection = harness.service.inspect_document(harness.document_id)
        assert len(inspection["links"]) == 2
        assert {item.get("uri") for item in inspection["links"]} == {None, "https://example.com/review"}
        assert {item.get("targetPageIndex") for item in inspection["links"]} == {None, 1}

        annotation = inspection["annotations"][0]
        delete_annotation = harness.submit(
            "annotation.delete",
            {"pageIndex": annotation["pageIndex"], "xref": annotation["xref"]},
        )
        assert delete_annotation["status"] == "succeeded", delete_annotation.get("error")
        link = harness.service.inspect_document(harness.document_id)["links"][0]
        delete_link = harness.submit(
            "link.delete",
            {"pageIndex": link["pageIndex"], "xref": link["xref"]},
        )
        assert delete_link["status"] == "succeeded", delete_link.get("error")
        final = harness.service.inspect_document(harness.document_id)
        assert len(final["annotations"]) == len(annotations) - 1
        assert len(final["links"]) == 1
    finally:
        harness.close()


def test_image_insert_replace_transform_and_delete_use_real_placements() -> None:
    harness = Harness(_source_pdf())
    try:
        red = harness.service.create_asset(_png(0xFF0000), "red.png", "image/png")
        insert = harness.submit(
            "image.insert",
            {
                "assetId": red["id"],
                "keepProportion": True,
                "pageIndex": 0,
                "rect": _rect(450, 600, 550, 700),
                "rotate": 0,
            },
        )
        assert insert["status"] == "succeeded", insert.get("error")
        [image] = harness.service.inspect_document(harness.document_id)["images"]
        assert image["editable"] is True
        assert image["pageIndexes"] == [0]
        assert image["occurrences"] == [{"pageIndex": 0, "rect": _rect(450, 600, 550, 700)}]

        green = harness.service.create_asset(_png(0x00FF00, height=10, width=30), "green.png", "image/png")
        replace = harness.submit(
            "image.replace",
            {"assetId": green["id"], "pageIndex": 0, "xref": image["xref"]},
        )
        assert replace["status"] == "succeeded", replace.get("error")
        [image] = harness.service.inspect_document(harness.document_id)["images"]
        assert (image["width"], image["height"]) == (30, 10)

        transform = harness.submit(
            "image.transform",
            {
                "keepProportion": True,
                "pageIndex": 0,
                "rect": _rect(430, 570, 570, 710),
                "rotate": 90,
                "xref": image["xref"],
            },
        )
        assert transform["status"] == "succeeded", transform.get("error")
        [image] = harness.service.inspect_document(harness.document_id)["images"]
        [occurrence] = image["occurrences"]
        assert occurrence["pageIndex"] == 0
        assert occurrence["rect"]["bottom"] == 570
        assert occurrence["rect"]["top"] == 710
        assert 430 < occurrence["rect"]["left"] < occurrence["rect"]["right"] < 570

        delete = harness.submit("image.delete", {"pageIndex": 0, "xref": image["xref"]})
        assert delete["status"] == "succeeded", delete.get("error")
        inspection = harness.service.inspect_document(harness.document_id)
        assert inspection["images"] == []
        assert inspection["pages"][0]["imageCount"] == 0
    finally:
        harness.close()


def test_shared_image_mutation_is_rejected_without_changing_revision() -> None:
    harness = Harness(_source_pdf(repeat_image=True))
    try:
        [image] = harness.service.inspect_document(harness.document_id)["images"]
        assert image["editable"] is False
        assert image["pageIndexes"] == [0, 1]
        before = harness.service.get_document(harness.document_id)
        job = harness.submit("image.delete", {"pageIndex": 0, "xref": image["xref"]})
        after = harness.service.get_document(harness.document_id)
        assert job["status"] == "failed"
        assert "one unique page occurrence" in job["error"]["message"]
        assert after["currentSha256"] == before["currentSha256"]
        assert after["revision"] == before["revision"]
    finally:
        harness.close()


def test_metadata_outline_repeated_text_and_watermark_round_trip() -> None:
    harness = Harness(_source_pdf())
    try:
        operations = [
            ("metadata.update", {"fields": {"author": "PDF Workbench", "title": "Content proof"}}),
            (
                "outline.set",
                {
                    "items": [
                        {
                            "level": 1,
                            "pageIndex": 0,
                            "point": {"x": 72, "y": 700},
                            "title": "Controlled content",
                        },
                        {"level": 1, "pageIndex": 1, "title": "Second page"},
                    ]
                },
            ),
            (
                "page.header-footer.add",
                {
                    "align": "center",
                    "fontSize": 10,
                    "margin": 24,
                    "pageIndexes": [0, 1],
                    "position": "header",
                    "text": "HEADER {page}/{pages}",
                },
            ),
            (
                "page.header-footer.add",
                {
                    "align": "left",
                    "fontSize": 10,
                    "margin": 24,
                    "pageIndexes": [0, 1],
                    "position": "footer",
                    "text": "FOOTER {page}",
                },
            ),
            (
                "page.number.add",
                {
                    "fontSize": 10,
                    "format": "Page {page} of {pages}",
                    "margin": 24,
                    "pageIndexes": [0, 1],
                    "position": "bottom-right",
                    "startAt": 1,
                },
            ),
            (
                "page.watermark.add",
                {
                    "fontSize": 48,
                    "opacity": 0.2,
                    "pageIndexes": [0, 1],
                    "rotation": 45,
                    "text": "DRAFT",
                },
            ),
        ]
        for capability, data in operations:
            job = harness.submit(capability, data)
            assert job["status"] == "succeeded", job.get("error")

        inspection = harness.service.inspect_document(harness.document_id)
        assert inspection["document"]["metadata"]["author"] == "PDF Workbench"
        assert inspection["document"]["metadata"]["title"] == "Content proof"
        assert [item["title"] for item in inspection["bookmarks"]] == [
            "Controlled content",
            "Second page",
        ]
        assert inspection["bookmarks"][0]["destination"]["point"] == {"x": 72.0, "y": 700.0}
        first_text = harness.service.extract_text(harness.document_id, 0)
        assert "HEADER 1/2" in first_text
        assert "FOOTER 1" in first_text
        assert "Page 1 of 2" in first_text
        assert "DRAFT" in first_text
    finally:
        harness.close()


def test_true_redaction_verifies_serialized_bytes_and_rolls_back_failures() -> None:
    source = _source_pdf()
    harness = Harness(source)
    try:
        with pymupdf.open(stream=source, filetype="pdf") as document:
            [target] = document[0].search_for("SECRET ALPHA")
            target_rect = _contract_rect(document[0].rect.height, target)
        successful = harness.submit(
            "redaction.apply",
            {
                "expectedText": "SECRET ALPHA",
                "pageIndex": 0,
                "rects": [target_rect],
            },
        )
        assert successful["status"] == "succeeded", successful.get("error")
        security = successful["result"]["data"]["redaction"]["verification"]
        assert security == {
            "contentStreamsClear": True,
            "extractedTextClear": True,
            "rawBytesClear": True,
        }
        output = harness.service.save_document(harness.document_id)
        assert b"SECRET ALPHA" not in output
        assert "SECRET ALPHA" not in harness.service.extract_text(harness.document_id)

        rollback = Harness(source, document_id="redaction-rollback")
        try:
            before = rollback.service.get_document(rollback.document_id)
            failed = rollback.submit(
                "redaction.apply",
                {
                    "expectedText": "SECRET ALPHA",
                    "pageIndex": 0,
                    "rects": [_rect(400, 400, 500, 450)],
                },
            )
            after = rollback.service.get_document(rollback.document_id)
            assert failed["status"] == "failed"
            assert "recoverable target text" in failed["error"]["message"]
            assert after["currentSha256"] == before["currentSha256"]
            assert after["revision"] == before["revision"]
        finally:
            rollback.close()
    finally:
        harness.close()


def test_comparison_reports_exact_and_changed_documents_without_mutating_source() -> None:
    source = _source_pdf()
    harness = Harness(source)
    try:
        exact = harness.service.create_document(source, "exact.pdf", document_id="exact")
        before = harness.service.get_document(harness.document_id)
        exact_job = harness.submit(
            "document.compare",
            {"compareDocumentId": exact["id"], "renderScale": 1},
        )
        assert exact_job["status"] == "succeeded", exact_job.get("error")
        assert exact_job["result"]["data"]["comparison"]["summary"] == {
            "changedPages": 0,
            "meanTextSimilarity": 1.0,
            "pageCountDelta": 0,
        }
        assert exact_job["artifacts"][0]["kind"] == "report"

        changed_document = pymupdf.open(stream=source, filetype="pdf")
        changed_document[0].insert_text((72, 140), "Added comparison evidence", fontsize=12)
        changed_document.new_page(width=612, height=792)
        changed = changed_document.tobytes()
        changed_document.close()
        changed_record = harness.service.create_document(changed, "changed.pdf", document_id="changed")
        changed_job = harness.submit(
            "document.compare",
            {"compareDocumentId": changed_record["id"], "renderScale": 1},
        )
        assert changed_job["status"] == "succeeded", changed_job.get("error")
        comparison = changed_job["result"]["data"]["comparison"]
        assert comparison["summary"]["changedPages"] == 2
        assert comparison["summary"]["pageCountDelta"] == 1
        assert comparison["pages"][0]["changedPixelCount"] > 0
        assert comparison["pages"][2]["changedPixelCount"] == 612 * 792
        assert comparison["target"]["sha256"] == hashlib.sha256(changed).hexdigest()
        after = harness.service.get_document(harness.document_id)
        assert after["currentSha256"] == before["currentSha256"]
        assert after["revision"] == before["revision"]
    finally:
        harness.close()
