from __future__ import annotations

import hashlib
from pathlib import Path

import pymupdf
import pytest
from pdf_pipeline.ocr.geometry import estimate_deskew
from pdf_pipeline.ocr.rebuild import load_page_records
from pdf_pipeline.ocr.schema import BBox, LineRecord, PageRecord, WordRecord
from pdf_pipeline.ocr.workflows.searchable import SearchableOptions, run_searchable_pdf
from PIL import Image

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_IMAGE = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.png"


def _fake_recognize_page(
    *,
    input_file: Path,
    options: object,
    source_pdf: Path,
    page_number: int,
    width: int,
    height: int,
    dpi: float,
) -> PageRecord:
    del input_file, options
    box = BBox(left=width * 0.1, top=height * 0.1, right=width * 0.9, bottom=height * 0.2)
    text = f"geometry page {page_number}"
    return PageRecord(
        dpi=dpi,
        height=height,
        lines=[
            LineRecord(
                bbox=box,
                id=f"p{page_number:04d}-l0001",
                text=text,
                words=[
                    WordRecord(
                        bbox=box,
                        id=f"p{page_number:04d}-l0001-w0001",
                        text=text,
                    )
                ],
            )
        ],
        page_number=page_number,
        plain_text=text,
        source_image=str(source_pdf),
        width=width,
    )


def _save_image_pdf(path: Path, images: list[tuple[Path, float, float]]) -> None:
    with pymupdf.open() as document:
        for image, width, height in images:
            page = document.new_page(width=width, height=height)
            page.insert_image(page.rect, filename=str(image))
        document.save(path)


def _image_stream_hashes(path: Path) -> list[str]:
    hashes: list[str] = []
    with pymupdf.open(path) as document:
        seen: set[int] = set()
        for page in document:
            for image in page.get_images(full=True):
                xref = int(image[0])
                if xref in seen:
                    continue
                seen.add(xref)
                hashes.append(hashlib.sha256(document.xref_stream_raw(xref)).hexdigest())
    return hashes


def test_searchable_writer_preserves_crop_rotation_and_mixed_resolution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    low_resolution = tmp_path / "low.png"
    with Image.open(CONTROL_IMAGE) as image:
        image.convert("RGB").resize((1275, 1650)).save(low_resolution, dpi=(150, 150))
    source = tmp_path / "geometry.pdf"
    output = tmp_path / "geometry.searchable.pdf"
    words = tmp_path / "geometry.words.jsonl"
    _save_image_pdf(
        source,
        [
            (CONTROL_IMAGE, 612, 792),
            (low_resolution, 612, 792),
            (CONTROL_IMAGE, 612, 792),
        ],
    )
    with pymupdf.open(source) as document:
        document[0].set_cropbox(pymupdf.Rect(36, 36, 576, 756))
        document[2].set_rotation(90)
        document.save(tmp_path / "geometry-mutated.pdf")
    source = tmp_path / "geometry-mutated.pdf"
    monkeypatch.setattr("pdf_pipeline.ocr.plugin._recognize_page", _fake_recognize_page)

    exit_code = run_searchable_pdf(
        SearchableOptions(
            input_pdf=source,
            jobs=1,
            optimize=0,
            output_pdf=output,
            output_type="pdf",
            rotate_pages=True,
            words_jsonl=words,
        )
    )

    assert exit_code == 0
    records = load_page_records(words)
    assert len({(record.width, record.height) for record in records}) > 1
    assert _image_stream_hashes(output) == _image_stream_hashes(source)
    with pymupdf.open(source) as before, pymupdf.open(output) as after:
        assert tuple(after[0].cropbox) == pytest.approx(tuple(before[0].cropbox))
        assert before[2].rotation == 90
        assert after[2].rotation == 0
        assert after.page_count == before.page_count == 3
        assert "geometry page 1" in after[0].get_text()
        assert "geometry page 2" in after[1].get_text()
        assert "geometry page 3" in after[2].get_text()


def test_deskew_preprocessor_straightens_the_visible_scan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    skewed_image = tmp_path / "skewed.png"
    with Image.open(CONTROL_IMAGE) as image:
        image.convert("RGB").rotate(-5, fillcolor="white").save(skewed_image, dpi=(300, 300))
    source = tmp_path / "skewed.pdf"
    output = tmp_path / "deskewed.pdf"
    words = tmp_path / "deskewed.words.jsonl"
    _save_image_pdf(source, [(skewed_image, 612, 792)])
    monkeypatch.setattr("pdf_pipeline.ocr.plugin._recognize_page", _fake_recognize_page)

    exit_code = run_searchable_pdf(
        SearchableOptions(
            deskew=True,
            input_pdf=source,
            jobs=1,
            optimize=0,
            output_pdf=output,
            output_type="pdf",
            words_jsonl=words,
        )
    )

    assert exit_code == 0
    with pymupdf.open(output) as document:
        pixmap = document[0].get_pixmap(dpi=150, alpha=False)
        rendered = tmp_path / "deskewed.png"
        pixmap.save(rendered)
        assert "geometry page 1" in document[0].get_text()
    assert abs(estimate_deskew(rendered)) < 0.75
