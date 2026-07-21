from __future__ import annotations

import hashlib
import io
import json
import multiprocessing
import os
import resource
import shutil
import statistics
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from importlib import import_module
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

BENCHMARK_OPERATIONS = {
    "extract": ("pdfium", "poppler", "pymupdf"),
    "inspect": ("pdfium", "pikepdf", "pymupdf"),
    "reorder": ("pikepdf", "pymupdf", "qpdf"),
    "render": ("pdfium", "poppler", "pymupdf"),
    "rotate": ("pikepdf", "pymupdf", "qpdf"),
    "verify": ("pdfium", "pikepdf", "poppler", "pymupdf", "qpdf"),
}
EDGE_OPERATIONS = {"inspect", "reorder", "rotate", "verify"}
BENCHMARK_TIMEOUT_SECONDS = 180
QPDF_WARNING_EXIT_CODE = 3
TEST_PASSWORD = "pdf-workbench-benchmark"  # noqa: S105 - credential for a generated benchmark fixture only.


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _package_version(name: str) -> str:
    try:
        return package_version(name)
    except PackageNotFoundError:
        return "unavailable"


def _command_version(command: str, flag: str) -> str:
    executable = shutil.which(command)
    if executable is None:
        return "unavailable"
    try:
        result = subprocess.run(  # noqa: S603 - executable is resolved locally and the flag is fixed.
            [executable, flag],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0].strip() if lines else "unknown"


LIBRARIES = {
    "pdfium": {
        "integration": "pypdfium2 CPython wheel with bundled PDFium shared library",
        "license": "Apache-2.0 OR BSD-3-Clause plus bundled PDFium notices",
        "maintenance": "active upstream; reviewed 2026-07-20",
        "source": "https://github.com/pypdfium2-team/pypdfium2",
        "version": _package_version("pypdfium2"),
    },
    "pikepdf": {
        "integration": "CPython wheel with bundled libqpdf",
        "license": "MPL-2.0",
        "maintenance": "active upstream; reviewed 2026-07-20",
        "source": "https://github.com/pikepdf/pikepdf",
        "version": _package_version("pikepdf"),
    },
    "poppler": {
        "integration": "Linux pdfinfo, pdftotext, and pdftoppm command-line tools",
        "license": "GPL-2.0-or-later",
        "maintenance": "active upstream; reviewed 2026-07-20",
        "source": "https://poppler.freedesktop.org/",
        "version": _command_version("pdfinfo", "-v"),
    },
    "pymupdf": {
        "integration": "CPython wheel with MuPDF native library",
        "license": "AGPL-3.0-or-later",
        "maintenance": "active upstream; reviewed 2026-07-20",
        "source": "https://github.com/pymupdf/PyMuPDF",
        "version": _package_version("pymupdf"),
    },
    "qpdf": {
        "integration": "Linux qpdf command-line tool",
        "license": "Apache-2.0",
        "maintenance": "active upstream; reviewed 2026-07-20",
        "source": "https://github.com/qpdf/qpdf",
        "version": _command_version("qpdf", "--version"),
    },
}

QUALITY_CHOICES = {
    "extract": "PyMuPDF primary; require PDFium and Poppler consensus in verification",
    "inspect": "PyMuPDF for the richest object inventory; pikepdf for low-level structural review",
    "reorder": "pikepdf object-preserving page assembly; QPDF remains an independent structural reference",
    "render": "PyMuPDF service renderer; PDFium independent reference renderer",
    "rotate": "QPDF/pikepdf structural path; PyMuPDF remains the current mutation fallback",
    "verify": "QPDF syntax plus pikepdf, PDFium, Poppler, and PyMuPDF independent reopen checks",
}


