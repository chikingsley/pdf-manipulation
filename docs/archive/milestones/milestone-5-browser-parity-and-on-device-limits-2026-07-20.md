# Milestone 5: browser parity and on-device limits

Date: 2026-07-20\
Status: passed with explicit geometry and WebGPU limits

## Outcome

The browser can now turn an English image-only PDF into a searchable PDF entirely on-device and offline. PDF rendering and OCR run in dedicated workers, the UI remains responsive, model files are integrity-checked and user-manageable, and the exported PDF retains every source pixel at 300 DPI.

The default is the PP-OCRv6 Fast model on ONNX Runtime WebAssembly. The measured Large model stays available as an explicit choice; it was slower and returned the same text on both acceptance pages. WebGPU remains experimental: the available Chrome environment exposed the API but no hardware adapter, and an operation through a forced software adapter remained unfinished after 50 seconds. The editor reports that result instead of silently changing to WebAssembly.

The material quality delta is geometry. PaddleOCR.js 0.4.2 returns line polygons, so the browser preserves each line as one placement unit. The Linux reference returned 93 real word boxes on the 13-line page. Browser output is qualified for search and copy; Linux is recommended when word-level selection or placement is required.

Machine-readable results: [`report.json`](../../../outputs/milestone-5/browser-ocr/report.json)

## Product behavior

- PDFium rendering and PaddleOCR inference run in separate workers.
- Render requests are scheduled, page thumbnails are lazy, and render results use a bounded cache.
- Undo/redo uses a 32-entry, 512 MiB bounded operation history with IndexedDB spillover instead of an unbounded in-memory snapshot list.
- The OCR panel exposes Fast/Large and WASM/WebGPU as explicit choices.
- The device preflight checks workers, image decoding, WASM SIMD, WebGPU adapter availability, cross-origin isolation, storage, cores, and reported memory.
- Model archives are pinned by URL, version, byte size, and SHA-256. Users can store or clear each profile.
- The application recommends Linux when the selected model, page count, raster size, storage, or runtime exceeds a measured browser boundary. Engine selection and upload remain user choices.
- The production application is installable. After the application, runtime, and chosen model are cached, OCR works without the server.

## Physical acceptance runs

### Controlled scan

Source SHA-256: `05b133d0e4a802bb3886e7db819d38c983f22d3e1c138ec023f49aa5b586abd9`

Expected and extracted text:

```text
CLEARSCAN EDIT TEST 2026
The edit target is the final digit.
```

| Profile        | Full browser wall time | OCR stages | Placement units | Text  | 300 DPI changed pixels |
| -------------- | ---------------------: | ---------: | --------------: | ----- | ---------------------: |
| Browser Fast   |                4.014 s |    2.769 s |               2 | Exact |          0 / 8,415,000 |
| Browser Large  |               11.992 s |    6.530 s |               2 | Exact |          0 / 8,415,000 |
| Linux OpenVINO |                    n/a |    0.476 s |              11 | Exact |                    n/a |

The browser exports reopened through QPDF, and Poppler extracted the expected text. Fast and Large both append a searchable layer without repainting the scan.

### Real English scan

The fixture is page 3 of the DLI Persian listening course overview, converted into a one-page image-only PDF. The printed footer is visibly `iii`.

![Real scanned source](../../../outputs/milestone-5/browser-ocr/real-english-scan/source-page-3.png)

| Profile        | Full browser wall time | OCR stages | Placement units | Footer | 300 DPI changed pixels |
| -------------- | ---------------------: | ---------: | --------------: | ------ | ---------------------: |
| Browser Fast   |                3.857 s |    3.004 s |              13 | `iii`  |          0 / 8,332,288 |
| Browser Large  |                9.803 s |    8.665 s |              13 | `iii`  |          0 / 8,332,288 |
| Linux OpenVINO |                    n/a |    1.626 s |              93 | `ii`   |                    n/a |

Both browser profiles read the visible footer correctly. The Linux reference made a one-character error there, while providing much better placement geometry. This is why the product reports text and geometry separately instead of treating one engine as universally superior.

![Large-model searchable export in the editor](../../../outputs/milestone-5/browser-ocr/real-english-scan/small-wasm-success.png)

## Offline proof

The production app, PDFium worker/WASM files, OCR worker, ONNX Runtime WASM files, and Fast model were loaded online once. The preview server was then stopped and a fresh navigation was served only from the service worker cache. A deliberately uncached request failed with `Failed to fetch`, proving the server was unavailable. The same cached app completed OCR in 3.748 seconds and exported the exact same PDF bytes as the prior Fast run.

![Searchable PDF completed with the server stopped](../../../outputs/milestone-5/browser-ocr/offline-searchable-success.png)

## Resource policy

The current measured recommendation limits are conservative product limits. They sit below the technical maximums:

| Device profile |     Fast |   Large |
| -------------- | -------: | ------: |
| Normal         | 10 pages | 3 pages |
| Constrained    |  3 pages |  1 page |

A constrained device reports fewer than four logical cores or less than 4 GiB of device memory. Any 300 DPI page over 16 megapixels, insufficient model storage, unavailable selected runtime, or missing required worker/SIMD feature also triggers a Linux recommendation.

The browser still waits for the user's choice. A recommendation never authorizes an upload.

The Fast model pair is 6,318,080 bytes. The Large pair is 31,211,520 bytes. A post-operation `measureUserAgentSpecificMemory()` sample on the real Fast run reported 34,246,094 bytes, of which 31,156,753 bytes were JavaScript. The sample records post-run memory only; peak memory remains unmeasured. A raw US Letter RGBA raster at 300 DPI is approximately 33.7 MB by itself.

## Regressions caught

### Nested-worker threading hang

Cross-origin isolation made ONNX Runtime threading available, but setting four threads inside the dedicated OCR worker caused the real operation to hang for more than 30 seconds. The worker is now deliberately pinned to one ONNX Runtime thread. A regression test asserts the fixed setting and the absence of runtime substitution.

### WebGPU requires adapter proof

`navigator.gpu` existed even though `requestAdapter()` returned `null`. The device preflight now requires an actual adapter before enabling the control. OCR through a forced software adapter remained unfinished after 50 seconds. It is recorded as rejected evidence rather than a fallback path.

### Insecure model-cache controls

Cache Storage was unavailable on the non-secure IP origin. The editor now disables the store action and says it is unavailable instead of showing an unsupported control.

## Verification

- 64 browser tests across 17 files passed.
- 125 Python tests passed.
- Ruff format and lint passed across 91 Python files.
- `ty check` passed.
- REUSE covered 318 of 318 files; 86 Python packages, 222 JavaScript packages, and seven declared assets passed the license inventory with no violations.
- Locked Python and Bun vulnerability audits reported no known vulnerabilities.
- The production Vite build passed.

The tests include focused regressions for bounded history, render scheduling, model integrity, device preflight, explicit runtime selection, single-threaded OCR worker settings, recommendation thresholds, and the rule that failed or unavailable WebGPU is never replaced silently.

## Remaining boundary

Hardware WebGPU remains unqualified because the available Chrome/Kasm environment supplied no hardware adapter. It should be measured on a real adapter; the UI continues to label it experimental. Persian browser OCR also remains unadvertised: the browser model set measured here is English-only, while the Linux engine retains the canonical Arabic-script word-box route.
