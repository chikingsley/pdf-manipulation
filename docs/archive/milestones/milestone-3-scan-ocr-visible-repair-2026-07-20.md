# Milestone 3: Scan OCR, searchable layers, and visible repair

Date: 2026-07-20

## Outcome

Milestone 3 passed. The Linux engine classifies every page as digital, scanned, or mixed with evidence; converts image pages into searchable PDFs without changing their encoded scan streams or rendered pixels; retains canonical word-box geometry through local or optional external correction; and can visibly replace selected scan text through localized inpainting and measured typography.

The two scan operations are deliberately different:

- `ocr.searchable-pdf.create` appends invisible Unicode text and leaves the source raster bytes unchanged.
- `scan.patch` changes visible pixels in a declared region, removes overlapping hidden OCR spans, and rebuilds a corrected hidden layer. Its warning classifies visible repair as cosmetic and unsuitable for security redaction.

Both use the shared document-engine request, progress, warning, artifact, and verification schemas.

## OCR runtime benchmark

The final benchmark ran RapidOCR 3.9.1 on an Intel Core Ultra 9 285H and NVIDIA GeForce RTX 5070 with 12 GB of VRAM. Complete pipeline time includes preprocessing, inference, postprocessing, and searchable-PDF writing with one page worker.

| Runtime               | Controlled English page | Ten-page Persian scan | Result                                                                        |
| --------------------- | ----------------------: | --------------------: | ----------------------------------------------------------------------------- |
| Paddle 3.3 GPU        |                 1.106 s |               6.995 s | Fastest complete profile; selected as the optional accelerated Linux profile. |
| OpenVINO 2026.2 CPU   |                 1.262 s |              13.201 s | Selected as the default Linux service profile.                                |
| MNN 3.6 CPU           |                 1.753 s |              19.147 s | Text matched, but geometry differed and speed lost to OpenVINO.               |
| ONNX Runtime 1.27 CPU |                 3.877 s |              32.111 s | Portable standalone CLI default and comparison baseline.                      |
| Torch 2.9             |                 1.850 s |           Unsupported | RapidOCR has no selected Arabic recognizer route for this engine.             |

The controlled case returned all 11 words through every supported profile, with character error rate 0. ONNX, OpenVINO, Paddle, and Torch emitted equal English geometry. ONNX, OpenVINO, and Paddle emitted equal Persian text and geometry. The Persian source lacks transcription ground truth, so the report omits an unsupported accuracy number.

RapidOCR 3.9.1 publishes no TensorRT routes for the selected PP-OCRv6 detector and recognizer combinations. The preflight reports that profile as unsupported instead of silently substituting another engine. The machine-readable report, model hashes, runtime versions, timings, outputs, and canonical word artifacts are under `outputs/milestone-3/ocr-benchmark/`.

## Pixel and source-stream preservation

The searchable writer runs OCRmyPDF's selection and raster stages, then grafts only the generated OCR Form XObjects onto the original PDF through pikepdf. The source page and its image objects remain in place. For every supported benchmark profile:

- every original encoded image stream has the same SHA-256 before and after;
- every decoded image has the same content hash;
- every rendered page is pixel-identical;
- the output reopens through PyMuPDF, pikepdf, PDFium, QPDF, and Poppler.

The controlled fixture is intentionally an uncompressed 25,248,570-byte scan. Its searchable output is 25,253,171 bytes, so the hidden text, fonts, and invocation add 4,601 bytes without rewriting the source raster.

The geometry fixture covers a crop box, 150 and 300 DPI pages, and a page stored with `/Rotate 90`. Its source image-stream hashes remain identical in the output. Orientation normalization changes page rotations from `[0, 0, 90]` to `[0, 0, 0]`, and PDFium and Poppler both return the expected text on all three pages with similarity 1.0. The verified artifact is `outputs/milestone-3/geometry/rotated-mixed.fixed.searchable.pdf` with SHA-256 `ac9550ecb6bc914cd336a9995b5ba3a591b7bb4fcdcb15ad1c538780df28ab9f`.

## Canonical correction lane

OCR emits one canonical JSONL representation for pages, lines, words, boxes, text, confidence, source geometry, engine, models, timings, and provenance. Reconciliation edits only word text and reconstructs line/page text from those words. It cannot silently move the boxes.

