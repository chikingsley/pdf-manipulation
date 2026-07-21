from __future__ import annotations

import logging
from pathlib import Path
from time import perf_counter_ns
from typing import TYPE_CHECKING, Any

from ocrmypdf import hookimpl
from ocrmypdf.exceptions import MissingDependencyError
from ocrmypdf.helpers import Resolution
from ocrmypdf.models.ocr_element import OcrElement
from ocrmypdf.pluginspec import GhostscriptRasterDevice, OcrEngine, OcrOptions, OrientationConfidence
from PIL import Image

from pdf_pipeline.ocr.backends import rapidocr as rapidocr_backend
from pdf_pipeline.ocr.constants import SUPPORTED_LANGUAGES
from pdf_pipeline.ocr.convert import append_jsonl, page_record_to_element
from pdf_pipeline.ocr.geometry import detect_orientation, estimate_deskew
from pdf_pipeline.ocr.pdfium_rasterizer import rasterize_pdf_page as _rasterize_pdf_page

if TYPE_CHECKING:
    from pdf_pipeline.ocr.schema import PageRecord

log = logging.getLogger(__name__)
OCR_ENGINE_NAME = "searchable-pdf-ocr"
DEFAULT_OCR_BACKEND = "rapidocr"
OCR_BACKENDS = {"rapidocr"}


@hookimpl(tryfirst=True)
def rasterize_pdf_page(
    input_file: Path,
    output_file: Path,
    raster_device: GhostscriptRasterDevice,
    raster_dpi: Resolution,
    pageno: int,
    page_dpi: Resolution | None,
    rotation: int | None,
    filter_vector: bool,  # noqa: FBT001
    stop_on_soft_error: bool,  # noqa: FBT001
    options: OcrOptions | None,
    use_cropbox: bool,  # noqa: FBT001
) -> Path | None:
    return _rasterize_pdf_page(
        input_file=input_file,
        output_file=output_file,
        raster_device=raster_device,
        raster_dpi=raster_dpi,
        pageno=pageno,
        page_dpi=page_dpi,
        rotation=rotation,
        filter_vector=filter_vector,
        stop_on_soft_error=stop_on_soft_error,
        options=options,
        use_cropbox=use_cropbox,
    )


def _register_ocr_engine_choice(parser: Any) -> None:  # noqa: ANN401
    for action in parser._actions:  # noqa: SLF001
        if action.dest == "ocr_engine" and action.choices:
            if OCR_ENGINE_NAME in action.choices:
                return
            action.choices = [*action.choices, OCR_ENGINE_NAME]
            return


@hookimpl
def add_options(parser: Any) -> None:  # noqa: ANN401
    _register_ocr_engine_choice(parser)
    group = parser.add_argument_group("Searchable PDF OCR", "PP-OCRv6 word-box engine options")
    group.add_argument(
        "--ocr-backend",
        choices=sorted(OCR_BACKENDS),
        default=DEFAULT_OCR_BACKEND,
        help="Word-box OCR backend used by the searchable PDF pipeline.",
    )
    group.add_argument(
        "--rapidocr-engine",
        choices=tuple(rapidocr_backend.ENGINE_TYPES),
        default="onnxruntime",
        help="Inference runtime for the PP-OCR detector and recognizer.",
    )
    group.add_argument("--word-box-jsonl", help="Append page-level PP-OCR word and line records to this JSONL.")
    group.add_argument(
        "--ocr-timing-jsonl",
        help="Append internal per-page inference intervals for benchmark accounting.",
    )


@hookimpl
def check_options(options: OcrOptions) -> None:
    backend = _ocr_backend(options)
    if backend == "rapidocr" and rapidocr_backend.available() is False:
        message = "RapidOCR is unavailable. Install project dependencies with uv sync."
        raise MissingDependencyError(message)


