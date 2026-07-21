from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pymupdf

from pdf_pipeline.ocr.backends.rapidocr import clear_engine_cache, profile_support, recognize_page
from pdf_pipeline.ocr.rebuild import load_page_records
from pdf_pipeline.ocr.workflows.searchable import SearchableOptions, run_searchable_pdf

if TYPE_CHECKING:
    from pdf_pipeline.ocr.backends.rapidocr import RapidOcrEngineName
    from pdf_pipeline.ocr.schema import PageRecord

DEFAULT_ENGINES: tuple[RapidOcrEngineName, ...] = ("onnxruntime", "openvino")
BENCHMARK_ENGINES: tuple[RapidOcrEngineName, ...] = (*DEFAULT_ENGINES, "paddle", "mnn", "torch")
RENDER_DPI = 300
VISUAL_DPI = 144


def run_ocr_benchmark(
    manifest_file: Path,
    output_directory: Path,
    *,
    engines: tuple[RapidOcrEngineName, ...] = DEFAULT_ENGINES,
    page_workers: int = 1,
) -> dict[str, Any]:
    if page_workers < 1:
        raise ValueError("OCR benchmark page workers must be at least one")
    repository_root = Path(__file__).resolve().parents[5]
    manifest_file = manifest_file.expanduser().resolve()
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    output_directory = output_directory.expanduser().resolve()
    output_directory.mkdir(parents=True, exist_ok=True)
    cases: list[dict[str, Any]] = []
    for entry in manifest.get("cases", []):
        benchmark = entry.get("ocrBenchmark")
        if not isinstance(entry, dict) or not isinstance(benchmark, dict):
            continue
        input_file = _resolve_input(repository_root, str(entry["input"]))
        if not input_file.is_file():
            if bool(entry.get("required")):
                message = f"Required OCR benchmark input is missing: {input_file}"
                raise FileNotFoundError(message)
            continue
        cases.append(
            _run_case(
                case_id=str(entry["id"]),
                input_file=input_file,
                benchmark=benchmark,
                output_directory=output_directory / str(entry["id"]),
                engines=engines,
                page_workers=page_workers,
            )
        )
    if cases == []:
        raise ValueError("The corpus manifest contains no available ocrBenchmark cases")
    report = {
        "cases": cases,
        "generatedAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "host": {
            "accelerators": _accelerators(),
            "machine": platform.machine(),
            "platform": platform.platform(),
            "processor": _cpu_name(),
        },
        "manifest": os.fspath(manifest_file),
        "pageWorkers": page_workers,
        "summary": _summary(cases, engines),
        "version": 1,
    }
    report_file = output_directory / "report.json"
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return report


def _run_case(
    *,
    case_id: str,
    input_file: Path,
    benchmark: dict[str, Any],
    output_directory: Path,
    engines: tuple[RapidOcrEngineName, ...],
    page_workers: int,
) -> dict[str, Any]:
    page_numbers = tuple(int(value) for value in benchmark["pages"])
    languages = tuple(str(value) for value in benchmark.get("languages", ["eng"]))
    expected_text = str(benchmark.get("expectedContains", ""))
    ground_truth_text = benchmark.get("expectedText")
    if ground_truth_text is not None and not isinstance(ground_truth_text, str):
        message = f"OCR benchmark expectedText must be a string for {case_id}"
        raise ValueError(message)
    expected_page = int(benchmark.get("expectedPage", page_numbers[0]))
    output_directory.mkdir(parents=True, exist_ok=True)
    source_bytes = input_file.read_bytes()
    source_sha256 = _sha256(source_bytes)
    image_hashes = _image_stream_hashes(source_bytes)
    raw_image_hashes = _raw_image_stream_hashes(source_bytes)
    page_render_hashes = _page_render_hashes(source_bytes, page_numbers)
    profiles: list[dict[str, Any]] = []
    unsupported_profiles: list[dict[str, str]] = []
    for engine in engines:
        supported, reason = profile_support(engine=engine, languages=languages)
        if not supported:
            unsupported_profiles.append(
                {
                    "engine": engine,
                    "reason": reason or "The selected RapidOCR model route is unsupported.",
                    "status": "unsupported",
                }
            )
            continue
        profiles.append(
            _run_profile(
                engine=engine,
                expected_page=expected_page,
                expected_text=expected_text,
                ground_truth_text=ground_truth_text,
                image_hashes=image_hashes,
                input_file=input_file,
                languages=languages,
                output_directory=output_directory / engine,
                page_numbers=page_numbers,
                page_workers=page_workers,
                page_render_hashes=page_render_hashes,
                raw_image_hashes=raw_image_hashes,
                source_sha256=source_sha256,
            )
        )
    if profiles == []:
        message = f"No requested OCR engine supports corpus case {case_id}"
        raise ValueError(message)
    return {
        "id": case_id,
        "input": os.fspath(input_file),
        "languages": list(languages),
        "pageNumbers": list(page_numbers),
        "profiles": profiles,
        "sourceSha256": source_sha256,
        "unsupportedProfiles": unsupported_profiles,
        "geometryEquivalentAcrossEngines": len({profile["geometrySha256"] for profile in profiles}) == 1,
        "textEquivalentAcrossEngines": len({profile["textSha256"] for profile in profiles}) == 1,
    }


