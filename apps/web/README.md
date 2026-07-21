# PDF Workbench

A local-first browser PDF workbench built around PDFium WebAssembly. Private operations keep document bytes in the browser; an explicitly selected Linux adapter can provide local or hosted reference-quality work.

## What works

- Inspect and replace existing digital PDF text objects without flattening pages.
- Select text through PDF-coordinate hit boxes and preserve the object's font, size, color, matrix, and identity when PDFium can encode the replacement.
- Undo and redo through bounded operation history, byte caps, checkpoints, and IndexedDB spillover.
- Merge, split, extract, duplicate, reorder, rotate, crop, resize, and delete pages.
- Cover a selected region on a scanned page and add visible replacement text.
- Run English PP-OCRv6 Fast or Large OCR in a dedicated browser worker and export a pixel-preserving searchable PDF.
- Import PP-OCRv6 word-box JSON/JSONL and add an invisible searchable layer.
- Preserve Persian and other Unicode text with OCRmyPDF's open-source Occulta glyphless font and a PDFium-generated CID/ToUnicode mapping.
- Preserve the original scan content stream while appending the searchable layer.
- Cache integrity-pinned OCR models, install the application, and perform qualified OCR offline.

The browser OCR route currently supports English and preserves PaddleOCR.js line polygons as line-level placement units. The Linux engine remains the reference path for PP-OCR word boxes, Persian/Arabic, difficult text reflow, and scan repair. Selecting hosted Linux requires explicit upload consent; the browser never changes execution location automatically.

## Commands

From the repository root:

```sh
bun install
bun run dev
bun run check
bun run corpus
bun run build
```

The corpus writes proof PDFs and a machine-readable report to `outputs/corpus-audit/`. The build emits the hosted Worker configuration at `apps/web/dist/pdf_manipulation_web/wrangler.json`. `bun run deploy:dry-run` validates that the emitted configuration contains the Container, Durable Object, D1, R2, Workflow, rate-limit, static asset, and signing-secret bindings before invoking Wrangler.

Validate the deploy package without deploying:

```sh
bun run deploy:dry-run
```

## Architecture

- `src/engine/pdfium-document-engine.ts`: rendering, inspection, direct object mutation, page operations, and PDFium overlay generation.
- `src/engine/pdfium-worker-client.ts`: dedicated PDFium worker transport.
- `src/engine/searchable-overlay.ts`: lazily loaded `pdf-lib` pass that appends an OCR overlay without regenerating the source page.
- `src/ocr/paddle-ocr-worker-client.ts`: explicit PaddleOCR.js/ONNX Runtime worker transport.
- `src/ocr/browser-device-preflight.ts`: runtime, adapter, storage, and device checks.
- `src/ocr/browser-model-cache.ts`: versioned, byte- and SHA-pinned model storage.
- `src/ocr/parse-jsonl.ts`: strict PP-OCRv6 page/line/word validation for JSON, JSON arrays, and JSONL.
- `src/ocr/occulta-font.ts`: exact open-source Occulta font bytes.
- `src/history/`: bounded mutation history and IndexedDB spillover.
- `tests/pdfium-document-engine.test.ts`: deterministic engine regressions.
- `tests/corpus/manifest.json`: controlled and real-document corpus contract.

See `../../docs/architecture.md` and `../../ROADMAP.md` for current direction. The completed spike proof is archived at `../../docs/archive/milestones/browser-editor-spike-2026-07-18.md`.
