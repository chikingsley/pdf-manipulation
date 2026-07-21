from __future__ import annotations

import hashlib
import io
import re
import resource
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from difflib import SequenceMatcher
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Any

import pikepdf
import pymupdf
import pypdfium2

WHITESPACE_PATTERN = re.compile(r"\s+")
QPDF_WARNING_EXIT_CODE = 3


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _normalized_text(value: str) -> str:
    return WHITESPACE_PATTERN.sub(" ", value).strip()


def _timed(name: str, operation: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        details = operation()
    except Exception as error:  # noqa: BLE001 - each independent parser must become a recorded check failure.
        return {
            "details": {},
            "durationMs": (time.perf_counter() - started) * 1000,
            "error": str(error),
            "name": name,
            "ok": False,
        }
    return {
        "details": details,
        "durationMs": (time.perf_counter() - started) * 1000,
        "name": name,
        "ok": True,
    }


def verify_pdf(
    source: bytes,
    *,
    page_indexes: list[int] | None = None,
    password: str | None = None,
    render_scale: float = 1.0,
) -> dict[str, Any]:
    """Verify one PDF revision through independent parsers and renderers."""
    started = time.perf_counter()
    with pymupdf.open(stream=source, filetype="pdf") as primary:
        password_protected = bool(primary.needs_pass)
        _authenticate(primary, password)
        selected_pages = _selected_pages(primary.page_count, page_indexes)
        primary_text = {index: _normalized_text(primary[index].get_text()) for index in selected_pages}
        expected_pages = primary.page_count

    with tempfile.TemporaryDirectory(prefix="pdf-workbench-verify-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(source)
        password_path = None
        if password_protected:
            password_path = Path(directory) / "password.txt"
            password_path.write_text(f"{password or ''}\n", encoding="utf-8")
            password_path.chmod(0o600)
        checks = [
            _timed("pymupdf-reopen", lambda: _pymupdf_check(source, selected_pages, password)),
            _timed("pikepdf-reopen", lambda: _pikepdf_check(source, password)),
            _timed(
                "pdfium-reopen-render",
                lambda: _pdfium_check(source, selected_pages, password, render_scale),
            ),
            _timed("qpdf-syntax", lambda: _qpdf_check(path, password_path)),
        ]
        skipped_checks: list[dict[str, str]] = []
        if password_protected:
            skipped_checks.append(
                {
                    "name": "poppler-reopen-extract",
                    "reason": "Poppler only accepts PDF passwords on the process command line",
                }
            )
        else:
            checks.append(_timed("poppler-reopen-extract", lambda: _poppler_check(path, selected_pages)))

    page_counts = {
        check["name"]: check["details"].get("pageCount")
        for check in checks
        if check["ok"] and "pageCount" in check["details"]
    }
    page_count_consistent = all(count == expected_pages for count in page_counts.values())
    text_comparisons: list[dict[str, Any]] = []
    pdfium_details = next(
        (check["details"] for check in checks if check["name"] == "pdfium-reopen-render" and check["ok"]),
        {},
    )
    poppler_details = next(
        (check["details"] for check in checks if check["name"] == "poppler-reopen-extract" and check["ok"]),
        {},
    )
    for page_index in selected_pages:
        primary_value = primary_text[page_index]
        text_comparisons.append(
            {
                "pageIndex": page_index,
                "pdfiumSimilarity": _similarity(primary_value, pdfium_details.get("text", {}).get(str(page_index), "")),
                "popplerSimilarity": _similarity(
                    primary_value,
                    poppler_details.get("text", {}).get(str(page_index), ""),
                ),
                "primaryCharacters": len(primary_value),
            }
        )
    required_checks_passed = all(check["ok"] for check in checks)
    return {
        "checks": checks,
        "durationMs": (time.perf_counter() - started) * 1000,
        "libraries": {
            "pikepdf": package_version("pikepdf"),
            "pymupdf": package_version("pymupdf"),
            "pypdfium2": package_version("pypdfium2"),
            "qpdf": _command_version("qpdf", "--version"),
            "poppler": _command_version("pdfinfo", "-v"),
        },
        "ok": required_checks_passed and page_count_consistent,
        "pageCount": expected_pages,
        "pageCountConsistent": page_count_consistent,
        "peakMemoryBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
        "selectedPageIndexes": selected_pages,
        "sha256": _sha256(source),
        "sizeBytes": len(source),
        "skippedChecks": skipped_checks,
        "textComparisons": text_comparisons,
    }


def _selected_pages(page_count: int, requested: list[int] | None) -> list[int]:
    if requested is None:
        return list(range(page_count))
    pages = sorted(set(requested))
    invalid = [index for index in pages if index < 0 or index >= page_count]
    if invalid:
        message = f"Verification page indexes are outside the document: {invalid}"
        raise ValueError(message)
    return pages


def _pymupdf_check(source: bytes, page_indexes: list[int], password: str | None) -> dict[str, Any]:
    with pymupdf.open(stream=source, filetype="pdf") as document:
        _authenticate(document, password)
        rendered = []
        for page_index in page_indexes:
            pixmap = document[page_index].get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25), alpha=False)
            rendered.append({"height": pixmap.height, "pageIndex": page_index, "width": pixmap.width})
        return {"pageCount": document.page_count, "rendered": rendered}