def _run_profile(
    *,
    engine: RapidOcrEngineName,
    expected_page: int,
    expected_text: str,
    ground_truth_text: str | None,
    image_hashes: list[str],
    input_file: Path,
    languages: tuple[str, ...],
    output_directory: Path,
    page_numbers: tuple[int, ...],
    page_workers: int,
    page_render_hashes: dict[int, str],
    raw_image_hashes: list[str],
    source_sha256: str,
) -> dict[str, Any]:
    output_directory.mkdir(parents=True, exist_ok=True)
    rendered_directory = output_directory / "rendered-pages"
    rendered_directory.mkdir(parents=True, exist_ok=True)
    rendered_pages = _render_pages(input_file, page_numbers, rendered_directory)
    options = SimpleNamespace(languages=list(languages), rapidocr_engine=engine)
    clear_engine_cache()
    direct_records: list[PageRecord] = []
    cold_started = time.perf_counter()
    first = _recognize_rendered(rendered_pages[0], input_file, options, source_sha256)
    cold_ms = (time.perf_counter() - cold_started) * 1000
    direct_records.append(first)
    warm_started = time.perf_counter()
    _recognize_rendered(rendered_pages[0], input_file, options, source_sha256)
    warm_ms = (time.perf_counter() - warm_started) * 1000
    direct_records.extend(
        _recognize_rendered(rendered, input_file, options, source_sha256) for rendered in rendered_pages[1:]
    )
    direct_file = output_directory / "direct.words.jsonl"
    _write_records(direct_file, direct_records)

    searchable_pdf = output_directory / "searchable.pdf"
    words_jsonl = output_directory / "searchable.words.jsonl"
    timing_jsonl = output_directory / "searchable.timings.jsonl"
    pipeline_started = time.perf_counter()
    exit_code = run_searchable_pdf(
        SearchableOptions(
            input_pdf=input_file,
            jobs=page_workers,
            output_pdf=searchable_pdf,
            language=languages,
            optimize=0,
            output_type="pdf",
            pages=_page_selection(page_numbers),
            rapidocr_engine=engine,
            ocr_timing_jsonl=timing_jsonl,
            words_jsonl=words_jsonl,
        )
    )
    pipeline_ms = (time.perf_counter() - pipeline_started) * 1000
    pipeline_records = load_page_records(words_jsonl)
    timing_intervals = _load_timing_intervals(timing_jsonl)
    recognition_wall_ms = _interval_union_ms(timing_intervals)
    summed_page_recognition_ms = sum((finished - started) / 1_000_000 for started, finished in timing_intervals)
    output_bytes = searchable_pdf.read_bytes()
    output_image_hashes = _image_stream_hashes(output_bytes)
    output_raw_image_hashes = _raw_image_stream_hashes(output_bytes)
    output_render_hashes = _page_render_hashes(output_bytes, page_numbers)
    combined_text = "\n\f\n".join(record.plain_text for record in pipeline_records)
    target = next((record for record in pipeline_records if record.page_number == expected_page), None)
    normalized_ground_truth = None if ground_truth_text is None else _normalize_text(ground_truth_text)
    normalized_text = _normalize_text(combined_text)
    return {
        "artifacts": {
            "directWords": _artifact(direct_file),
            "searchablePdf": _artifact(searchable_pdf),
            "searchableTimings": _artifact(timing_jsonl),
            "searchableWords": _artifact(words_jsonl),
        },
        "cold": {
            "engineInitializationMs": max(cold_ms - (first.timing.total_ms if first.timing else cold_ms), 0),
            "firstPageMs": cold_ms,
        },
        "engine": None if first.engine is None else first.engine.model_dump(mode="json"),
        "expectedTextFound": expected_text == "" or (target is not None and expected_text in target.plain_text),
        "encodedImageStreamsPreserved": sorted(raw_image_hashes) == sorted(output_raw_image_hashes),
        "imageContentPreserved": sorted(image_hashes) == sorted(output_image_hashes),
        "geometrySha256": _geometry_sha256(pipeline_records),
        "pagePixelsPreserved": page_render_hashes == output_render_hashes,
        "pipeline": {
            "exitCode": exit_code,
            "overheadAndPdfWriteMs": max(pipeline_ms - recognition_wall_ms, 0),
            "recognitionWallMs": recognition_wall_ms,
            "summedPageRecognitionMs": summed_page_recognition_ms,
            "totalMs": pipeline_ms,
            "workers": page_workers,
        },
        "quality": None
        if normalized_ground_truth is None
        else {
            "characterErrorRate": _character_error_rate(normalized_ground_truth, normalized_text),
            "exactText": normalized_text == normalized_ground_truth,
        },
        "textSha256": _sha256(combined_text.encode()),
        "wordCount": sum(len(record.words) for record in pipeline_records),
        "warmFirstPageMs": warm_ms,
    }


