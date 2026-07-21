from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from dotenv import dotenv_values

from pdf_pipeline.ocr.constants import DEFAULT_RECONCILE_MODEL, DEFAULT_SUPERWHISPER_URL
from pdf_pipeline.ocr.mistral_sidecar import run_mistral_ocr
from pdf_pipeline.ocr.rebuild import rebuild_pdf
from pdf_pipeline.ocr.reconcile import reconcile_words
from pdf_pipeline.ocr.visualize import render_pdf_page_previews, visualize_bboxes
from pdf_pipeline.ocr.workflows.searchable import (
    OcrBackendName,
    SearchableOptions,
    run_searchable_pdf,
)

if TYPE_CHECKING:
    from pdf_pipeline.ocr.backends.rapidocr import RapidOcrEngineName

ReconcileMode = Literal["auto", "always", "never"]


@dataclass(frozen=True, slots=True)
class WordReviewResult:
    bboxes_pdf: Path | None
    page_count: int = 0
    line_count: int = 0
    word_count: int = 0
    preview_files: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class PipelineOptions:
    input_pdf: Path
    out_dir: Path
    ocr_backend: OcrBackendName = "rapidocr"
    rapidocr_engine: RapidOcrEngineName = "onnxruntime"
    language: tuple[str, ...] = ("eng",)
    pages: str | None = None
    jobs: int | None = None
    force_ocr: bool = False
    skip_text: bool = False
    deskew: bool = False
    rotate_pages: bool = False
    review_bboxes: bool = False
    review_pages: str | None = None
    review_labels: bool = False
    preview_pages: tuple[int, ...] = ()
    optimize: int = 1
    output_type: str = "pdf"
    env_file: Path | None = None
    reconcile_mode: ReconcileMode = "auto"
    rebuild_corrected: bool = True
    superwhisper_base_url: str = DEFAULT_SUPERWHISPER_URL
    reconcile_model: str = DEFAULT_RECONCILE_MODEL
    reconcile_timeout: float = 600.0
    final_pdf: Path | None = None
    final_suffix: str = "-OCR"
    font_file: Path | None = None


@dataclass(frozen=True, slots=True)
class PipelineResult:
    input_pdf: Path
    out_dir: Path
    searchable_pdf: Path
    words_jsonl: Path
    word_review_pdf: Path | None
    word_review_page_count: int
    word_review_line_count: int
    word_review_word_count: int
    word_preview_files: tuple[Path, ...]
    mistral_markdown: Path
    corrected_words_jsonl: Path | None
    corrected_searchable_pdf: Path | None
    final_pdf: Path
    manifest_file: Path
    searchable_exit_code: int
    mistral_pages: int
    reconcile_status: str
    reconcile_pages: int
    corrections: int
    rebuild_pages: int
    rebuild_boxes: int

    def manifest(self) -> dict[str, object]:
        return {
            "input_pdf": os.fspath(self.input_pdf),
            "out_dir": os.fspath(self.out_dir),
            "steps": {
                "searchable": {
                    "status": "done",
                    "exit_code": self.searchable_exit_code,
                    "pdf": os.fspath(self.searchable_pdf),
                    "words_jsonl": os.fspath(self.words_jsonl),
                },
                "word_review": word_review_manifest(self),
                "mistral": {
                    "status": "done",
                    "pages": self.mistral_pages,
                    "markdown": os.fspath(self.mistral_markdown),
                },
                "reconcile": {
                    "status": self.reconcile_status,
                    "pages": self.reconcile_pages,
                    "corrections": self.corrections,
                    "words_jsonl": _optional_path(self.corrected_words_jsonl),
                    "sidecars": [os.fspath(self.mistral_markdown)],
                },
                "rebuild": {
                    "status": "done" if self.corrected_searchable_pdf else "skipped",
                    "pages": self.rebuild_pages,
                    "boxes": self.rebuild_boxes,
                    "pdf": _optional_path(self.corrected_searchable_pdf),
                },
                "final": {
                    "status": "done",
                    "pdf": os.fspath(self.final_pdf),
                },
            },
            "manifest": os.fspath(self.manifest_file),
        }