def run_library_benchmark(
    inputs: list[tuple[str, Path]],
    output_directory: Path,
    *,
    warm_iterations: int = 3,
) -> dict[str, Any]:
    if warm_iterations < 1:
        raise ValueError("warm_iterations must be at least one")
    output_directory.mkdir(parents=True, exist_ok=True)
    variants = _input_variants(inputs, output_directory / "fixtures")
    results: list[dict[str, Any]] = []
    for entry in variants:
        operations = (
            BENCHMARK_OPERATIONS
            if entry["variant"] == "standard"
            else {key: value for key, value in BENCHMARK_OPERATIONS.items() if key in EDGE_OPERATIONS}
        )
        for operation, candidates in operations.items():
            for candidate in candidates:
                result = _isolated_measurement(
                    candidate=candidate,
                    input_entry=entry,
                    operation=operation,
                    warm_iterations=warm_iterations,
                )
                results.append(result)
    host = {
        "architecture": os.uname().machine,
        "cpuCount": os.cpu_count() or 1,
        "platform": os.uname().sysname + " " + os.uname().release,
    }
    libraries = {
        name: {**details, "testedPlatform": f"{host['platform']} {host['architecture']}"}
        for name, details in LIBRARIES.items()
    }
    report = {
        "generatedAt": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "host": host,
        "libraries": libraries,
        "results": results,
        "selections": _selections(results),
        "summary": {
            "failed": sum(result["status"] == "failed" for result in results),
            "passed": sum(result["status"] == "passed" for result in results),
            "total": len(results),
        },
        "warmIterations": warm_iterations,
    }
    (output_directory / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    (output_directory / "report.md").write_text(_markdown_report(report))
    return report


def _input_variants(inputs: list[tuple[str, Path]], fixture_directory: Path) -> list[dict[str, Any]]:
    available = [(identifier, path) for identifier, path in inputs if path.is_file()]
    if not available:
        raise ValueError("No benchmark input PDFs exist")
    variants = [
        {"id": identifier, "password": None, "path": str(path.resolve()), "variant": "standard"}
        for identifier, path in available
    ]
    fixture_directory.mkdir(parents=True, exist_ok=True)
    pikepdf = import_module("pikepdf")
    identifier, source_path = available[0]
    source = source_path.read_bytes()
    encrypted_path = fixture_directory / f"{identifier}-encrypted.pdf"
    with pikepdf.Pdf.open(io.BytesIO(source)) as document:
        document.save(
            encrypted_path,
            encryption=pikepdf.Encryption(owner=TEST_PASSWORD, user=TEST_PASSWORD, R=6),
        )
    malformed_path = fixture_directory / f"{identifier}-truncated.pdf"
    malformed_path.write_bytes(source[:-32])
    variants.extend(
        [
            {
                "id": f"{identifier}-encrypted",
                "password": TEST_PASSWORD,
                "path": str(encrypted_path.resolve()),
                "variant": "encrypted",
            },
            {
                "id": f"{identifier}-truncated",
                "password": None,
                "path": str(malformed_path.resolve()),
                "variant": "malformed",
            },
        ]
    )
    return variants


def _isolated_measurement(
    *,
    candidate: str,
    input_entry: dict[str, Any],
    operation: str,
    warm_iterations: int,
) -> dict[str, Any]:
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe(duplex=False)
    process = context.Process(
        target=_measurement_worker,
        args=(child, candidate, input_entry, operation, warm_iterations),
    )
    process.start()
    child.close()
    if not parent.poll(BENCHMARK_TIMEOUT_SECONDS):
        process.terminate()
        process.join(timeout=5)
        return {
            "candidate": candidate,
            "error": f"Benchmark exceeded {BENCHMARK_TIMEOUT_SECONDS} seconds",
            "inputId": input_entry["id"],
            "operation": operation,
            "status": "failed",
            "variant": input_entry["variant"],
        }
    result = parent.recv()
    process.join(timeout=5)
    return result


def _measurement_worker(
    connection: Any,  # noqa: ANN401 - multiprocessing connection has no public protocol type.
    candidate: str,
    input_entry: dict[str, Any],
    operation: str,
    warm_iterations: int,
) -> None:
    try:
        cold_started = time.perf_counter()
        details = _run_operation(candidate, operation, Path(input_entry["path"]), input_entry["password"])
        cold_ms = (time.perf_counter() - cold_started) * 1000
        warm_values: list[float] = []
        for _index in range(warm_iterations):
            started = time.perf_counter()
            details = _run_operation(candidate, operation, Path(input_entry["path"]), input_entry["password"])
            warm_values.append((time.perf_counter() - started) * 1000)
        warm_median_ms = statistics.median(warm_values)
        throughput = None
        if warm_median_ms > 0 and isinstance(details.get("pageCount"), int):
            throughput = float(details["pageCount"]) * 1000 / warm_median_ms
        connection.send(
            {
                "candidate": candidate,
                "coldMs": cold_ms,
                "details": details,
                "inputId": input_entry["id"],
                "operation": operation,
                "peakMemoryBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
                "status": "passed",
                "throughputPagesPerSecond": throughput,
                "variant": input_entry["variant"],
                "warmMedianMs": warm_median_ms,
                "warmSamplesMs": warm_values,
            }
        )
    except Exception as error:  # noqa: BLE001 - benchmark failures are data, not runner failures.
        connection.send(
            {
                "candidate": candidate,
                "error": str(error),
                "inputId": input_entry["id"],
                "operation": operation,
                "peakMemoryBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
                "status": "failed",
                "variant": input_entry["variant"],
            }
        )
    finally:
        connection.close()


def _run_operation(
    candidate: str,
    operation: str,
    path: Path,
    password: str | None,
) -> dict[str, Any]:
    if candidate == "pymupdf":
        return _pymupdf_operation(operation, path, password)
    if candidate == "pikepdf":
        return _pikepdf_operation(operation, path, password)
    if candidate == "pdfium":
        return _pdfium_operation(operation, path, password)
    if candidate == "qpdf":
        return _qpdf_operation(operation, path, password)
    if candidate == "poppler":
        return _poppler_operation(operation, path, password)
    message = f"Unknown benchmark candidate: {candidate}"
    raise ValueError(message)


def _pymupdf_operation(operation: str, path: Path, password: str | None) -> dict[str, Any]:
    pymupdf = import_module("pymupdf")
    inspect_document = import_module("pdf_linux_engine.inspection").inspect_document

    with pymupdf.open(path) as document:
        _authenticate_pymupdf(document, password)
        if operation == "inspect":
            report = inspect_document(document)
            return {
                "annotations": len(report["annotations"]),
                "fonts": len(report["fonts"]),
                "images": len(report["images"]),
                "pageCount": report["document"]["pageCount"],
            }
        if operation == "render":
            pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(150 / 72, 150 / 72), alpha=False)
            return {
                "height": pixmap.height,
                "pixelSha256": _sha256(bytes(pixmap.samples)),
                "width": pixmap.width,
            }
        if operation == "extract":
            text = "\n".join(document[index].get_text() for index in range(document.page_count))
            return {"characters": len(text), "textSha256": _sha256(text.encode())}
        if operation == "rotate":
            document[0].set_rotation((document[0].rotation + 90) % 360)
            output = document.tobytes(
                deflate=True,
                encryption=getattr(pymupdf, "PDF_ENCRYPT_KEEP", 0),
                garbage=4,
                no_new_id=True,
            )
            return _rotation_facts(bytes(output), path, password)
        if operation == "reorder":
            document.select(list(reversed(range(document.page_count))))
            output = document.tobytes(
                deflate=False,
                encryption=getattr(pymupdf, "PDF_ENCRYPT_KEEP", 0),
                garbage=0,
                no_new_id=True,
            )
            return _reorder_facts(bytes(output), path, password)
        if operation == "verify":
            pixmap = document[0].get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25), alpha=False)
            return {"pageCount": document.page_count, "thumbnailBytes": len(pixmap.samples)}
    message = f"PyMuPDF does not implement benchmark operation {operation}"
    raise ValueError(message)


