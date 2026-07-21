from __future__ import annotations

import hashlib
import io
import json
import math
import re
import resource
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

import pymupdf
from fontTools.ttLib import TTFont
from pdf_pipeline.ocr.schema import PageRecord
from pdf_pipeline.ocr.searchable_bytes import create_searchable_pdf_bytes

from pdf_linux_engine.accessibility import set_structure_reading_order, update_accessibility_metadata
from pdf_linux_engine.classification import classify_document, classify_page
from pdf_linux_engine.content import (
    add_annotation,
    add_header_footer,
    add_link,
    add_page_numbers,
    add_watermark,
    apply_redactions,
    compare_documents,
    delete_annotation,
    delete_image,
    delete_link,
    insert_image,
    replace_image,
    set_outline,
    transform_image,
    update_metadata,
    verify_redaction,
)
from pdf_linux_engine.forms import create_form_field, fill_form_field, flatten_form_fields
from pdf_linux_engine.inspection import inspect_document
from pdf_linux_engine.layout import build_document_model
from pdf_linux_engine.reflow import reflow_text as apply_text_reflow
from pdf_linux_engine.runtime import build_runtime_cache_manifest, detect_acceleration
from pdf_linux_engine.scan_patch import apply_scan_patch
from pdf_linux_engine.security import decrypt_pdf_bytes, pdf_has_encryption, require_signatures_preserved
from pdf_linux_engine.standards import VERAPDF_PROFILES, resolve_verapdf, validate_standard, verapdf_version
from pdf_linux_engine.state import DurableState
from pdf_linux_engine.structural import (
    StructuralSource,
    add_page_margins,
    crop_pages,
    extract_pages,
    insert_document,
    merge_documents,
    normalize_page_boxes,
    output_manifest,
    rebuild_page_order,
    resize_pages,
    split_document,
)
from pdf_linux_engine.verification import verify_pdf

if TYPE_CHECKING:
    from pdf_linux_engine.fonts import FallbackPolicy
    from pdf_linux_engine.reflow import FitPolicy

CONTRACT_VERSION = "0.9.0"
MAX_DOCUMENT_BYTES = 256 * 1024 * 1024
MAX_ASSET_BYTES = 64 * 1024 * 1024
MAX_DOCUMENT_PAGES = 2_000
MAX_DOCUMENT_XREF_OBJECTS = 500_000
MAX_PAGE_RASTER_PIXELS_AT_300_DPI = 200_000_000
MAX_IMAGE_DECODED_BYTES = 1 * 1024 * 1024 * 1024
MAX_DOCUMENT_IMAGE_DECODED_BYTES = 8 * 1024 * 1024 * 1024
PDF_GUARD_RASTER_DPI = 300
DEFAULT_MAX_WORKERS = 1
DEFAULT_OCR_PAGE_WORKERS = 1
MAX_OCR_PAGE_WORKERS = 4
MIN_CHOICE_COUNT = 2
EXTERNAL_MUTATING_CAPABILITIES = {
    "document.merge",
    "ocr.searchable-pdf.create",
    "page.boxes.normalize",
    "page.crop",
    "page.duplicate",
    "page.insert",
    "page.margins.add",
    "page.reorder",
    "page.resize",
}
IN_PLACE_MUTATING_CAPABILITIES = {
    "accessibility.metadata.update",
    "accessibility.reading-order.set",
    "annotation.add",
    "annotation.delete",
    "form.create",
    "form.fill",
    "form.flatten",
    "image.delete",
    "image.insert",
    "image.replace",
    "image.transform",
    "link.add",
    "link.delete",
    "metadata.update",
    "outline.set",
    "page.header-footer.add",
    "page.number.add",
    "page.delete",
    "page.move",
    "page.rotate",
    "page.watermark.add",
    "redaction.apply",
    "scan.patch",
    "text.replace",
    "text.reflow",
}
DERIVED_DOCUMENT_CAPABILITIES = {"document.split", "page.extract"}
SECURITY_MUTATING_CAPABILITIES = {"document.unlock"}
STRUCTURAL_CAPABILITIES = (EXTERNAL_MUTATING_CAPABILITIES - {"ocr.searchable-pdf.create"}) | {
    "document.split",
    "page.extract",
}
CONTENT_CAPABILITIES = {
    "annotation.add",
    "annotation.delete",
    "document.compare",
    "image.delete",
    "image.insert",
    "image.replace",
    "image.transform",
    "link.add",
    "link.delete",
    "metadata.update",
    "outline.set",
    "page.header-footer.add",
    "page.number.add",
    "page.watermark.add",
    "redaction.apply",
}
FORM_CAPABILITIES = {"form.create", "form.fill", "form.flatten"}
ACCESSIBILITY_CAPABILITIES = {"accessibility.metadata.update", "accessibility.reading-order.set"}
MUTATING_CAPABILITIES = EXTERNAL_MUTATING_CAPABILITIES | IN_PLACE_MUTATING_CAPABILITIES | SECURITY_MUTATING_CAPABILITIES
SIGNATURE_PRESERVING_CAPABILITIES = {
    "accessibility.metadata.update",
    "accessibility.reading-order.set",
    "annotation.add",
    "form.create",
    "form.fill",
    "link.add",
    "metadata.update",
    "outline.set",
    "page.header-footer.add",
    "page.number.add",
    "page.watermark.add",
}
RUN_ID_PATTERN = re.compile(r"^p(?P<page>\d+):b(?P<block>\d+):l(?P<line>\d+):s(?P<span>\d+)$")
LANGUAGE_TAG_PATTERN = re.compile(r"^[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*$")
BASE14_ALIASES = {
    "Courier": "cour",
    "Courier-Bold": "cobo",
    "Courier-BoldOblique": "cobi",
    "Courier-Oblique": "coit",
    "Helvetica": "helv",
    "Helvetica-Bold": "hebo",
    "Helvetica-BoldOblique": "hebi",
    "Helvetica-Oblique": "heit",
    "Symbol": "symb",
    "Times-Bold": "tibo",
    "Times-BoldItalic": "tibi",
    "Times-Italic": "tiit",
    "Times-Roman": "tiro",
    "ZapfDingbats": "zadb",
}
TRANSPARENT_REDACTION_FILL: Any = False
TEXT_REFLOW_FALLBACK_POLICIES = {"compatible", "exact-only", "reject"}
TEXT_REFLOW_FIT_POLICIES = {
    "adjust-tracking",
    "allow-overflow",
    "expand-frame",
    "preserve-size",
    "reduce-size",
    "wrap-frame",
}
MIN_LANGUAGE_CODE_LENGTH = 2
USER_AUTHENTICATION_CODE = 2
MIN_SCAN_PATCH_FONT_SIZE = 4
MAX_COLOR_COMPONENT = 255
MIN_SPLIT_BYTES = 1024

ExecutionProfile = Literal["hosted-service", "local-service"]


class JobCanceledError(RuntimeError):
    """Raised at safe interruption points so mutations can roll back."""


def _now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_hash(value: object) -> str:
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
    return _sha256(payload)


def _decoded_image_bytes(image: tuple[Any, ...]) -> int:
    """Estimate a PDF image's uncompressed footprint without decoding its stream."""
    width = int(image[2])
    height = int(image[3])
    bits_per_component = max(1, int(image[4]))
    color_space = str(image[5]).lower()
    color_components = 1 if "gray" in color_space else 3 if "rgb" in color_space else 4
    return math.ceil(width * height * bits_per_component * color_components / 8)


def _validate_document_complexity(document: pymupdf.Document, *, name: str) -> None:
    """Reject metadata-level PDF bombs before rendering, extraction, or OCR."""
    if document.page_count > MAX_DOCUMENT_PAGES:
        raise ValueError(f"{name} has {document.page_count} pages; the engine limit is {MAX_DOCUMENT_PAGES}")
    xref_objects = document.xref_length()
    if xref_objects > MAX_DOCUMENT_XREF_OBJECTS:
        raise ValueError(f"{name} has {xref_objects} PDF objects; the engine limit is {MAX_DOCUMENT_XREF_OBJECTS}")
    image_xrefs: set[int] = set()
    decoded_image_bytes = 0
    raster_scale = PDF_GUARD_RASTER_DPI / 72
    for page_index in range(document.page_count):
        page = document.load_page(page_index)
        raster_pixels = math.ceil(page.rect.width * raster_scale) * math.ceil(page.rect.height * raster_scale)
        if raster_pixels > MAX_PAGE_RASTER_PIXELS_AT_300_DPI:
            raise ValueError(
                f"{name} page {page_index + 1} would rasterize to {raster_pixels} pixels at "
                f"{PDF_GUARD_RASTER_DPI} DPI; the engine limit is "
                f"{MAX_PAGE_RASTER_PIXELS_AT_300_DPI}"
            )
        for image in page.get_images(full=True):
            xref = int(image[0])
            if xref in image_xrefs:
                continue
            image_xrefs.add(xref)
            estimated_bytes = _decoded_image_bytes(image)
            if estimated_bytes > MAX_IMAGE_DECODED_BYTES:
                raise ValueError(
                    f"{name} image object {xref} has an estimated decoded size of {estimated_bytes} bytes; "
                    f"the per-image limit is {MAX_IMAGE_DECODED_BYTES}"
                )
            decoded_image_bytes += estimated_bytes
            if decoded_image_bytes > MAX_DOCUMENT_IMAGE_DECODED_BYTES:
                raise ValueError(
                    f"{name} images have an estimated decoded size above {MAX_DOCUMENT_IMAGE_DECODED_BYTES} bytes"
                )


def _validate_unlocked_document(
    document: pymupdf.Document,
    *,
    name: str,
    text_before: list[str],
) -> None:
    if document.needs_pass:
        raise RuntimeError("Unlock output still requires a password")
    if document.page_count < 1:
        raise RuntimeError("Unlock produced a PDF without pages")
    text_after = [str(document[index].get_text()) for index in range(document.page_count)]
    if any(before and after != before for before, after in zip(text_before, text_after, strict=True)):
        raise RuntimeError("Unlock changed extractable document text")
    _validate_document_complexity(document, name=name)


def _clone[Value](value: Value) -> Value:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _color(value: int, alpha: int = 255) -> dict[str, int]:
    return {
        "alpha": alpha,
        "blue": value & 255,
        "green": (value >> 8) & 255,
        "red": (value >> 16) & 255,
    }


def _rgb(value: int) -> tuple[float, float, float]:
    return ((value >> 16 & 255) / 255, (value >> 8 & 255) / 255, (value & 255) / 255)


def _contract_rect(page_height: float, bbox: list[float] | tuple[float, ...]) -> dict[str, float]:
    x0, y0, x1, y1 = (float(value) for value in bbox)
    return {"bottom": page_height - y1, "left": x0, "right": x1, "top": page_height - y0}


def _span_text(span: dict[str, Any]) -> str:
    chars = span.get("chars")
    if isinstance(chars, list):
        return "".join(str(char.get("c", "")) for char in chars if isinstance(char, dict))
    return str(span.get("text", ""))


def _package_version(name: str) -> str:
    try:
        return package_version(name)
    except PackageNotFoundError:
        return "unavailable"


def _authenticate_document(document: pymupdf.Document, password: str | None, *, name: str) -> str:
    if not document.needs_pass:
        return "none"
    code = int(document.authenticate(password or ""))
    if code <= 0:
        message = f"{name} is password protected; provide the correct document password"
        raise ValueError(message)
    if code in {4, 6}:
        return "owner"
    if code == USER_AUTHENTICATION_CODE:
        return "user"
    return "none"


