from __future__ import annotations

from pathlib import Path

import pytest
from pdf_pipeline.ocr.rebuild import load_page_records, word_text
from pdf_pipeline.ocr.reconcile import (
    apply_correction_response,
    apply_local_corrections,
    changed_correction_map,
    extract_json,
)
from pdf_pipeline.ocr.schema import BBox, LineRecord, PageRecord, ReconcileResponse, WordRecord


def test_extract_json_accepts_plain_object() -> None:
    payload = extract_json('{"page_number": 1, "corrections": []}')

    assert payload == {"page_number": 1, "corrections": []}


def test_extract_json_accepts_fenced_object() -> None:
    payload = extract_json('```json\n{"page_number": 2, "corrections": []}\n```')

    assert payload == {"page_number": 2, "corrections": []}


def test_extract_json_uses_first_valid_object() -> None:
    payload = extract_json('notes\n{"page_number": 3, "corrections": []}\n{"ignored": true}')

    assert payload == {"page_number": 3, "corrections": []}


def test_extract_json_rejects_non_object() -> None:
    with pytest.raises(ValueError, match="JSON object"):
        extract_json("[]")


def test_changed_correction_map_drops_no_ops_and_unknown_ids() -> None:
    bbox = BBox(left=0, top=0, right=10, bottom=10)
    record = PageRecord(
        source_image="page.png",
        page_number=1,
        width=100,
        height=100,
        dpi=300,
        plain_text="DESCEIPTORS prices",
        lines=[
            LineRecord(
                id="p0001-l0001",
                text="DESCEIPTORS prices",
                bbox=bbox,
                words=[
                    WordRecord(id="p0001-l0001-w0001", text="DESCEIPTORS", bbox=bbox),
                    WordRecord(id="p0001-l0001-w0002", text="prices", bbox=bbox),
                ],
            )
        ],
    )
    reconcile = ReconcileResponse.model_validate(
        {
            "page_number": 1,
            "corrections": [
                {"word_id": "p0001-l0001-w0001", "text": "DESCRIPTORS"},
                {"word_id": "p0001-l0001-w0002", "text": "prices"},
                {"word_id": "unknown", "text": "ignored"},
            ],
        }
    )

    assert changed_correction_map(record, reconcile) == {"p0001-l0001-w0001": "DESCRIPTORS"}


def test_local_corrections_change_only_canonical_text_and_preserve_geometry(tmp_path: Path) -> None:
    bbox = BBox(left=10, top=20, right=80, bottom=40)
    record = PageRecord(
        source_image="page.png",
        page_number=1,
        width=100,
        height=100,
        dpi=300,
        plain_text="DESCEIPTORS noise",
        lines=[
            LineRecord(
                id="p0001-l0001",
                text="DESCEIPTORS noise",
                bbox=bbox,
                words=[
                    WordRecord(id="p0001-l0001-w0001", text="DESCEIPTORS", bbox=bbox),
                    WordRecord(id="p0001-l0001-w0002", text="noise", bbox=bbox),
                ],
            )
        ],
    )
    words_jsonl = tmp_path / "words.jsonl"
    corrections_json = tmp_path / "corrections.json"
    output_jsonl = tmp_path / "corrected.words.jsonl"
    words_jsonl.write_text(record.model_dump_json() + "\n", encoding="utf-8")
    corrections_json.write_text(
        '{"page_number":1,"corrections":['
        '{"word_id":"p0001-l0001-w0001","text":"DESCRIPTORS"},'
        '{"word_id":"p0001-l0001-w0002","text":""}]}'
    )

    pages, corrections = apply_local_corrections(
        words_jsonl=words_jsonl,
        corrections_json=corrections_json,
        output_jsonl=output_jsonl,
    )
    corrected = load_page_records(output_jsonl)[0]

    assert pages == 1
    assert corrections == 2
    assert [word.bbox for word in corrected.words] == [word.bbox for word in record.words]
    assert corrected.words[0].text == "DESCEIPTORS"
    assert corrected.words[0].corrected_text == "DESCRIPTORS"
    assert word_text(corrected.words[1]) == ""


def test_local_corrections_reject_unknown_word_ids() -> None:
    bbox = BBox(left=0, top=0, right=10, bottom=10)
    record = PageRecord(
        source_image="page.png",
        page_number=1,
        width=100,
        height=100,
        dpi=300,
        plain_text="known",
        lines=[
            LineRecord(
                id="p0001-l0001",
                text="known",
                bbox=bbox,
                words=[WordRecord(id="known", text="known", bbox=bbox)],
            )
        ],
    )
    response = ReconcileResponse.model_validate(
        {"page_number": 1, "corrections": [{"word_id": "unknown", "text": "value"}]}
    )

    with pytest.raises(ValueError, match="unknown word IDs"):
        apply_correction_response(record, response, reject_unknown_words=True)
