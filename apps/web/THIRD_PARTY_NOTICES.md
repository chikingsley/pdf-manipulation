# Third-party notices

## Occulta.ttf

The web editor embeds the 12,512-byte `Occulta.ttf` glyphless font from OCRmyPDF 17.7.0. It is used only for invisible searchable text layers.

- Source project: <https://github.com/ocrmypdf/OCRmyPDF>
- Installed source: `ocrmypdf/data/Occulta.ttf`
- SHA-256: `a1abee200c4d1b3d51295e0d9618b90883e67e3224c50cb31949f46933171903`
- Copyright: Copyright 2026 James R. Barlow
- License: Apache License 2.0; see `licenses/Apache-2.0.txt`
- Upstream SPDX record: <https://github.com/ocrmypdf/OCRmyPDF/blob/v17.7.0/REUSE.toml#L169-L173>

The font is kept as a distinct base64-encoded asset in `src/ocr/occulta-font.ts`; no changes were made to the font bytes.

## PDFium browser bindings

`@embedpdf/pdfium` 2.14.4 provides the PDFium WebAssembly bindings used by the document engine. The JavaScript wrapper is distributed under the MIT License. The package's `dist/pdfium.wasm` also contains PDFium code under BSD-3-Clause and third-party code under Apache-2.0. The dependency inventory records the binary and license-file hashes rather than treating the wrapper's MIT license as the license for the entire binary.

- Source: <https://github.com/embedpdf/embed-pdf-viewer/tree/main/packages/pdfium>
- PDFium source: <https://pdfium.googlesource.com/pdfium/>
- PDFium copyright: Copyright 2014 The PDFium Authors
- WASM SHA-256: `c0af5a6aca30d7e54a149c3a68e317116ca906d6edc28fd3318b12c7d9478ac8`
- Wrapper `LICENSE` SHA-256: `f5031b66adba8ef5ef57666deff980a7f2ccff5c8a8c22a8117e854d2b8dfcd3`
- Bundled `LICENSE.pdfium` SHA-256: `b033ffb8fc19c23ca81f7e98019ab658cc6f4cf14587c7c6a2a67fb0f6ac0f5a`

## pdf-lib

`pdf-lib` 1.17.1 appends generated OCR overlay pages without rewriting the source page content stream. The package is distributed under the MIT License.

- Source: <https://github.com/Hopding/pdf-lib>

## Browser OCR

The optional browser OCR path uses `@paddleocr/paddleocr-js` 0.4.2 under Apache-2.0 and `onnxruntime-web` 1.24.3 under MIT. The PaddleOCR worker includes `@techstark/opencv-js` 4.10.0-release.1 under Apache-2.0 and `clipper-lib` 6.4.2 under BSL-1.0.

- PaddleOCR.js source: <https://github.com/PaddlePaddle/PaddleOCR/tree/main/paddleocr-js>
- ONNX Runtime source: <https://github.com/microsoft/onnxruntime>
- OpenCV.js package source: <https://github.com/TechStark/opencv-js>
- Clipper source: <https://github.com/junmer/clipper-lib>
- Boost Software License text: `licenses/BSL-1.0.txt`

The PP-OCRv6 tiny and small detector/recognizer archives are downloaded only after the user starts or explicitly stores browser OCR. Their exact URLs, byte sizes, and SHA-256 hashes are pinned in `src/ocr/browser-ocr-models.ts`. The archives are verified before use and are not bundled into the static application.
