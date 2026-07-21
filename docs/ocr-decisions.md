# OCR Stack Decisions

Decision date: 2026-06-26.\
Last reviewed: 2026-07-20.

This document owns OCR-specific choices. The cross-engine product direction lives in [`architecture.md`](architecture.md) and [`../ROADMAP.md`](../ROADMAP.md).

This repo is a PDF workbench with a searchable-PDF lane. OCRmyPDF supplies its raster and PDF-writing stages, while RapidOCR provides local PP-OCR word boxes.

## Active Stack

1. RapidOCR 3.9+ is the single active searchable-PDF locator. The standalone pipeline defaults to its portable ONNX Runtime profile. The Linux service defaults to OpenVINO CPU. A measured Paddle 3.3 GPU profile is available for local or hosted acceleration. These runtime profiles belong to the same RapidOCR integration and are separate from the removed PaddleOCR/PaddleX application stack.

1. Surya is the retained local layout/content sidecar. It gives readable line/block layout and useful review overlays. Word-level PDF placement comes from RapidOCR.

1. Mistral OCR is retained for content extraction and reconciliation input. It is external/API-backed, lightweight in this repo, and feeds the reconciler without taking over box placement.

1. OCRmyPDF supplies page selection, rasterization, and OCR Form XObjects. The production writer grafts those text-only forms onto the original PDF without recompressing its encoded image streams.

1. Canonical JSONL owns page geometry and word boxes. Local manual corrections or optional Mistral/Sonnet review can change text without moving boxes; the corrected PDF is rebuilt from that artifact.

## Model Roles

- DET models detect text boxes.
- REC models recognize text inside detected boxes.

They are paired stages. English uses the PP-OCRv6 small detector and recognizer. Persian and Arabic keep the PP-OCRv6 detector and select the Arabic PP-OCRv5 mobile recognizer. Every result records the exact model-file hash and runtime version.

## Runtime Decision

The final benchmark used an Intel Core Ultra 9 285H, an NVIDIA GeForce RTX 5070 with 12 GB of VRAM, RapidOCR 3.9.1, and one worker. Times include preprocessing, inference, postprocessing, and PDF writing. The controlled English case has ground truth; every supported profile returned exact text with character error rate 0. The ten-page Persian scan lacks transcription ground truth, so the gate checks equal recognized text, geometry, searchable output, and source preservation rather than inventing an accuracy score.

| Runtime               | Controlled page | Ten Persian pages | Coverage and decision                                                                  |
| --------------------- | --------------: | ----------------: | -------------------------------------------------------------------------------------- |
| Paddle 3.3 GPU        |         1.106 s |           6.995 s | Fastest complete profile; optional accelerated Linux profile.                          |
| OpenVINO 2026.2 CPU   |         1.262 s |          13.201 s | Default Linux service profile; complete and geometry-equivalent to ONNX/Paddle.        |
| MNN 3.6 CPU           |         1.753 s |          19.147 s | Complete text, but slower than OpenVINO and emitted different word geometry. Rejected. |
| ONNX Runtime 1.27 CPU |         3.877 s |          32.111 s | Portable standalone default and comparison baseline.                                   |
| Torch 2.9             |         1.850 s |       Unsupported | English only; RapidOCR lacks the selected Arabic recognizer route for Torch.           |

All supported outputs preserved the original decoded image content, rendered page pixels, and raw encoded image streams. ONNX, OpenVINO, Paddle, and Torch emitted the same English geometry. ONNX, OpenVINO, and Paddle emitted the same Persian geometry. MNN's different geometry makes it a rejected candidate even though its text matched.

The RapidOCR 3.9.1 manifest lacks TensorRT model routes for the selected PP-OCRv6 detector/recognizer combinations. The engine therefore reports that profile as unsupported instead of substituting ONNX or Paddle. The complete report is [`../outputs/milestone-3/ocr-benchmark/report.json`](../outputs/milestone-3/ocr-benchmark/report.json).

## Browser OCR Decision

The private browser engine uses official PaddleOCR.js 0.4.2 with ONNX Runtime Web 1.24.3 in a dedicated worker. It advertises English searchable-PDF OCR after physical corpus qualification; Persian and Arabic remain Linux-engine capabilities until a browser model route produces the same canonical script and geometry evidence.

