# Third-party notices

This file is the project-level index. Exact installed versions, declared licenses, local license-file hashes, and shipped asset hashes are generated under `outputs/licenses/` by `bun run licenses:report`.

## Browser distribution

The browser profile includes PDFium WASM, `@embedpdf/pdfium`, `pdf-lib`, the OCRmyPDF Occulta glyphless font, and an optional PaddleOCR.js/ONNX Runtime Web OCR worker. Their versions, provenance, and binary or model hashes are recorded in [`apps/web/THIRD_PARTY_NOTICES.md`](apps/web/THIRD_PARTY_NOTICES.md).

The MIT JavaScript wrapper does not relicense the underlying PDFium WebAssembly binary. PDFium's BSD-3-Clause and Apache-2.0 notices and Occulta's separate Apache-2.0 provenance remain distinct inventory entries.

## Linux distribution

The current Linux workspace includes open-source packages under multiple licenses, including:

- PyMuPDF/MuPDF under the selected AGPL-3.0 open-source option.
- OCRmyPDF, pikepdf, and certifi under MPL-2.0.
- RapidOCR under Apache-2.0. The removed PaddleOCR/PaddleX experiment is not part of the locked or shipped profile.
- QPDF-derived and PDFium-derived components under their recorded permissive licenses.

This summary is not a substitute for the generated inventory. A release must ship the notices and corresponding source required by the exact dependencies in that deployment profile.

## Model caches

Legacy local PaddleX model caches are not repository source and do not ship. When present, the inventory discovers every model directory, reads its declared license, hashes each file, and marks it as a non-distributed local cache. Any release that bundles OCR weights, including the RapidOCR models in its installed distribution, must record the selected files and upstream notices in that release profile.
