from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pdf_pipeline.ocr.backends.rapidocr import prepare_models

from pdf_linux_engine.benchmark import run_library_benchmark
from pdf_linux_engine.corpus import run_linux_corpus
from pdf_linux_engine.http import serve
from pdf_linux_engine.service import LinuxEngineService
from pdf_linux_engine.visual import compare_page_renderings

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]


def _write_json(value: object) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def _request(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError("Operation request must be a JSON object")
    return value


def main() -> None:  # noqa: C901,PLR0911,PLR0912,PLR0915 - explicit CLI routing stays auditable.
    parser = argparse.ArgumentParser(description="PDF Workbench Linux document engine")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("capabilities", help="Print the versioned capability handshake")
    cache_parser = subparsers.add_parser("cache-models", help="Download and verify production OCR model assets")
    cache_parser.add_argument("--language", action="append", default=[])

    benchmark_parser = subparsers.add_parser("benchmark", help="Benchmark PDF libraries by operation")
    benchmark_parser.add_argument(
        "--input",
        action="append",
        default=[],
        metavar="ID=PATH",
        help="Add a corpus PDF; may be repeated",
    )
    benchmark_parser.add_argument("--output-dir", type=Path, default=Path("outputs/milestone-1/library-matrix"))
    benchmark_parser.add_argument("--warm-iterations", type=int, default=3)

    corpus_parser = subparsers.add_parser("corpus", help="Run the Linux engine against the real corpus")
    corpus_parser.add_argument(
        "--manifest",
        type=Path,
        default=REPOSITORY_ROOT / "apps/web/tests/corpus/manifest.json",
    )
    corpus_parser.add_argument("--output-dir", type=Path, default=Path("outputs/milestone-1/corpus"))
    corpus_parser.add_argument("--repository-root", type=Path, default=REPOSITORY_ROOT)

    inspect_parser = subparsers.add_parser("inspect", help="Inspect a PDF through the in-process adapter")
    inspect_parser.add_argument("input", type=Path)
    inspect_parser.add_argument("--document-id", default="cli-document")
    inspect_parser.add_argument("--page", type=int, default=1)

    verify_parser = subparsers.add_parser("verify", help="Verify a PDF with independent Linux readers")
    verify_parser.add_argument("input", type=Path)
    verify_parser.add_argument("--document-id", default="cli-document")
    verify_parser.add_argument("--page", action="append", type=int)
    verify_parser.add_argument("--render-scale", type=float, default=1.0)

    visual_parser = subparsers.add_parser("visual-diff", help="Localize rendered changes between two PDFs")
    visual_parser.add_argument("before", type=Path)
    visual_parser.add_argument("after", type=Path)
    visual_parser.add_argument("--page", type=int, default=1)
    visual_parser.add_argument("--scale", type=float, default=2.0)
    visual_parser.add_argument(
        "--expected-bounds",
        nargs=4,
        type=float,
        metavar=("LEFT", "BOTTOM", "RIGHT", "TOP"),
    )
    visual_parser.add_argument("--padding-points", type=float, default=1.0)
    visual_parser.add_argument("--output-dir", type=Path, default=Path("outputs/visual-diff"))

    run_parser = subparsers.add_parser("run-request", help="Run one shared-contract request against a PDF")
    run_parser.add_argument("input", type=Path)
    run_parser.add_argument("request", type=Path)
    run_parser.add_argument("--output", type=Path)
    run_parser.add_argument("--job-output", type=Path)

    serve_parser = subparsers.add_parser("serve", help="Start the HTTP/job adapter")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8766)
    serve_parser.add_argument("--execution", choices=("hosted-service", "local-service"), default="local-service")
    serve_parser.add_argument("--max-workers", type=int, default=1)
    serve_parser.add_argument("--ocr-page-workers", type=int, choices=range(1, 5), default=1)
    serve_parser.add_argument("--state-dir", type=Path, default=Path("runs/linux-engine"))

    args = parser.parse_args()
    if args.command == "cache-models":
        records = prepare_models(languages=tuple(args.language or ["eng", "fas"]))
        _write_json({"profiles": [record.model_dump(mode="json") for record in records]})
        return
    if args.command == "serve":
        service = LinuxEngineService(
            execution=args.execution,
            max_workers=args.max_workers,
            ocr_page_workers=args.ocr_page_workers,
            state_dir=args.state_dir,
        )
        sys.stderr.write(f"pdf-linux-engine {args.execution} listening on http://{args.host}:{args.port}\n")
        try:
            serve(service, args.host, args.port)
        except KeyboardInterrupt:
            sys.stderr.write("pdf-linux-engine stopped\n")
        return
    if args.command == "benchmark":
        inputs = _benchmark_inputs(args.input)
        report = run_library_benchmark(inputs, args.output_dir, warm_iterations=args.warm_iterations)
        _write_json({"output": str(args.output_dir / "report.json"), "summary": report["summary"]})
        return
    if args.command == "corpus":
        report = run_linux_corpus(
            args.manifest,
            args.output_dir,
            repository_root=args.repository_root,
        )
        _write_json({"output": str(args.output_dir / "report.json"), "summary": report["summary"]})
        if report["summary"]["requiredFailed"] > 0:
            raise SystemExit(1)
        return
    if args.command == "visual-diff":
        expected_bounds = None
        if args.expected_bounds is not None:
            left, bottom, right, top = args.expected_bounds
            expected_bounds = {"bottom": bottom, "left": left, "right": right, "top": top}
        report = compare_page_renderings(
            args.before.read_bytes(),
            args.after.read_bytes(),
            page_index=args.page - 1,
            scale=args.scale,
            expected_change_bounds=expected_bounds,
            padding_points=args.padding_points,
            output_directory=args.output_dir,
        )
        report_path = args.output_dir / "report.json"
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
        _write_json({"output": str(report_path), "summary": report})
        if not report["withinExpectedBounds"]:
            raise SystemExit(1)
        return

    service = LinuxEngineService()
    if args.command == "capabilities":
        _write_json(service.capabilities())
        service.shutdown()
        return
    if args.command == "inspect":
        document = service.create_document(args.input.read_bytes(), args.input.name, document_id=args.document_id)
        _write_json(
            {
                "capabilities": service.capabilities(),
                "document": document,
                "inspection": service.inspect_document(args.document_id),
                "runs": service.get_text_runs(args.document_id, args.page - 1),
            }
        )
        service.shutdown()
        return
    if args.command == "verify":
        service.create_document(args.input.read_bytes(), args.input.name, document_id=args.document_id)
        page_indexes = None if args.page is None else [value - 1 for value in args.page]
        _write_json(
            service.verify_document(
                args.document_id,
                page_indexes=page_indexes,
                render_scale=args.render_scale,
            )
        )
        service.shutdown()
        return
    request = _request(args.request)
    document_id = str(request.get("documentId", "cli-document"))
    service.create_document(args.input.read_bytes(), args.input.name, document_id=document_id)
    job = service.submit(request)
    if args.output is not None and job["status"] == "succeeded":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(service.save_document(document_id))
    if args.job_output is not None:
        args.job_output.parent.mkdir(parents=True, exist_ok=True)
        args.job_output.write_text(json.dumps(job, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    _write_json(job)
    if job["status"] != "succeeded":
        service.shutdown()
        raise SystemExit(1)
    service.shutdown()


def _benchmark_inputs(values: list[str]) -> list[tuple[str, Path]]:
    if not values:
        return [
            ("controlled-digital", Path("experiments/fixtures/control/control_source.pdf")),
            (
                "modern-resume",
                Path("/home/simon/github/jobkit/job-search/resumes/pdfs/Chibuzor Ejimofor - Resume.pdf"),
            ),
            ("controlled-scan", Path("experiments/fixtures/control/control_scan.pdf")),
        ]
    inputs: list[tuple[str, Path]] = []
    for value in values:
        identifier, separator, path = value.partition("=")
        if not separator or not identifier or not path:
            message = f"Benchmark input must use ID=PATH: {value!r}"
            raise ValueError(message)
        inputs.append((identifier, Path(path)))
    return inputs


if __name__ == "__main__":
    main()