def _recognize_rendered(
    rendered: tuple[int, Path, int, int],
    source_pdf: Path,
    options: SimpleNamespace,
    source_sha256: str,
) -> PageRecord:
    page_number, image_file, width, height = rendered
    record = recognize_page(
        input_file=image_file,
        options=options,
        source_pdf=source_pdf,
        page_number=page_number,
        width=width,
        height=height,
        dpi=RENDER_DPI,
    )
    return record.model_copy(update={"source_sha256": source_sha256})


def _render_pages(
    input_file: Path,
    page_numbers: tuple[int, ...],
    output_directory: Path,
) -> list[tuple[int, Path, int, int]]:
    rendered: list[tuple[int, Path, int, int]] = []
    with pymupdf.open(input_file) as document:
        for page_number in page_numbers:
            if page_number < 1 or page_number > document.page_count:
                message = f"Page {page_number} is outside {input_file.name}"
                raise ValueError(message)
            pixmap = document[page_number - 1].get_pixmap(dpi=RENDER_DPI, alpha=False)
            image_file = output_directory / f"page-{page_number:04d}.png"
            pixmap.save(image_file)
            rendered.append((page_number, image_file, pixmap.width, pixmap.height))
    return rendered


def _write_records(output_file: Path, records: list[PageRecord]) -> None:
    output_file.write_text("".join(record.model_dump_json() + "\n" for record in records), encoding="utf-8")


def _image_stream_hashes(pdf_bytes: bytes) -> list[str]:
    hashes: list[str] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        seen: set[int] = set()
        for page in document:
            for image in page.get_images(full=True):
                xref = int(image[0])
                if xref in seen:
                    continue
                seen.add(xref)
                hashes.append(_sha256(document.xref_stream(xref)))
    return hashes


def _raw_image_stream_hashes(pdf_bytes: bytes) -> list[str]:
    hashes: list[str] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        seen: set[int] = set()
        for page in document:
            for image in page.get_images(full=True):
                xref = int(image[0])
                if xref in seen:
                    continue
                seen.add(xref)
                hashes.append(_sha256(document.xref_stream_raw(xref)))
    return hashes


def _page_render_hashes(pdf_bytes: bytes, page_numbers: tuple[int, ...]) -> dict[int, str]:
    hashes: dict[int, str] = {}
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        for page_number in page_numbers:
            pixmap = document[page_number - 1].get_pixmap(dpi=VISUAL_DPI, alpha=False)
            hashes[page_number] = _sha256(bytes(pixmap.samples))
    return hashes


def _page_selection(page_numbers: tuple[int, ...]) -> str:
    if page_numbers == tuple(range(page_numbers[0], page_numbers[-1] + 1)):
        return f"{page_numbers[0]}-{page_numbers[-1]}"
    return ",".join(str(page_number) for page_number in page_numbers)


def _artifact(path: Path) -> dict[str, Any]:
    value = path.read_bytes()
    return {"path": os.fspath(path), "sha256": _sha256(value), "sizeBytes": len(value)}


