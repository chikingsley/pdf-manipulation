from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any, NoReturn

import pdf_linux_engine.service as service_module
import pymupdf
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService
from pdf_linux_engine.visual import compare_page_renderings

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_PDF = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.pdf"
CONTROL_SCAN_PDF = REPOSITORY_ROOT / "experiments/fixtures/control/control_scan.pdf"
CONTROL_EDITED_PDF = REPOSITORY_ROOT / "experiments/fixtures/control/control_source_edited.pdf"


def replacement_request(document_id: str, run_id: str, source_sha256: str, text: str) -> dict[str, Any]:
    return {
        "capability": "text.replace",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document"],
        "input": {"runId": run_id, "text": text},
        "quality": "reference",
        "requestId": "base14-regression",
        "sourceSha256": source_sha256,
    }


def searchable_pdf_request(document_id: str, source_sha256: str) -> dict[str, Any]:
    return {
        "capability": "ocr.searchable-pdf.create",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document", "ocr-words"],
        "input": {"deskew": False, "languages": ["eng"], "rotatePages": False},
        "quality": "reference",
        "requestId": "controlled-searchable-scan",
        "sourceSha256": source_sha256,
    }


def scan_patch_request(document_id: str, source_sha256: str) -> dict[str, Any]:
    return {
        "capability": "scan.patch",
        "contractVersion": CONTRACT_VERSION,
        "documentId": document_id,
        "expectedArtifacts": ["document"],
        "input": {
            "pageIndex": 0,
            "rect": {
                "bottom": 662.4320068359375,
                "left": 72.0,
                "right": 520.1279907226562,
                "top": 706.4000015258789,
            },
            "sourceText": "CLEARSCAN EDIT TEST 2026",
            "text": "CLEARSCAN EDIT TEST 2027",
        },
        "quality": "reference",
        "requestId": "controlled-visible-scan-repair",
        "sourceSha256": source_sha256,
    }


def image_content_hashes(source: bytes) -> list[str]:
    hashes: list[str] = []
    with pymupdf.open(stream=source, filetype="pdf") as document:
        for page in document:
            hashes.extend(
                hashlib.sha256(document.xref_stream(int(image[0]))).hexdigest() for image in page.get_images(full=True)
            )
    return hashes


def encoded_image_stream_hashes(source: bytes) -> list[str]:
    hashes: list[str] = []
    with pymupdf.open(stream=source, filetype="pdf") as document:
        for page in document:
            hashes.extend(
                hashlib.sha256(document.xref_stream_raw(int(image[0]))).hexdigest()
                for image in page.get_images(full=True)
            )
    return hashes


def rendered_page_hash(source: bytes) -> str:
    with pymupdf.open(stream=source, filetype="pdf") as document:
        pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False)
    return hashlib.sha256(bytes(pixmap.samples)).hexdigest()


