from __future__ import annotations

import threading
from contextlib import closing
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
from ocrmypdf.helpers import Resolution
from ocrmypdf.pluginspec import GhostscriptRasterDevice
from PIL import Image

_PDFIUM_LOCK = threading.Lock()
MAX_RENDER_SIZE_ROUNDING_ERROR = 2


def rasterize_pdf_page(
    *,
    input_file: Path,
    output_file: Path,
    raster_device: GhostscriptRasterDevice,
    raster_dpi: Resolution,
    pageno: int,
    page_dpi: Resolution | None,
    rotation: int | None,
    filter_vector: bool,
    stop_on_soft_error: bool,
    options: Any,  # noqa: ANN401
    use_cropbox: bool,
) -> Path | None:
    """Rasterize with PDFium while composing autorotation with page /Rotate.

    OCRmyPDF 17.7's PDFium rasterizer replaces an existing page rotation when
    applying its orientation correction. A page with ``/Rotate 90`` and a
    90-degree counterclockwise correction is therefore rendered at 270 degrees
    instead of 0. Compose the two angles here so OCR receives the same upright
    page that will remain visible in the output PDF.
    """
    if getattr(options, "rasterizer", "pypdfium") == "ghostscript":
        return None
    del filter_vector, stop_on_soft_error
    device = str(raster_device).lower()
    with _PDFIUM_LOCK, closing(pdfium.PdfDocument(input_file)) as document, closing(document[pageno - 1]) as page:
        if not use_cropbox:
            page.set_cropbox(*page.get_mediabox())
        correction = int(rotation or 0) % 360
        if correction:
            page.set_rotation((page.get_rotation() - correction) % 360)
        width_points, height_points = page.get_size()
        scale = raster_dpi.to_scalar() / 72.0
        bitmap = page.render(
            scale=scale,
            rotation=0,
            may_draw_forms=True,
            draw_annots=True,
            grayscale=device in {"jpeggray", "pnggray", "pngmono", "pngmonod"},
        )
        with closing(bitmap):
            image = bitmap.to_pil()

    expected_size = (
        round(width_points * float(raster_dpi.x) / 72.0),
        round(height_points * float(raster_dpi.y) / 72.0),
    )
    within_rounding_error = all(
        abs(actual - expected) <= MAX_RENDER_SIZE_ROUNDING_ERROR
        for actual, expected in zip(image.size, expected_size, strict=True)
    )
    if image.size != expected_size and within_rounding_error:
        image = image.resize(expected_size, Image.Resampling.LANCZOS)
    image, format_name = _prepare_image(image, device)
    resolved_dpi = page_dpi or raster_dpi
    image.save(
        output_file,
        format=format_name,
        dpi=(float(resolved_dpi.x), float(resolved_dpi.y)),
    )
    return output_file


def _prepare_image(image: Image.Image, device: str) -> tuple[Image.Image, str]:
    if device == "jpeggray":
        return image.convert("L"), "JPEG"
    if device == "jpeg":
        return image.convert("RGB"), "JPEG"
    if device in {"pngmono", "pngmonod"}:
        return image.convert("L").convert("1"), "PNG"
    if device == "pnggray":
        return image.convert("L"), "PNG"
    if device == "png256":
        return image.convert("RGB").quantize(colors=256), "PNG"
    return image.convert("RGB"), "PNG"