def _command_version(command: str, *arguments: str) -> str:
    try:
        result = subprocess.run(  # noqa: S603 - the command and arguments come from the static capability manifest.
            [command, *arguments],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return "unavailable"
    lines = (result.stdout or result.stderr).splitlines()
    return lines[0].strip() if lines else "unknown"


@dataclass(slots=True)
class _RunTarget:
    bbox: pymupdf.Rect
    color: int
    font: str
    origin: tuple[float, float]
    size: float
    text: str


class DocumentSession:
    """One source-preserving PDF session shared by every adapter."""

    def __init__(
        self,
        *,
        current: bytes | None = None,
        document_id: str,
        name: str,
        password: str | None = None,
        revision: int = 0,
        source: bytes,
    ) -> None:
        if not source:
            raise ValueError("The PDF is empty")
        if len(source) > MAX_DOCUMENT_BYTES:
            raise ValueError(f"The PDF exceeds the {MAX_DOCUMENT_BYTES}-byte engine limit")
        current_bytes = bytes(current if current is not None else source)
        try:
            document = pymupdf.open(stream=current_bytes, filetype="pdf")
        except Exception as error:
            raise ValueError(f"PyMuPDF could not open {name}: {error}") from error
        self.password_protected = pdf_has_encryption(current_bytes, password)
        self._password = password
        try:
            self.authentication = _authenticate_document(document, password, name=name)
        except Exception:
            document.close()
            raise
        if document.page_count < 1:
            document.close()
            raise ValueError("The PDF has no pages")
        try:
            _validate_document_complexity(document, name=name)
        except Exception:
            document.close()
            raise
        self.document_id = document_id
        self.name = name
        self.revision = revision
        self.source = bytes(source)
        self.source_sha256 = _sha256(source)
        self._current_bytes = current_bytes
        self._document = document
        self._dirty = False
        self._lock = threading.RLock()

    @property
    def current_bytes(self) -> bytes:
        with self._lock:
            return self.save()

    @property
    def page_count(self) -> int:
        with self._lock:
            return self._document.page_count

    @property
    def verification_password(self) -> str | None:
        return self._password

    def close(self) -> None:
        with self._lock:
            self._document.close()

    def describe(self) -> dict[str, Any]:
        with self._lock:
            pages = [self._page_info(index) for index in range(self._document.page_count)]
            lane = classify_document([page["lane"] for page in pages])
            current = self.save()
            return {
                "currentSha256": _sha256(current),
                "id": self.document_id,
                "lane": lane,
                "name": self.name,
                "pageCount": len(pages),
                "pages": pages,
                "revision": self.revision,
                "sizeBytes": len(current),
                "sourceSha256": self.source_sha256,
            }

    def inspect(self) -> dict[str, Any]:
        with self._lock:
            return inspect_document(
                self._document,
                authentication=self.authentication,
                encrypted=self.password_protected,
            )

    def mutate_content[Value](self, operation: Callable[[pymupdf.Document], Value]) -> Value:
        with self._lock:
            result = operation(self._document)
            self._dirty = True
            return result

    def document_model(self, page_indexes: list[int] | None = None) -> dict[str, Any]:
        with self._lock:
            return build_document_model(
                self._document,
                self.describe(),
                contract_version=CONTRACT_VERSION,
                page_indexes=page_indexes,
            )

    def verify(
        self,
        *,
        page_indexes: list[int] | None = None,
        render_scale: float = 1.0,
    ) -> dict[str, Any]:
        with self._lock:
            return verify_pdf(
                self.save(),
                page_indexes=page_indexes,
                password=self._password,
                render_scale=render_scale,
            )

    def list_text_runs(self, page_index: int) -> list[dict[str, Any]]:
        with self._lock:
            page = self._page(page_index)
            raw = page.get_text("rawdict")
            runs: list[dict[str, Any]] = []
            for block_index, block in enumerate(raw.get("blocks", [])):
                for line_index, line in enumerate(block.get("lines", [])):
                    direction = line.get("dir", (1.0, 0.0))
                    for span_index, span in enumerate(line.get("spans", [])):
                        text = _span_text(span)
                        if not text:
                            continue
                        origin = span.get("origin", (span["bbox"][0], span["bbox"][3]))
                        runs.append(
                            {
                                "bounds": _contract_rect(page.rect.height, span["bbox"]),
                                "color": _color(int(span.get("color", 0)), int(span.get("alpha", 255))),
                                "fontFamily": str(span.get("font", "")),
                                "fontName": str(span.get("font", "")),
                                "fontSize": float(span.get("size", 0.0)),
                                "id": f"p{page_index}:b{block_index}:l{line_index}:s{span_index}",
                                "matrix": {
                                    "a": float(direction[0]),
                                    "b": float(direction[1]),
                                    "c": -float(direction[1]),
                                    "d": float(direction[0]),
                                    "e": float(origin[0]),
                                    "f": page.rect.height - float(origin[1]),
                                },
                                "pageIndex": page_index,
                                "text": text,
                            }
                        )
            return runs

    def extract_text(self, page_index: int | None = None) -> str:
        with self._lock:
            if page_index is not None:
                return str(self._page(page_index).get_text())
            return "\n\n".join(str(self._document[index].get_text()) for index in range(self._document.page_count))

    def replace_text(self, run_id: str, text: str) -> dict[str, Any]:
        match = RUN_ID_PATTERN.fullmatch(run_id)
        if match is None:
            raise ValueError(f"Invalid text run id: {run_id}")
        page_index = int(match.group("page"))
        before_runs = self.list_text_runs(page_index)
        before = next((run for run in before_runs if run["id"] == run_id), None)
        if before is None:
            raise ValueError(f"Text run {run_id} no longer exists")
        target = self._target(match)
        font_buffer, font_name, missing = self._font_resource(page_index, target.font, text)
        if missing:
            raise ValueError(f"Embedded font {target.font!r} is missing glyphs for {missing!r}")

        page = self._page(page_index)
        page.add_redact_annot(target.bbox, fill=TRANSPARENT_REDACTION_FILL)
        page.apply_redactions(
            images=0,
            graphics=0,
            text=0,
        )
        if font_buffer is not None:
            font_name = f"Workbench{_sha256(font_buffer)[:10]}"
            page.insert_font(fontname=font_name, fontbuffer=font_buffer)
        page.insert_text(
            target.origin,
            text,
            fontname=font_name,
            fontsize=target.size,
            color=_rgb(target.color),
        )
        self._dirty = True
        after_runs = self.list_text_runs(page_index)
        after = self._nearest_run(after_runs, before, text)
        if after is None:
            raise RuntimeError("The replacement was written but could not be rediscovered")
        return {
            "after": after,
            "before": before,
            "objectCountAfter": len(after_runs),
            "objectCountBefore": len(before_runs),
        }

    def reflow_text(
        self,
        run_id: str,
        text: str,
        *,
        fallback_policy: str,
        fit_policy: str,
        frame: dict[str, float] | None = None,
        max_tracking_reduction: float | None = None,
        min_font_size: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            result = apply_text_reflow(
                self._document,
                run_id,
                text,
                fallback_policy=cast("FallbackPolicy", fallback_policy),
                fit_policy=cast("FitPolicy", fit_policy),
                frame=frame,
                max_tracking_reduction=max_tracking_reduction,
                min_font_size=min_font_size,
            )
            self._dirty = True
            return result

    def delete_page(self, page_index: int) -> None:
        self._page(page_index)
        if self._document.page_count == 1:
            raise ValueError("A PDF must retain at least one page")
        self._document.delete_page(page_index)
        self._dirty = True

    def move_page(self, page_index: int, destination_index: int) -> None:
        self._page(page_index)
        self._page(destination_index)
        self._document.move_page(page_index, to=destination_index)
        self._dirty = True

    def rotate_page(self, page_index: int, quarter_turns: int) -> None:
        page = self._page(page_index)
        page.set_rotation((page.rotation + quarter_turns * 90) % 360)
        self._dirty = True

    def render_page(self, page_index: int, scale: float = 1.0) -> tuple[bytes, int, int]:
        with self._lock:
            if scale <= 0:
                raise ValueError("Render scale must be positive")
            pixmap = self._page(page_index).get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=True)
            return bytes(pixmap.samples), pixmap.width, pixmap.height

    def save(self) -> bytes:
        if not self._dirty:
            return self._current_bytes
        self._current_bytes = self._serialize()
        self._dirty = False
        return self._current_bytes

    def remove_password(
        self,
        verifier: Callable[[bytes], dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Rewrite an authenticated PDF without encryption and commit only after verification."""
        with self._lock:
            if not self.password_protected:
                raise ValueError("This PDF is not password protected")
            base = self.save()
            text_before = [str(self._document[index].get_text()) for index in range(self._document.page_count)]
            output = decrypt_pdf_bytes(base, self._password)
            if output == base:
                raise RuntimeError("Unlock completed without changing the PDF revision")
            candidate = pymupdf.open(stream=output, filetype="pdf")
            try:
                _validate_unlocked_document(candidate, name=self.name, text_before=text_before)
                verification = verifier(output)
                _require_verification(verification)
            except Exception:
                candidate.close()
                raise
            previous_document = self._document
            self._document = candidate
            self._current_bytes = output
            self._dirty = False
            self.password_protected = False
            self._password = None
            self.authentication = "none"
            self.revision += 1
            previous_document.close()
            return {"encryptionRemoved": True}, verification

    def copy_on_write[Value](
        self,
        operation: Callable[[], Value],
        verifier: Callable[[bytes], dict[str, Any]],
    ) -> tuple[Value, dict[str, Any]]:
        """Run a mutation against a cloned revision and commit only after verification."""
        with self._lock:
            base = self.save()
            previous_document = self._document
            working = self._open_pdf(base)
            self._document = working
            self._current_bytes = base
            self._dirty = False
            try:
                value = operation()
                _require_mutation(dirty=self._dirty)
                output = self._serialize()
                verification = verifier(output)
                _require_verification(verification)
                candidate = self._open_pdf(output)
            except Exception:
                working.close()
                self._document = previous_document
                self._current_bytes = base
                self._dirty = False
                raise
            working.close()
            previous_document.close()
            self._document = candidate
            self._current_bytes = output
            self._dirty = False
            self.revision += 1
            return value, verification

    def copy_on_write_bytes[Value](
        self,
        operation: Callable[[bytes], tuple[Value, bytes]],
        verifier: Callable[[bytes], dict[str, Any]],
    ) -> tuple[Value, dict[str, Any]]:
        """Commit an externally produced PDF revision only after verification."""
        with self._lock:
            base = self.save()
            value, output = operation(base)
            if output == base:
                raise RuntimeError("Mutation completed without changing the PDF revision")
            if self.password_protected:
                raise ValueError("Structural operations on encrypted PDFs are not enabled yet")
            candidate = self._open_pdf(output)
            if candidate.page_count < 1:
                candidate.close()
                raise RuntimeError("Mutation produced a PDF without pages")
            try:
                verification = verifier(output)
                _require_verification(verification)
            except Exception:
                candidate.close()
                raise
            previous_document = self._document
            self._document = candidate
            self._current_bytes = bytes(output)
            self._dirty = False
            self.revision += 1
            previous_document.close()
            return value, verification

    def copy_on_write_incremental[Value](
        self,
        operation: Callable[[], Value],
        verifier: Callable[[bytes], dict[str, Any]],
    ) -> tuple[Value, dict[str, Any], dict[str, Any]]:
        """Commit an append-only revision and prove original signatures remain valid."""
        with self._lock:
            if self.password_protected:
                raise ValueError("Signature-preserving edits on encrypted PDFs are not enabled")
            base = self.save()
            previous_document = self._document
            with tempfile.TemporaryDirectory(prefix="pdf-workbench-incremental-") as directory:
                path = Path(directory) / "document.pdf"
                path.write_bytes(base)
                working = pymupdf.open(path)
                self._document = working
                self._current_bytes = base
                self._dirty = False
                try:
                    value = operation()
                    _require_mutation(dirty=self._dirty)
                    _require_incremental_save(working)
                    working.saveIncr()
                    working.close()
                    output = path.read_bytes()
                    verification = verifier(output)
                    _require_verification(verification)
                    signature_effect = require_signatures_preserved(base, output)
                    candidate = self._open_pdf(output)
                except Exception:
                    if not working.is_closed:
                        working.close()
                    self._document = previous_document
                    self._current_bytes = base
                    self._dirty = False
                    raise
            previous_document.close()
            self._document = candidate
            self._current_bytes = output
            self._dirty = False
            self.revision += 1
            return value, verification, signature_effect

    def scan_page_indexes(self, requested: list[int] | None = None) -> list[int]:
        with self._lock:
            indexes = list(range(self._document.page_count)) if requested is None else requested
            selected: list[int] = []
            for page_index in indexes:
                page = self._page(page_index)
                lane = classify_page(page)["lane"]
                if lane != "scan":
                    if requested is None:
                        continue
                    message = f"Page {page_index + 1} is classified as {lane}, not scan; force OCR is not implicit"
                    raise ValueError(message)
                selected.append(page_index)
            if selected == []:
                raise ValueError("This document has no pages classified as scans")
            return sorted(set(selected))

    def patch_scan_region(
        self,
        page_index: int,
        *,
        background: dict[str, int] | None,
        baseline_offset: float | None,
        font_family: str | None,
        font_size: float | None,
        font_slant: Literal["italic", "upright"] | None,
        font_weight: Literal["bold", "regular"] | None,
        letter_spacing: float | None,
        rect: dict[str, float],
        source_text: str | None,
        text: str,
        text_color: dict[str, int] | None,
    ) -> dict[str, Any]:
        with self._lock:
            page = self._page(page_index)
            lane = classify_page(page)["lane"]
            if lane == "digital":
                raise ValueError("Visible scan repair requires a scan or mixed page")
            result = apply_scan_patch(
                self._document,
                background=background,
                baseline_offset=baseline_offset,
                font_family=font_family,
                font_size=font_size,
                font_slant=font_slant,
                font_weight=font_weight,
                letter_spacing=letter_spacing,
                page_index=page_index,
                rect=rect,
                source_text=source_text,
                text=text,
                text_color=text_color,
            )
            self._dirty = True
            return result

    def _serialize(self) -> bytes:
        encryption = pymupdf.PDF_ENCRYPT_KEEP if self.password_protected else pymupdf.PDF_ENCRYPT_NONE
        return bytes(
            self._document.tobytes(
                deflate=True,
                encryption=encryption,
                garbage=4,
                no_new_id=True,
            )
        )

    def _open_pdf(self, source: bytes) -> pymupdf.Document:
        document = pymupdf.open(stream=source, filetype="pdf")
        try:
            _authenticate_document(document, self._password, name=self.name)
        except Exception:
            document.close()
            raise
        return document

    def _page(self, page_index: int) -> pymupdf.Page:
        if page_index < 0 or page_index >= self._document.page_count:
            raise ValueError(f"Page {page_index + 1} is outside this {self._document.page_count}-page document")
        return self._document[page_index]

    def _page_info(self, page_index: int) -> dict[str, Any]:
        page = self._page(page_index)
        classification = classify_page(page)
        return {
            **classification,
            "height": float(page.rect.height),
            "index": page_index,
            "rotation": int(page.rotation),
            "width": float(page.rect.width),
        }

    def _target(self, match: re.Match[str]) -> _RunTarget:
        page = self._page(int(match.group("page")))
        raw = page.get_text("rawdict")
        try:
            block = raw["blocks"][int(match.group("block"))]
            line = block["lines"][int(match.group("line"))]
            span = line["spans"][int(match.group("span"))]
        except (IndexError, KeyError, TypeError) as error:
            raise ValueError(f"Text run {match.group(0)} no longer exists") from error
        origin = span.get("origin", (span["bbox"][0], span["bbox"][3]))
        return _RunTarget(
            bbox=pymupdf.Rect(span["bbox"]),
            color=int(span.get("color", 0)),
            font=str(span.get("font", "")),
            origin=(float(origin[0]), float(origin[1])),
            size=float(span.get("size", 10.0)),
            text=_span_text(span),
        )

    def _font_resource(self, page_index: int, basefont: str, text: str) -> tuple[bytes | None, str, list[str]]:
        best: tuple[bytes, list[str]] | None = None
        page = self._page(page_index)
        for font in page.get_fonts(full=True):
            xref, extension = font[0], font[1]
            embedded_name = str(font[3]).rpartition("+")[2]
            if not extension or embedded_name != basefont.rpartition("+")[2]:
                continue
            buffer = self._document.extract_font(xref)[3]
            if not buffer:
                continue
            cmap: dict[int, str] = TTFont(io.BytesIO(buffer)).getBestCmap() or {}
            missing = sorted(
                {character for character in text if ord(character) not in cmap and not character.isspace()}
            )
            if not missing:
                return bytes(buffer), basefont, []
            if best is None or len(missing) < len(best[1]):
                best = (bytes(buffer), missing)
        if best is not None:
            return best[0], basefont, best[1]
        base14_name = basefont.rpartition("+")[2]
        alias = BASE14_ALIASES.get(base14_name)
        if alias is not None:
            return None, alias, []
        raise ValueError(f"No embedded or PDF Base-14 font matches {basefont!r}")

    @staticmethod
    def _nearest_run(runs: list[dict[str, Any]], before: dict[str, Any], text: str) -> dict[str, Any] | None:
        matches = [run for run in runs if run["text"] == text]
        if not matches:
            return None
        left = float(before["bounds"]["left"])
        top = float(before["bounds"]["top"])
        return min(
            matches,
            key=lambda run: abs(float(run["bounds"]["left"]) - left) + abs(float(run["bounds"]["top"]) - top),
        )


class LinuxEngineService:
    """In-process API used unchanged by the CLI and HTTP adapters."""

    def __init__(
        self,
        *,
        execution: ExecutionProfile = "local-service",
        max_workers: int = DEFAULT_MAX_WORKERS,
        ocr_page_workers: int = DEFAULT_OCR_PAGE_WORKERS,
        state_dir: Path | None = None,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least one")
        if not 1 <= ocr_page_workers <= MAX_OCR_PAGE_WORKERS:
            raise ValueError(f"ocr_page_workers must be between one and {MAX_OCR_PAGE_WORKERS}")
        self.execution = execution
        self.max_workers = max_workers
        self.ocr_page_workers = ocr_page_workers
        self.state_dir = state_dir
        self._ocr_work_root = None if state_dir is None else state_dir / "work"
        self.assets: dict[str, dict[str, Any]] = {}
        self.documents: dict[str, DocumentSession] = {}
        self.jobs: dict[str, dict[str, Any]] = {}
        self._request_hashes: dict[str, str] = {}
        self._cancel_events: dict[str, threading.Event] = {}
        self._lock = threading.RLock()
        self._state = DurableState(state_dir)
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="pdf-linux-job")
        self._cache, self._models = build_runtime_cache_manifest(None if state_dir is None else state_dir / "cache")
        self._verapdf = resolve_verapdf()
        self._verapdf_version = None if self._verapdf is None else verapdf_version(self._verapdf)
        self._restore_state()

    def capabilities(self) -> dict[str, Any]:
        return {
            "acceleration": detect_acceleration(),
            "cache": self._cache,
            "capabilities": [
                "accessibility.metadata.update",
                "accessibility.reading-order.set",
                "annotation.add",
                "annotation.delete",
                "document.compare",
                "document.export",
                "document.inspect",
                "document.load",
                "document.merge",
                "document.split",
                "document.unlock",
                "document.verify",
                "form.create",
                "form.fill",
                "form.flatten",
                "image.delete",
                "image.insert",
                "image.replace",
                "image.transform",
                "link.add",
                "link.delete",
                "metadata.update",
                "ocr.searchable-pdf.create",
                "outline.set",
                "page.boxes.normalize",
                "page.crop",
                "page.delete",
                "page.duplicate",
                "page.extract",
                "page.insert",
                "page.header-footer.add",
                "page.margins.add",
                "page.move",
                "page.number.add",
                "page.render",
                "page.reorder",
                "page.resize",
                "page.rotate",
                "page.watermark.add",
                "redaction.apply",
                "scan.patch",
                "text.extract",
                "text.layout.analyze",
                "text.replace",
                "text.reflow",
                "text.runs.list",
            ]
            + ([] if self._verapdf is None else ["standard.validate"]),
            "contractVersion": CONTRACT_VERSION,
            "engine": {
                "execution": self.execution,
                "id": "linux-reference",
                "libraries": [
                    {
                        "licenseSpdx": "AGPL-3.0-or-later",
                        "name": "PyMuPDF",
                        "source": "https://github.com/pymupdf/PyMuPDF",
                        "version": _package_version("pymupdf"),
                    },
                    {
                        "licenseSpdx": "MPL-2.0",
                        "name": "OCRmyPDF",
                        "source": "https://github.com/ocrmypdf/OCRmyPDF",
                        "version": _package_version("ocrmypdf"),
                    },
                    {
                        "licenseSpdx": "Apache-2.0",
                        "name": "OpenVINO",
                        "source": "https://github.com/openvinotoolkit/openvino",
                        "version": _package_version("openvino"),
                    },
                    {
                        "licenseSpdx": "Apache-2.0",
                        "name": "RapidOCR",
                        "source": "https://github.com/RapidAI/RapidOCR",
                        "version": _package_version("rapidocr"),
                    },
                    {
                        "licenseSpdx": "Apache-2.0",
                        "name": "qpdf",
                        "source": "https://github.com/qpdf/qpdf",
                        "version": _command_version("qpdf", "--version"),
                    },
                    {
                        "licenseSpdx": "MPL-2.0",
                        "name": "pikepdf",
                        "source": "https://github.com/pikepdf/pikepdf",
                        "version": _package_version("pikepdf"),
                    },
                    {
                        "licenseSpdx": "Apache-2.0 OR BSD-3-Clause",
                        "name": "pypdfium2",
                        "source": "https://github.com/pypdfium2-team/pypdfium2",
                        "version": _package_version("pypdfium2"),
                    },
                    {
                        "licenseSpdx": "MIT",
                        "name": "fonttools",
                        "source": "https://github.com/fonttools/fonttools",
                        "version": _package_version("fonttools"),
                    },
                    {
                        "licenseSpdx": "Apache-2.0",
                        "name": "uharfbuzz",
                        "source": "https://github.com/harfbuzz/uharfbuzz",
                        "version": _package_version("uharfbuzz"),
                    },
                ]
                + (
                    []
                    if self._verapdf is None
                    else [
                        {
                            "licenseSpdx": "GPL-3.0-only OR MPL-2.0",
                            "name": "veraPDF",
                            "source": "https://github.com/veraPDF/veraPDF-library",
                            "version": self._verapdf_version or "unknown",
                        }
                    ]
                ),
                "licenses": [
                    {
                        "name": "GNU Affero General Public License v3 or later",
                        "scope": "PDF Linux engine and PyMuPDF/MuPDF path",
                        "spdx": "AGPL-3.0-or-later",
                    },
                    {"name": "Mozilla Public License 2.0", "scope": "OCRmyPDF", "spdx": "MPL-2.0"},
                    {"name": "Apache License 2.0", "scope": "OpenVINO", "spdx": "Apache-2.0"},
                    {"name": "Apache License 2.0", "scope": "RapidOCR", "spdx": "Apache-2.0"},
                    {"name": "Apache License 2.0", "scope": "qpdf", "spdx": "Apache-2.0"},
                    {"name": "Mozilla Public License 2.0", "scope": "pikepdf", "spdx": "MPL-2.0"},
                    {
                        "name": "Apache License 2.0 or BSD 3-Clause",
                        "scope": "pypdfium2 wrapper; bundled PDFium notices also apply",
                        "spdx": "Apache-2.0 OR BSD-3-Clause",
                    },
                    {"name": "MIT License", "scope": "fontTools", "spdx": "MIT"},
                    {"name": "Apache License 2.0", "scope": "uharfbuzz", "spdx": "Apache-2.0"},
                ]
                + (
                    []
                    if self._verapdf is None
                    else [
                        {
                            "name": "GNU General Public License v3 or Mozilla Public License 2.0+",
                            "scope": "Optional veraPDF standards validator",
                            "spdx": "GPL-3.0-only OR MPL-2.0",
                        }
                    ]
                ),
                "name": "PDF Workbench Linux reference engine",
                "version": _package_version("pdf-linux-engine"),
            },
            "limits": {
                "maxConcurrentJobs": self.max_workers,
                "maxDocumentBytes": MAX_DOCUMENT_BYTES,
                "maxDocumentImageDecodedBytes": MAX_DOCUMENT_IMAGE_DECODED_BYTES,
                "maxDocumentPages": MAX_DOCUMENT_PAGES,
                "maxDocumentXrefObjects": MAX_DOCUMENT_XREF_OBJECTS,
                "maxImageDecodedBytes": MAX_IMAGE_DECODED_BYTES,
                "maxOcrPageWorkers": self.ocr_page_workers,
                "maxPageRasterPixelsAt300Dpi": MAX_PAGE_RASTER_PIXELS_AT_300_DPI,
                "supportsCancellation": True,
                "supportsStreamingProgress": True,
            },
            "models": self._models,
        }

    def create_document(
        self,
        source: bytes,
        name: str,
        *,
        document_id: str | None = None,
        password: str | None = None,
    ) -> dict[str, Any]:
        identifier = document_id or uuid.uuid4().hex
        session = DocumentSession(document_id=identifier, name=name, password=password, source=source)
        with self._lock:
            if identifier in self.documents:
                self.close_document(identifier)
            self.documents[identifier] = session
            self._persist_document(session)
            return session.describe()

    def restore_document(
        self,
        source: bytes,
        current: bytes,
        name: str,
        *,
        document_id: str,
        revision: int,
    ) -> dict[str, Any]:
        if revision < 0:
            raise ValueError("Document revision must not be negative")
        session = DocumentSession(
            current=current,
            document_id=document_id,
            name=name,
            revision=revision,
            source=source,
        )
        with self._lock:
            if document_id in self.documents:
                self.close_document(document_id)
            self.documents[document_id] = session
            self._persist_document(session)
            return session.describe()

    def create_asset(
        self,
        source: bytes,
        name: str,
        media_type: str,
        *,
        asset_id: str | None = None,
    ) -> dict[str, Any]:
        if not source:
            raise ValueError("The uploaded asset is empty")
        if len(source) > MAX_ASSET_BYTES:
            message = f"The asset exceeds the {MAX_ASSET_BYTES}-byte engine limit"
            raise ValueError(message)
        if not name.strip():
            raise ValueError("Asset name must be nonempty")
        identifier = asset_id or uuid.uuid4().hex
        record = {
            "bytes": bytes(source),
            "id": identifier,
            "mediaType": media_type or "application/octet-stream",
            "name": name,
            "sha256": _sha256(source),
            "sizeBytes": len(source),
        }
        with self._lock:
            self.assets[identifier] = record
        return {key: value for key, value in record.items() if key != "bytes"}

    def close_asset(self, asset_id: str) -> None:
        with self._lock:
            self.assets.pop(asset_id, None)

    def get_document(self, document_id: str) -> dict[str, Any]:
        return self._session(document_id).describe()

    def inspect_document(self, document_id: str) -> dict[str, Any]:
        return self._session(document_id).inspect()

    def get_document_model(
        self,
        document_id: str,
        page_indexes: list[int] | None = None,
    ) -> dict[str, Any]:
        return self._session(document_id).document_model(page_indexes)

    def verify_document(
        self,
        document_id: str,
        *,
        page_indexes: list[int] | None = None,
        render_scale: float = 1.0,
    ) -> dict[str, Any]:
        return self._session(document_id).verify(page_indexes=page_indexes, render_scale=render_scale)

    def get_text_runs(self, document_id: str, page_index: int) -> list[dict[str, Any]]:
        return self._session(document_id).list_text_runs(page_index)

    def extract_text(self, document_id: str, page_index: int | None = None) -> str:
        return self._session(document_id).extract_text(page_index)

    def render_page(self, document_id: str, page_index: int, scale: float) -> tuple[bytes, int, int]:
        return self._session(document_id).render_page(page_index, scale)

    def save_document(self, document_id: str) -> bytes:
        return self._session(document_id).current_bytes

    def save_source_document(self, document_id: str) -> bytes:
        """Return the immutable upload bytes rather than the current revision."""
        return self._session(document_id).source

    def close_document(self, document_id: str) -> None:
        with self._lock:
            session = self.documents.pop(document_id, None)
            if session is not None:
                session.close()
            self._state.delete_document(document_id)

    def submit(self, request: dict[str, Any], *, wait: bool = True) -> dict[str, Any]:
        self._validate_request(request)
        normalized_request = _clone(request)
        normalized_request.setdefault("expectedArtifacts", [])
        normalized_request.setdefault("quality", "balanced")
        request_hash_payload = {key: value for key, value in normalized_request.items() if key != "requestId"}
        request_hash = _canonical_hash(request_hash_payload)
        idempotency_key = normalized_request.get("idempotencyKey")
        if isinstance(idempotency_key, str):
            existing = self._state.idempotent_job(idempotency_key)
            if existing is not None:
                job, previous_hash = existing
                if previous_hash != request_hash:
                    raise ValueError("Idempotency key was already used for a different operation")
                self.jobs[job["id"]] = job
                self._request_hashes[job["id"]] = previous_hash
                return _clone(job)

        job_id = uuid.uuid4().hex
        created_at = _now()
        job = {
            "artifacts": [],
            "createdAt": created_at,
            "id": job_id,
            "progress": {
                "completed": 0,
                "message": "Queued",
                "phase": "queued",
                "total": 4,
                "unit": "steps",
            },
            "request": normalized_request,
            "status": "queued",
            "updatedAt": created_at,
            "warnings": [],
        }
        with self._lock:
            self.jobs[job_id] = job
            self._request_hashes[job_id] = request_hash
            self._cancel_events[job_id] = threading.Event()
            self._save_job(job)
            self._emit(job_id, "job.queued", message="Operation queued", progress=job["progress"])
        if wait:
            self._execute_job(job_id)
        else:
            self._executor.submit(self._execute_job, job_id)
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                return _clone(self.jobs[job_id])
            except KeyError as error:
                raise KeyError(f"Unknown job: {job_id}") from error

    def get_job_events(self, job_id: str, *, after: int = -1) -> list[dict[str, Any]]:
        self.get_job(job_id)
        return self._state.events(job_id, after=after)

    def get_job_ocr_words(self, job_id: str) -> bytes:
        job = self.get_job(job_id)
        result = job.get("result")
        data = result.get("data") if isinstance(result, dict) else None
        records = data.get("records") if isinstance(data, dict) else None
        if not isinstance(records, list):
            raise KeyError(f"Job has no OCR words artifact: {job_id}")
        return _records_jsonl(records)

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._job(job_id)
            if job["status"] in {"canceled", "failed", "succeeded"}:
                return _clone(job)
            self._cancel_events.setdefault(job_id, threading.Event()).set()
            if job["status"] == "queued":
                self._finish_canceled(job_id)
            return _clone(self.jobs[job_id])

    def shutdown(self, *, wait: bool = True) -> None:
        self._executor.shutdown(wait=wait, cancel_futures=False)
        with self._lock:
            for session in self.documents.values():
                session.close()
            self.documents.clear()
            self.assets.clear()
            self._state.close()

    def _execute_job(self, job_id: str) -> None:  # noqa: C901, PLR0912, PLR0915 - linear job state machine.
        started = time.perf_counter()
        with self._lock:
            job = self._job(job_id)
            if job["status"] == "canceled":
                return
            job["status"] = "running"
            self._set_progress(job_id, completed=1, message="Inspecting document", phase="analysis")
            self._emit(job_id, "job.started", message="Operation started", progress=job["progress"])
        try:
            self._check_canceled(job_id)
            request = self._job(job_id)["request"]
            session = self._session(str(request["documentId"]))
            capability = str(request["capability"])
            data: dict[str, Any]
            verification: dict[str, Any] | None = None
            signature_count_before = (
                int(session.inspect()["document"]["signatureCount"]) if capability in MUTATING_CAPABILITIES else 0
            )
            signature_effect: dict[str, Any] | None = None
            if capability in SECURITY_MUTATING_CAPABILITIES:

                def security_verifier(output: bytes) -> dict[str, Any]:
                    self._check_canceled(job_id)
                    self._set_progress(job_id, completed=3, message="Verifying unlocked PDF", phase="verification")
                    result = verify_pdf(output, password=None)
                    self._check_canceled(job_id)
                    return result

                data, verification = session.remove_password(security_verifier)
                self._persist_document(session)
            elif capability in EXTERNAL_MUTATING_CAPABILITIES:

                def external_operation(source: bytes) -> tuple[dict[str, Any], bytes]:
                    if capability == "ocr.searchable-pdf.create":
                        return self._run_searchable_pdf_operation(job_id, request, source)
                    return self._run_structural_mutation(request, source)

                def external_verifier(output: bytes) -> dict[str, Any]:
                    self._check_canceled(job_id)
                    message = (
                        "Verifying searchable PDF" if capability == "ocr.searchable-pdf.create" else "Verifying output"
                    )
                    self._set_progress(job_id, completed=3, message=message, phase="verification")
                    result = verify_pdf(output, password=session.verification_password)
                    self._check_canceled(job_id)
                    return result

                data, verification = session.copy_on_write_bytes(external_operation, external_verifier)
                self._persist_document(session)
            elif capability in IN_PLACE_MUTATING_CAPABILITIES:

                def operation() -> dict[str, Any]:
                    return self._run_operation(request)

                def verifier(output: bytes) -> dict[str, Any]:
                    self._check_canceled(job_id)
                    self._set_progress(job_id, completed=3, message="Verifying output", phase="verification")
                    result = verify_pdf(output, password=session.verification_password)
                    if capability == "redaction.apply":
                        security = verify_redaction(
                            output,
                            request["input"].get("expectedText"),
                            password=session.verification_password,
                        )
                        _require_redaction_verification(security)
                        result["redaction"] = security
                    self._check_canceled(job_id)
                    return result

                if signature_count_before and request.get("signaturePolicy", "reject") == "preserve":
                    data, verification, signature_effect = session.copy_on_write_incremental(operation, verifier)
                else:
                    data, verification = session.copy_on_write(operation, verifier)
                if capability == "redaction.apply":
                    data["redaction"]["verification"] = verification["redaction"]
                self._persist_document(session)
            elif capability in DERIVED_DOCUMENT_CAPABILITIES:
                data = self._run_derived_document_operation(job_id, request)
            else:
                data = self._run_operation(request)
                if capability != "document.verify":
                    self._set_progress(job_id, completed=3, message="Verifying revision", phase="verification")
                    verification = session.verify()
                    _require_verification(verification)
            warnings = data.pop("_warnings", [])
            if signature_count_before:
                if signature_effect is None:
                    signature_effect = {
                        "existingSignatures": signature_count_before,
                        "status": "invalidated",
                        "verification": "not-valid-for-current-revision",
                    }
                    warnings.append(
                        {
                            "code": "signatures_invalidated",
                            "details": {"count": signature_count_before},
                            "message": "The explicit rewrite invalidated the document's existing signatures",
                            "severity": "warning",
                        }
                    )
                else:
                    warnings.append(
                        {
                            "code": "signatures_preserved_for_original_revision",
                            "details": {"count": signature_count_before},
                            "message": (
                                "Existing signatures remain valid for the original bytes; "
                                "the new incremental revision is unsigned"
                            ),
                            "severity": "warning",
                        }
                    )
                data["signatureEffect"] = signature_effect
            self._check_canceled(job_id)
            output = session.current_bytes
            artifacts = self._artifacts(job_id, capability, data, output, session)
            metrics: dict[str, Any] = {
                "durationMs": (time.perf_counter() - started) * 1000,
                "peakMemoryBytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
            }
            if verification is not None:
                metrics["values"] = {"verificationDurationMs": float(verification["durationMs"])}
                data = {**data, "verification": verification}
            result = {
                "artifacts": artifacts,
                "contractVersion": CONTRACT_VERSION,
                "data": data,
                "document": session.describe(),
                "metrics": metrics,
                "requestId": request["requestId"],
                "status": "succeeded",
                "warnings": warnings,
            }
            with self._lock:
                job = self._job(job_id)
                job.update(
                    {
                        "artifacts": artifacts,
                        "result": result,
                        "status": "succeeded",
                        "updatedAt": _now(),
                        "warnings": warnings,
                    }
                )
                self._set_progress(job_id, completed=4, message="Operation verified", phase="export")
                self._save_job(job)
                for artifact in artifacts:
                    self._emit(job_id, "artifact.created", artifact=artifact)
                for warning in warnings:
                    self._emit(job_id, "job.progress", warning=warning)
                self._emit(job_id, "job.completed", message="Operation verified", progress=job["progress"])
        except JobCanceledError:
            with self._lock:
                self._finish_canceled(job_id)
        except Exception as error:
            with self._lock:
                self._finish_failed(job_id, error, started)

    def _run_searchable_pdf_operation(
        self,
        job_id: str,
        request: dict[str, Any],
        source: bytes,
    ) -> tuple[dict[str, Any], bytes]:
        session = self._session(str(request["documentId"]))
        data = request["input"]
        requested = data.get("pageIndexes")
        requested_indexes = None if requested is None else [int(index) for index in requested]
        page_indexes = session.scan_page_indexes(requested_indexes)
        pages_skipped = 0 if requested_indexes is not None else session.page_count - len(page_indexes)
        languages = tuple(str(language) for language in data.get("languages", ["eng"]))
        completed = 0
        progress_lock = threading.Lock()

        with self._lock:
            self._set_progress(
                job_id,
                completed=0,
                message=f"Recognizing {len(page_indexes)} scan pages",
                phase="recognition",
                total=len(page_indexes),
                unit="pages",
            )

        def on_page(record: PageRecord) -> None:
            del record
            nonlocal completed
            self._check_canceled(job_id)
            with progress_lock:
                completed += 1
                with self._lock:
                    self._set_progress(
                        job_id,
                        completed=completed,
                        message=f"Recognized {completed} of {len(page_indexes)} scan pages",
                        phase="recognition",
                        total=len(page_indexes),
                        unit="pages",
                    )

        result = create_searchable_pdf_bytes(
            source,
            deskew=bool(data.get("deskew", False)),
            document_name=session.name,
            jobs=self.ocr_page_workers,
            languages=languages,
            page_indexes=tuple(page_indexes),
            progress_callback=on_page,
            rotate_pages=bool(data.get("rotatePages", False)),
            work_root=self._ocr_work_root,
        )
        record_pages = {record.page_number - 1 for record in result.records}
        if record_pages != set(page_indexes):
            message = f"OCR returned page records {sorted(record_pages)}, expected {page_indexes}"
            raise RuntimeError(message)
        warnings = [
            {
                "code": "ocr_no_text_detected",
                "message": f"RapidOCR found no text on page {record.page_number}",
                "pageIndex": record.page_number - 1,
                "severity": "info",
            }
            for record in result.records
            if record.words == []
        ]
        records = [record.model_dump(mode="json") for record in result.records]
        return (
            {
                "_warnings": warnings,
                "ocrExitCode": result.exit_code,
                "pagesApplied": len(result.records),
                "pagesSkipped": pages_skipped,
                "records": records,
                "runtime": "openvino",
                "wordsInserted": sum(len(record.words) for record in result.records),
            },
            result.output_pdf,
        )

    def _run_structural_mutation(  # noqa: C901, PLR0912 - explicit capability dispatch.
        self,
        request: dict[str, Any],
        source_bytes: bytes,
    ) -> tuple[dict[str, Any], bytes]:
        session = self._session(str(request["documentId"]))
        capability = str(request["capability"])
        data = request["input"]
        target = StructuralSource(session.document_id, session.name, source_bytes)
        if capability == "document.merge":
            sources: list[StructuralSource] = []
            target_occurrences = 0
            for item in data["sources"]:
                source_session = self._session(str(item["documentId"]))
                if source_session.document_id == session.document_id:
                    target_occurrences += 1
                indexes = item.get("pageIndexes")
                sources.append(
                    StructuralSource(
                        source_session.document_id,
                        source_session.name,
                        source_bytes
                        if source_session.document_id == session.document_id
                        else source_session.current_bytes,
                        None if indexes is None else tuple(int(index) for index in indexes),
                    )
                )
            if target_occurrences != 1:
                raise ValueError("document.merge sources must include the target document exactly once")
            output_name = str(data.get("outputName") or f"{Path(session.name).stem}.merged.pdf")
            result, output = merge_documents(sources, output_name=output_name)
            return {**result, "outputName": output_name}, output
        if capability == "page.insert":
            inserted_session = self._session(str(data["sourceDocumentId"]))
            inserted_indexes = data.get("sourcePageIndexes")
            inserted = StructuralSource(
                inserted_session.document_id,
                inserted_session.name,
                source_bytes if inserted_session.document_id == session.document_id else inserted_session.current_bytes,
                None if inserted_indexes is None else tuple(int(index) for index in inserted_indexes),
            )
            return insert_document(target, inserted, destination_index=int(data["destinationIndex"]))
        if capability == "page.duplicate":
            page_index = int(data["pageIndex"])
            if not 0 <= page_index < session.page_count:
                raise ValueError("Duplicate source page is outside the document")
            destination_index = int(data.get("destinationIndex", page_index + 1))
            if not 0 <= destination_index <= session.page_count:
                raise ValueError("Duplicate destination is outside the document")
            page_order = list(range(session.page_count))
            page_order.insert(destination_index, page_index)
            result, output = rebuild_page_order(target, tuple(page_order), operation=capability)
            return {**result, "destinationIndex": destination_index, "pageIndex": page_index}, output
        if capability == "page.reorder":
            page_order = tuple(int(index) for index in data["pageIndexes"])
            if len(page_order) != session.page_count or sorted(page_order) != list(range(session.page_count)):
                raise ValueError("page.reorder must contain every page index exactly once")
            return rebuild_page_order(target, page_order, operation=capability)
        page_indexes = tuple(int(index) for index in data["pageIndexes"])
        if capability == "page.crop":
            return crop_pages(target, page_indexes=page_indexes, rect=data["rect"])
        if capability == "page.boxes.normalize":
            return normalize_page_boxes(
                target,
                page_indexes=page_indexes,
                reference=cast("Literal['crop', 'media']", data.get("reference", "media")),
            )
        if capability == "page.resize":
            return resize_pages(
                target,
                height=float(data["height"]),
                mode=cast("Literal['fit', 'stretch']", data.get("mode", "fit")),
                page_indexes=page_indexes,
                width=float(data["width"]),
            )
        if capability == "page.margins.add":
            return add_page_margins(
                target,
                bottom=float(data.get("bottom", 0)),
                left=float(data.get("left", 0)),
                page_indexes=page_indexes,
                right=float(data.get("right", 0)),
                top=float(data.get("top", 0)),
            )
        raise ValueError(f"Unsupported structural mutation: {capability}")

    def _run_derived_document_operation(
        self,
        job_id: str,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        session = self._session(str(request["documentId"]))
        capability = str(request["capability"])
        source = StructuralSource(session.document_id, session.name, session.current_bytes)
        data = request["input"]
        if capability == "document.split":
            outputs = split_document(source, options=data)
        elif capability == "page.extract":
            outputs = [extract_pages(source, tuple(int(index) for index in data["pageIndexes"]))]
        else:
            raise ValueError(f"Unsupported derived-document operation: {capability}")
        self._set_progress(job_id, completed=2, message=f"Created {len(outputs)} output PDFs", phase="export")
        records: list[dict[str, Any]] = []
        created_document_ids: list[str] = []
        try:
            for output in outputs:
                self._check_canceled(job_id)
                verification = verify_pdf(output.pdf_bytes)
                _require_verification(verification)
                document = self.create_document(output.pdf_bytes, output.name)
                document_id = str(document["id"])
                created_document_ids.append(document_id)
                records.append(
                    {
                        "documentId": document_id,
                        "name": output.name,
                        "pageCount": int(document["pageCount"]),
                        "pageIndexes": list(output.page_indexes),
                        "sha256": output.sha256,
                        "sizeBytes": len(output.pdf_bytes),
                        "verification": verification,
                    }
                )
        except Exception:
            for document_id in created_document_ids:
                self.close_document(document_id)
            raise
        self._set_progress(job_id, completed=3, message="Verified output PDFs", phase="verification")
        warnings = []
        if capability == "document.split" and data.get("strategy") == "file-size":
            max_bytes = int(data["maxBytes"])
            warnings = [
                {
                    "code": "split_single_page_exceeds_size",
                    "details": {"maxBytes": max_bytes, "sizeBytes": record["sizeBytes"]},
                    "message": f"{record['name']} contains one page that exceeds the requested size",
                    "severity": "warning",
                }
                for record in records
                if int(record["pageCount"]) == 1 and int(record["sizeBytes"]) > max_bytes
            ]
        return {
            "_warnings": warnings,
            "manifest": output_manifest(capability, source, outputs),
            "outputs": records,
        }

    def _run_operation(  # noqa: C901,PLR0912,PLR0915 - capability dispatch is explicit.
        self,
        request: dict[str, Any],
    ) -> dict[str, Any]:
        session = self._session(str(request["documentId"]))
        capability = str(request["capability"])
        data = request["input"]
        if capability == "accessibility.metadata.update":
            return {
                "accessibility": session.mutate_content(
                    lambda document: update_accessibility_metadata(document, data["fields"])
                )
            }
        if capability == "accessibility.reading-order.set":
            return {
                "readingOrder": session.mutate_content(
                    lambda document: set_structure_reading_order(
                        document,
                        child_xrefs=[int(xref) for xref in data["childXrefs"]],
                        parent_xref=int(data["parentXref"]),
                    )
                )
            }
        if capability == "annotation.add":
            annotation = data["annotation"]
            attachment = None
            if annotation["kind"] == "attachment":
                attachment = bytes(self._asset(str(annotation["assetId"]))["bytes"])
            result = session.mutate_content(
                lambda document: add_annotation(
                    document,
                    annotation=annotation,
                    attachment=attachment,
                    page_index=int(data["pageIndex"]),
                )
            )
            return {"annotation": result}
        if capability == "annotation.delete":
            result = session.mutate_content(
                lambda document: delete_annotation(
                    document,
                    page_index=int(data["pageIndex"]),
                    xref=int(data["xref"]),
                )
            )
            return {"annotation": result}
        if capability == "document.compare":
            comparison = self._session(str(data["compareDocumentId"]))
            return {
                "comparison": compare_documents(
                    session.current_bytes,
                    comparison.current_bytes,
                    render_scale=float(data.get("renderScale", 1)),
                )
            }
        if capability == "document.export":
            return {"sizeBytes": len(session.current_bytes)}
        if capability == "document.inspect":
            return {"inspection": session.inspect()}
        if capability == "document.verify":
            indexes = data.get("pageIndexes")
            page_indexes = None if indexes is None else [int(index) for index in indexes]
            return {
                "verification": session.verify(
                    page_indexes=page_indexes,
                    render_scale=float(data.get("renderScale", 1.0)),
                )
            }
        if capability == "form.create":
            result = session.mutate_content(
                lambda document: create_form_field(
                    document,
                    field=data["field"],
                    page_index=int(data["pageIndex"]),
                )
            )
            return {"form": result}
        if capability == "form.fill":
            result = session.mutate_content(
                lambda document: fill_form_field(
                    document,
                    page_index=int(data["pageIndex"]),
                    value=data["value"],
                    xref=int(data["xref"]),
                )
            )
            return {"form": result}
        if capability == "form.flatten":
            return {"forms": session.mutate_content(flatten_form_fields)}
        if capability == "image.delete":
            result = session.mutate_content(
                lambda document: delete_image(
                    document,
                    page_index=int(data["pageIndex"]),
                    xref=int(data["xref"]),
                )
            )
            return {"image": result}
        if capability == "image.insert":
            asset = self._asset(str(data["assetId"]))
            result = session.mutate_content(
                lambda document: insert_image(
                    document,
                    asset=bytes(asset["bytes"]),
                    keep_proportion=bool(data.get("keepProportion", True)),
                    page_index=int(data["pageIndex"]),
                    rect=data["rect"],
                    rotate=int(data.get("rotate", 0)),
                )
            )
            return {"image": result}
        if capability == "image.replace":
            asset = self._asset(str(data["assetId"]))
            result = session.mutate_content(
                lambda document: replace_image(
                    document,
                    asset=bytes(asset["bytes"]),
                    page_index=int(data["pageIndex"]),
                    xref=int(data["xref"]),
                )
            )
            return {"image": result}
        if capability == "image.transform":
            result = session.mutate_content(
                lambda document: transform_image(
                    document,
                    keep_proportion=bool(data.get("keepProportion", True)),
                    page_index=int(data["pageIndex"]),
                    rect=data["rect"],
                    rotate=int(data.get("rotate", 0)),
                    xref=int(data["xref"]),
                )
            )
            return {"image": result}
        if capability == "link.add":
            return {"link": session.mutate_content(lambda document: add_link(document, data))}
        if capability == "link.delete":
            result = session.mutate_content(
                lambda document: delete_link(
                    document,
                    page_index=int(data["pageIndex"]),
                    xref=int(data["xref"]),
                )
            )
            return {"link": result}
        if capability == "metadata.update":
            return {
                "metadata": session.mutate_content(lambda document: update_metadata(document, data["fields"]))[
                    "metadata"
                ]
            }
        if capability == "outline.set":
            return {"outline": session.mutate_content(lambda document: set_outline(document, data["items"]))}
        if capability == "page.header-footer.add":
            result = session.mutate_content(
                lambda document: add_header_footer(
                    document,
                    align=str(data.get("align", "center")),
                    color=data.get("color"),
                    font_size=float(data.get("fontSize", 10)),
                    margin=float(data.get("margin", 24)),
                    page_indexes=[int(index) for index in data["pageIndexes"]],
                    position=str(data["position"]),
                    text=str(data["text"]),
                )
            )
            return {"repeatedText": result}
        if capability == "page.number.add":
            result = session.mutate_content(
                lambda document: add_page_numbers(
                    document,
                    align=str(data.get("align", "center")),
                    color=data.get("color"),
                    font_size=float(data.get("fontSize", 10)),
                    format_text=str(data.get("format", "{page}")),
                    margin=float(data.get("margin", 24)),
                    page_indexes=[int(index) for index in data["pageIndexes"]],
                    position=str(data["position"]),
                    start_at=int(data.get("startAt", 1)),
                )
            )
            return {"pageNumbers": result}
        if capability == "page.delete":
            session.delete_page(int(data["pageIndex"]))
            return {}
        if capability == "page.move":
            session.move_page(int(data["pageIndex"]), int(data["destinationIndex"]))
            return {}
        if capability == "page.render":
            rgba, width, height = session.render_page(int(data["pageIndex"]), float(data.get("scale", 1.0)))
            return {"height": height, "rgbaSha256": _sha256(rgba), "sizeBytes": len(rgba), "width": width}
        if capability == "page.rotate":
            session.rotate_page(int(data["pageIndex"]), int(data["quarterTurns"]))
            return {}
        if capability == "page.watermark.add":
            result = session.mutate_content(
                lambda document: add_watermark(
                    document,
                    color=data.get("color"),
                    font_size=float(data.get("fontSize", 48)),
                    opacity=float(data.get("opacity", 0.2)),
                    page_indexes=[int(index) for index in data["pageIndexes"]],
                    rotation=float(data.get("rotation", 45)),
                    text=str(data["text"]),
                )
            )
            return {"watermark": result}
        if capability == "redaction.apply":
            result = session.mutate_content(
                lambda document: apply_redactions(
                    document,
                    expected_text=data.get("expectedText"),
                    fill_color=data.get("fillColor"),
                    page_index=int(data["pageIndex"]),
                    rects=data["rects"],
                )
            )
            return {"redaction": result}
        if capability == "scan.patch":
            return session.patch_scan_region(
                int(data["pageIndex"]),
                background=data.get("background"),
                baseline_offset=_optional_float(data, "baselineOffset"),
                font_family=data.get("fontFamily"),
                font_size=_optional_float(data, "fontSize"),
                font_slant=data.get("fontSlant"),
                font_weight=data.get("fontWeight"),
                letter_spacing=_optional_float(data, "letterSpacing"),
                rect=data["rect"],
                source_text=data.get("sourceText"),
                text=str(data["text"]),
                text_color=data.get("textColor"),
            )
        if capability == "standard.validate":
            if self._verapdf is None:
                raise RuntimeError("veraPDF is not installed; this service does not advertise standards validation")
            if session.password_protected:
                raise ValueError(
                    "Standards validation is unavailable for password-protected PDFs because veraPDF "
                    "accepts passwords only as process arguments"
                )
            return {
                "standardValidation": validate_standard(
                    session.current_bytes,
                    str(data["profile"]),
                    executable=self._verapdf,
                )
            }
        if capability == "text.extract":
            return {"text": session.extract_text(data.get("pageIndex"))}
        if capability == "text.layout.analyze":
            indexes = data.get("pageIndexes")
            page_indexes = None if indexes is None else [int(index) for index in indexes]
            return {"model": session.document_model(page_indexes)}
        if capability == "text.replace":
            return {"replacement": session.replace_text(str(data["runId"]), str(data["text"]))}
        if capability == "text.reflow":
            return session.reflow_text(
                str(data["runId"]),
                str(data["text"]),
                fallback_policy=str(data.get("fallbackPolicy", "compatible")),
                fit_policy=str(data["fitPolicy"]),
                frame=data.get("frame"),
                max_tracking_reduction=_optional_float(data, "maxTrackingReduction"),
                min_font_size=_optional_float(data, "minFontSize"),
            )
        if capability == "text.runs.list":
            return {"runs": session.list_text_runs(int(data["pageIndex"]))}
        raise ValueError(f"Capability is not available through jobs: {capability}")

    def _artifacts(
        self,
        job_id: str,
        capability: str,
        data: dict[str, Any],
        output: bytes,
        session: DocumentSession,
    ) -> list[dict[str, Any]]:
        created_at = _now()
        if capability in DERIVED_DOCUMENT_CAPABILITIES:
            return [
                {
                    "createdAt": created_at,
                    "id": f"{job_id}-document-{index + 1}",
                    "kind": "document",
                    "mediaType": "application/pdf",
                    "metadata": {
                        "pageCount": item["pageCount"],
                        "pageIndexes": item["pageIndexes"],
                    },
                    "name": item["name"],
                    "role": "output",
                    "sha256": item["sha256"],
                    "sizeBytes": item["sizeBytes"],
                    "uri": f"/v1/documents/{item['documentId']}/pdf",
                }
                for index, item in enumerate(data["outputs"])
            ]
        if capability == "ocr.searchable-pdf.create":
            words = _records_jsonl(data["records"])
            return [
                {
                    "createdAt": created_at,
                    "id": f"{job_id}-document",
                    "kind": "document",
                    "mediaType": "application/pdf",
                    "name": session.name,
                    "role": "output",
                    "sha256": _sha256(output),
                    "sizeBytes": len(output),
                    "uri": f"/v1/documents/{session.document_id}/pdf",
                },
                {
                    "createdAt": created_at,
                    "id": f"{job_id}-ocr-words",
                    "kind": "ocr-words",
                    "mediaType": "application/x-ndjson",
                    "metadata": {"pageCount": data["pagesApplied"], "runtime": data["runtime"]},
                    "name": f"{session.name}.words.jsonl",
                    "role": "intermediate",
                    "sha256": _sha256(words),
                    "sizeBytes": len(words),
                    "uri": f"/v1/jobs/{job_id}/ocr-words",
                },
            ]
        if capability == "page.render":
            page_index = int(self.jobs[job_id]["request"]["input"]["pageIndex"])
            return [
                {
                    "createdAt": created_at,
                    "id": f"{job_id}-render",
                    "kind": "page-render",
                    "mediaType": "application/octet-stream",
                    "metadata": {"height": data["height"], "pageIndex": page_index, "width": data["width"]},
                    "name": f"page-{page_index + 1}.rgba",
                    "role": "evidence",
                    "sha256": data["rgbaSha256"],
                    "sizeBytes": data["sizeBytes"],
                    "uri": f"/v1/documents/{session.document_id}/render?pageIndex={page_index}",
                }
            ]
        if capability in {
            "document.compare",
            "document.inspect",
            "document.verify",
            "standard.validate",
            "text.layout.analyze",
        }:
            report = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()
            endpoint = {
                "document.compare": "comparison",
                "document.inspect": "inspection",
                "document.verify": "verification",
                "standard.validate": "standard-validation",
                "text.layout.analyze": "layout",
            }[capability]
            return [
                {
                    "createdAt": created_at,
                    "id": f"{job_id}-{endpoint}",
                    "kind": "report",
                    "mediaType": "application/json",
                    "name": f"{session.name}.{endpoint}.json",
                    "role": "evidence",
                    "sha256": _sha256(report),
                    "sizeBytes": len(report),
                    **(
                        {}
                        if capability in {"document.compare", "standard.validate"}
                        else {"uri": f"/v1/documents/{session.document_id}/{endpoint}"}
                    ),
                }
            ]
        return [
            {
                "createdAt": created_at,
                "id": f"{job_id}-document",
                "kind": "document",
                "mediaType": "application/pdf",
                "name": data.get("outputName", session.name),
                "role": "output",
                "sha256": _sha256(output),
                "sizeBytes": len(output),
                "uri": f"/v1/documents/{session.document_id}/pdf",
            }
        ]

    def _set_progress(
        self,
        job_id: str,
        *,
        completed: int,
        message: str,
        phase: str,
        total: int = 4,
        unit: str = "steps",
    ) -> None:
        job = self._job(job_id)
        job["progress"] = {
            "completed": completed,
            "message": message,
            "phase": phase,
            "total": total,
            "unit": unit,
        }
        job["updatedAt"] = _now()
        self._save_job(job)
        self._emit(job_id, "job.progress", message=message, progress=job["progress"])

    def _finish_canceled(self, job_id: str) -> None:
        job = self._job(job_id)
        if job["status"] == "canceled":
            return
        job["status"] = "canceled"
        job["updatedAt"] = _now()
        job["progress"] = {
            "completed": job["progress"]["completed"],
            "message": "Canceled",
            "phase": "verification",
            "total": job["progress"]["total"],
            "unit": job["progress"]["unit"],
        }
        self._save_job(job)
        self._emit(job_id, "job.canceled", message="Operation canceled", progress=job["progress"])

    def _finish_failed(self, job_id: str, error: Exception, started: float) -> None:
        job = self._job(job_id)
        operation_error = {
            "code": "operation_failed",
            "message": str(error),
            "retryable": False,
        }
        result = {
            "artifacts": [],
            "contractVersion": CONTRACT_VERSION,
            "error": operation_error,
            "metrics": {"durationMs": (time.perf_counter() - started) * 1000},
            "requestId": job["request"]["requestId"],
            "status": "failed",
            "warnings": [],
        }
        job.update(
            {
                "artifacts": [],
                "error": operation_error,
                "result": result,
                "status": "failed",
                "updatedAt": _now(),
                "warnings": [],
            }
        )
        job["progress"] = {
            "completed": job["progress"]["total"],
            "message": "Operation failed",
            "phase": "verification",
            "total": job["progress"]["total"],
            "unit": job["progress"]["unit"],
        }
        self._save_job(job)
        self._emit(job_id, "job.failed", error=operation_error, message=str(error), progress=job["progress"])

    def _emit(
        self,
        job_id: str,
        event_type: str,
        *,
        artifact: dict[str, Any] | None = None,
        error: dict[str, Any] | None = None,
        message: str | None = None,
        progress: dict[str, Any] | None = None,
        warning: dict[str, Any] | None = None,
    ) -> None:
        events = self._state.events(job_id)
        sequence = events[-1]["sequence"] + 1 if events else 0
        event: dict[str, Any] = {
            "at": _now(),
            "jobId": job_id,
            "sequence": sequence,
            "type": event_type,
        }
        if artifact is not None:
            event["artifact"] = artifact
        if error is not None:
            event["error"] = error
        if message is not None:
            event["message"] = message
        if progress is not None:
            event["progress"] = progress
        if warning is not None:
            event["warning"] = warning
        self._state.append_event(event)

    def _save_job(self, job: dict[str, Any]) -> None:
        self._state.save_job(
            job,
            idempotency_key=job["request"].get("idempotencyKey"),
            request_hash=self._request_hashes[job["id"]],
        )

    def _persist_document(self, session: DocumentSession) -> None:
        if session.password_protected:
            return
        self._state.save_document(
            current=session.current_bytes,
            document_id=session.document_id,
            name=session.name,
            revision=session.revision,
            source=session.source,
            source_sha256=session.source_sha256,
            updated_at=_now(),
        )

    def _restore_state(self) -> None:
        for value in self._state.load_documents():
            session = DocumentSession(
                current=bytes(value["current"]),
                document_id=str(value["id"]),
                name=str(value["name"]),
                revision=int(value["revision"]),
                source=bytes(value["source"]),
            )
            self.documents[session.document_id] = session
        pending: list[str] = []
        for job, request_hash in self._state.load_jobs():
            self.jobs[job["id"]] = job
            self._request_hashes[job["id"]] = request_hash
            self._cancel_events[job["id"]] = threading.Event()
            if job["status"] in {"queued", "running"}:
                job["status"] = "queued"
                job["updatedAt"] = _now()
                self._save_job(job)
                pending.append(job["id"])
        for job_id in pending:
            self._executor.submit(self._execute_job, job_id)

    def _session(self, document_id: str) -> DocumentSession:
        with self._lock:
            try:
                return self.documents[document_id]
            except KeyError as error:
                raise KeyError(f"Unknown document: {document_id}") from error

    def _asset(self, asset_id: str) -> dict[str, Any]:
        with self._lock:
            try:
                return self.assets[asset_id]
            except KeyError as error:
                raise KeyError(f"Unknown asset: {asset_id}") from error

    def _job(self, job_id: str) -> dict[str, Any]:
        try:
            return self.jobs[job_id]
        except KeyError as error:
            raise KeyError(f"Unknown job: {job_id}") from error

    def _check_canceled(self, job_id: str) -> None:
        if self._cancel_events.setdefault(job_id, threading.Event()).is_set():
            raise JobCanceledError("Operation canceled")

    def _validate_request(self, request: dict[str, Any]) -> None:  # noqa: C901, PLR0912 - explicit schema gates.
        if request.get("contractVersion") != CONTRACT_VERSION:
            raise ValueError(f"Unsupported contract version: {request.get('contractVersion')!r}")
        for key in ("capability", "documentId", "input", "requestId"):
            if key not in request:
                raise ValueError(f"Operation request is missing {key}")
        if request["capability"] not in self.capabilities()["capabilities"]:
            raise ValueError(f"Unsupported capability: {request['capability']}")
        session = self._session(str(request["documentId"]))
        source_sha256 = request.get("sourceSha256")
        if source_sha256 is not None and source_sha256 != session.source_sha256:
            raise ValueError("Operation sourceSha256 does not match the loaded document")
        if not isinstance(request["input"], dict):
            raise TypeError("Operation input must be an object")
        capability = str(request["capability"])
        if capability in MUTATING_CAPABILITIES:
            signature_count = int(session.inspect()["document"]["signatureCount"])
            if signature_count:
                policy = request.get("signaturePolicy", "reject")
                if policy not in {"invalidate", "preserve", "reject"}:
                    raise ValueError(f"Unknown signature mutation policy: {policy!r}")
                if policy == "reject":
                    raise ValueError(
                        "This PDF is digitally signed; choose preserve or explicitly allow signature invalidation"
                    )
                if policy == "preserve" and capability not in SIGNATURE_PRESERVING_CAPABILITIES:
                    raise ValueError(
                        f"{capability} requires a full rewrite; explicitly allow signature invalidation to continue"
                    )
        if request["capability"] == "text.reflow":
            _validate_reflow_input(request["input"])
        if request["capability"] == "ocr.searchable-pdf.create":
            _validate_ocr_input(request["input"])
        if request["capability"] == "scan.patch":
            _validate_scan_patch_input(request["input"])
        if request["capability"] == "standard.validate" and request["input"].get("profile") not in VERAPDF_PROFILES:
            raise ValueError("standard.validate profile is unsupported")
        if request["capability"] == "document.unlock" and request["input"]:
            raise ValueError("document.unlock input must be empty")
        if request["capability"] in STRUCTURAL_CAPABILITIES:
            _validate_structural_input(str(request["capability"]), request["input"])
        if request["capability"] in CONTENT_CAPABILITIES:
            _validate_content_input(str(request["capability"]), request["input"])
        if request["capability"] in FORM_CAPABILITIES:
            _validate_form_input(str(request["capability"]), request["input"])
        if request["capability"] in ACCESSIBILITY_CAPABILITIES:
            _validate_accessibility_input(str(request["capability"]), request["input"])


def _require_mutation(*, dirty: bool) -> None:
    if not dirty:
        raise RuntimeError("Mutation completed without changing the PDF revision")


def _require_incremental_save(document: pymupdf.Document) -> None:
    if not document.can_save_incrementally():
        raise RuntimeError("This operation cannot be saved as an incremental PDF revision")


def _require_verification(verification: dict[str, Any]) -> None:
    if not verification["ok"]:
        raise RuntimeError("Independent verification rejected the PDF revision")


def _require_redaction_verification(verification: dict[str, bool]) -> None:
    if not all(verification.values()):
        raise RuntimeError("Redaction verification found recoverable target text")


def _optional_float(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    return None if value is None else float(value)


def _records_jsonl(records: list[object]) -> bytes:
    return "".join(
        json.dumps(record, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n" for record in records
    ).encode()


def _validate_form_input(capability: str, data: dict[str, Any]) -> None:  # noqa: C901
    if capability == "form.flatten":
        if data:
            raise ValueError("form.flatten input must be empty")
        return
    page_index = data.get("pageIndex")
    if not isinstance(page_index, int) or isinstance(page_index, bool) or page_index < 0:
        raise ValueError(f"{capability} input.pageIndex must be a nonnegative integer")
    if capability == "form.fill":
        xref = data.get("xref")
        if not isinstance(xref, int) or isinstance(xref, bool) or xref < 1:
            raise ValueError("form.fill input.xref must be a positive integer")
        if not isinstance(data.get("value"), (bool, str)):
            raise TypeError("form.fill input.value must be a string or boolean")
        return
    field = data.get("field")
    if not isinstance(field, dict):
        raise TypeError("form.create input.field must be an object")
    if field.get("kind") not in {"checkbox", "combobox", "listbox", "text"}:
        raise ValueError("form.create field.kind must be text, checkbox, combobox, or listbox")
    if not isinstance(field.get("name"), str) or not str(field["name"]).strip():
        raise ValueError("form.create field.name must be nonempty")
    _validate_rect(field.get("rect"), label="form.create field.rect")
    if field["kind"] in {"combobox", "listbox"}:
        choices = field.get("choices")
        if (
            not isinstance(choices, list)
            or len(choices) < MIN_CHOICE_COUNT
            or not all(isinstance(item, str) for item in choices)
        ):
            raise ValueError("Choice fields require at least two string choices")


def _validate_accessibility_input(capability: str, data: dict[str, Any]) -> None:
    if capability == "accessibility.metadata.update":
        fields = data.get("fields")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("accessibility.metadata.update fields must be a nonempty object")
        if unknown := set(fields) - {"displayDocumentTitle", "language", "title"}:
            raise ValueError(f"Unknown accessibility metadata fields: {', '.join(sorted(unknown))}")
        if "displayDocumentTitle" in fields and not isinstance(fields["displayDocumentTitle"], bool):
            raise TypeError("displayDocumentTitle must be true or false")
        if "language" in fields and (
            not isinstance(fields["language"], str)
            or LANGUAGE_TAG_PATTERN.fullmatch(fields["language"].strip()) is None
        ):
            raise ValueError("Document language must be a BCP 47-style language tag such as en-US")
        if "title" in fields and (not isinstance(fields["title"], str) or not fields["title"].strip()):
            raise ValueError("Accessibility metadata title must not be blank")
        return
    parent_xref = data.get("parentXref")
    child_xrefs = data.get("childXrefs")
    if isinstance(parent_xref, bool) or not isinstance(parent_xref, int) or parent_xref <= 0:
        raise ValueError("accessibility.reading-order.set parentXref must be a positive integer")
    if (
        not isinstance(child_xrefs, list)
        or not child_xrefs
        or any(isinstance(xref, bool) or not isinstance(xref, int) or xref <= 0 for xref in child_xrefs)
    ):
        raise ValueError("accessibility.reading-order.set childXrefs must be positive integers")
    if len(set(child_xrefs)) != len(child_xrefs):
        raise ValueError("accessibility.reading-order.set childXrefs must be unique")


def _validate_reflow_input(data: dict[str, Any]) -> None:
    run_id = data.get("runId")
    if not isinstance(run_id, str) or RUN_ID_PATTERN.fullmatch(run_id) is None:
        raise ValueError("text.reflow input.runId must be a stable text-run id")
    if not isinstance(data.get("text"), str):
        raise TypeError("text.reflow input.text must be a string")
    fallback_policy = data.get("fallbackPolicy", "compatible")
    if fallback_policy not in TEXT_REFLOW_FALLBACK_POLICIES:
        raise ValueError(f"Unknown text.reflow fallback policy: {fallback_policy!r}")
    fit_policy = data.get("fitPolicy")
    if fit_policy not in TEXT_REFLOW_FIT_POLICIES:
        raise ValueError(f"Unknown text.reflow fit policy: {fit_policy!r}")
    _validate_optional_number(
        data,
        "maxTrackingReduction",
        label="text.reflow input",
        minimum=0,
        strict=False,
    )
    _validate_optional_number(data, "minFontSize", label="text.reflow input", minimum=0, strict=True)
    frame = data.get("frame")
    if frame is None:
        return
    if not isinstance(frame, dict):
        raise TypeError("text.reflow input.frame must be an object")
    for key in ("bottom", "left", "right", "top"):
        _validate_optional_number(frame, key, label="text.reflow input.frame", required=True)
    if float(frame["right"]) <= float(frame["left"]):
        raise ValueError("text.reflow input.frame right must be greater than left")
    if float(frame["top"]) <= float(frame["bottom"]):
        raise ValueError("text.reflow input.frame top must be greater than bottom")


def _validate_ocr_input(data: dict[str, Any]) -> None:
    languages = data.get("languages", ["eng"])
    if not isinstance(languages, list) or len(languages) != 1:
        raise ValueError("ocr.searchable-pdf.create requires exactly one language")
    if any(not isinstance(language, str) or len(language.strip()) < MIN_LANGUAGE_CODE_LENGTH for language in languages):
        raise ValueError("Every OCR language must be a nonempty language code")
    if languages[0] not in {"eng", "fas"}:
        raise ValueError("The corpus-backed OCR languages are currently eng and fas")
    page_indexes = data.get("pageIndexes")
    if page_indexes is not None:
        if not isinstance(page_indexes, list) or page_indexes == []:
            raise ValueError("OCR pageIndexes must be a nonempty array when provided")
        if any(isinstance(index, bool) or not isinstance(index, int) or index < 0 for index in page_indexes):
            raise ValueError("Every OCR page index must be a nonnegative integer")
    for key in ("deskew", "rotatePages"):
        if key in data and not isinstance(data[key], bool):
            raise TypeError(f"OCR {key} must be a boolean")


def _validate_scan_patch_input(data: dict[str, Any]) -> None:
    text = data.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("scan.patch input.text must be a nonempty string")
    page_index = data.get("pageIndex")
    if isinstance(page_index, bool) or not isinstance(page_index, int) or page_index < 0:
        raise ValueError("scan.patch input.pageIndex must be a nonnegative integer")
    _validate_scan_patch_rect(data.get("rect"))
    _validate_scan_patch_font_size(data.get("fontSize"))
    for key in ("fontFamily", "sourceText"):
        if key in data and data[key] is not None and not isinstance(data[key], str):
            raise TypeError(f"scan.patch input.{key} must be a string")
    if data.get("fontSlant") not in {None, "italic", "upright"}:
        raise ValueError("scan.patch input.fontSlant must be italic or upright")
    if data.get("fontWeight") not in {None, "bold", "regular"}:
        raise ValueError("scan.patch input.fontWeight must be bold or regular")
    for key in ("baselineOffset", "letterSpacing"):
        value = data.get(key)
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(float(value))
        ):
            raise TypeError(f"scan.patch input.{key} must be a finite number")
    for key in ("background", "textColor"):
        _validate_pdf_color(data.get(key), key)


def _validate_content_input(capability: str, data: dict[str, Any]) -> None:  # noqa: C901,PLR0912,PLR0915
    if capability == "document.compare":
        if not isinstance(data.get("compareDocumentId"), str) or not str(data["compareDocumentId"]).strip():
            raise ValueError("document.compare compareDocumentId must be a nonempty string")
        _validate_optional_number(
            data,
            "renderScale",
            label="document.compare input",
            minimum=0,
            required=False,
            strict=True,
        )
        return
    if capability == "annotation.add":
        _validate_page_index(data.get("pageIndex"), "annotation.add pageIndex")
        annotation = data.get("annotation")
        if not isinstance(annotation, dict):
            raise TypeError("annotation.add annotation must be an object")
        kind = annotation.get("kind")
        if kind in {"highlight", "strikeout", "underline"}:
            rects = annotation.get("rects")
            if not isinstance(rects, list) or rects == []:
                raise ValueError("Text markup annotations require at least one rectangle")
            for rect in rects:
                _validate_rect(rect, "annotation markup rect")
        elif kind in {"free-text", "shape", "stamp"}:
            _validate_rect(annotation.get("rect"), f"annotation {kind} rect")
        elif kind in {"attachment", "comment"}:
            _validate_point(annotation.get("point"), f"annotation {kind} point")
        else:
            raise ValueError("annotation.add kind is invalid")
        if kind == "attachment":
            _validate_asset_id(annotation.get("assetId"), "annotation attachment")
        for key in ("borderColor", "color", "fillColor", "strokeColor", "textColor"):
            _validate_content_color(annotation.get(key), f"annotation.{key}")
        _validate_optional_number(
            annotation,
            "opacity",
            label="annotation input",
            maximum=1,
            minimum=0,
            required=False,
        )
        return
    if capability == "annotation.delete":
        _validate_page_index(data.get("pageIndex"), "annotation.delete pageIndex")
        _validate_positive_xref(data.get("xref"), "annotation.delete xref")
        return
    if capability in {"image.delete", "image.replace", "image.transform"}:
        _validate_page_index(data.get("pageIndex"), f"{capability} pageIndex")
        _validate_positive_xref(data.get("xref"), f"{capability} xref")
    if capability in {"image.insert", "image.replace"}:
        _validate_asset_id(data.get("assetId"), capability)
    if capability in {"image.insert", "image.transform"}:
        if capability == "image.insert":
            _validate_page_index(data.get("pageIndex"), "image.insert pageIndex")
        _validate_rect(data.get("rect"), f"{capability} rect")
        if data.get("rotate", 0) not in {0, 90, 180, 270}:
            raise ValueError(f"{capability} rotate must be 0, 90, 180, or 270")
    if capability.startswith("image."):
        return
    if capability == "link.add":
        _validate_page_index(data.get("pageIndex"), "link.add pageIndex")
        _validate_rect(data.get("rect"), "link.add rect")
        if data.get("kind") == "page":
            _validate_page_index(data.get("targetPageIndex"), "link.add targetPageIndex")
            if data.get("point") is not None:
                _validate_point(data["point"], "link.add point")
        elif data.get("kind") == "uri":
            if not isinstance(data.get("uri"), str) or not str(data["uri"]).strip():
                raise ValueError("link.add uri must be a nonempty string")
        else:
            raise ValueError("link.add kind must be page or uri")
        return
    if capability == "link.delete":
        _validate_page_index(data.get("pageIndex"), "link.delete pageIndex")
        _validate_page_index(data.get("xref"), "link.delete xref")
        return
    if capability == "metadata.update":
        if not isinstance(data.get("fields"), dict) or data["fields"] == {}:
            raise ValueError("metadata.update fields must be a nonempty object")
        return
    if capability == "outline.set":
        items = data.get("items")
        if not isinstance(items, list):
            raise TypeError("outline.set items must be an array")
        for item in items:
            if not isinstance(item, dict):
                raise TypeError("Every outline item must be an object")
            _validate_page_index(item.get("level"), "outline level", positive=True)
            _validate_page_index(item.get("pageIndex"), "outline pageIndex")
            if not isinstance(item.get("title"), str) or not str(item["title"]).strip():
                raise ValueError("Outline titles must be nonempty strings")
        return
    if capability in {"page.header-footer.add", "page.number.add"}:
        _validate_page_indexes(data.get("pageIndexes"), required=True)
        _validate_optional_number(
            data,
            "fontSize",
            label=f"{capability} input",
            minimum=0,
            required=False,
            strict=True,
        )
        _validate_optional_number(
            data,
            "margin",
            label=f"{capability} input",
            minimum=0,
            required=False,
        )
        _validate_content_color(data.get("color"), f"{capability}.color")
        return
    if capability == "page.watermark.add":
        _validate_page_indexes(data.get("pageIndexes"), required=True)
        if not isinstance(data.get("text"), str) or not str(data["text"]).strip():
            raise ValueError("page.watermark.add text must be nonempty")
        for key in ("fontSize", "opacity", "rotation"):
            _validate_optional_number(data, key, label="page.watermark.add input", required=False)
        _validate_content_color(data.get("color"), "page.watermark.add.color")
        return
    if capability == "redaction.apply":
        _validate_page_index(data.get("pageIndex"), "redaction.apply pageIndex")
        rects = data.get("rects")
        if not isinstance(rects, list) or rects == []:
            raise ValueError("redaction.apply requires at least one rectangle")
        for rect in rects:
            _validate_rect(rect, "redaction.apply rect")
        _validate_content_color(data.get("fillColor"), "redaction.apply.fillColor")


def _validate_asset_id(value: object, label: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} assetId must be a nonempty string")


def _validate_positive_xref(value: object, label: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer")


def _validate_point(value: object, label: str) -> None:
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    for key in ("x", "y"):
        component = value.get(key)
        if isinstance(component, bool) or not isinstance(component, int | float) or not math.isfinite(float(component)):
            raise TypeError(f"{label}.{key} must be a finite number")


def _validate_content_color(value: object, label: str) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be a color object")
    for channel in ("alpha", "blue", "green", "red"):
        component = value.get(channel)
        if isinstance(component, bool) or not isinstance(component, int) or not 0 <= component <= MAX_COLOR_COMPONENT:
            raise ValueError(f"{label}.{channel} must be an integer from 0 to {MAX_COLOR_COMPONENT}")


def _validate_structural_input(capability: str, data: dict[str, Any]) -> None:  # noqa: C901, PLR0912
    if capability == "document.merge":
        sources = data.get("sources")
        if not isinstance(sources, list) or sources == []:
            raise ValueError("document.merge input.sources must be a nonempty array")
        for source in sources:
            if not isinstance(source, dict) or not isinstance(source.get("documentId"), str):
                raise TypeError("Every merge source must contain a documentId")
            _validate_page_indexes(source.get("pageIndexes"), required=False)
        output_name = data.get("outputName")
        if output_name is not None and (not isinstance(output_name, str) or not output_name.strip()):
            raise ValueError("document.merge outputName must be a nonempty string")
        return
    if capability == "document.split":
        _validate_split_input(data)
        return
    if capability == "page.duplicate":
        _validate_page_index(data.get("pageIndex"), "page.duplicate pageIndex")
        if data.get("destinationIndex") is not None:
            _validate_page_index(data.get("destinationIndex"), "page.duplicate destinationIndex")
        return
    if capability == "page.insert":
        _validate_page_index(data.get("destinationIndex"), "page.insert destinationIndex")
        if not isinstance(data.get("sourceDocumentId"), str) or not str(data["sourceDocumentId"]).strip():
            raise ValueError("page.insert sourceDocumentId must be a nonempty string")
        _validate_page_indexes(data.get("sourcePageIndexes"), required=False)
        return
    _validate_page_indexes(data.get("pageIndexes"), required=True)
    if capability == "page.crop":
        _validate_rect(data.get("rect"), "page.crop rect")
    elif capability == "page.boxes.normalize":
        if data.get("reference", "media") not in {"crop", "media"}:
            raise ValueError("page.boxes.normalize reference must be crop or media")
    elif capability == "page.resize":
        for key in ("height", "width"):
            _validate_optional_number(
                data,
                key,
                label="page.resize input",
                minimum=0,
                required=True,
                strict=True,
            )
        if data.get("mode", "fit") not in {"fit", "stretch"}:
            raise ValueError("page.resize mode must be fit or stretch")
    elif capability == "page.margins.add":
        values = []
        for key in ("bottom", "left", "right", "top"):
            _validate_optional_number(
                data,
                key,
                label="page.margins.add input",
                minimum=0,
                required=False,
                strict=False,
            )
            values.append(float(data.get(key, 0)))
        if all(value == 0 for value in values):
            raise ValueError("page.margins.add requires at least one positive margin")


def _validate_split_input(data: dict[str, Any]) -> None:  # noqa: C901, PLR0912 - discriminated input variants.
    strategy = data.get("strategy")
    if strategy == "ranges":
        ranges = data.get("ranges")
        if not isinstance(ranges, list) or ranges == []:
            raise ValueError("Range splitting requires at least one range")
        for item in ranges:
            if not isinstance(item, dict):
                raise TypeError("Every split range must be an object")
            _validate_page_index(item.get("startPageIndex"), "split range startPageIndex")
            _validate_page_index(item.get("endPageIndex"), "split range endPageIndex")
            if int(item["endPageIndex"]) < int(item["startPageIndex"]):
                raise ValueError("Split range endPageIndex must follow startPageIndex")
        return
    if strategy == "selected-pages":
        groups = data.get("groups")
        if not isinstance(groups, list) or groups == []:
            raise ValueError("Selected-page splitting requires at least one group")
        for group in groups:
            if not isinstance(group, dict):
                raise TypeError("Every selected-page split group must be an object")
            _validate_page_indexes(group.get("pageIndexes"), required=True)
        return
    if strategy == "bookmarks":
        _validate_page_index(data.get("level", 1), "document.split bookmark level", positive=True)
        return
    if strategy == "file-size":
        max_bytes = data.get("maxBytes")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes < MIN_SPLIT_BYTES:
            raise ValueError("document.split maxBytes must be an integer of at least 1024")
        return
    if strategy == "blank-pages":
        _validate_optional_number(
            data,
            "maxInkFraction",
            label="document.split input",
            maximum=1,
            minimum=0,
            required=False,
            strict=False,
        )
        white_level = data.get("whiteLevel", 245)
        if (
            isinstance(white_level, bool)
            or not isinstance(white_level, int)
            or not 0 <= white_level <= MAX_COLOR_COMPONENT
        ):
            raise ValueError("document.split whiteLevel must be an integer from 0 to 255")
        if "keepBlankPages" in data and not isinstance(data["keepBlankPages"], bool):
            raise TypeError("document.split keepBlankPages must be a boolean")
        return
    raise ValueError("document.split strategy is invalid")


def _validate_page_indexes(value: object, *, required: bool) -> None:
    if value is None:
        if required:
            raise ValueError("pageIndexes is required")
        return
    if not isinstance(value, list) or value == []:
        raise ValueError("pageIndexes must be a nonempty array")
    for index in value:
        _validate_page_index(index, "page index")
    if len(set(value)) != len(value):
        raise ValueError("pageIndexes must contain unique values")


def _validate_page_index(value: object, label: str, *, positive: bool = False) -> None:
    minimum = 1 if positive else 0
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        comparison = "positive" if positive else "nonnegative"
        raise ValueError(f"{label} must be a {comparison} integer")


def _validate_rect(value: object, label: str) -> None:
    if not isinstance(value, dict):
        raise TypeError(f"{label} must be an object")
    rect = cast("dict[str, object]", value)
    for key in ("bottom", "left", "right", "top"):
        component = rect.get(key)
        if isinstance(component, bool) or not isinstance(component, int | float) or not math.isfinite(float(component)):
            raise TypeError(f"{label}.{key} must be a finite number")
    left = cast("int | float", rect["left"])
    right = cast("int | float", rect["right"])
    bottom = cast("int | float", rect["bottom"])
    top = cast("int | float", rect["top"])
    if float(right) <= float(left) or float(top) <= float(bottom):
        raise ValueError(f"{label} must have positive width and height")


def _validate_scan_patch_rect(rect: object) -> None:
    if not isinstance(rect, dict):
        raise TypeError("scan.patch input.rect must be an object")
    values = cast("dict[str, object]", rect)
    for key in ("bottom", "left", "right", "top"):
        value = values.get(key)
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(float(value)):
            raise TypeError(f"scan.patch input.rect.{key} must be a finite number")
    left = cast("int | float", values["left"])
    right = cast("int | float", values["right"])
    bottom = cast("int | float", values["bottom"])
    top = cast("int | float", values["top"])
    if float(right) <= float(left):
        raise ValueError("scan.patch input.rect right must be greater than left")
    if float(top) <= float(bottom):
        raise ValueError("scan.patch input.rect top must be greater than bottom")


def _validate_scan_patch_font_size(font_size: object) -> None:
    if font_size is not None and (
        isinstance(font_size, bool)
        or not isinstance(font_size, int | float)
        or not math.isfinite(float(font_size))
        or float(font_size) < MIN_SCAN_PATCH_FONT_SIZE
    ):
        message = f"scan.patch input.fontSize must be at least {MIN_SCAN_PATCH_FONT_SIZE} points"
        raise ValueError(message)


def _validate_pdf_color(value: object, key: str) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        raise TypeError(f"scan.patch input.{key} must be a color object")
    for channel in ("alpha", "blue", "green", "red"):
        component = value.get(channel)
        if isinstance(component, bool) or not isinstance(component, int) or not 0 <= component <= MAX_COLOR_COMPONENT:
            message = f"scan.patch input.{key}.{channel} must be an integer from 0 to {MAX_COLOR_COMPONENT}"
            raise ValueError(message)


def _validate_optional_number(
    data: dict[str, Any],
    key: str,
    *,
    label: str,
    maximum: float | None = None,
    minimum: float | None = None,
    required: bool = False,
    strict: bool = False,
) -> None:
    value = data.get(key)
    if value is None:
        if required:
            raise ValueError(f"{label}.{key} is required")
        return
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise TypeError(f"{label}.{key} must be a finite number")
    if minimum is not None and (float(value) <= minimum if strict else float(value) < minimum):
        comparison = "greater than" if strict else "at least"
        raise ValueError(f"{label}.{key} must be {comparison} {minimum}")
    if maximum is not None and float(value) > maximum:
        raise ValueError(f"{label}.{key} must be at most {maximum}")
