from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

CURRENT_RESUME = Path("/home/simon/github/jobkit/job-search/resumes/pdfs/Chibuzor Ejimofor - Resume.pdf")
LONG_TITLE = (
    "Senior Project Manager - Global Site Engineering, Construction, Commissioning, and Capital Project Delivery"
)


def test_layout_traverses_nested_forms_and_keeps_container_provenance() -> None:
    source = pymupdf.open()
    source_page = source.new_page(width=200, height=100)
    source_page.insert_text((20, 50), "Nested form text", fontname="helv", fontsize=12)
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    page.show_pdf_page(pymupdf.Rect(20, 20, 280, 180), source, 0)

    service = LinuxEngineService()
    service.create_document(document.tobytes(), "nested-form.pdf", document_id="nested-form")
    model = service.get_document_model("nested-form")
    service.shutdown()

    forms = [item for item in model["objects"] if item["kind"] == "form"]
    text_object = next(item for item in model["objects"] if item["kind"] == "text")
    assert len(forms) == 2
    assert [run["text"] for run in model["textRuns"]] == ["Nested form text"]
    assert text_object["editability"] == "direct"
    assert text_object["source"]["containerXrefs"]


def test_vector_glyph_pattern_routes_to_reconstruction() -> None:
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    for index in range(7):
        page.draw_rect(
            pymupdf.Rect(20 + index * 12, 50, 26 + index * 12, 62),
            color=None,
            fill=(0, 0, 0),
        )

    service = LinuxEngineService()
    service.create_document(document.tobytes(), "outline.pdf", document_id="outline")
    model = service.get_document_model("outline")
    service.shutdown()

    warning = next(item for item in model["warnings"] if item["code"] == "outline_text_candidate")
    candidate = next(item for item in model["objects"] if item["id"] == warning["objectId"])
    assert candidate["editability"] == "reconstruct"
    assert candidate["kind"] == "path"


def test_two_column_reflow_moves_only_its_dependency_column() -> None:
    fixture = pymupdf.open()
    page = fixture.new_page(width=500, height=400)
    for y, left, right in (
        (100, "Left column title", "Right column title"),
        (130, "Left downstream one", "Right downstream one"),
        (160, "Left downstream two", "Right downstream two"),
    ):
        page.insert_text((40, y), left, fontname="helv", fontsize=12)
        page.insert_text((300, y), right, fontname="helv", fontsize=12)
    service = LinuxEngineService()
    document = service.create_document(fixture.tobytes(), "two-columns.pdf", document_id="two-columns")
    model = service.get_document_model("two-columns")
    before_runs = service.get_text_runs("two-columns", 0)
    target = next(run for run in before_runs if run["text"] == "Left column title")
    left_before = next(run for run in before_runs if run["text"] == "Left downstream one")
    right_before = next(run for run in before_runs if run["text"] == "Right downstream one")

    job = service.submit(
        {
            "capability": "text.reflow",
            "contractVersion": CONTRACT_VERSION,
            "documentId": "two-columns",
            "expectedArtifacts": ["document"],
            "input": {
                "fallbackPolicy": "compatible",
                "fitPolicy": "wrap-frame",
                "runId": target["id"],
                "text": "Left column title extended across enough words to wrap into another line",
            },
            "quality": "reference",
            "requestId": "two-column-reflow",
            "sourceSha256": document["sourceSha256"],
        }
    )
    after_runs = service.get_text_runs("two-columns", 0)
    left_after = next(run for run in after_runs if run["text"] == "Left downstream one")
    right_after = next(run for run in after_runs if run["text"] == "Right downstream one")
    service.shutdown()

    columns = [region for region in model["regions"] if region["kind"] == "column"]
    assert len(columns) == 2
    assert job["status"] == "succeeded"
    reflow = job["result"]["data"]["reflow"]
    assert reflow["dependencyGraph"]["columnIndex"] == 0
    assert len(reflow["renderedLines"]) > 1
    assert left_after["bounds"]["top"] == pytest.approx(left_before["bounds"]["top"] - reflow["shiftedByPoints"])
    assert right_after["bounds"] == right_before["bounds"]