def assert_control_visible_scan_patch(service: LinuxEngineService, *, source: bytes, searchable: bytes) -> None:
    patch_job = service.submit(
        scan_patch_request(
            "searchable-control",
            service.get_document("searchable-control")["sourceSha256"],
        )
    )
    assert patch_job["status"] == "succeeded"
    patch = patch_job["result"]["data"]
    assert patch["font"]["family"] == "Liberation Sans"
    assert isinstance(patch["font"]["baseline"], float)
    assert isinstance(patch["font"]["letterSpacing"], float)
    assert isinstance(patch["font"]["originX"], float)
    assert patch["background"]["kind"] == "plain"
    assert patch["visibleReplacementText"] == "7"
    assert patch["textSpansRemoved"] > 0
    assert {warning["code"] for warning in patch_job["warnings"]} >= {
        "scan_patch_minimal_glyph_repair",
        "scan_patch_not_redaction",
    }

    patched = service.save_document("searchable-control")
    assert set(image_content_hashes(searchable)).issubset(image_content_hashes(patched))
    with pymupdf.open(stream=patched, filetype="pdf") as reopened:
        pymupdf_text = " ".join(reopened[0].get_text().split())
        assert pymupdf_text == "CLEARSCAN EDIT TEST 2027 The edit target is the final digit."
        assert "CLEARSCAN EDIT TEST 2026" not in pymupdf_text
    reader_text = {
        check["name"]: " ".join(check["details"].get("text", {}).values())
        for check in patch["verification"]["checks"]
        if "text" in check["details"]
    }
    expected_reader_text = "CLEARSCAN EDIT TEST 2027 The edit target is the final digit."
    assert " ".join(reader_text["pdfium-reopen-render"].split()) == expected_reader_text
    assert " ".join(reader_text["poppler-reopen-extract"].split()) == expected_reader_text

    localized = compare_page_renderings(
        searchable,
        patched,
        scale=3,
        expected_change_bounds=patch["changeBounds"],
        padding_points=1,
    )
    assert localized["withinExpectedBounds"] is True
    assert localized["outsideExpectedPixels"] == 0
    assert 0 < localized["changedFraction"] < 0.001
    source_error = compare_page_renderings(source, CONTROL_EDITED_PDF.read_bytes(), scale=3)
    patched_error = compare_page_renderings(patched, CONTROL_EDITED_PDF.read_bytes(), scale=3)
    assert patched_error["changedPixels"] < source_error["changedPixels"]


def test_base14_helvetica_fixture_remains_editable() -> None:
    """Regression: unembedded PDF Base-14 fonts must not require an extractable font stream."""
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    document = service.create_document(source, CONTROL_PDF.name, document_id="base14-control")
    target = next(run for run in service.get_text_runs("base14-control", 0) if "2026" in run["text"])

    job = service.submit(
        replacement_request(
            "base14-control",
            target["id"],
            document["sourceSha256"],
            "CLEARSCAN EDIT TEST 2027",
        )
    )

    assert job["status"] == "succeeded"
    replacement = job["result"]["data"]["replacement"]
    assert replacement["objectCountBefore"] == replacement["objectCountAfter"] == 2
    assert replacement["after"]["fontName"] == "Helvetica"
    output = service.save_document("base14-control")
    reopened = pymupdf.open(stream=output, filetype="pdf")
    assert "CLEARSCAN EDIT TEST 2027" in reopened[0].get_text()


def test_job_artifact_hash_and_engine_versions_describe_real_output() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    document = service.create_document(source, CONTROL_PDF.name, document_id="hash-control")
    target = next(run for run in service.get_text_runs("hash-control", 0) if "2026" in run["text"])
    job = service.submit(
        replacement_request(
            "hash-control",
            target["id"],
            document["sourceSha256"],
            "CLEARSCAN EDIT TEST 2029",
        )
    )

    output = service.save_document("hash-control")
    artifact = job["artifacts"][0]
    assert artifact["sha256"] == hashlib.sha256(output).hexdigest()
    assert artifact["sizeBytes"] == len(output)
    capabilities = service.capabilities()
    libraries = {item["name"]: item["version"] for item in capabilities["engine"]["libraries"]}
    assert libraries["PyMuPDF"] == pymupdf.__version__
    assert capabilities["limits"]["supportsCancellation"] is True
    assert capabilities["limits"]["supportsStreamingProgress"] is True


