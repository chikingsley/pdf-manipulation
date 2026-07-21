from __future__ import annotations

from pathlib import Path

import pymupdf
from pdf_linux_engine.classification import classify_document, classify_page

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_DIRECTORY = REPOSITORY_ROOT / "experiments/fixtures/control"
SEARCHABLE_SCAN = (
    REPOSITORY_ROOT
    / "runs/dli-persian/units-01-05-listening/triage-pages-1-10/compare-page7/rapidocr"
    / "Units 01-05 Listening.pages-1-10.searchable.pdf"
)


def test_classifies_real_digital_scan_and_hidden_searchable_pages() -> None:
    with pymupdf.open(CONTROL_DIRECTORY / "control_source.pdf") as document:
        digital = classify_page(document[0])
    with pymupdf.open(CONTROL_DIRECTORY / "control_scan.pdf") as document:
        scan = classify_page(document[0])
    with pymupdf.open(SEARCHABLE_SCAN) as document:
        searchable = classify_page(document[6])

    assert digital["lane"] == "digital"
    assert digital["classification"]["confidence"] >= 0.8
    assert digital["classification"]["evidence"]["visibleTextCharacterCount"] > 20
    assert scan["lane"] == "scan"
    assert scan["classification"]["confidence"] >= 0.85
    assert scan["classification"]["reasons"] == ["full_page_raster", "insufficient_visible_text"]
    assert searchable["lane"] == "scan"
    assert searchable["classification"]["evidence"]["hiddenTextCharacterCount"] > 20
    assert "hidden_searchable_text" in searchable["classification"]["reasons"]


def test_classifies_full_page_raster_plus_visible_text_as_mixed() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_image(page.rect, filename=CONTROL_DIRECTORY / "control_source.png")
    page.insert_text((72, 720), "Visible digital annotation over the scan", fontsize=14)

    result = classify_page(page)

    assert result["lane"] == "mixed"
    assert result["classification"]["reasons"] == ["full_page_raster", "visible_digital_text"]
    assert classify_document(["digital", "scan", "mixed"]) == "mixed"
    document.close()


def test_uses_union_coverage_for_tiled_scan_images() -> None:
    document = pymupdf.open()
    page = document.new_page(width=612, height=792)
    page.insert_image(
        pymupdf.Rect(0, 0, 306, 792),
        filename=CONTROL_DIRECTORY / "control_source.png",
        keep_proportion=False,
    )
    page.insert_image(
        pymupdf.Rect(306, 0, 612, 792),
        filename=CONTROL_DIRECTORY / "control_source.png",
        keep_proportion=False,
    )

    result = classify_page(page)

    assert result["lane"] == "scan"
    assert result["imageCoverage"] == 1
    assert result["classification"]["evidence"]["fullPageImageCount"] == 0
    document.close()
