from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from pdf_linux_engine import benchmark


def structural_fixture(path: Path) -> None:
    with pymupdf.open() as document:
        first = document.new_page(width=300, height=400)
        first.insert_text((40, 80), "FIRST PAGE", fontsize=16)
        first.insert_link(
            {
                "from": pymupdf.Rect(38, 62, 140, 84),
                "kind": pymupdf.LINK_URI,
                "uri": "https://example.com/first",
            }
        )
        second = document.new_page(width=500, height=600)
        second.insert_text((40, 80), "SECOND PAGE", fontsize=16)
        document.set_metadata({"author": "PDF Workbench", "title": "Structural benchmark fixture"})
        document.save(path, deflate=True, garbage=4, no_new_id=True)


@pytest.mark.parametrize("candidate", ["pikepdf", "pymupdf", "qpdf"])
def test_reorder_benchmark_measures_real_preservation(candidate: str, tmp_path: Path) -> None:
    source = tmp_path / "structural.pdf"
    structural_fixture(source)

    result = benchmark._run_operation(candidate, "reorder", source, None)  # noqa: SLF001

    assert result["pageCount"] == 2
    assert result["pageCountPreserved"] is True
    assert result["pageOrderReversed"] is True
    assert result["pageBoxesPreserved"] is True
    assert result["linksPreserved"] is True
    assert result["metadataPreserved"] is True
    assert result["sourceSizeBytes"] == source.stat().st_size
    assert result["sizeBytes"] > 0
