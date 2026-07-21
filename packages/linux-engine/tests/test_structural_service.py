from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_SCAN = REPOSITORY_ROOT / "experiments/fixtures/control/control_scan.pdf"
CONTROL_DIGITAL = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.pdf"


def request(
    document_id: str,
    source_sha256: str,
    capability: str,
    data: dict[str, Any],
    *,
    request_id: str,
) -> dict[str, Any]:
    return {
        "capability": capability,
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document"],
        "input": data,
        "quality": "reference",
        "requestId": request_id,
        "sourceSha256": source_sha256,
    }


def raw_image_hashes(source: bytes) -> list[str]:
    with pymupdf.open(stream=source, filetype="pdf") as document:
        return [
            hashlib.sha256(document.xref_stream_raw(int(image[0]))).hexdigest()
            for page in document
            for image in page.get_images(full=True)
        ]


def split_fixture() -> bytes:
    with pymupdf.open() as document:
        for text in ("FIRST", "", "SECOND", "THIRD"):
            page = document.new_page(width=300, height=400)
            if text:
                page.insert_text((40, 80), text, fontsize=14)
        document.set_toc([[1, "Opening", 1], [1, "Closing", 3]])
        return bytes(document.tobytes(garbage=4, deflate=True, no_new_id=True))


def test_service_merges_real_pdfs_and_preserves_the_scan_stream() -> None:
    service = LinuxEngineService()
    digital = service.create_document(CONTROL_DIGITAL.read_bytes(), CONTROL_DIGITAL.name, document_id="digital")
    scan_source = CONTROL_SCAN.read_bytes()
    service.create_document(scan_source, CONTROL_SCAN.name, document_id="scan")

    job = service.submit(
        request(
            "digital",
            digital["sourceSha256"],
            "document.merge",
            {
                "outputName": "controlled-combined.pdf",
                "sources": [{"documentId": "digital"}, {"documentId": "scan"}],
            },
            request_id="merge-real-digital-and-scan",
        )
    )

    assert job["status"] == "succeeded"
    assert job["result"]["document"]["pageCount"] == 2
    assert job["artifacts"][0]["name"] == "controlled-combined.pdf"
    assert job["result"]["data"]["sourceCount"] == 2
    output = service.save_document("digital")
    assert raw_image_hashes(output) == raw_image_hashes(scan_source)
    with pymupdf.open(stream=output, filetype="pdf") as document:
        assert "CLEARSCAN EDIT TEST 2026" in document[0].get_text()
        assert document.page_count == 2
    service.shutdown()


def test_service_duplicates_reorders_crops_resizes_and_adds_margins() -> None:
    service = LinuxEngineService()
    source = service.create_document(split_fixture(), "sections.pdf", document_id="sections")

    duplicate = service.submit(
        request(
            "sections",
            source["sourceSha256"],
            "page.duplicate",
            {"destinationIndex": 1, "pageIndex": 0},
            request_id="duplicate-first-page",
        )
    )
    assert duplicate["status"] == "succeeded"
    assert duplicate["result"]["document"]["pageCount"] == 5

    reorder = service.submit(
        request(
            "sections",
            source["sourceSha256"],
            "page.reorder",
            {"pageIndexes": [4, 3, 2, 1, 0]},
            request_id="reverse-pages",
        )
    )
    assert reorder["status"] == "succeeded"
    with pymupdf.open(stream=service.save_document("sections"), filetype="pdf") as document:
        assert "THIRD" in document[0].get_text()

    crop = service.submit(
        request(
            "sections",
            source["sourceSha256"],
            "page.crop",
            {
                "pageIndexes": [0],
                "rect": {"bottom": 20, "left": 20, "right": 280, "top": 380},
            },
            request_id="crop-first-page",
        )
    )
    assert crop["status"] == "succeeded"

    resize = service.submit(
        request(
            "sections",
            source["sourceSha256"],
            "page.resize",
            {"height": 500, "mode": "fit", "pageIndexes": [0], "width": 500},
            request_id="resize-first-page",
        )
    )
    assert resize["status"] == "succeeded"

    margins = service.submit(
        request(
            "sections",
            source["sourceSha256"],
            "page.margins.add",
            {"bottom": 10, "left": 10, "pageIndexes": [1], "right": 10, "top": 10},
            request_id="margin-second-page",
        )
    )
    assert margins["status"] == "succeeded"
    with pymupdf.open(stream=service.save_document("sections"), filetype="pdf") as document:
        assert document[0].rect == pymupdf.Rect(0, 0, 500, 500)
        assert document[1].rect == pymupdf.Rect(0, 0, 320, 420)
    service.shutdown()


def test_service_split_and_extract_register_downloadable_verified_documents() -> None:
    service = LinuxEngineService()
    source = service.create_document(split_fixture(), "sections.pdf", document_id="split-source")

    split = service.submit(
        request(
            "split-source",
            source["sourceSha256"],
            "document.split",
            {"level": 1, "strategy": "bookmarks"},
            request_id="split-at-bookmarks",
        )
    )

    assert split["status"] == "succeeded"
    outputs = split["result"]["data"]["outputs"]
    assert [output["pageIndexes"] for output in outputs] == [[0, 1], [2, 3]]
    assert [artifact["name"] for artifact in split["artifacts"]] == [
        "sections.part-001.Opening.pdf",
        "sections.part-002.Closing.pdf",
    ]
    for output in outputs:
        assert output["verification"]["ok"] is True
        assert service.get_document(output["documentId"])["pageCount"] == 2
        assert hashlib.sha256(service.save_document(output["documentId"])).hexdigest() == output["sha256"]

    extracted = service.submit(
        request(
            "split-source",
            source["sourceSha256"],
            "page.extract",
            {"pageIndexes": [0, 2]},
            request_id="extract-selected-pages",
        )
    )
    assert extracted["status"] == "succeeded"
    result = extracted["result"]["data"]["outputs"][0]
    assert result["pageIndexes"] == [0, 2]
    assert result["name"] == "sections.pages-1_3.pdf"
    assert service.get_document("split-source")["pageCount"] == 4
    service.shutdown()


def test_structural_validation_reports_the_right_operation_and_bounds() -> None:
    service = LinuxEngineService()
    source = service.create_document(split_fixture(), "sections.pdf", document_id="validation-source")

    with pytest.raises(ValueError, match=r"page\.resize input\.width must be greater than 0"):
        service.submit(
            request(
                "validation-source",
                source["sourceSha256"],
                "page.resize",
                {"height": 400, "pageIndexes": [0], "width": 0},
                request_id="reject-zero-width",
            )
        )

    with pytest.raises(ValueError, match=r"document\.split input\.maxInkFraction must be at most 1"):
        service.submit(
            request(
                "validation-source",
                source["sourceSha256"],
                "document.split",
                {"maxInkFraction": 1.1, "strategy": "blank-pages"},
                request_id="reject-impossible-blank-threshold",
            )
        )
    service.shutdown()
