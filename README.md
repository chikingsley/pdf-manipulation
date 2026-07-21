# PDF Manipulation

A local-first PDF workbench with two implementations: an on-device browser engine and a Python Linux engine. The Linux engine is the unrestricted reference-quality implementation and can run on the user's machine or behind a hosted service. The product direction covers digital text editing, scan/OCR repair, and the ordinary PDF toolbox without a required paid SDK.

The existing OCR pipeline is built on OCRmyPDF's writer/raster pipeline, with local word-box OCR backends, review overlays, optional content sidecars, and text reconciliation.

The browser engine also includes qualified on-device English OCR through PaddleOCR.js and ONNX Runtime WebAssembly. It runs in a dedicated worker, caches integrity-pinned models, works offline after caching, and preserves scan pixels while appending searchable text. Browser line geometry and measured resource limits remain visible; Linux is recommended when real word boxes, Persian/Arabic, or reference-quality repair is required.

## Product direction

- [`ROADMAP.md`](ROADMAP.md): active end-to-end GitHub-style tasks, acceptance gates, and current milestone.
- [`docs/architecture.md`](docs/architecture.md): canonical engine boundaries, execution profiles, and deployment architecture.
- [`CHANGELOG.md`](CHANGELOG.md): completed capabilities, regressions, and links to their reproducible evidence.
- [`docs/ocr-decisions.md`](docs/ocr-decisions.md): current OCR-specific choices.
- [`docs/archive/`](docs/archive/): dated research, experiments, and milestone records.

## Repository layout

This repo contains the product UI plus a `uv` workspace for Linux processing:

- `apps/web/src/engine/`: the actual browser-engine implementation; `apps/web/` also contains the React/Vite UI around it.
- `packages/document-engine-contract/`: shared TypeScript adapter surface and generated JSON Schemas for engine capabilities, document operations, jobs, progress events, warnings, and artifacts.
- `packages/linux-engine/`: Python facade with one durable service plus in-process, CLI, and HTTP/job adapters. It exposes inspection, rendering, digital text reflow, scan classification and repair, the page/content toolbox, forms, encrypted-document handling, signed-revision safeguards, tagged-PDF repair, optional standards validation, and export.
- `packages/pipeline/`: `pdf-pipeline`: OCR → searchable PDF (`pdf_pipeline.ocr`, CLI `searchable-pdf-ocr`) and the faithful ClearScan text-layer rebuild (`pdf_pipeline.clearscan`, CLIs `clearscan-page` / `clearscan-build` / `clearscan-toc` / `clearscan-verify`). Recipes: `packages/pipeline/recipes.md`.
- `packages/edit-pdf/`: Linux digital-layout and reflow module using the approved open-source PyMuPDF/AGPL path.
- `experiments/`: runnable prototypes and deterministic fixture tools; historical logs live in `docs/archive/`.
- `runs/` and `outputs/`: generated OCR/editor results and proof artifacts.

The commands below run from the repo root via the shared `uv` workspace env. The rest of this README documents the OCR (step 1) CLI.

## Milestone 0 quickstart

Start the loopback Linux engine and the Vite frontend in separate terminals:

```bash
uv run pdf-linux-engine serve --host 127.0.0.1 --port 8766
bun run dev
```

The frontend offers browser, local Linux, and hosted Linux profiles. Local Linux accepts only a loopback endpoint. A hosted endpoint cannot receive PDF bytes until the user explicitly approves the upload.

## Self-hosted deployment

The production self-hosted profile runs the static browser application and the same Python Linux engine as two persistent Docker services. Only the web gateway binds to the host, on loopback port `8788`; the Linux engine remains private on the Compose network. The gateway serves the application, applies the cross-origin isolation headers required by PDFium/ONNX workers, and proxies `/linux-engine/` to the hosted-service adapter.

```bash
docker compose up --build --detach
curl --fail http://127.0.0.1:8788/
curl --fail http://127.0.0.1:8788/linux-engine/health
```

The current public dogfood deployment maps `https://pdf.peacockery.studio` through the existing Cloudflare Tunnel to `http://127.0.0.1:8788`. It has no Cloudflare Access login. Browser-private operations stay on the visitor's device; selecting Hosted Linux still requires explicit upload consent before PDF bytes are sent.

PDF/A and PDF/UA validation is advertised only when a veraPDF CLI is available on `PATH` or through `VERAPDF_PATH`. Validation is read-only. PDF/A conversion requires a separate explicit workflow because the measured conversion path can remove forms, signatures, and tags.

Run the same corpus operation against every enabled backend and write the comparison report under `outputs/corpus-audit/`:

```bash
bun run corpus
```

## Active Stack

