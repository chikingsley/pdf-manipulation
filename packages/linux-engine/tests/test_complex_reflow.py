from __future__ import annotations

import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import pymupdf
import pypdfium2 as pdfium
import pytest
from pdf_linux_engine.service import CONTRACT_VERSION, LinuxEngineService

LIBERATION_SANS = Path("/usr/share/fonts/liberation/LiberationSans-Regular.ttf")
NOTO_ARABIC = next(
    (
        path
        for path in (
            Path("/home/simon/.local/share/fonts/NotoSansArabic.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"),
        )
        if path.is_file()
    ),
    Path("NotoSansArabic-unavailable.ttf"),
)
NOTO_DEVANAGARI = next(
    (
        path
        for path in (
            Path("/home/simon/.local/share/fonts/NotoSansDevanagari.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        )
        if path.is_file()
    ),
    Path("NotoSansDevanagari-unavailable.ttf"),
)
BIDI_CONTROLS = str.maketrans("", "", "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


def _source_with_placeholder(font_path: Path, *, rotate: int = 0) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=400, height=200)
    page.insert_font(fontname="fixture", fontfile=str(font_path))
    point = (30, 70) if rotate == 0 else (80, 170)
    page.insert_text(point, "EDIT ME", fontname="fixture", fontsize=20, rotate=rotate)
    return document.tobytes()


def _vertical_source(font_path: Path) -> bytes:
    document = pymupdf.open()
    page = document.new_page(width=300, height=300)
    page.insert_font(fontname="fixture", fontfile=str(font_path))
    page.insert_text((40, 100), "VERTICAL", fontname="fixture", fontsize=18)
    font_xref = int(page.get_fonts(full=True)[0][0])
    document.xref_set_key(font_xref, "Encoding", "/Identity-V")
    return document.tobytes()


def _reflow(font_path: Path, replacement: str) -> tuple[dict[str, Any], bytes]:
    source = _source_with_placeholder(font_path)
    service = LinuxEngineService()
    document = service.create_document(source, "complex-script.pdf", document_id="complex-script")
    target = service.get_text_runs("complex-script", 0)[0]
    job = service.submit(
        {
            "capability": "text.reflow",
            "contractVersion": CONTRACT_VERSION,
            "documentId": "complex-script",
            "expectedArtifacts": ["document"],
            "input": {
                "fallbackPolicy": "exact-only",
                "fitPolicy": "preserve-size",
                "frame": {"bottom": 20, "left": 30, "right": 370, "top": 180},
                "runId": target["id"],
                "text": replacement,
            },
            "quality": "reference",
            "requestId": "complex-script-reflow",
            "sourceSha256": document["sourceSha256"],
        }
    )
    output = service.save_document("complex-script")
    service.shutdown()
    return job, output


def _pdfium_text(output: bytes) -> str:
    document = pdfium.PdfDocument(output)
    return document[0].get_textpage().get_text_range()


def _poppler_text(output: bytes) -> str:
    pdftotext = shutil.which("pdftotext")
    if pdftotext is None:
        pytest.skip("Poppler pdftotext is unavailable")
    result = subprocess.run(  # noqa: S603 - executable is resolved locally and receives no user-controlled args.
        [pdftotext, "-", "-"],
        input=output,
        capture_output=True,
        check=True,
    )
    return result.stdout.decode().translate(BIDI_CONTROLS).replace("\x0c", "").strip()


@pytest.mark.parametrize(
    ("font_path", "replacement"),
    [
        (LIBERATION_SANS, "office affine Cafe\u0301"),
        (NOTO_ARABIC, "مرحبا بالعالم الجديد"),
        (NOTO_ARABIC, "Project 2026 — مرحبا بالعالم"),
        (NOTO_DEVANAGARI, "नमस्ते सुंदर दुनिया"),
    ],
)
def test_complex_reflow_is_shaped_and_extracts_as_logical_unicode(font_path: Path, replacement: str) -> None:
    if not font_path.is_file():
        pytest.skip(f"Required test font is unavailable: {font_path}")

    job, output = _reflow(font_path, replacement)

    assert job["status"] == "succeeded"
    reflow = job["result"]["data"]["reflow"]
    assert reflow["shape"]["requiresComplexRenderer"] is True
    assert job["result"]["data"]["verification"]["ok"] is True
    expected = unicodedata.normalize("NFC", replacement)
    pdfium_text = unicodedata.normalize("NFC", _pdfium_text(output))
    poppler_text = unicodedata.normalize("NFC", _poppler_text(output))
    if "Project 2026" in replacement and "مرحبا" in replacement:
        assert "Project" in pdfium_text
        assert "2026" in pdfium_text
        assert "مرحبا بالعالم" in pdfium_text
        assert "Project" in poppler_text
        assert "2026" in poppler_text
        assert "مرحبا بالعالم" in poppler_text
        assert job["warnings"][0]["code"] == "mixed_bidi_extraction_order"
    else:
        assert pdfium_text == expected
        assert poppler_text == expected


@pytest.mark.skipif(not LIBERATION_SANS.is_file(), reason="Liberation Sans is unavailable")
def test_rotated_text_is_detected_and_routed_to_reconstruction() -> None:
    source = _source_with_placeholder(LIBERATION_SANS, rotate=90)
    service = LinuxEngineService()
    service.create_document(source, "rotated.pdf", document_id="rotated")
    model = service.get_document_model("rotated")
    target = service.get_text_runs("rotated", 0)[0]

    job = service.submit(
        {
            "capability": "text.reflow",
            "contractVersion": CONTRACT_VERSION,
            "documentId": "rotated",
            "input": {
                "fallbackPolicy": "exact-only",
                "fitPolicy": "preserve-size",
                "runId": target["id"],
                "text": "Rotated replacement",
            },
            "requestId": "rotated-reflow",
        }
    )
    service.shutdown()

    assert model["lines"][0]["writingMode"] == "rotated"
    assert job["status"] == "failed"
    assert "reconstruction" in job["error"]["message"]


@pytest.mark.skipif(not LIBERATION_SANS.is_file(), reason="Liberation Sans is unavailable")
def test_vertical_text_is_detected_and_routed_to_reconstruction() -> None:
    service = LinuxEngineService()
    service.create_document(_vertical_source(LIBERATION_SANS), "vertical.pdf", document_id="vertical")
    model = service.get_document_model("vertical")
    target = service.get_text_runs("vertical", 0)[0]

    job = service.submit(
        {
            "capability": "text.reflow",
            "contractVersion": CONTRACT_VERSION,
            "documentId": "vertical",
            "input": {
                "fallbackPolicy": "exact-only",
                "fitPolicy": "preserve-size",
                "runId": target["id"],
                "text": "V",
            },
            "requestId": "vertical-reflow",
        }
    )
    service.shutdown()

    assert {line["writingMode"] for line in model["lines"]} == {"vertical"}
    assert {line["direction"] for line in model["lines"]} == {"ttb"}
    assert job["status"] == "failed"
    assert "Vertical-writing" in job["error"]["message"]
    assert "reconstruction" in job["error"]["message"]