def test_real_scan_becomes_searchable_without_changing_image_content_or_pixels(tmp_path: Path) -> None:
    source = CONTROL_SCAN_PDF.read_bytes()
    service = LinuxEngineService(state_dir=tmp_path / "state")
    document = service.create_document(source, CONTROL_SCAN_PDF.name, document_id="searchable-control")

    job = service.submit(searchable_pdf_request("searchable-control", document["sourceSha256"]))

    assert job["status"] == "succeeded"
    result = job["result"]["data"]
    assert result["runtime"] == "openvino"
    assert result["pagesApplied"] == 1
    assert result["pagesSkipped"] == 0
    assert result["wordsInserted"] == 11
    assert "CLEARSCAN EDIT TEST 2026" in result["records"][0]["plain_text"]
    assert [artifact["kind"] for artifact in job["artifacts"]] == ["document", "ocr-words"]
    words_artifact = job["artifacts"][1]
    words = service.get_job_ocr_words(job["id"])
    assert words_artifact["sha256"] == hashlib.sha256(words).hexdigest()
    assert words_artifact["sizeBytes"] == len(words)

    output = service.save_document("searchable-control")
    assert encoded_image_stream_hashes(output) == encoded_image_stream_hashes(source)
    assert rendered_page_hash(output) == rendered_page_hash(source)
    with pymupdf.open(stream=output, filetype="pdf") as reopened:
        assert "CLEARSCAN EDIT TEST 2026" in reopened[0].get_text()
    output_document = service.get_document("searchable-control")
    assert output_document["pages"][0]["lane"] == "scan"
    assert output_document["pages"][0]["classification"]["evidence"]["hiddenTextCharacterCount"] > 0
    recognition_progress = [
        event["progress"]
        for event in service.get_job_events(job["id"])
        if event.get("progress", {}).get("phase") == "recognition"
    ]
    assert recognition_progress[-1]["completed"] == recognition_progress[-1]["total"] == 1

    assert_control_visible_scan_patch(service, source=source, searchable=output)
    service.shutdown()


def test_scan_patch_accepts_explicit_manual_typography_corrections() -> None:
    source = CONTROL_SCAN_PDF.read_bytes()
    service = LinuxEngineService()
    document = service.create_document(source, CONTROL_SCAN_PDF.name, document_id="manual-scan-style")
    request = scan_patch_request("manual-scan-style", document["sourceSha256"])
    request["requestId"] = "manual-scan-style-correction"
    request["input"].update(
        {
            "baselineOffset": 1.5,
            "fontFamily": "Liberation Serif",
            "fontSlant": "italic",
            "fontWeight": "bold",
            "letterSpacing": 0.75,
        }
    )

    job = service.submit(request)

    assert job["status"] == "succeeded"
    font = job["result"]["data"]["font"]
    assert font["family"] == "Liberation Serif"
    assert font["slant"] == "italic"
    assert font["weight"] == "bold"
    assert font["letterSpacing"] == 0.75
    service.shutdown()


def test_searchable_pdf_rejects_digital_page_without_force_rasterizing() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    document = service.create_document(source, CONTROL_PDF.name, document_id="digital-ocr-rejection")

    job = service.submit(searchable_pdf_request("digital-ocr-rejection", document["sourceSha256"]))

    assert job["status"] == "failed"
    assert job["error"]["message"] == "This document has no pages classified as scans"
    assert service.save_document("digital-ocr-rejection") == source
    assert service.get_document("digital-ocr-rejection")["revision"] == 0

    explicit_request = searchable_pdf_request("digital-ocr-rejection", document["sourceSha256"])
    explicit_request["requestId"] = "explicit-digital-ocr-rejection"
    explicit_request["input"]["pageIndexes"] = [0]
    explicit_job = service.submit(explicit_request)
    assert explicit_job["status"] == "failed"
    assert "classified as digital" in explicit_job["error"]["message"]
    service.shutdown()


def test_automatic_searchable_pdf_selection_skips_digital_pages_in_a_mixed_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_document = pymupdf.open()
    with pymupdf.open(CONTROL_PDF) as digital, pymupdf.open(CONTROL_SCAN_PDF) as scan:
        source_document.insert_pdf(digital)
        source_document.insert_pdf(scan)
    source = source_document.tobytes()
    source_document.close()
    service = LinuxEngineService()
    document = service.create_document(source, "mixed.pdf", document_id="mixed-auto-ocr")
    captured: dict[str, Any] = {}

    def fake_create_searchable_pdf_bytes(
        source: bytes,
        *,
        deskew: bool,
        document_name: str,
        languages: tuple[str, ...],
        jobs: int,
        page_indexes: tuple[int, ...],
        progress_callback: object,
        rotate_pages: bool,
        work_root: Path | None,
    ) -> NoReturn:
        del source, deskew, document_name, jobs, languages, progress_callback, rotate_pages, work_root
        captured["page_indexes"] = page_indexes
        raise RuntimeError("selection captured")

    monkeypatch.setattr("pdf_linux_engine.service.create_searchable_pdf_bytes", fake_create_searchable_pdf_bytes)
    job = service.submit(searchable_pdf_request("mixed-auto-ocr", document["sourceSha256"]))

    assert job["status"] == "failed"
    assert job["error"]["message"] == "selection captured"
    assert captured["page_indexes"] == (1,)
    service.shutdown()