class SearchablePdfOcrEngine(OcrEngine):
    @staticmethod
    def version() -> str:
        return rapidocr_backend.version()

    @staticmethod
    def creator_tag(options: Any) -> str:  # noqa: ANN401
        del options
        return f"RapidOCR {rapidocr_backend.version()} (PP-OCRv6 word boxes)"

    def __str__(self) -> str:
        return f"Searchable PDF OCR ({DEFAULT_OCR_BACKEND})"

    @staticmethod
    def languages(options: Any) -> set[str]:  # noqa: ANN401, ARG004
        return set(SUPPORTED_LANGUAGES)

    @staticmethod
    def get_orientation(input_file: Path, options: Any) -> OrientationConfidence:  # noqa: ANN401
        engine = rapidocr_backend.orientation_engine(options)
        angle, confidence = detect_orientation(input_file, engine)
        return OrientationConfidence(angle=angle, confidence=confidence)

    @staticmethod
    def get_deskew(input_file: Path, options: Any) -> float:  # noqa: ARG004, ANN401
        return estimate_deskew(input_file)

    @staticmethod
    def supports_generate_ocr() -> bool:
        return True

    @staticmethod
    def generate_ocr(input_file: Path, options: Any, page_number: int = 0) -> tuple[OcrElement, str]:  # noqa: ANN401
        with Image.open(input_file) as image:
            width, height = image.size
            dpi_value = _image_dpi(image.info.get("dpi"), getattr(options, "image_dpi", None))
        started_ns = perf_counter_ns()
        record = _recognize_page(
            input_file=input_file,
            options=options,
            source_pdf=_source_pdf(options, input_file),
            page_number=page_number + 1,
            width=width,
            height=height,
            dpi=float(dpi_value),
        )
        finished_ns = perf_counter_ns()
        debug_jsonl = getattr(options, "word_box_jsonl", None)
        if debug_jsonl:
            append_jsonl(Path(debug_jsonl), record.model_dump(mode="json"))
        timing_jsonl = getattr(options, "ocr_timing_jsonl", None)
        if timing_jsonl:
            append_jsonl(
                Path(timing_jsonl),
                {
                    "finishedNs": finished_ns,
                    "pageNumber": page_number + 1,
                    "startedNs": started_ns,
                },
            )
        progress_callback = getattr(options, "ocr_progress_callback", None)
        if callable(progress_callback):
            progress_callback(record)
        return page_record_to_element(record), record.plain_text

    @staticmethod
    def generate_hocr(
        input_file: Path,
        output_hocr: Path,
        output_text: Path,
        options: OcrOptions,
    ) -> None:
        del input_file, output_hocr, output_text, options
        raise NotImplementedError("RapidOCR uses OCRmyPDF's generate_ocr() API.")

    @staticmethod
    def generate_pdf(
        input_file: Path,
        output_pdf: Path,
        output_text: Path,
        options: OcrOptions,
    ) -> None:
        del input_file, output_pdf, output_text, options
        raise NotImplementedError("RapidOCR uses OCRmyPDF's generate_ocr() API.")


def _recognize_page(
    *,
    input_file: Path,
    options: Any,  # noqa: ANN401
    source_pdf: Path,
    page_number: int,
    width: int,
    height: int,
    dpi: float,
) -> PageRecord:
    return rapidocr_backend.recognize_page(
        input_file=input_file,
        options=options,
        source_pdf=source_pdf,
        page_number=page_number,
        width=width,
        height=height,
        dpi=dpi,
    )


def _image_dpi(raw_dpi: object, option_dpi: object) -> float:
    fallback = float(option_dpi) if isinstance(option_dpi, int | float) and option_dpi > 0 else 300.0
    if isinstance(raw_dpi, list | tuple) and raw_dpi:
        value = raw_dpi[0]
        if isinstance(value, int | float) and value > 0:
            return float(value)
    return fallback


def _source_pdf(options: Any, fallback: Path) -> Path:  # noqa: ANN401
    source = getattr(options, "input_file", None)
    if isinstance(source, str | Path):
        return Path(source)
    return fallback


def _ocr_backend(options: Any) -> str:  # noqa: ANN401
    backend = str(getattr(options, "ocr_backend", DEFAULT_OCR_BACKEND))
    if backend in OCR_BACKENDS:
        return backend
    return DEFAULT_OCR_BACKEND


@hookimpl(tryfirst=True)
def get_ocr_engine(options: Any | None = None) -> SearchablePdfOcrEngine | None:  # noqa: ANN401
    if options is None:
        return SearchablePdfOcrEngine()
    selected = getattr(options, "ocr_engine", "auto")
    if selected in ("auto", OCR_ENGINE_NAME):
        return SearchablePdfOcrEngine()
    return None