- **PDF writer:** OCRmyPDF 17 creates text-only OCR Form XObjects. The production writer grafts them onto the original PDF without recompressing its encoded scan image streams.
- **Locator/recognizer:** RapidOCR 3.9+ runs explicit PP-OCR models and returns word boxes. The standalone CLI defaults to ONNX Runtime, the Linux service defaults to OpenVINO CPU, and an explicit measured Paddle GPU profile is available. Arabic-script requests retain the PP-OCRv6 detector and use the Arabic PP-OCRv5 mobile recognizer.
- **Removed integration:** The separate PaddleOCR/PaddleX application stack and its unresolved `aistudio-sdk` dependency are no longer installed or selectable. This is distinct from RapidOCR's licensed Paddle inference runtime. Historical results remain in `docs/archive/`.
- **Content sidecar:** Mistral OCR Markdown.
- **Layout review sidecar:** Surya `results.json` overlays through `review-surya`.
- **Correction pass:** Local JSONL correction or optional Superwhisper/Sonnet reconciliation changes canonical text while keeping box coordinates fixed.

No Tesseract path is used.

The project is `AGPL-3.0-or-later`. The inherited pipeline remains available under `MPL-2.0 OR AGPL-3.0-or-later`, preserving its MPL provenance instead of pretending it was newly authored. Third-party libraries, models, and assets keep their own licenses. Run `bun run licenses` for the REUSE source check plus the installed dependency and binary-asset gate; see [`licenses/README.md`](licenses/README.md) for the generated inventories and override policy.

## Model Roles

DET and REC models are different pieces of an OCR pipeline:

- **DET** means text detection. It finds text regions or line boxes on the page.
- **REC** means text recognition. It reads the cropped text image and returns characters.

They are paired stages with different jobs. For example, `PP-OCRv6_medium_det_onnx` finds text areas, while `arabic_PP-OCRv5_mobile_rec_onnx` reads Arabic-script text inside those areas. A better detector can find cleaner boxes; a better recognizer can read text better inside a box. Bad output can come from either side.

RapidOCR also uses detector/recognizer models internally. In this repo, “RapidOCR ONNX” means the RapidOCR runtime plus its ONNX detector/recognizer model set.

## One-Shot Searchable PDF

Run the whole workflow into one output directory:

```bash
uv run searchable-pdf-ocr pipeline input.pdf runs/input \
  --ocr-backend rapidocr \
  --pages 1-10
```

The pipeline writes:

- `searchable/input.searchable.pdf`
- `searchable/input.words.jsonl`
- optional `review-bboxes/input.words.bboxes.pdf`
- optional `review-bboxes/previews/input.words.bboxes-0001.png`
- `sidecars/input/input.mistral.md`
- `input.pipeline.json`
- `final/input-OCR.pdf`

When `SUPERWHISPER_API_KEY` is available, the pipeline can run reconciliation and rebuild:

- `reconcile/input.corrected.words.jsonl`
- `rebuild/input.corrected.searchable.pdf`

Use `--reconcile` to require reconciliation, `--no-reconcile` to skip it, and `--no-rebuild` to keep corrected JSONL without regenerating the PDF. `--env-file` is passed to Mistral and can also supply `SUPERWHISPER_API_KEY`.

The `final` PDF copies the best generated PDF for quick review: the corrected rebuild when reconciliation runs, otherwise the first searchable PDF. Use `--final-suffix -OCR` or `--final-pdf /path/to/output-OCR.pdf` to control that review copy.

Use `--font-file /home/simon/.local/share/fonts/NotoNaskhArabic.ttf` when rebuilding Persian or Arabic text layers.

## Important Options

```bash
--ocr-backend rapidocr
--language eng
--language ara
--pages 1-10
--jobs 2
--force-ocr
--skip-text
--deskew
--rotate-pages
--words-jsonl runs/doc.words.jsonl
```

`--force-ocr` tells OCRmyPDF to rasterize and OCR pages even if the source PDF already has a text layer. Use it for scanned PDFs, bad existing OCR, or tests where you want the chosen backend to produce fresh boxes. Avoid it when the existing text layer is already good and you only need PDF optimization.

`--skip-text` is the opposite: skip pages that already have text.

## Persian/Farsi Recipe

RapidOCR is the default first pass:

```bash
uv run searchable-pdf-ocr pipeline input.pdf runs/input-fa \
  --ocr-backend rapidocr \
  --language fas \
  --force-ocr \
  --review-bboxes \
  --preview-page 7
```

Arabic-script requests select the configured RapidOCR recognizer automatically:

```bash
uv run searchable-pdf-ocr pipeline input.pdf runs/input-fa-rapidocr \
  --ocr-backend rapidocr \
  --language fas \
  --force-ocr
```

The current Arabic-script model pairing is:

- Detector: PP-OCRv6 small
- Recognizer: Arabic PP-OCRv5 mobile
- Standalone CLI default: ONNX Runtime
- Linux service default: OpenVINO CPU

## Review Commands

Render word-box placement directly on the PDF:

