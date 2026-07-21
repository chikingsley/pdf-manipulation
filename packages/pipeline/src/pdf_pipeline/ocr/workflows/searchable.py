from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING, Literal

import ocrmypdf

from pdf_pipeline.ocr.graft import graft_ocr_text_layer
from pdf_pipeline.ocr.plugin import OCR_ENGINE_NAME
from pdf_pipeline.ocr.rebuild import load_page_records, sort_page_records_jsonl
from pdf_pipeline.ocr.runtime import searchable_pdf_plugin_manager

if TYPE_CHECKING:
    from pdf_pipeline.ocr.backends.rapidocr import RapidOcrEngineName
    from pdf_pipeline.ocr.schema import PageRecord

OcrBackendName = Literal["rapidocr"]


@dataclass(frozen=True, slots=True, kw_only=True)
class SearchableOptions:
    input_pdf: Path
    output_pdf: Path
    ocr_backend: OcrBackendName = "rapidocr"
    rapidocr_engine: RapidOcrEngineName = "onnxruntime"
    language: tuple[str, ...] = ("eng",)
    words_jsonl: Path | None = None
    ocr_timing_jsonl: Path | None = None
    progress_callback: Callable[[PageRecord], None] | None = None
    pages: str | None = None
    jobs: int | None = None
    force_ocr: bool = False
    skip_text: bool = False
    deskew: bool = False
    rotate_pages: bool = False
    optimize: int = 1
    output_type: str = "pdf"
    preserve_source_image_streams: bool = True


def run_searchable_pdf(options: SearchableOptions) -> int:
    options.output_pdf.parent.mkdir(parents=True, exist_ok=True)
    if options.words_jsonl:
        options.words_jsonl.parent.mkdir(parents=True, exist_ok=True)
        if options.words_jsonl.exists():
            options.words_jsonl.unlink()
    if options.ocr_timing_jsonl:
        options.ocr_timing_jsonl.parent.mkdir(parents=True, exist_ok=True)
        if options.ocr_timing_jsonl.exists():
            options.ocr_timing_jsonl.unlink()
    if _should_graft_to_source(options):
        with TemporaryDirectory(prefix="ocr-layer-", dir=options.output_pdf.parent) as raw_directory:
            directory = Path(raw_directory)
            generated_pdf = directory / "ocrmypdf-output.pdf"
            words_jsonl = options.words_jsonl or directory / "words.jsonl"
            exit_code = _run_ocrmypdf(options, output_pdf=generated_pdf, words_jsonl=words_jsonl)
            sort_page_records_jsonl(words_jsonl)
            required_pages = frozenset(
                record.page_number for record in load_page_records(words_jsonl) if record.plain_text.strip()
            )
            graft_ocr_text_layer(
                options.input_pdf,
                generated_pdf,
                options.output_pdf,
                required_page_numbers=required_pages,
                copy_page_rotation=options.rotate_pages,
            )
        return int(exit_code)
    exit_code = _run_ocrmypdf(options, output_pdf=options.output_pdf, words_jsonl=options.words_jsonl)
    if options.words_jsonl:
        sort_page_records_jsonl(options.words_jsonl)
    return int(exit_code)


def _run_ocrmypdf(options: SearchableOptions, *, output_pdf: Path, words_jsonl: Path | None) -> int:
    return int(
        ocrmypdf.ocr(
            options.input_pdf,
            output_pdf,
            language=list(options.language),
            jobs=options.jobs,
            force_ocr=options.force_ocr,
            skip_text=options.skip_text,
            deskew=options.deskew,
            rotate_pages=options.rotate_pages,
            optimize=options.optimize,
            output_type=options.output_type,
            pages=options.pages,
            progress_bar=True,
            # The Linux service invokes OCRmyPDF from a job thread. Keep OCRmyPDF's
            # own page workers thread-based so it never forks a multithreaded host.
            use_threads=True,
            plugin_manager=searchable_pdf_plugin_manager(),
            ocr_engine=OCR_ENGINE_NAME,
            ocr_backend=options.ocr_backend,
            rapidocr_engine=options.rapidocr_engine,
            word_box_jsonl=str(words_jsonl) if words_jsonl else None,
            ocr_timing_jsonl=str(options.ocr_timing_jsonl) if options.ocr_timing_jsonl else None,
            ocr_progress_callback=options.progress_callback,
        )
    )


def _should_graft_to_source(options: SearchableOptions) -> bool:
    return (
        options.preserve_source_image_streams
        and not options.deskew
        and not options.force_ocr
        and options.optimize == 0
        and options.output_type == "pdf"
    )