def run_pipeline(options: PipelineOptions) -> PipelineResult:
    input_pdf = options.input_pdf.expanduser().resolve()
    out_dir = options.out_dir.expanduser().resolve()
    stem = input_pdf.stem
    searchable_pdf = out_dir / "searchable" / f"{stem}.searchable.pdf"
    words_jsonl = out_dir / "searchable" / f"{stem}.words.jsonl"
    corrected_words_jsonl = out_dir / "reconcile" / f"{stem}.corrected.words.jsonl"
    corrected_pdf = out_dir / "rebuild" / f"{stem}.corrected.searchable.pdf"
    final_pdf = (
        options.final_pdf.expanduser().resolve()
        if options.final_pdf
        else out_dir / "final" / f"{stem}{options.final_suffix}.pdf"
    )
    manifest_file = out_dir / f"{stem}.pipeline.json"

    searchable_exit_code = run_searchable_pdf(
        SearchableOptions(
            input_pdf=input_pdf,
            output_pdf=searchable_pdf,
            ocr_backend=options.ocr_backend,
            rapidocr_engine=options.rapidocr_engine,
            language=options.language,
            words_jsonl=words_jsonl,
            pages=options.pages,
            jobs=options.jobs,
            force_ocr=options.force_ocr,
            skip_text=options.skip_text,
            deskew=options.deskew,
            rotate_pages=options.rotate_pages,
            optimize=options.optimize,
            output_type=options.output_type,
        )
    )
    if searchable_exit_code != 0:
        raise SystemExit(searchable_exit_code)

    word_review = run_pipeline_word_review(options, input_pdf=input_pdf, words_jsonl=words_jsonl, out_dir=out_dir)

    mistral_result = run_mistral_ocr(
        input_pdf,
        out_dir / "sidecars",
        pages=options.pages,
        env_file=options.env_file.expanduser().resolve() if options.env_file else None,
    )

    token = superwhisper_api_key(options.env_file)
    run_reconcile = should_reconcile(options.reconcile_mode, token)
    corrected_jsonl_for_result: Path | None = None
    reconcile_pages = 0
    corrections = 0
    reconcile_status = "skipped-key-missing" if options.reconcile_mode == "auto" else "skipped"
    if options.reconcile_mode == "always" and token is None:
        raise SystemExit("SUPERWHISPER_API_KEY is required for --reconcile.")
    if run_reconcile:
        sidecars = [mistral_result.combined_file]
        reconcile_pages, corrections = reconcile_words(
            words_jsonl=words_jsonl,
            sidecars=sidecars,
            output_jsonl=corrected_words_jsonl,
            base_url=options.superwhisper_base_url,
            model=options.reconcile_model,
            timeout=options.reconcile_timeout,
            api_key=token,
        )
        corrected_jsonl_for_result = corrected_words_jsonl
        reconcile_status = "done"

    corrected_pdf_for_result: Path | None = None
    rebuild_pages = 0
    rebuild_boxes = 0
    if corrected_jsonl_for_result and options.rebuild_corrected:
        rebuild_pages, rebuild_boxes = rebuild_pdf(
            input_pdf, corrected_jsonl_for_result, corrected_pdf, font_file=options.font_file
        )
        corrected_pdf_for_result = corrected_pdf
    final_source_pdf = corrected_pdf_for_result or searchable_pdf
    final_pdf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(final_source_pdf, final_pdf)

    result = PipelineResult(
        input_pdf=input_pdf,
        out_dir=out_dir,
        searchable_pdf=searchable_pdf,
        words_jsonl=words_jsonl,
        word_review_pdf=word_review.bboxes_pdf,
        word_review_page_count=word_review.page_count,
        word_review_line_count=word_review.line_count,
        word_review_word_count=word_review.word_count,
        word_preview_files=word_review.preview_files,
        mistral_markdown=mistral_result.combined_file,
        corrected_words_jsonl=corrected_jsonl_for_result,
        corrected_searchable_pdf=corrected_pdf_for_result,
        final_pdf=final_pdf,
        manifest_file=manifest_file,
        searchable_exit_code=searchable_exit_code,
        mistral_pages=mistral_result.page_count,
        reconcile_status=reconcile_status,
        reconcile_pages=reconcile_pages,
        corrections=corrections,
        rebuild_pages=rebuild_pages,
        rebuild_boxes=rebuild_boxes,
    )
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    manifest_file.write_text(json.dumps(result.manifest(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def run_pipeline_word_review(
    options: PipelineOptions, *, input_pdf: Path, words_jsonl: Path, out_dir: Path
) -> WordReviewResult:
    if options.review_bboxes is False and options.preview_pages == ():
        return WordReviewResult(bboxes_pdf=None)
    stem = input_pdf.stem
    output_pdf = out_dir / "review-bboxes" / f"{stem}.words.bboxes.pdf"
    pages = options.review_pages or options.pages
    page_count, line_count, word_count = visualize_bboxes(
        input_pdf=input_pdf,
        words_jsonl=words_jsonl,
        output_pdf=output_pdf,
        pages=pages,
        labels=options.review_labels,
    )
    preview_files = render_pdf_page_previews(
        output_pdf,
        out_dir=output_pdf.parent / "previews",
        pages=options.preview_pages,
        prefix=output_pdf.stem,
    )
    return WordReviewResult(
        bboxes_pdf=output_pdf,
        page_count=page_count,
        line_count=line_count,
        word_count=word_count,
        preview_files=tuple(preview_files),
    )


def superwhisper_api_key(env_file: Path | None = None) -> str | None:
    value = os.environ.get("SUPERWHISPER_API_KEY")
    if value and value.strip():
        return value
    if env_file is None:
        return None
    candidate = env_file.expanduser()
    if candidate.is_file():
        file_value = dotenv_values(candidate).get("SUPERWHISPER_API_KEY")
        if file_value and file_value.strip():
            return file_value
    return None


def should_reconcile(mode: ReconcileMode, api_key: str | None) -> bool:
    if mode == "never":
        return False
    if mode == "always":
        return True
    return isinstance(api_key, str)


def _optional_path(path: Path | None) -> str | None:
    return os.fspath(path) if path else None


def word_review_manifest(result: PipelineResult) -> dict[str, object]:
    if result.word_review_pdf is None:
        return {"status": "skipped"}
    return {
        "status": "done",
        "pdf": os.fspath(result.word_review_pdf),
        "pages": result.word_review_page_count,
        "lines": result.word_review_line_count,
        "words": result.word_review_word_count,
        "previews": [os.fspath(path) for path in result.word_preview_files],
    }
