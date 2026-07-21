# pdf-pipeline

The active Linux OCR, searchable-PDF, and ClearScan capability module for PDF Workbench. It is called through the Linux engine facade described in [`../../docs/architecture.md`](../../docs/architecture.md).

- `pdf_pipeline.ocr`: OCR a scanned/image PDF into a searchable PDF plus PP-OCR word boxes through RapidOCR and OCRmyPDF. CLI: `searchable-pdf-ocr`. See the repo root README for usage.
- `pdf_pipeline.clearscan`: turn the OCR word boxes into a faithful, searchable ClearScan-style re-render (`clearscan_page`), assemble multi-page documents with bookmarks (`build_document`), extract a TOC (`toc_from_ocr`), and segment letters (`letter_boxes`).
- `pdf_pipeline.verify`: probe/compare PDFs for verification.

Per-script recipes (English / Cyrillic-Tajik / Persian) are in `recipes.md`.

RapidOCR 3.9+ is the single active word-box backend. The standalone pipeline defaults to PP-OCRv6 small models on ONNX Runtime; the Linux service uses the measured OpenVINO CPU profile, and an explicit Paddle GPU profile is available. Arabic-script requests use the Arabic PP-OCRv5 mobile recognizer. Runtime/model coverage is checked before execution, with no silent fallback. The former PaddleOCR/PaddleX application integration and its unresolved `aistudio-sdk` dependency were removed rather than shipped.
