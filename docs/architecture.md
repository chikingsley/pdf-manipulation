# PDF Workbench architecture

Status: canonical product architecture\
Last reviewed: 2026-07-20

## Decision

Build one product with one UI, one versioned document-operation contract, and multiple execution profiles.

The product has two engine implementations:

1. The browser engine in `apps/web/src/engine/`, optimized for privacy, instant operations, and offline use.
1. The Python Linux engine, developed without browser or edge-runtime constraints and allowed to use the available CPU and NVIDIA GPU. Its facade lives in `packages/linux-engine/`; the OCR and earlier digital-edit capability modules live in `packages/pipeline/` and `packages/edit-pdf/`.

“Reference” describes the Linux engine's quality-baseline role. Engine implementations remain browser and Linux. Hosted execution is a deployment profile of that same Linux engine and retains the same document semantics. A Cloudflare Worker routes and coordinates work while Linux workers pull jobs from Cloudflare Queues on owned hardware or an external CPU/GPU host. Cloudflare Containers are excluded from the product architecture.

This keeps the frontend stable and makes quality differences measurable instead of letting browser, local, and hosted implementations silently drift.

## Execution profiles

| Profile          | Runtime                                                                    | Primary purpose                                                     | Current state                                                                                    |
| ---------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ |
| Linux local      | Python process or Linux container                                          | Reference quality, unrestricted profiling, local CPU/GPU benchmarks | Digital reflow, searchable OCR, visible scan repair, durable jobs, and page-operation foundation |
| Browser private  | PDFium WASM, dedicated workers, IndexedDB, PaddleOCR.js and ORT Web WASM   | No-upload editing, instant page tools, offline-capable OCR          | Direct editing, toolbox, bounded history/rendering, and offline English OCR qualified            |
| Linux hosted CPU | Linux service on an owned or external host; Cloudflare Queue pull consumer | Reliable remote jobs on devices that cannot finish locally          | Service contract exists; external pull-consumer transport remains deployment work                |
| Linux hosted GPU | Linux service API on an NVIDIA host, routed through the same control plane | Best OCR and measured accelerated profiles                          | Local Paddle GPU profile measured; remote runner remains architecture work                       |

CPU and GPU runners use the same external pull-consumer protocol. A deployment may attach one always-on machine, an autoscaled provider, or several consumers with different capability profiles. The queue message selects only a job and artifact manifest; each runner advertises its measured capabilities through the shared engine contract.

## System shape

```text
PDF Workbench UI
  -> capability and privacy router
       -> BrowserEngine
            -> implementation: apps/web/src/engine/
            -> PDFium WASM / pdf-lib
            -> PaddleOCR.js / ONNX Runtime Web in a dedicated OCR worker
       -> LinuxEngineClient (versioned HTTP/job protocol)
            -> local Linux service on loopback
                 -> PyMuPDF operation facade
                 -> OCR, digital-layout, and scan-repair capability modules
            -> Cloudflare Worker control plane
                 -> R2 document artifacts / D1 job metadata
                 -> Queue dispatch / optional Workflow lifecycle
                 -> external Linux CPU pull consumer
                 -> external Linux GPU pull consumer
```

The user chooses the execution policy:

- **Private:** browser only; never upload.
- **Local accelerated:** use the local Linux service and local GPU; document bytes stay on the local machine.
- **Hosted quality:** explicitly upload for the hosted Linux engine.
- **Auto recommendation:** calculate the preferred engine from measured limits and show the expected tradeoff. The user still chooses; the router never changes runtime or crosses the device boundary on its own.

The application must never upload a document merely because the browser backend lacks a capability.

The browser OCR default is the PP-OCRv6 Fast model on ONNX Runtime WebAssembly. Large remains an explicit option because it was slower without a text improvement on the measured pages. WebGPU is experimental and disabled unless a real adapter passes preflight; a failed WebGPU operation is reported as failed rather than retried through WASM. PaddleOCR.js currently returns line polygons, so Linux remains the reference when word-level OCR geometry matters.

Browser and Linux work are both jobs under the shared contract. A browser job runs in the page or a Web Worker; a Linux job runs through the same operation/result envelope in-process, through the CLI, or through HTTP. Local and hosted HTTP can share one TypeScript service client configured with different endpoints, but the execution location remains explicit in every capability response and artifact manifest. Consent applies before remote transfer; an explicitly configured loopback service remains local execution.

## Shared contract

The contract is capability-based rather than library-based. It needs:

- A versioned capability handshake with engine identity, engine/library/model versions, supported operations, acceleration providers, limits, and licenses.
- Stable document, page, text-run, line, paragraph, region, annotation, and job schemas.
- A deterministic operation envelope with source hash, operation parameters, requested quality policy, and expected output type.
- Progress events for upload, analysis, rasterization, detection, recognition, reconciliation, rendering, verification, and export.
- Cancellation, idempotency, retry, and structured warnings.
- An artifact manifest containing source/output hashes, timings, memory, engine versions, fallbacks, validation results, and visual/text metrics.
- The same corpus request and result schema for every backend.