def test_capabilities_advertise_only_active_ocr_models() -> None:
    service = LinuxEngineService()

    models = {model["name"]: model for model in service.capabilities()["models"]}

    assert set(models) == {
        "PP-OCRv6_det_small.onnx",
        "PP-OCRv6_rec_small.onnx",
        "arabic_PP-OCRv5_rec_mobile.onnx",
    }
    assert models["PP-OCRv6_det_small.onnx"]["version"] == "PP-OCRv6 small"
    assert models["arabic_PP-OCRv5_rec_mobile.onnx"]["version"] == "PP-OCRv5 Arabic mobile"
    assert service.capabilities()["limits"]["maxOcrPageWorkers"] == 1
    service.shutdown()


def test_ocr_page_worker_limit_rejects_accidental_memory_overcommit() -> None:
    with pytest.raises(ValueError, match="between one and 4"):
        LinuxEngineService(ocr_page_workers=5)


def test_identical_request_is_byte_deterministic_across_sessions() -> None:
    """Regression: PyMuPDF must not create a fresh trailer ID for every equivalent job."""

    def run_once() -> bytes:
        source = CONTROL_PDF.read_bytes()
        service = LinuxEngineService()
        document = service.create_document(source, CONTROL_PDF.name, document_id="deterministic-control")
        target = next(run for run in service.get_text_runs("deterministic-control", 0) if "2026" in run["text"])
        job = service.submit(
            replacement_request(
                "deterministic-control",
                target["id"],
                document["sourceSha256"],
                "CLEARSCAN EDIT TEST 2030",
            )
        )
        assert job["status"] == "succeeded"
        return service.save_document("deterministic-control")

    assert run_once() == run_once()


def test_inspection_and_independent_verification_report_real_structure() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    service.create_document(source, CONTROL_PDF.name, document_id="inspection-control")

    inspection = service.inspect_document("inspection-control")
    verification = service.verify_document("inspection-control")

    assert inspection["document"]["pageCount"] == 1
    assert inspection["pages"][0]["fontCount"] == 1
    assert inspection["fonts"][0]["baseFont"] == "Helvetica"
    assert inspection["fonts"][0]["embedded"] is False
    assert verification["ok"] is True
    assert {check["name"] for check in verification["checks"]} == {
        "pdfium-reopen-render",
        "pikepdf-reopen",
        "poppler-reopen-extract",
        "pymupdf-reopen",
        "qpdf-syntax",
    }


def test_copy_on_write_rolls_back_a_partially_applied_mutation() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    service.create_document(source, CONTROL_PDF.name, document_id="rollback-control")
    session = service.documents["rollback-control"]

    def fail_after_rotation() -> None:
        session.rotate_page(0, 1)
        raise RuntimeError("simulated failure after mutation")

    with pytest.raises(RuntimeError, match="simulated failure"):
        session.copy_on_write(fail_after_rotation, lambda _output: {"ok": True})

    assert service.save_document("rollback-control") == source
    assert service.get_document("rollback-control")["revision"] == 0
    assert service.get_document("rollback-control")["pages"][0]["rotation"] == 0


def test_invalid_reflow_options_are_rejected_before_a_job_is_queued() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService()
    document = service.create_document(source, CONTROL_PDF.name, document_id="invalid-reflow")
    target = service.get_text_runs("invalid-reflow", 0)[0]
    request = {
        "capability": "text.reflow",
        "contractVersion": CONTRACT_VERSION,
        "documentId": "invalid-reflow",
        "input": {
            "fitPolicy": "adjust-tracking",
            "maxTrackingReduction": "tight",
            "runId": target["id"],
            "text": "Replacement",
        },
        "requestId": "invalid-reflow-options",
        "sourceSha256": document["sourceSha256"],
    }

    with pytest.raises(TypeError, match="finite number"):
        service.submit(request)

    assert service.jobs == {}
    service.shutdown()