Corrections can be supplied locally without an account or model call. Mistral and Sonnet remain optional review sidecars. Rebuilding from corrected JSONL preserves the source's raw encoded raster stream, so external review is never a prerequisite for a self-hosted searchable PDF.

## Visible repair acceptance

The controlled edit changed the final digit in:

> CLEARSCAN EDIT TEST 2026

to:

> CLEARSCAN EDIT TEST 2027

The engine localized the edit to the final glyph, inpainted it with OpenCV Navier-Stokes at a one-pixel radius, and drew only `7`. At a 216 DPI comparison:

- 2,246 of 4,362,336 pixels changed, or 0.051486%;
- zero pixels changed outside the declared repair bounds plus one point of raster tolerance;
- the repaired rendering is 304 pixels closer to the ideal edited fixture than the source;
- PDFium and Poppler both extract `CLEARSCAN EDIT TEST 2027` in the direct scan, and retain the following sentence in the searchable-layer case.

Evidence is under `outputs/milestone-3/scan-patch/`, including the source request, result, output PDF, before/after/diff renderings, and closeups.

## Background and typography behavior

Classical inpainting was tested against plain paper, gradients, paper texture, rules, and a stamp crossing the repair region. Mean absolute color error stayed within the declared thresholds: 0.1 for plain paper, 0.2 for gradients, 3.0 for texture and rules, and 6.0 for stamps. The classical path passed every threshold, so Milestone 3 ends without a vision-model dependency or hidden GPU fallback.

Automatic font matching scores installed Liberation Sans, Serif, and Mono faces across regular, bold, italic, and bold italic styles. The result records family, weight, slant, size, baseline, origin, letter spacing, text/background color, font path, font SHA-256, and confidence. The shared request also accepts explicit corrections for each typography field; an unavailable family/style fails with the installed choices rather than being ignored.

For joined or ambiguous glyphs, the engine repairs the whole requested line and reports why a minimal glyph edit was unsafe. Cursive and historical type lacking a reproducible installed face route to explicit full-line repair and manual review. Low-confidence modern substitutes remain labeled approximations.

## Product dogfood

The visible editor was run in persistent Kasm Chrome against the real Linux service. A scan was imported, analyzed, converted to searchable text, visibly repaired, and exported. The editor reports the page lane, processing location, progress, recognition result, visible-repair warnings, and output artifact instead of presenting OCR as an instant browser-only action.

The refreshed UI evidence is under `outputs/milestone-3/browser-dogfood/`, including `screenshots/before-searchable-final.png` and `screenshots/after-searchable.png`.

## Production image

The final Milestone 3 image is `pdf-workbench-linux-engine@sha256:50c8b244614293a55e393d42c8c2145b2f1301c7fc4ed78824c9943bf8d631b4`, sized 667,781,258 bytes. It is a locked Debian Trixie image with the English and Arabic-script OpenVINO models cached at build time.

The container accepted the controlled 25 MB scan through HTTP, completed the real OpenVINO OCR job, and returned 11 words. Its output has SHA-256 `45086645b100eefab81086232783fe0e8ee280d8362c5331fbf92e8eb2ca2310`; the source's encoded image-stream hashes and 144 DPI page pixels remain equal, and extraction returns `CLEARSCAN EDIT TEST 2026 The edit target is the final digit.` The five-reader verification passed with the image's QPDF 12.2.0 and Poppler 25.03.0. Evidence is under `outputs/milestone-3/container-current/`.

## Validation

- Python workspace: 94 tests pass, including real controlled-scan service acceptance, raw-stream preservation, orientation/crop/mixed-resolution geometry, reconciliation, visible-locality, manual typography, and inpainting thresholds.
- Linux engine: Ruff formatting and lint pass; `ty` passes.
- Web and contract: generated schemas are current; Ultracite and TypeScript pass; 28 Vitest tests pass.
- Independent readers: PyMuPDF, pikepdf, PDFium, QPDF, and Poppler pass the searchable and visible-edit outputs.

## Next boundary

Milestone 4 is active. It turns the editor's **Organize** rail into the everyday page/file toolbox, then adds content review, forms, security, and standards operations through the same contract. The next work starts with merge, split, extract, duplicate, reorder, rotate, delete, insert, crop, resize, page-box normalization, margins, deterministic batch names, and manifests.