@pytest.mark.skipif(not CURRENT_RESUME.is_file(), reason="Current real resume corpus is unavailable")
def test_real_resume_long_title_reflows_around_date_and_preserves_untouched_pixels() -> None:
    source = CURRENT_RESUME.read_bytes()
    before_pdf = pymupdf.open(stream=source, filetype="pdf")
    before_page = before_pdf[0]
    before_pixmap = before_page.get_pixmap(alpha=False)
    service = LinuxEngineService()
    document = service.create_document(source, CURRENT_RESUME.name, document_id="real-reflow")
    runs = service.get_text_runs("real-reflow", 0)
    target = next(run for run in runs if run["text"] == "Senior Project Manager - Site Engineering and Construction")
    anchor = next(run for run in runs if run["text"] == "2022 to Present")
    arcadis = next(run for run in runs if run["text"] == "Arcadis Inc.")
    request = {
        "capability": "text.reflow",
        "contractVersion": CONTRACT_VERSION,
        "documentId": "real-reflow",
        "expectedArtifacts": ["document"],
        "input": {
            "fallbackPolicy": "exact-only",
            "fitPolicy": "wrap-frame",
            "runId": target["id"],
            "text": LONG_TITLE,
        },
        "quality": "reference",
        "requestId": "real-resume-long-title",
        "sourceSha256": document["sourceSha256"],
    }

    job = service.submit(request)

    assert job["status"] == "succeeded"
    reflow = job["result"]["data"]["reflow"]
    assert reflow["renderedLines"] == [
        "Senior Project Manager - Global Site Engineering, Construction, Commissioning, and Capital",
        "Project Delivery",
    ]
    assert reflow["shiftedByPoints"] == pytest.approx(11.8000183)
    assert reflow["fallback"]["source"] == "exact-full-font"
    assert reflow["fallback"]["family"] == "Liberation Sans"
    assert reflow["fallback"]["licenseSpdx"] == "OFL-1.1"
    assert reflow["fallback"]["sha256"] == hashlib.sha256(Path(reflow["fallback"]["path"]).read_bytes()).hexdigest()
    assert reflow["fallback"]["version"] == "Version 2.1.5"
    assert reflow["anchors"][0]["text"] == "2022 to Present"
    assert reflow["anchors"][0]["bounds"] == anchor["bounds"]
    assert job["result"]["data"]["verification"]["ok"] is True

    output = service.save_document("real-reflow")
    after_pdf = pymupdf.open(stream=output, filetype="pdf")
    after_page = after_pdf[0]
    after_pixmap = after_page.get_pixmap(alpha=False)
    after_text = after_page.get_text()
    after_runs = service.get_text_runs("real-reflow", 0)
    after_anchor = next(run for run in after_runs if run["text"] == "2022 to Present")
    after_arcadis = next(run for run in after_runs if run["text"] == "Arcadis Inc.")
    max_bottom = max(
        span["bbox"][3]
        for block in after_page.get_text("dict")["blocks"]
        for line in block.get("lines", [])
        for span in line.get("spans", [])
    )
    service.shutdown()

    assert all(line in after_text for line in reflow["renderedLines"])
    assert after_anchor["bounds"] == anchor["bounds"]
    assert after_arcadis["bounds"]["left"] == pytest.approx(arcadis["bounds"]["left"])
    assert after_arcadis["bounds"]["top"] == pytest.approx(arcadis["bounds"]["top"] - reflow["shiftedByPoints"])
    assert max_bottom <= after_page.rect.height - 18
    assert _pixels_above(before_pixmap, target["bounds"]["top"]) == _pixels_above(after_pixmap, target["bounds"]["top"])


def _pixels_above(pixmap: pymupdf.Pixmap, contract_top: float) -> bytes:
    page_height = pixmap.height
    row = max(0, min(page_height, round(page_height - contract_top)))
    return bytes(pixmap.samples[: row * pixmap.width * pixmap.n])