def _pikepdf_operation(operation: str, path: Path, password: str | None) -> dict[str, Any]:
    pikepdf = import_module("pikepdf")
    with pikepdf.Pdf.open(path, password=password or "") as document:
        if operation == "inspect":
            return {
                "encrypted": bool(document.is_encrypted),
                "objectCount": len(document.objects),
                "pageCount": len(document.pages),
                "rootKeys": sorted(str(key) for key in document.Root),
            }
        if operation == "rotate":
            rotation = int(document.pages[0].get("/Rotate", 0))
            document.pages[0].Rotate = (rotation + 90) % 360
            output = io.BytesIO()
            document.save(
                output,
                deterministic_id=not document.is_encrypted,
                encryption=bool(document.is_encrypted),
            )
            return _rotation_facts(output.getvalue(), path, password)
        if operation == "reorder":
            document.pages.reverse()
            output = io.BytesIO()
            document.save(
                output,
                compress_streams=False,
                deterministic_id=not document.is_encrypted,
                encryption=bool(document.is_encrypted),
                recompress_flate=False,
            )
            return _reorder_facts(output.getvalue(), path, password)
        if operation == "verify":
            return {
                "encrypted": bool(document.is_encrypted),
                "objectCount": len(document.objects),
                "pageCount": len(document.pages),
            }
    message = f"pikepdf does not implement benchmark operation {operation}"
    raise ValueError(message)


