from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from pdf_pipeline.ocr.rebuild import load_page_records
from pdf_pipeline.ocr.workflows.searchable import SearchableOptions, run_searchable_pdf

if TYPE_CHECKING:
    from pdf_pipeline.ocr.schema import PageRecord


@dataclass(frozen=True, slots=True)
class SearchablePdfBytesResult:
    exit_code: int
    output_pdf: bytes
    records: list[PageRecord]


def create_searchable_pdf_bytes(
    source: bytes,
    *,
    document_name: str,
    languages: tuple[str, ...],
    page_indexes: tuple[int, ...],
    deskew: bool = False,
    jobs: int = 1,
    progress_callback: Callable[[PageRecord], None] | None = None,
    rotate_pages: bool = False,
    work_root: Path | None = None,
) -> SearchablePdfBytesResult:
    if page_indexes == ():
        raise ValueError("At least one page is required for searchable PDF creation")
    if languages == ():
        raise ValueError("At least one OCR language is required")
    if jobs < 1:
        raise ValueError("OCR jobs must be at least one")
    if work_root is not None:
        work_root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="searchable-pdf-", dir=work_root) as raw_directory:
        directory = Path(raw_directory)
        input_pdf = directory / "input.pdf"
        output_pdf = directory / "output.pdf"
        words_jsonl = directory / "words.jsonl"
        input_pdf.write_bytes(source)
        exit_code = run_searchable_pdf(
            SearchableOptions(
                deskew=deskew,
                input_pdf=input_pdf,
                jobs=jobs,
                language=languages,
                optimize=0,
                output_pdf=output_pdf,
                output_type="pdf",
                pages=_page_selection(page_indexes),
                progress_callback=progress_callback,
                rapidocr_engine="openvino",
                rotate_pages=rotate_pages,
                words_jsonl=words_jsonl,
            )
        )
        source_sha256 = hashlib.sha256(source).hexdigest()
        records = [
            record.model_copy(
                update={
                    "source_image": document_name,
                    "source_sha256": source_sha256,
                }
            )
            for record in load_page_records(words_jsonl)
        ]
        return SearchablePdfBytesResult(
            exit_code=exit_code,
            output_pdf=output_pdf.read_bytes(),
            records=records,
        )


def _page_selection(page_indexes: tuple[int, ...]) -> str:
    page_numbers = tuple(index + 1 for index in sorted(set(page_indexes)))
    if page_numbers == tuple(range(page_numbers[0], page_numbers[-1] + 1)):
        return f"{page_numbers[0]}-{page_numbers[-1]}"
    return ",".join(str(page_number) for page_number in page_numbers)