The transport implements `GET /v1/capabilities`, document/session creation, inspection, rendering, text runs, job submission, progress events, cancellation, idempotency, and artifact retrieval. The in-process, CLI, and HTTP adapters all invoke the same durable `LinuxEngineService`.

The contract implementation lives in `packages/document-engine-contract/`. Zod is the TypeScript source of truth, and checked-in JSON Schema 2020-12 files make the same request, result, job, progress, capability, document, and artifact shapes available to Python and HTTP implementations.

Capability groups are logical protocol namespaces that can span implementation folders. For example, `page.*` groups structural operations and `text.*` groups extraction and replacement. An engine advertises atomic capabilities such as `page.move` or `text.replace`; the frontend talks only to the shared `DocumentEngine` adapter, which hides whether PDFium, PyMuPDF, QPDF, or a remote service performed the work.

## Engine modules

The engine is a facade over operation-specific components. Each capability uses the library with the strongest measured behavior for that operation.

### Document core

- Open, classify, inspect, render, save, and verify documents.
- Preserve original bytes until an operation requires mutation.
- Expose page objects, fonts, images, forms, annotations, signatures, metadata, bookmarks, encryption, and structural warnings.

### Structural page tools

- Merge, split, extract, duplicate, reorder, rotate, crop, resize, and delete.
- Prefer object-preserving transforms and retain digital pages as PDF objects.
- Compare candidate libraries primarily on preservation, compatibility, memory, and speed because visual quality should be identical for structural copies.

### Digital layout and editing

- Mutate existing text objects when possible.
- Infer text runs, lines, paragraphs, columns, and layout frames.
- Measure replacements with real font metrics and support fit, wrap, expand, and explicit-overflow policies.
- Preflight embedded font subsets and shape complex scripts.
- Embed exact or metrically compatible fallback fonts under an explicit policy.
- Treat outlined text as a separate reconstruction case.

### Scan and OCR

- Classify image-only, digital, and mixed pages independently.
- Produce canonical word boxes and text through interchangeable recognizers.
- Add a visually nondestructive searchable Unicode layer.
- Support optional reconciliation without changing geometry.
- Remove visible scan text through background sampling/inpainting, then match or reconstruct visible font, color, baseline, and spacing.

### Verification

- Validate syntax and reopen in independent readers.
- Compare extracted text, object counts, fonts, page boxes, and metadata.
- Render through independent engines and localize changed pixels.
- Record OCR accuracy, geometry, latency, peak memory, model load, and cost.

## Reference-first development policy

Implement difficult new behavior in the Linux engine first, backed by corpus tests and a stable operation schema. Then determine whether the browser can produce the same result with acceptable latency and memory.

Easy, already-understood structural tools may be implemented in both profiles in parallel. Server-first establishes the quality baseline while browser-qualified operations stay private and local.

The hosted profile reuses the Linux service, operation semantics, and test suite. A Worker coordinates those capabilities instead of reimplementing OCR, reflow, or PDF mutation.

## Acceleration policy

The current Linux reference machine has an NVIDIA GeForce RTX 5070 with 12 GB of VRAM, 16 CPU cores, and 93 GiB of RAM. It is suitable for establishing an unconstrained baseline.

Benchmark actual supported combinations rather than assuming a GPU backend wins:

- RapidOCR ONNX Runtime CPU.
- RapidOCR OpenVINO CPU.
- RapidOCR Paddle GPU on the measured Linux acceleration profile.
- RapidOCR MNN and Torch only as compatibility measurements; MNN changed geometry and Torch lacks the selected Arabic route.
- RapidOCR TensorRT only when its model manifest publishes both selected routes. The RapidOCR 3.9.1 manifest lacks TensorRT routes for this product's PP-OCRv6 combinations, so the current profile is explicitly unsupported.
- Browser WASM and WebGPU through an evaluated PP-OCR model/runtime combination.

OCR has dynamic input shapes and meaningful preprocessing/postprocessing costs. The product metric includes cold start, page rasterization, full-document throughput, memory, text accuracy, and box geometry alongside warm model latency.

## Cloudflare deployment profile

The owner-hosted dogfood profile runs the static Vite client and the Linux HTTP/job adapter in Docker on the reference machine. A same-origin web gateway proxies `/linux-engine/`, and the existing Cloudflare Tunnel publishes that loopback-only gateway at `pdf.peacockery.studio`. This direct profile is deliberately separate from the future multi-runner control plane: it proves the hosted product end to end without making Cloudflare Containers part of the architecture. It has no Access gate, while the frontend still requires explicit consent before using the remote Linux engine.

The current Vite application remains a static, local-first frontend. A future hosted path can add:

- A Worker for authentication, routing, capability discovery, signed artifact access, quotas, and abuse controls.
- R2 for encrypted source/output artifacts with an explicit configurable retention policy and user-triggered deletion. Local browser and loopback execution have no hosted-retention policy.
- D1 for owner-scoped document, job, quota, expiry, and result metadata.
- Queues with an HTTP pull consumer so a Python process outside Cloudflare can claim, acknowledge, or retry work only when it has capacity.
- Workflows where durable multi-step coordination or waiting for an external completion event adds value; simple jobs may use Queue state plus D1 without a Workflow.
- External CPU and GPU runners behind the same job contract when remote execution is enabled.

Large PDFs belong in object storage; Workflow state should carry references and small manifests rather than document bytes.

The deployment uses the Workers assets binding exclusively for the frontend and Worker static assets; Cloudflare Pages stays outside the architecture.

## Quality comparison contract

Every backend comparison must use the same source hash and operation request. Reports should include:

- Structural validity and independent reopen results across the required reader set.
- Output text, extraction order, and per-reader similarity where text exists.
- Object, font, page-box, source-stream, and metadata preservation evidence.
- Changed-pixel count, ratio, bounding box, and channel delta.
- OCR character/word error rate and word-box geometry where ground truth exists.
- Cold/warm latency by stage and by page.
- Peak host, WASM, GPU, and browser memory.
- Output size, model/download size, and hosted cost.
- Browser/platform compatibility and whether data left the device.

Parity requires the PDF plus measured structural, visual, textual, quality, and performance evidence. Known deltas must be visible in the corpus report and, when material, in the product UI.

## License boundary

Paid SDKs such as Apryse are out of scope. Production dependencies must pass an explicit license gate.

- Current project code is `AGPL-3.0-or-later`; the inherited pipeline is `MPL-2.0 OR AGPL-3.0-or-later`, with its original contributors and MPL provenance preserved through REUSE metadata.
- The browser JavaScript wrappers use MIT licenses. The bundled PDFium WASM also carries PDFium's BSD-3-Clause and Apache-2.0 notices. OCRmyPDF 17.7.0 identifies the embedded Occulta font itself as Apache-2.0.
- OCRmyPDF and pikepdf are MPL-2.0 dependencies, and RapidOCR uses Apache-2.0. The former PaddleOCR/PaddleX integration was removed because its dependency chain installed `aistudio-sdk 0.3.8`, whose wheel is missing license and source metadata. QPDF (Apache-2.0) remains a structural candidate.
- PyMuPDF/MuPDF 1.28.0 is approved for the open-source Linux and hosted-service path under AGPL-3.0. That choice retains MPL file notices and third-party attribution.
- `bun run licenses` enforces REUSE coverage, validates installed Python and JavaScript package licenses against an explicit allowlist, and verifies declared binary/font/model assets. `bun run licenses:report` emits dependency/asset JSON plus source SPDX under `outputs/licenses/`.

This engineering gate records exact versions, licenses, notices, and redistribution obligations before a component enters a shipped profile. Obtain appropriate legal review separately.

## Repository roles

- `apps/web/src/engine/`: browser-engine implementation; the rest of `apps/web/` is its product UI, browser workers, corpus runner, and deployment shell.
- `packages/document-engine-contract/`: backend-neutral adapter types plus generated JSON Schemas for capabilities, operations, jobs, progress, warnings, and artifacts.
- `packages/linux-engine/`: current Python facade and in-process, CLI, and HTTP/job adapters. It calls operation-specific components rather than absorbing every implementation into transport code.
- `packages/pipeline/`: active Linux OCR, searchable-layer, and ClearScan capability module; this becomes part of the Linux engine rather than an archive.
- `packages/edit-pdf/`: AGPL Linux digital-layout and reflow capability module called through the Linux service facade.
- `experiments/`: runnable prototypes and fixture generation only.
- `docs/ocr-decisions.md`: current OCR-specific decision record.
- `docs/archive/`: dated milestone, research, and experiment evidence.
- `ROADMAP.md`: active end-to-end product task.
- `CHANGELOG.md`: completed milestones and proof links.

## Current external references

- [Cloudflare Workers static assets](https://developers.cloudflare.com/workers/static-assets/)
- [Cloudflare Queues pull consumers](https://developers.cloudflare.com/queues/configuration/pull-consumers/)
- [Cloudflare Workflows](https://developers.cloudflare.com/workflows/)
- [PaddleOCR browser deployment](https://www.paddleocr.ai/latest/en/version3.x/inference_deployment/cross_platform/browser.html)
- [ONNX Runtime WebGPU](https://onnxruntime.ai/docs/tutorials/web/ep-webgpu.html)
- [RapidOCR inference engines](https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/how_to_use_infer_engine/)
- [PyMuPDF licensing](https://pymupdf.org/)
- [QPDF](https://github.com/qpdf/qpdf)
- [pikepdf](https://github.com/pikepdf/pikepdf)