def _load_timing_intervals(path: Path) -> list[tuple[int, int]]:
    intervals: list[tuple[int, int]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        payload = json.loads(line)
        started = int(payload["startedNs"])
        finished = int(payload["finishedNs"])
        if finished < started:
            message = f"OCR timing interval finishes before it starts: {payload}"
            raise ValueError(message)
        intervals.append((started, finished))
    return intervals


def _interval_union_ms(intervals: list[tuple[int, int]]) -> float:
    if intervals == []:
        return 0
    merged_total_ns = 0
    current_start, current_end = sorted(intervals)[0]
    for started, finished in sorted(intervals)[1:]:
        if started <= current_end:
            current_end = max(current_end, finished)
            continue
        merged_total_ns += current_end - current_start
        current_start, current_end = started, finished
    merged_total_ns += current_end - current_start
    return merged_total_ns / 1_000_000


def _summary(cases: list[dict[str, Any]], engines: tuple[RapidOcrEngineName, ...]) -> dict[str, Any]:
    by_engine: dict[str, dict[str, Any]] = {}
    for engine in engines:
        profiles = [profile for case in cases for profile in case["profiles"] if profile["engine"]["runtime"] == engine]
        unsupported_cases = [
            case["id"] for case in cases if any(profile["engine"] == engine for profile in case["unsupportedProfiles"])
        ]
        by_engine[engine] = {
            "allExactGroundTruthText": all(
                profile["quality"] is None or profile["quality"]["exactText"] for profile in profiles
            ),
            "allExpectedTextFound": all(profile["expectedTextFound"] for profile in profiles),
            "allEncodedImageStreamsPreserved": all(profile["encodedImageStreamsPreserved"] for profile in profiles),
            "allImageContentPreserved": all(profile["imageContentPreserved"] for profile in profiles),
            "allPagePixelsPreserved": all(profile["pagePixelsPreserved"] for profile in profiles),
            "supportedCaseCount": len(profiles),
            "unsupportedCases": unsupported_cases,
            "pipelineTotalMs": sum(profile["pipeline"]["totalMs"] for profile in profiles),
        }
    complete_engines = [engine for engine in engines if by_engine[engine]["supportedCaseCount"] == len(cases)]
    fastest_complete = min(
        complete_engines,
        key=lambda name: float(by_engine[name]["pipelineTotalMs"]),
        default=None,
    )
    fastest_by_case = {
        case["id"]: min(case["profiles"], key=lambda profile: float(profile["pipeline"]["totalMs"]))["engine"][
            "runtime"
        ]
        for case in cases
    }
    return {
        "byEngine": by_engine,
        "engines": list(engines),
        "fastestCompletePipeline": fastest_complete,
        "fastestPipelineByCase": fastest_by_case,
        "geometryEquivalentAcrossEngines": all(case["geometryEquivalentAcrossEngines"] for case in cases),
        "textEquivalentAcrossEngines": all(case["textEquivalentAcrossEngines"] for case in cases),
    }


def _resolve_input(repository_root: Path, value: str) -> Path:
    candidate = Path(value).expanduser()
    return candidate.resolve() if candidate.is_absolute() else (repository_root / candidate).resolve()


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                return line.partition(":")[2].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _accelerators() -> list[dict[str, str | int]]:
    executable = shutil.which("nvidia-smi")
    if executable is None:
        return []
    try:
        result = subprocess.run(  # noqa: S603
            [
                executable,
                "--query-gpu=index,name,driver_version,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=False,
            text=True,
        )
    except OSError:
        return []
    if result.returncode != 0:
        return []
    accelerators: list[dict[str, str | int]] = []
    for line in result.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 4:  # noqa: PLR2004
            continue
        index, name, driver, memory = fields
        accelerators.append(
            {
                "driverVersion": driver,
                "index": int(index),
                "memoryMiB": int(memory),
                "name": name,
                "vendor": "NVIDIA",
            }
        )
    return accelerators


def _geometry_sha256(records: list[PageRecord]) -> str:
    geometry = [
        {
            "bbox": [
                round(word.bbox.left, 3),
                round(word.bbox.top, 3),
                round(word.bbox.right, 3),
                round(word.bbox.bottom, 3),
            ],
            "page": record.page_number,
            "text": word.text,
        }
        for record in records
        for word in record.words
    ]
    return _sha256(json.dumps(geometry, ensure_ascii=False, separators=(",", ":")).encode())


def _normalize_text(value: str) -> str:
    return "\n\f\n".join(part.strip() for part in value.replace("\r\n", "\n").split("\f")).strip()


def _character_error_rate(reference: str, hypothesis: str) -> float:
    if reference == "":
        return 0.0 if hypothesis == "" else 1.0
    previous = list(range(len(hypothesis) + 1))
    for reference_index, reference_character in enumerate(reference, start=1):
        current = [reference_index]
        for hypothesis_index, hypothesis_character in enumerate(hypothesis, start=1):
            current.append(
                min(
                    current[-1] + 1,
                    previous[hypothesis_index] + 1,
                    previous[hypothesis_index - 1] + (reference_character != hypothesis_character),
                )
            )
        previous = current
    return previous[-1] / len(reference)
