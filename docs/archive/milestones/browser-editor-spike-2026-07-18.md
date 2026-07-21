# Browser PDF editor spike — 2026-07-18

> Historical milestone record. For current architecture and active work, see [`../../architecture.md`](../../architecture.md) and [`../../../ROADMAP.md`](../../../ROADMAP.md).

## Verdict

The direct-edit spike succeeded, and the repository now contains a working pre-deployment browser editor rather than only an experiment. It proves that a fully open-source stack can support direct text-object mutation, practical page operations, scanned-page patches, and multilingual searchable OCR layers without Apryse or another paid SDK.

This is a strong engine foundation, not Adobe Acrobat parity. The hard remaining work is document-layout intelligence and production hardening, not basic PDF serialization.

## Milestone status

1. **Direct digital mutation: passed.** A controlled object changed from 2026 to 2027 with two objects before and after. A real resume changed one `2018` text object to `2019`, retained `FranklinGothic-Book`, and retained 224 page objects.
1. **Document engine and editor: passed.** The React UI renders through PDFium, exposes actual text hit boxes, edits the selected object, supports undo/redo, exports the real PDF, and moves, rotates, or deletes pages.
1. **Scanned-document lane: passed as a foundation.** The UI can patch a selected raster region and can import PP-OCRv6 word boxes as invisible searchable text. A glyphless CID font preserves Persian logical text across PDFium, Poppler, and PyMuPDF.
1. **Serious corpus: passed.** Five cases cover controlled digital text, a real modern resume, a 300-DPI scan, a real ten-page Persian scan, and OCRmyPDF interoperability.
1. **Cloudflare pre-deploy: passed.** The Vite production build emits an asset-only Workers configuration, and Wrangler 4.112.0 accepts all 11 assets in `--dry-run`. No deployment was made.

## Important implementation result

Calling `FPDFPage_GenerateContent` on an existing scan reserialized page matrix numbers. PDFium rendered that consistently, but Poppler exposed a roughly one-pixel antialias shift at 150 DPI. The final searchable-layer path avoids that damage:

1. PDFium creates the invisible Unicode/CID text on a new blank overlay page.
1. The engine serializes that overlay only.
1. A lazily loaded `pdf-lib` pass appends the overlay as a form XObject to the exact original document bytes.
1. The original scan content stream and decimal page box remain untouched.

On the real Persian page, the source and final 150-DPI Poppler PPM renders have the same SHA-256:

`e7c0032be366e413ef1f61ec8b6d368eebe2d5acc8ccbde1d4522133044d274d`

The final PDF is qpdf-valid, contains 96 valid PP-OCRv6 word objects (one malformed zero-height box is skipped), and exposes `همكاری` to PDFium, Poppler, and PyMuPDF.

## Test contract

Run:

```sh
bun run check
bun run corpus
bun run build
bun run deploy:dry-run
```

Current result:

- Ultracite/Biome: clean.
- TypeScript: clean.
- Vitest: 5/5 tests passed.
- Corpus: 5/5 cases passed.
- Controlled and Persian OCR render comparison: zero changed pixels at 150 DPI.
- Wrangler dry-run: 11 static assets accepted; no bindings and no deployment.
- Bun dependency audit: no known vulnerabilities.
- The adjacent Python OCR lock currently reports nine advisories: eight in Pillow 12.2.0 (fixed in 12.3.0) and one in setuptools 82.0.1 (fixed in 83.0.0). Neither package is shipped in the static browser deployment, but both should be upgraded and regression-tested before exposing an OCR service.

The corpus report is `outputs/corpus-audit/report.json`. Browser evidence is under `outputs/dogfood/screenshots/`, and exported PDFs are under `outputs/dogfood/exported/`.

## What is not solved yet

### Digital text editing

- Replacement is one existing PDF text object at a time. There is no line, paragraph, or multi-column reflow engine.
- Longer text can overflow its original allocation. The editor does not yet choose between resizing, tracking changes, splitting objects, or moving neighboring content.
- Subset fonts may not contain a requested replacement glyph. There is no fallback font embedding and metric-matching policy yet.
- Complex shaping, vertical writing, text represented as outlines, and malformed content streams need explicit corpus cases.
- PDFium content regeneration causes small page-wide antialias differences on some digital PDFs even for a no-op regeneration. The resume no-op measured 3,093 of 2,103,750 pixels (0.147%) at 150 DPI, with a low mean channel delta.

### Scans

- PP-OCRv6 does not execute in the browser yet. The app imports JSON/JSONL created by the existing local pipeline.
- The manual scan edit is a white cover plus Helvetica. It is useful but is not yet background inpainting, source-font reconstruction, or ClearScan-style faithful visible text replacement.
- Rotated scans and arbitrary crop boxes need more coordinate-system tests.

### Product hardening

- Snapshot-based undo retains full PDF copies in memory. Large documents need a bounded history, IndexedDB spillover, cancellation, and worker-thread isolation.
- There are no merge/split/crop tools, annotations, form editing, signatures, password handling, or tagged-PDF repair yet.
- A digital signature will not survive a content edit; the UI must detect and warn before mutation.
- The corpus needs more producers, languages, rotations, damaged files, and large documents before public launch.

## Recommended next sequence

1. Build a text-layout model above `DocumentEngine`: group objects into lines and paragraphs, measure replacements, and offer explicit fit/reflow choices.
1. Add font capability checks and an open-source fallback embedding path before an edit is committed.
1. Connect the existing PP-OCRv6 pipeline to a deliberate local/self-hosted job boundary with progress events; keep the Cloudflare app itself static and local-first.
1. Upgrade scan patching with background sampling/inpainting and font matching.
1. Add merge, split, crop, annotations, signature detection, bounded history, and large-file stress tests.
1. Expand the corpus and only then make the first real Cloudflare deployment.

## Open-source components

- `@embedpdf/pdfium` 2.14.4 — MIT; PDFium WebAssembly bindings.
- `pdf-lib` 1.17.1 — MIT; used only for the non-destructive overlay merge.
- OCRmyPDF `Occulta.ttf` 17.7.0 — MPL-2.0; exact bytes and license are recorded in `apps/web/THIRD_PARTY_NOTICES.md`.

Apryse is not used.