def _pdfium_operation(operation: str, path: Path, password: str | None) -> dict[str, Any]:
    pypdfium2 = import_module("pypdfium2")

    with pypdfium2.PdfDocument(path, password=password) as document:
        if operation == "inspect":
            return {"pageCount": len(document), "pdfVersion": document.get_version()}
        if operation == "render":
            page = document[0]
            try:
                bitmap = page.render(scale=150 / 72, maybe_alpha=True)
                try:
                    value = bytes(bitmap.buffer)
                    return {
                        "height": bitmap.height,
                        "pixelSha256": _sha256(value),
                        "width": bitmap.width,
                    }
                finally:
                    bitmap.close()
            finally:
                page.close()
        if operation == "extract":
            values = []
            for page_index in range(len(document)):
                page = document[page_index]
                try:
                    text_page = page.get_textpage()
                    try:
                        values.append(text_page.get_text_range())
                    finally:
                        text_page.close()
                finally:
                    page.close()
            text = "\n".join(values)
            return {"characters": len(text), "textSha256": _sha256(text.encode())}
        if operation == "verify":
            page = document[0]
            try:
                bitmap = page.render(scale=0.25)
                try:
                    return {"pageCount": len(document), "thumbnailBytes": len(bitmap.buffer)}
                finally:
                    bitmap.close()
            finally:
                page.close()
    message = f"PDFium does not implement benchmark operation {operation}"
    raise ValueError(message)


def _qpdf_operation(operation: str, path: Path, password: str | None) -> dict[str, Any]:
    executable = _required_command("qpdf")
    password_arguments = [] if password is None else [f"--password={password}"]
    if operation == "verify":
        result = _command(
            [executable, *password_arguments, "--check", str(path)],
            accepted={0, QPDF_WARNING_EXIT_CODE},
        )
        return {
            "exitCode": result.returncode,
            "warnings": result.returncode == QPDF_WARNING_EXIT_CODE,
        }
    if operation == "rotate":
        with tempfile.TemporaryDirectory(prefix="pdf-benchmark-qpdf-") as directory:
            output = Path(directory) / "rotated.pdf"
            _command(
                [executable, *password_arguments, "--rotate=+90:1", str(path), str(output)],
                accepted={0, QPDF_WARNING_EXIT_CODE},
            )
            return _rotation_facts(output.read_bytes(), path, password)
    if operation == "reorder":
        with tempfile.TemporaryDirectory(prefix="pdf-benchmark-qpdf-") as directory:
            output = Path(directory) / "reordered.pdf"
            _command(
                [
                    executable,
                    *password_arguments,
                    str(path),
                    "--pages",
                    ".",
                    "z-1",
                    "--",
                    str(output),
                ],
                accepted={0, QPDF_WARNING_EXIT_CODE},
            )
            return _reorder_facts(output.read_bytes(), path, password)
    message = f"qpdf does not implement benchmark operation {operation}"
    raise ValueError(message)