```bash
uv run searchable-pdf-ocr review-bboxes input.pdf \
  --words-jsonl runs/input-fa/rapidocr/words.jsonl \
  --out runs/input-fa/review-bboxes/rapidocr.bboxes.pdf \
  --pages 7 \
  --labels \
  --preview-page 7
```

Run the backend report and review artifacts in one folder:

```bash
uv run searchable-pdf-ocr compare-backends input.pdf runs/input-fa/compare-page7 \
  --language fas \
  --force-ocr \
  --jobs 1 \
  --pages 7 \
  --preview-page 7
```

`compare-backends` writes one backend folder per engine, review bbox PDFs, optional preview PNGs, and a `*.compare.json` manifest with page/line/word counts, Arabic-script counts, per-page stats, and elapsed time.

## Sidecars

Mistral OCR creates Markdown content for review and reconciliation:

```bash
uv run searchable-pdf-ocr mistral-ocr input.pdf \
  --out-dir runs/sidecars
```

`MISTRAL_API_KEY` is read from the process environment first, then from `/home/simon/github/pimsleur-hub/.env.local`. Use `--env-file` to point at a different file.

Surya is retained as a local layout/content review sidecar. The automatic pipeline currently uses Mistral for content sidecars; run Surya separately, then use this repo to draw its boxes on the source PDF:

```bash
uv run searchable-pdf-ocr review-surya input.pdf runs/surya/results.json \
  --out runs/surya/review-bboxes/input.surya.bboxes.pdf \
  --pages 7 \
  --labels \
  --preview-page 7
```

When Surya was run on a selected page, its `results.json` page numbers are local to that run. Use `--page-base` and `--page-offset` to map those boxes back to the original PDF:

```bash
uv run searchable-pdf-ocr review-surya input.pdf runs/surya/results.json \
  --document-key "Units 01-05 Listening" \
  --page-base 1 \
  --page-offset 6 \
  --out runs/surya/review-bboxes/page-7.surya.bboxes.pdf \
  --pages 7 \
  --preview-page 7
```

PaddleOCR/PaddleX, Chandra, and dots.mocr experiments are archived in [the June 2026 OCR research record](docs/archive/research/ocr-backend-experiments-2026-06.md). Active code uses RapidOCR, Surya review, Mistral, and OCRmyPDF.

## Reconcile

Use Sonnet through the local Superwhisper API to correct OCR word text against one or more sidecars:

```bash
SUPERWHISPER_API_KEY=... uv run searchable-pdf-ocr reconcile \
  --words-jsonl runs/input.words.jsonl \
  --sidecar runs/sidecars/input/input.mistral.md \
  --out runs/input.corrected.words.jsonl
```

The reconciler keeps `word_id` and `bbox` fixed. It only writes `corrected_text`.

## Rebuild From Corrected Words

```bash
uv run searchable-pdf-ocr rebuild input.pdf \
  --words-jsonl runs/input.corrected.words.jsonl \
  --out output.corrected.searchable.pdf
```

Normal production should prefer the OCRmyPDF one-shot renderer. `rebuild` exists so corrected OCR data can be regenerated without running OCR again.

## Architecture

```text
PDF
  -> OCRmyPDF raster page
  -> selected word-box backend
       -> RapidOCR return_word_box=True
  -> PAGE/LINE/WORD OcrElement tree
  -> text-only OCR Form XObjects grafted onto the original PDF
  -> optional word JSONL
  -> optional sidecar content
       -> Mistral OCR Markdown
       -> Surya block/layout JSON review overlays
  -> optional LLM reconciliation
  -> optional corrected rebuild
```

## Runtime Notes

The CLI bypasses OCRmyPDF's built-in Tesseract binary probe while keeping OCRmyPDF's page-selection and raster stages. `--rapidocr-engine` selects only an explicitly supported RapidOCR model/runtime route. Unsupported routes stop before work begins; the engine never silently substitutes another runtime.

The one-shot OCRmyPDF path is validated on scanned/image PDFs. Vector-only synthetic PDFs currently hit an OCRmyPDF 17 zero-DPI renderer edge case in the modern `generate_ocr()` path; for those, use `rebuild` from generated word JSONL or rasterize first.

ONNX Runtime CPU, OpenVINO CPU, Paddle GPU, MNN, and Torch profiles have complete-document measurements in [`outputs/milestone-3/ocr-benchmark/report.json`](outputs/milestone-3/ocr-benchmark/report.json). Paddle GPU was fastest across the complete English and Persian cases. OpenVINO is the Linux service default because it is complete, CPU-only, and geometry-equivalent to ONNX and Paddle. RapidOCR 3.9.1 publishes no TensorRT route for the selected PP-OCRv6 model combinations, so TensorRT is reported as unsupported.

## Development

```bash
uv lock
uv run ruff format .
uv run ruff check .
uv run ty check
uv run pytest
uv run vulture packages/pipeline/src packages/edit-pdf/src --min-confidence 80
uv run dslop README.md AGENTS.md docs packages
uv run mdformat --check README.md AGENTS.md docs packages
```
