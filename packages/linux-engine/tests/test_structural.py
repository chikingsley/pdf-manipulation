from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest
from pdf_linux_engine.structural import (
    StructuralSource,
    add_page_margins,
    crop_pages,
    extract_pages,
    insert_document,
    merge_documents,
    normalize_page_boxes,
    rebuild_page_order,
    resize_pages,
    split_document,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_SCAN = REPOSITORY_ROOT / "experiments/fixtures/control/control_scan.pdf"
CONTROL_DIGITAL = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.pdf"


def image_stream_hashes(source: bytes) -> list[str]:
    with pymupdf.open(stream=source, filetype="pdf") as document:
        return [
            hashlib.sha256(document.xref_stream_raw(int(image[0]))).hexdigest()
            for page in document
            for image in page.get_images(full=True)
        ]


def synthetic_sections() -> bytes:
    with pymupdf.open() as document:
        first = document.new_page(width=300, height=400)
        first.insert_text((40, 80), "SECTION ONE", fontsize=14)
        first.insert_link(
            {
                "from": pymupdf.Rect(38, 62, 145, 84),
                "kind": pymupdf.LINK_URI,
                "uri": "https://example.com/one",
            }
        )
        document.new_page(width=300, height=400)
        third = document.new_page(width=300, height=400)
        third.insert_text((40, 80), "SECTION TWO", fontsize=14)
        fourth = document.new_page(width=300, height=400)
        fourth.insert_text((40, 80), "TAIL", fontsize=14)
        document.set_metadata({"author": "PDF Workbench", "title": "Structural fixture"})
        document.set_toc([[1, "First", 1], [1, "Second", 3]])
        return bytes(document.tobytes(garbage=4, deflate=True, no_new_id=True))


def test_merge_and_extract_preserve_real_scan_streams_and_digital_pages() -> None:
    digital_bytes = CONTROL_DIGITAL.read_bytes()
    scan_bytes = CONTROL_SCAN.read_bytes()
    digital = StructuralSource("digital", CONTROL_DIGITAL.name, digital_bytes)
    scan = StructuralSource("scan", CONTROL_SCAN.name, scan_bytes)

    data, merged = merge_documents([digital, scan], output_name="combined.pdf")

    with pymupdf.open(stream=merged, filetype="pdf") as document:
        assert document.page_count == 2
        assert "CLEARSCAN EDIT TEST 2026" in document[0].get_text()
        assert document.get_toc() == [[1, "control_source", 1], [1, "control_scan", 2]]
    assert image_stream_hashes(merged) == image_stream_hashes(scan_bytes)
    assert data["manifest"]["sources"][0]["sha256"] == hashlib.sha256(digital_bytes).hexdigest()
    assert data["manifest"]["outputs"][0]["sha256"] == hashlib.sha256(merged).hexdigest()

    extracted = extract_pages(StructuralSource("merged", "combined.pdf", merged), (1,))
    assert extracted.name == "combined.page-2.pdf"
    assert image_stream_hashes(extracted.pdf_bytes) == image_stream_hashes(scan_bytes)


def test_split_strategies_have_deterministic_names_page_groups_and_hashes() -> None:
    source_bytes = synthetic_sections()
    source = StructuralSource("sections", "Sections.pdf", source_bytes)

    blank_parts = split_document(
        source,
        options={"keepBlankPages": False, "strategy": "blank-pages"},
    )
    bookmark_parts = split_document(source, options={"level": 1, "strategy": "bookmarks"})
    range_parts = split_document(
        source,
        options={
            "ranges": [
                {"endPageIndex": 1, "name": "Opening", "startPageIndex": 0},
                {"endPageIndex": 3, "name": "Closing", "startPageIndex": 2},
            ],
            "strategy": "ranges",
        },
    )
    selected_parts = split_document(
        source,
        options={
            "groups": [
                {"name": "Odd", "pageIndexes": [0, 2]},
                {"name": "Last", "pageIndexes": [3]},
            ],
            "strategy": "selected-pages",
        },
    )

    assert [part.page_indexes for part in blank_parts] == [(0,), (2, 3)]
    assert [part.page_indexes for part in bookmark_parts] == [(0, 1), (2, 3)]
    assert [part.name for part in bookmark_parts] == [
        "Sections.part-001.First.pdf",
        "Sections.part-002.Second.pdf",
    ]
    assert [part.page_indexes for part in range_parts] == [(0, 1), (2, 3)]
    assert [part.page_indexes for part in selected_parts] == [(0, 2), (3,)]
    size_parts = split_document(source, options={"maxBytes": 1600, "strategy": "file-size"})
    assert [part.page_indexes for part in size_parts] == [(0, 1), (2, 3)]
    assert all(len(part.pdf_bytes) <= 1600 for part in size_parts)
    repeated = split_document(source, options={"level": 1, "strategy": "bookmarks"})
    assert [(part.name, part.sha256) for part in repeated] == [(part.name, part.sha256) for part in bookmark_parts]


def test_insert_duplicate_and_reorder_copy_page_objects_without_rasterization() -> None:
    source_bytes = synthetic_sections()
    source = StructuralSource("sections", "Sections.pdf", source_bytes)
    inserted = StructuralSource("insert", CONTROL_DIGITAL.name, CONTROL_DIGITAL.read_bytes())

    insert_result, inserted_bytes = insert_document(source, inserted, destination_index=2)
    assert insert_result["insertedPageCount"] == 1
    with pymupdf.open(stream=inserted_bytes, filetype="pdf") as document:
        assert document.page_count == 5
        assert "CLEARSCAN EDIT TEST 2026" in document[2].get_text()

    duplicate_result, duplicated = rebuild_page_order(
        source,
        (0, 0, 1, 2, 3),
        operation="page.duplicate",
    )
    assert duplicate_result["pageCount"] == 5
    with pymupdf.open(stream=duplicated, filetype="pdf") as document:
        assert document[0].get_text() == document[1].get_text()

    reorder_result, reordered = rebuild_page_order(
        source,
        (3, 2, 1, 0),
        operation="page.reorder",
    )
    assert reorder_result["pageIndexes"] == [3, 2, 1, 0]
    with pymupdf.open(stream=reordered, filetype="pdf") as document:
        assert "TAIL" in document[0].get_text()
        assert "SECTION ONE" in document[3].get_text()


def test_crop_normalize_resize_and_margins_preserve_vector_text_and_links() -> None:
    source_bytes = synthetic_sections()
    source = StructuralSource("sections", "Sections.pdf", source_bytes)

    _, cropped = crop_pages(
        source,
        page_indexes=(0,),
        rect={"bottom": 20, "left": 20, "right": 280, "top": 380},
    )
    with pymupdf.open(stream=cropped, filetype="pdf") as document:
        assert tuple(document[0].cropbox) == pytest.approx((20, 20, 280, 380))
        assert "SECTION ONE" in document[0].get_text()

    _, normalized = normalize_page_boxes(source, page_indexes=(0,), reference="media")
    with pymupdf.open(stream=normalized, filetype="pdf") as document:
        page = document[0]
        assert tuple(page.cropbox) == pytest.approx(tuple(page.mediabox))
        assert tuple(page.artbox) == pytest.approx(tuple(page.mediabox))

    _, resized = resize_pages(source, height=500, mode="fit", page_indexes=(0,), width=500)
    with pymupdf.open(stream=resized, filetype="pdf") as document:
        assert document[0].rect == pymupdf.Rect(0, 0, 500, 500)
        assert "SECTION ONE" in document[0].get_text()
        assert document[0].get_links()[0]["uri"] == "https://example.com/one"
        assert document[1].rect == pymupdf.Rect(0, 0, 300, 400)
        assert document.metadata["title"] == "Structural fixture"

    _, margin_output = add_page_margins(
        source,
        bottom=20,
        left=40,
        page_indexes=(0,),
        right=40,
        top=20,
    )
    with pymupdf.open(stream=margin_output, filetype="pdf") as document:
        assert document[0].rect == pymupdf.Rect(0, 0, 380, 440)
        assert "SECTION ONE" in document[0].get_text()
        link = document[0].get_links()[0]
        assert link["from"].x0 == pytest.approx(78)
        assert link["from"].y0 == pytest.approx(82)


def test_resize_rejects_annotations_instead_of_losing_them() -> None:
    with pymupdf.open() as document:
        page = document.new_page(width=300, height=400)
        page.insert_text((40, 80), "ANNOTATED")
        page.add_text_annot((50, 100), "Keep me")
        source = StructuralSource("annotated", "annotated.pdf", bytes(document.tobytes()))

    with pytest.raises(ValueError, match="annotation movement"):
        resize_pages(source, height=500, mode="fit", page_indexes=(0,), width=500)
