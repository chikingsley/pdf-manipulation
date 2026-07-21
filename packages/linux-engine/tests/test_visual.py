from pathlib import Path

import pymupdf
from pdf_linux_engine.visual import compare_page_renderings


def _text_pdf(text: str) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    page.insert_text((40, 80), text, fontname="helv", fontsize=14)
    result = document.tobytes()
    document.close()
    return result


def test_visual_diff_localizes_pixels_and_writes_evidence(tmp_path: Path) -> None:
    result = compare_page_renderings(
        _text_pdf("Before"),
        _text_pdf("After"),
        expected_change_bounds={"bottom": 110, "left": 35, "right": 100, "top": 135},
        output_directory=tmp_path,
    )

    assert result["changedPixels"] > 0
    assert result["outsideExpectedPixels"] == 0
    assert result["withinExpectedBounds"] is True
    assert set(result["artifacts"]) == {"after", "before", "diff"}
    assert all((tmp_path / name).is_file() for name in ("after.png", "before.png", "diff.png"))


def test_visual_diff_reports_changes_outside_declared_region() -> None:
    result = compare_page_renderings(
        _text_pdf("Before"),
        _text_pdf("After"),
        expected_change_bounds={"bottom": 0, "left": 0, "right": 10, "top": 10},
    )

    assert result["outsideExpectedPixels"] > 0
    assert result["withinExpectedBounds"] is False