def test_durable_state_and_idempotency_survive_restart(tmp_path: Path) -> None:
    source = CONTROL_PDF.read_bytes()
    state_dir = tmp_path / "state"
    service = LinuxEngineService(state_dir=state_dir)
    document = service.create_document(source, CONTROL_PDF.name, document_id="durable-control")
    target = next(run for run in service.get_text_runs("durable-control", 0) if "2026" in run["text"])
    request = replacement_request(
        "durable-control",
        target["id"],
        document["sourceSha256"],
        "CLEARSCAN EDIT TEST 2031",
    )
    request["idempotencyKey"] = "durable-replacement"
    first = service.submit(request)
    output = service.save_document("durable-control")
    service.shutdown()

    restored = LinuxEngineService(state_dir=state_dir)
    repeated = restored.submit({**request, "requestId": "retry-after-restart"})

    assert repeated["id"] == first["id"]
    assert restored.save_document("durable-control") == output
    assert restored.get_document("durable-control")["revision"] == 1
    conflicting = {**request, "input": {**request["input"], "text": "different"}}
    with pytest.raises(ValueError, match="different operation"):
        restored.submit(conflicting)
    restored.shutdown()


def test_restore_rehydrates_exact_source_current_revision_and_identity() -> None:
    source = CONTROL_PDF.read_bytes()
    with pymupdf.open(stream=source, filetype="pdf") as document:
        metadata = document.metadata
        metadata["title"] = "Retained current revision"
        document.set_metadata(metadata)
        current = document.tobytes()
    service = LinuxEngineService()

    restored = service.restore_document(
        source,
        current,
        "restored-control.pdf",
        document_id="restored-control",
        revision=7,
    )

    assert restored["id"] == "restored-control"
    assert restored["revision"] == 7
    assert restored["sourceSha256"] == hashlib.sha256(source).hexdigest()
    assert restored["currentSha256"] == hashlib.sha256(current).hexdigest()
    assert service.save_source_document("restored-control") == source
    assert service.save_document("restored-control") == current
    with pytest.raises(ValueError, match="could not open"):
        service.create_document(b"not a PDF", "invalid.pdf", document_id="restored-control")
    assert service.save_document("restored-control") == current
    service.shutdown()


def test_document_complexity_guard_rejects_page_bomb_before_processing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pymupdf.open() as document:
        document.new_page()
        document.new_page()
        source = document.tobytes()
    monkeypatch.setattr(service_module, "MAX_DOCUMENT_PAGES", 1)
    service = LinuxEngineService()

    with pytest.raises(ValueError, match="2 pages; the engine limit is 1"):
        service.create_document(source, "page-bomb.pdf")

    assert service.documents == {}
    service.shutdown()


def test_queued_job_can_be_canceled_before_execution() -> None:
    source = CONTROL_PDF.read_bytes()
    service = LinuxEngineService(max_workers=1)
    document = service.create_document(source, CONTROL_PDF.name, document_id="cancel-control")
    target = next(run for run in service.get_text_runs("cancel-control", 0) if "2026" in run["text"])
    blocker = threading.Event()
    occupied = service._executor.submit(blocker.wait)  # noqa: SLF001 - deterministic queued-cancel regression.
    job = service.submit(
        replacement_request(
            "cancel-control",
            target["id"],
            document["sourceSha256"],
            "CLEARSCAN EDIT TEST 2032",
        ),
        wait=False,
    )

    canceled = service.cancel_job(job["id"])
    blocker.set()
    occupied.result(timeout=5)
    events = service.get_job_events(job["id"])
    service.shutdown()

    assert canceled["status"] == "canceled"
    assert events[-1]["type"] == "job.canceled"