def _poppler_operation(operation: str, path: Path, password: str | None) -> dict[str, Any]:
    password_arguments = [] if password is None else ["-upw", password]
    if operation in {"inspect", "verify"}:
        executable = _required_command("pdfinfo")
        result = _command([executable, *password_arguments, str(path)])
        return {"pageCount": _pdfinfo_pages(result.stdout)}
    if operation == "extract":
        executable = _required_command("pdftotext")
        result = _command([executable, *password_arguments, str(path), "-"])
        return {"characters": len(result.stdout), "textSha256": _sha256(result.stdout.encode())}
    if operation == "render":
        executable = _required_command("pdftoppm")
        with tempfile.TemporaryDirectory(prefix="pdf-benchmark-poppler-") as directory:
            prefix = Path(directory) / "page"
            _command(
                [
                    executable,
                    *password_arguments,
                    "-f",
                    "1",
                    "-l",
                    "1",
                    "-r",
                    "150",
                    "-png",
                    "-singlefile",
                    str(path),
                    str(prefix),
                ]
            )
            value = prefix.with_suffix(".png").read_bytes()
            return {"imageBytes": len(value), "pixelSha256": _sha256(value)}
    message = f"Poppler does not implement benchmark operation {operation}"
    raise ValueError(message)


def _rotation_facts(output: bytes, source_path: Path, password: str | None) -> dict[str, Any]:
    before = _pdf_facts(source_path.read_bytes(), password)
    after = _pdf_facts(output, password)
    return {
        **after,
        "encryptionPreserved": before["encrypted"] == after["encrypted"],
        "metadataPreserved": before["metadataSha256"] == after["metadataSha256"],
        "objectCountDelta": after["objectCount"] - before["objectCount"],
        "pageCountPreserved": before["pageCount"] == after["pageCount"],
        "rootKeysPreserved": before["rootKeys"] == after["rootKeys"],
        "sourceObjectCount": before["objectCount"],
        "sourceSizeBytes": before["sizeBytes"],
    }


def _reorder_facts(output: bytes, source_path: Path, password: str | None) -> dict[str, Any]:
    before = _pdf_facts(source_path.read_bytes(), password)
    after = _pdf_facts(output, password)
    expected_order = list(reversed(range(before["pageCount"])))

    def reversed_values(key: str) -> bool:
        return after[key] == [before[key][index] for index in expected_order]

    return {
        **after,
        "contentStreamsPreserved": reversed_values("contentStreamHashes"),
        "encryptionPreserved": before["encrypted"] == after["encrypted"],
        "imageStreamsPreserved": reversed_values("imageStreamHashes"),
        "linksPreserved": reversed_values("linkCounts"),
        "metadataPreserved": before["metadataSha256"] == after["metadataSha256"],
        "objectCountDelta": after["objectCount"] - before["objectCount"],
        "pageBoxesPreserved": reversed_values("pageBoxes"),
        "pageCountPreserved": before["pageCount"] == after["pageCount"],
        "pageOrderReversed": reversed_values("textSha256ByPage"),
        "rootKeysPreserved": before["rootKeys"] == after["rootKeys"],
        "sourceObjectCount": before["objectCount"],
        "sourceSizeBytes": before["sizeBytes"],
    }