Fast/WASM is the default. Its PP-OCRv6 tiny detector and recognizer total 6,318,080 bytes. The explicitly selected Large/WASM profile uses the PP-OCRv6 small models and totals 31,211,520 bytes. Both profiles returned exact controlled text, and both correctly read the real scanned footer as `iii`. Large took 9.803 seconds on that page versus Fast's 3.857 seconds. These measurements support Fast as the default and leave Large as a targeted option for future hard-page evaluation.

PaddleOCR.js returns line polygons rather than word boxes. The browser retains one canonical placement unit per line and emits a `line_level_geometry` warning instead of fabricating word coordinates. The Linux OpenVINO route returned 93 word boxes for the same 13-line page. Browser output is therefore qualified for search and copy; word-level placement and selection recommend Linux.

WebGPU is experimental. Chrome exposed `navigator.gpu` in the test environment but returned no normal adapter. OCR through a forced software adapter remained unfinished after 50 seconds. The editor requires a real adapter during preflight and never substitutes WASM after an unavailable or failed WebGPU selection.

The measured browser recommendation limit is ten Fast or three Large scan pages on a normal device, and three Fast or one Large page on a device reporting fewer than four logical cores or less than 4 GiB of memory. A 300 DPI raster over 16 megapixels, insufficient storage, or a missing required browser feature also recommends Linux. A recommendation never switches engines or authorizes upload.

After the application shell, runtime, and selected model are cached, the production app can perform OCR offline. The server-down acceptance run completed in 3.748 seconds and produced the same output hash as the online Fast run. Full results and screenshots are in [the Milestone 5 evidence record](archive/milestones/milestone-5-browser-parity-and-on-device-limits-2026-07-20.md).

## Archived Or Removed

| Engine                              | Local Result                                                                                                                                                                 | Decision                                                                                                                                                             |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| PaddleOCR/PaddleX application stack | Slower than RapidOCR on the checked Persian fixtures. Its dependency chain also introduced `aistudio-sdk 0.3.8`, which is missing both license and source metadata.          | Removed from the environment and active code. RapidOCR's Paddle inference engine remains a separate benchmarked profile. Historical sidecar parsers remain.          |
| Chandra OCR 2                       | Good structured content on FSI/DLI pages, but geometry was coarse chunk/list/table blocks rather than usable line/word placement. It also required a large vLLM/model cache. | Removed from active code. Experiment evidence stays in [the archived OCR research record](archive/research/ocr-backend-experiments-2026-06.md) and commit `4fc0f99`. |
| dots.mocr                           | Interesting layout/content model, outside the chosen searchable-PDF locator path.                                                                                            | Removed from this repo's active plan.                                                                                                                                |
| PaddleOCR-VL / PP-StructureV3       | Useful research candidates for document structure, outside the active word-box backend set here.                                                                             | Keep as research notes only.                                                                                                                                         |

## Historical Fixture Evidence

| Fixture                |                Paddle |             RapidOCR | Result                                                    |
| ---------------------- | --------------------: | -------------------: | --------------------------------------------------------- |
| FSI Persian page 39    |    34 words / 18.106s |    82 words / 5.551s | RapidOCR gave the more useful word-level locator output.  |
| DLI Persian page 7     |    97 words / 14.985s |   109 words / 4.621s | RapidOCR was faster and more granular.                    |
| FSI Persian pages 1-10 | 1501 words / 163.820s | 1735 words / 39.894s | RapidOCR was much faster on the broader scanned baseline. |

## Current Recipe

```bash
uv run searchable-pdf-ocr pipeline input.pdf runs/input \
  --ocr-backend rapidocr \
  --language fas \
  --force-ocr \
  --review-bboxes \
  --preview-page 7
```

The CLI accepts an explicit `--rapidocr-engine` when a non-default measured profile is wanted. It checks the RapidOCR model manifest before work begins. Unsupported engine/language combinations fail with their missing route; they never silently fall back.

When placement or recognition is inadequate, record the corpus failure and add a benchmarked recognizer/model combination. Treat silent routing to another runtime or the removed PaddleX path as a failure.
