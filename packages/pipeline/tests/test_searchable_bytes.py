from __future__ import annotations

from pathlib import Path

import pytest
from pdf_pipeline.ocr import searchable_bytes
from pdf_pipeline.ocr.schema import BBox, LineRecord, PageRecord, WordRecord


def test_create_searchable_pdf_bytes_returns_canonical_records(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = b"%PDF controlled scan"
    progress_records: list[PageRecord] = []

    def fake_run(options: searchable_bytes.SearchableOptions) -> int:
        assert options.pages == "1,3"
        assert options.jobs == 1
        assert options.rapidocr_engine == "openvino"
        options.output_pdf.write_bytes(source + b" searchable")
        record = PageRecord(
            dpi=300,
            height=200,
            lines=[
                LineRecord(
                    bbox=BBox(bottom=40, left=10, right=100, top=20),
                    id="p0001-l0001",
                    text="Test",
                    words=[
                        WordRecord(
                            bbox=BBox(bottom=40, left=10, right=100, top=20),
                            id="p0001-l0001-w0001",
                            text="Test",
                        )
                    ],
                )
            ],
            page_number=1,
            plain_text="Test",
            source_image="temporary.pdf",
            width=200,
        )
        assert options.words_jsonl is not None
        options.words_jsonl.write_text(record.model_dump_json() + "\n")
        if options.progress_callback is not None:
            options.progress_callback(record)
        return 0

    monkeypatch.setattr(searchable_bytes, "run_searchable_pdf", fake_run)

    result = searchable_bytes.create_searchable_pdf_bytes(
        source,
        document_name="scan.pdf",
        languages=("eng",),
        page_indexes=(2, 0),
        progress_callback=progress_records.append,
        work_root=tmp_path,
    )

    assert result.exit_code == 0
    assert result.output_pdf == source + b" searchable"
    assert result.records[0].source_image == "scan.pdf"
    assert result.records[0].source_sha256 is not None
    assert progress_records[0].source_image == "temporary.pdf"