def _pdf_facts(value: bytes, password: str | None) -> dict[str, Any]:
    pikepdf = import_module("pikepdf")
    pymupdf = import_module("pymupdf")
    with pikepdf.Pdf.open(io.BytesIO(value), password=password or "") as document:
        metadata = {str(key): str(item) for key, item in document.docinfo.items()}
        facts = {
            "encrypted": bool(document.is_encrypted),
            "metadataSha256": _sha256(
                json.dumps(metadata, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
            ),
            "objectCount": len(document.objects),
            "outputSha256": _sha256(value),
            "pageCount": len(document.pages),
            "rotation": int(document.pages[0].get("/Rotate", 0)),
            "rootKeys": sorted(str(key) for key in document.Root),
            "sizeBytes": len(value),
        }
    with pymupdf.open(stream=value, filetype="pdf") as document:
        _authenticate_pymupdf(document, password)
        facts.update(
            {
                "contentStreamHashes": [
                    [_sha256(document.xref_stream_raw(xref)) for xref in page.get_contents()] for page in document
                ],
                "imageStreamHashes": [
                    [_sha256(document.xref_stream_raw(int(image[0]))) for image in page.get_images(full=True)]
                    for page in document
                ],
                "linkCounts": [len(page.get_links()) for page in document],
                "pageBoxes": [
                    {
                        "crop": list(page.cropbox),
                        "media": list(page.mediabox),
                        "rotation": page.rotation,
                    }
                    for page in document
                ],
                "textSha256ByPage": [_sha256(page.get_text().encode()) for page in document],
            }
        )
    return facts


def _authenticate_pymupdf(document: Any, password: str | None) -> None:  # noqa: ANN401 - PyMuPDF runtime type.
    if document.needs_pass and (password is None or document.authenticate(password) <= 0):
        raise ValueError("PDF password authentication failed")


def _command(arguments: list[str], *, accepted: set[int] | None = None) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(  # noqa: S603 - every executable is resolved and arguments come from benchmark fixtures.
        arguments,
        capture_output=True,
        check=False,
        text=True,
        timeout=120,
    )
    if result.returncode not in (accepted or {0}):
        message = (result.stderr or result.stdout).strip() or f"Command exited {result.returncode}"
        raise RuntimeError(message)
    return result


def _required_command(name: str) -> str:
    value = shutil.which(name)
    if value is None:
        message = f"Required benchmark command is unavailable: {name}"
        raise RuntimeError(message)
    return value


def _pdfinfo_pages(value: str) -> int:
    for line in value.splitlines():
        if line.startswith("Pages:"):
            return int(line.partition(":")[2].strip())
    raise RuntimeError("pdfinfo did not report a page count")


def _selections(results: list[dict[str, Any]]) -> dict[str, Any]:
    selections: dict[str, Any] = {}
    for operation in BENCHMARK_OPERATIONS:
        successful = [
            result
            for result in results
            if result["operation"] == operation and result["status"] == "passed" and result["variant"] == "standard"
        ]
        medians: dict[str, list[float]] = {}
        for result in successful:
            medians.setdefault(result["candidate"], []).append(float(result["warmMedianMs"]))
        averages = {candidate: statistics.fmean(values) for candidate, values in medians.items()}
        fastest = min(averages, key=lambda library: averages[library]) if averages else None
        selections[operation] = {
            "fastest": fastest,
            "meanWarmMedianMs": averages,
            "qualityChoice": QUALITY_CHOICES[operation],
        }
    return selections


def _markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    measurement_sentence = (
        f"{summary['passed']} measurements passed and {summary['failed']} failed out of "
        f"{summary['total']} total measurements. Failures on malformed inputs remain evidence rather than "
        "being converted into fallbacks."
    )
    contents_sentence = (
        "The JSON report contains cold time, warm samples, median warm time, peak process memory, output size "
        "and hashes, encryption behavior, page/object preservation, and the exact error for every failed "
        "candidate operation."
    )
    lines = [
        "# Linux PDF library matrix",
        "",
        f"Generated: {report['generatedAt']}",
        "",
        "## Candidate inventory",
        "",
        "| Candidate | Version | License | Maintenance | Linux integration | Intended role |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    roles = {
        candidate: ", ".join(operation for operation, values in BENCHMARK_OPERATIONS.items() if candidate in values)
        for candidate in LIBRARIES
    }
    for candidate, library in report["libraries"].items():
        lines.append(
            f"| {candidate} | {library['version']} | {library['license']} | {library['maintenance']} | "
            f"{library['integration']} | {roles[candidate]} |"
        )
    lines.extend(
        [
            "",
            "## Operation choices",
            "",
            "| Operation | Fastest measured candidate | Reference-quality path |",
            "| --- | --- | --- |",
        ]
    )
    for operation, selection in report["selections"].items():
        lines.append(f"| {operation} | {selection['fastest'] or 'none'} | {selection['qualityChoice']} |")
    lines.extend(
        [
            "",
            "## Result summary",
            "",
            measurement_sentence,
            "",
            contents_sentence,
            "",
        ]
    )
    return "\n".join(lines)