def _pikepdf_check(source: bytes, password: str | None) -> dict[str, Any]:
    with pikepdf.Pdf.open(io.BytesIO(source), password=password or "") as document:
        return {
            "encrypted": bool(document.is_encrypted),
            "pageCount": len(document.pages),
            "pdfVersion": str(document.pdf_version),
        }


def _pdfium_check(
    source: bytes,
    page_indexes: list[int],
    password: str | None,
    render_scale: float,
) -> dict[str, Any]:
    rendered = []
    text: dict[str, str] = {}
    with pypdfium2.PdfDocument(source, password=password) as document:
        for page_index in page_indexes:
            page = document[page_index]
            try:
                bitmap = page.render(scale=render_scale, maybe_alpha=True)
                try:
                    rendered.append({"height": bitmap.height, "pageIndex": page_index, "width": bitmap.width})
                finally:
                    bitmap.close()
                text_page = page.get_textpage()
                try:
                    text[str(page_index)] = _normalized_text(text_page.get_text_range())
                finally:
                    text_page.close()
            finally:
                page.close()
        return {"pageCount": len(document), "rendered": rendered, "text": text}


def _qpdf_check(path: Path, password_path: Path | None) -> dict[str, Any]:
    executable = shutil.which("qpdf")
    if executable is None:
        raise RuntimeError("qpdf is unavailable")
    password_arguments = [] if password_path is None else [f"--password-file={password_path}"]
    result = subprocess.run(  # noqa: S603 - executable is resolved by shutil and paths are private temp files.
        [executable, *password_arguments, "--check", str(path)],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    if result.returncode not in {0, QPDF_WARNING_EXIT_CODE}:
        raise RuntimeError((result.stderr or result.stdout).strip() or f"qpdf exited {result.returncode}")
    return {
        "exitCode": result.returncode,
        "output": (result.stdout + result.stderr).strip(),
        "warnings": result.returncode == QPDF_WARNING_EXIT_CODE,
    }


def _poppler_check(path: Path, page_indexes: list[int]) -> dict[str, Any]:
    pdfinfo = shutil.which("pdfinfo")
    pdftotext = shutil.which("pdftotext")
    if pdfinfo is None or pdftotext is None:
        raise RuntimeError("Poppler pdfinfo/pdftotext are unavailable")
    info = subprocess.run(  # noqa: S603 - executable is resolved by shutil and the path is a private temp file.
        [pdfinfo, str(path)],
        capture_output=True,
        check=False,
        text=True,
        timeout=60,
    )
    if info.returncode != 0:
        raise RuntimeError(info.stderr.strip() or f"pdfinfo exited {info.returncode}")
    page_count = _pdfinfo_page_count(info.stdout)
    text: dict[str, str] = {}
    for page_index in page_indexes:
        result = subprocess.run(  # noqa: S603 - executable is resolved by shutil and arguments are generated integers.
            [pdftotext, "-f", str(page_index + 1), "-l", str(page_index + 1), str(path), "-"],
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or f"pdftotext exited {result.returncode}")
        text[str(page_index)] = _normalized_text(result.stdout)
    return {"pageCount": page_count, "text": text}


def _pdfinfo_page_count(value: str) -> int:
    for line in value.splitlines():
        if line.startswith("Pages:"):
            return int(line.partition(":")[2].strip())
    raise RuntimeError("pdfinfo did not report a page count")


def _authenticate(document: pymupdf.Document, password: str | None) -> None:
    if document.needs_pass and document.authenticate(password or "") <= 0:
        raise ValueError("PDF password authentication failed")


def _similarity(primary: str, independent: str) -> float | None:
    normalized = _normalized_text(independent)
    if not primary and not normalized:
        return 1.0
    if not primary or not normalized:
        return 0.0
    return SequenceMatcher(None, primary, normalized, autojunk=False).ratio()


def _command_version(command: str, flag: str) -> str:
    executable = shutil.which(command)
    if executable is None:
        return "unavailable"
    result = subprocess.run(  # noqa: S603 - executable is resolved by shutil and the version flag is internal.
        [executable, flag],
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )
    line = (result.stdout or result.stderr).splitlines()
    return line[0].strip() if line else "unknown"
