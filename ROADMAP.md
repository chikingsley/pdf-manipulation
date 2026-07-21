# PDF Workbench end-state roadmap

Status: active product task\
Current milestone: 6, hosted CPU/GPU service\
Architecture: [`docs/architecture.md`](docs/architecture.md)\
Completed work: [`CHANGELOG.md`](CHANGELOG.md)

## Goal

Build a genuinely self-hostable PDF workbench that can inspect, edit, repair, rearrange, and export ordinary digital and scanned PDFs without a paid PDF SDK. The same frontend must support private browser execution and an explicitly selected local or hosted Linux engine.

## Definition of done

- A user can drop in a digital, scanned, or mixed PDF and receive a truthful per-page capability analysis.
- Ordinary text can be edited as lines and paragraphs with controlled reflow, font-subset handling, collision detection, and explicit fallbacks.
- Scans can become searchable and can receive visually credible visible-text repairs through inpainting and font matching.
- Page organization, merge/split/crop, annotations, forms, metadata, bookmarks, redaction, encryption, and signature warnings are product features rather than disconnected scripts.
- The browser can perform every operation that meets its quality and resource bar without uploading the file.
- The Python Linux engine supplies the reference-quality implementation and is reused by local accelerated and hosted profiles. The two implementation types remain browser and Linux; “reference” describes the Linux quality role.
- Cross-engine reports quantify correctness, visual fidelity, OCR quality, latency, memory, output size, and cost on the same corpus.
- No document leaves the device without explicit user consent.
- Production dependencies pass security, provenance, and license gates without a required paid SDK.

## Working rule

Build hard capabilities against the unrestricted Linux engine first. Freeze their request/result contracts and corpus expectations, then implement or port the browser path. Deploy the same Linux service contract and document semantics for hosted work.

## Milestone 0: Unify the engine contract and corpus

- [x] Approve PyMuPDF for the open-source Linux engine path under its AGPL terms; retain release-profile source-offer and notice packaging as a release gate.
- [x] Adopt `AGPL-3.0-or-later`, preserve inherited MPL provenance, and add automated REUSE, dependency-license, and binary/model-asset gates.
- [x] Remove the PaddleX/`aistudio-sdk` integration and its optional profile; use RapidOCR 3.9+ with explicit PP-OCRv6 ONNX Runtime models as the active word-box backend.
- [x] Define versioned schemas for documents, pages, objects, text runs, lines, paragraphs, regions, operations, jobs, progress events, warnings, and artifact manifests.
- [x] Define a capability handshake covering operations, limits, acceleration, models, library versions, licenses, and engine identity.
- [x] Extract the browser `DocumentEngine` surface into a backend-neutral contract package without coupling it to React or PDFium pointers.
- [x] Create `packages/linux-engine/` with one Python service layer and in-process, CLI, and HTTP/job adapters.
- [x] Keep the browser implementation in `apps/web/src/engine/` and add local-Linux and hosted-Linux service adapters behind one frontend engine selector.
- [x] Require explicit consent only before a remote upload; connecting to a loopback Linux service is local execution and must remain distinguishable from hosted execution.
- [x] Rename the archived Franklin Gothic corpus case to `legacy-word-resume`.
- [x] Add the current Pandoc/WeasyPrint Liberation Sans resume as the canonical modern-resume case.
- [x] Make one corpus runner execute the same operation request against every enabled backend and emit a comparable report.
- [x] Add source/output hashes and exact engine/model/library versions to every corpus result.

Acceptance gate: the UI can discover browser and local-service capabilities, perform the same controlled digital edit through either adapter, and generate a single comparison report without backend-specific test logic.

Gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-0-engine-contract-and-corpus-2026-07-20.md`](docs/archive/milestones/milestone-0-engine-contract-and-corpus-2026-07-20.md).

## Milestone 1: Linux document engine

- [x] Build an operation-by-operation library matrix instead of selecting one universal PDF library.
- [x] Benchmark the PDFium Linux build, QPDF/pikepdf, the current PyMuPDF prototype, and other permissive candidates for the specific operations they claim to support.
- [x] Record license, maintenance, platform, preservation, malformed-file, encrypted-file, memory, and speed results for each candidate.
- [x] Implement source-byte preservation and copy-on-write mutation.
- [x] Implement document/page inspection with fonts, images, forms, annotations, bookmarks, page boxes, encryption, signatures, tags, and producer metadata.
- [x] Implement independent render, text extraction, syntax validation, and reopen verification hooks.
- [x] Implement durable jobs with per-stage/page progress, cancellation, idempotency, and structured errors.
- [x] Add local CPU/GPU capability detection and reproducible engine/model caches.
- [x] Package the engine as a Linux container and a direct local command without duplicating business logic.
- [x] Keep generated PDFs, JSONL, screenshots, timings, and manifests under `runs/` or `outputs/`.

Acceptance gate: one Linux command/service can inspect, render, mutate, verify, and report on every required corpus document with no UI dependency.

Gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-1-linux-document-engine-2026-07-20.md`](docs/archive/milestones/milestone-1-linux-document-engine-2026-07-20.md).

## Milestone 2: Digital text editing and reflow

- [x] Build stable text-object traversal across page objects and nested forms.
- [x] Infer text runs, baselines, lines, paragraphs, columns, lists, and layout frames with confidence scores.
- [x] Detect text represented as outlines and route it to reconstruction rather than claiming it is directly editable.
- [x] Measure replacements using embedded font metrics and complex-script shaping.
- [x] Implement exact in-object replacement when the new text fits.
- [x] Implement explicit fit policies: preserve size, adjust tracking, reduce size, wrap in frame, expand frame, and allow warned overflow.
- [x] Move downstream text only inside a detected layout dependency graph; reject ambiguous flow and downstream structural objects until object movement is available in Milestone 4.
- [x] Preserve alignment constraints such as right-aligned dates, centered titles, columns, and bullet indentation.
- [x] Preflight every replacement against the embedded font subset.
- [x] Embed a full exact font when available and permitted.
- [x] Define metrically compatible Liberation/Noto fallback and mixed-font-run behavior when exact glyphs are unavailable.
- [x] Support ligatures, kerning, bidirectional text, Arabic shaping, and combining marks; detect vertical and rotated text and route those cases to reconstruction.
- [x] Confine visual changes to the edited layout region and emit a reproducible pixel-delta report.
- [x] Expose the fit policy through the shared Linux adapter and editor while retaining undo, redo, and export.

Acceptance gate: a long job-title edit in the current resume wraps without colliding with the right-aligned date or following bullets, preserves Liberation Sans or reports an explicit fallback, reopens correctly, and changes only the expected layout region.

Gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-2-digital-text-reflow-2026-07-20.md`](docs/archive/milestones/milestone-2-digital-text-reflow-2026-07-20.md).

## Milestone 3: Scan OCR, searchable layers, and visible repair

- [x] Classify digital, scanned, and mixed pages independently with confidence and explain the detected evidence.
- [x] Standardize canonical OCR word/line/page artifacts so recognizers can be swapped without changing the PDF writer.
- [x] Benchmark RapidOCR ONNX Runtime CPU and OpenVINO CPU on the full corpus.
- [x] Benchmark RapidOCR Paddle GPU and TensorRT only for model combinations the runtime supports.
- [x] Benchmark alternative RapidOCR engine/model combinations only where the selected detector and recognizer explicitly support them.
- [x] Measure complete cold/warm page and document latency, including preprocessing, inference, postprocessing, and PDF writing.
- [x] Preserve word-box geometry while allowing text reconciliation to update only canonical text.
- [x] Keep Mistral/Sonnet review optional and add a fully local correction path for the self-hosted product.
- [x] Add deskew, orientation, crop-box, rotated-page, mixed-resolution, and malformed-box tests.
- [x] Preserve original scan content bytes while appending searchable Unicode overlays.
- [x] Add background sampling for plain scan patches.
- [x] Add classical inpainting for paper texture, rules, gradients, stamps, and simple nonuniform backgrounds.
- [x] Evaluate a local vision inpainting model only where classical repair fails the documented visual thresholds.
- [x] Estimate visible font family class, weight, slant, size, spacing, color, and baseline; expose manual correction when confidence is low.
- [x] Define scan-edit behavior for cursive and historical type where no installed font can reproduce the source.
- [x] Verify search/copy order in PDFium, Poppler, and an independent Linux reader.

Acceptance gate: dropping a representative scan can automatically produce a pixel-preserving searchable PDF and a visible replacement whose background and type treatment pass documented visual thresholds.

Gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-3-scan-ocr-visible-repair-2026-07-20.md`](docs/archive/milestones/milestone-3-scan-ocr-visible-repair-2026-07-20.md).

## Milestone 4: Complete PDF toolbox

### Page and file operations

- [x] Merge multiple PDFs without rasterization.
- [x] Split by ranges, selected pages, bookmarks, file size, and blank-page rules.
- [x] Extract, duplicate, reorder, rotate, delete, and insert pages.
- [x] Crop, resize, normalize page boxes, and add margins.
- [x] Compare structural-tool candidates on source preservation, malformed-file behavior, peak memory, throughput, and output size.
- [x] Add batch operations with deterministic naming and manifests.

Page/file gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-4-page-and-file-operations-2026-07-20.md`](docs/archive/milestones/milestone-4-page-and-file-operations-2026-07-20.md).

### Content and review

- [x] Add text highlight, underline, strikeout, free text, shapes, stamps, links, comments, and attachment annotations.
- [x] Add image insertion, replacement, movement, scaling, rotation, and deletion.
- [x] Add bookmarks/outlines, metadata, headers/footers, page numbers, and watermarks.
- [x] Add true redaction with independent verification that removed content cannot be recovered.
- [x] Add comparison mode for visual and textual document diffs.

Content/review gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-4-content-and-review-2026-07-20.md`](docs/archive/milestones/milestone-4-content-and-review-2026-07-20.md).

### Forms, security, and standards

- [x] Fill and edit AcroForm fields.
- [x] Detect XFA and clearly report unsupported behavior.
- [x] Create and flatten form fields under explicit user control.
- [x] Open and save password-protected documents with safe credential handling.
- [x] Remove password encryption from an authenticated PDF and independently verify the exported copy opens without a password.
- [x] Detect digital signatures before mutation and explain that content edits invalidate existing signatures.
- [x] Preserve signatures on operations that can do so, and never claim validity without verification.
- [x] Inspect and repair tagged-PDF reading order and accessibility metadata.
- [x] Evaluate PDF/A conversion and validation as an optional profile.
- [x] Treat signing itself as a separate security milestone rather than a casual canvas feature.

Acceptance gate: the product covers the expected everyday toolbox without using a different UI or flattening digital pages to images.

Forms/security/standards gate passed 2026-07-20. Evidence: [`docs/archive/milestones/milestone-4-forms-security-and-standards-2026-07-20.md`](docs/archive/milestones/milestone-4-forms-security-and-standards-2026-07-20.md).

## Milestone 5: Browser parity and on-device limits

- [x] Move PDF and OCR work off the UI thread into dedicated workers.
- [x] Replace unbounded full-PDF undo snapshots with operation history, byte caps, checkpoints, and IndexedDB spillover.
- [x] Add page virtualization, thumbnail scheduling, lazy object inspection, and bounded render caches.
- [x] Integrate official PaddleOCR.js as one browser OCR candidate.
- [x] Integrate ONNX Runtime Web WASM and expose WebGPU only where an actual adapter passes preflight.
- [x] Cache model artifacts with versions, integrity hashes, and user-visible disk controls.
- [x] Feature-detect WebGPU, cross-origin isolation, threading, memory, storage, and device constraints before starting work.
- [x] Reject unavailable or failed WebGPU without silently substituting WASM; keep result schemas unchanged.
- [x] Publish browser-versus-reference OCR accuracy, geometry, latency, memory, model-size, and compatibility results.
- [x] Define document and page thresholds at which the browser recommends the local or hosted engine and requires explicit user choice before switching.
- [x] Make the application installable/offline after required assets and selected models are cached.

Acceptance gate: every browser-advertised capability passes the same corpus contract, stays responsive, respects memory limits, and reports any quality delta from the Linux reference implementation.

Gate passed 2026-07-20. Hardware WebGPU and browser Persian OCR remain explicitly unadvertised. Evidence: [`docs/archive/milestones/milestone-5-browser-parity-and-on-device-limits-2026-07-20.md`](docs/archive/milestones/milestone-5-browser-parity-and-on-device-limits-2026-07-20.md).

## Milestone 6: Hosted CPU/GPU service

- [ ] Reuse the Linux service contract and operation semantics in external CPU/GPU Queue pull consumers, with Cloudflare Containers excluded.
- [x] Keep the Vite/Worker static frontend deployment independently usable without an account or upload.
- [x] Add a Worker control plane for authentication, capability discovery, quotas, signed URLs, routing, and abuse protection.
- [ ] Replace the rejected Cloudflare Container dispatch prototype with a Cloudflare Queue producer and authenticated HTTP pull-consumer adapter for the Python Linux engine.
- [ ] Store encrypted source/output artifacts in R2 with explicit configurable retention and user-triggered deletion.
- [ ] Coordinate durable page jobs, retries, and progress through Workflows while keeping large binaries out of Workflow state.
- [ ] Pilot the Linux CPU worker on an owned or external host and measure startup, queue latency, throughput, memory, disk, and total job cost.
- [ ] Connect the same job protocol to a GPU runner for OCR/inpainting profiles where measurements prove a material benefit.
- [ ] Add resumable uploads, cancellation, partial failures, backpressure, and deterministic cleanup.
- [ ] Add server-side malware/content guards and decompression-bomb limits before parsing untrusted documents.
- [ ] Make execution location, retention, estimated time, and estimated cost clear before upload.
- [ ] Compare hosted CPU, hosted GPU, local GPU, and browser outputs on identical requests.

Acceptance gate: the same UI can explicitly run a job privately, on the local reference service, or remotely and receive a comparable manifest and result.

Implementation checkpoint recorded 2026-07-20. The real network-disabled Linux image passed digital edit and offline OCR jobs. The Cloudflare Container prototype is rejected as a deployment target; its image proof remains useful while dispatch moves to Queues and external Linux workers. Remote R2, Queue, Workflow, cost, malware, GPU, and cross-engine gates remain open. Evidence: [`docs/archive/milestones/milestone-6-hosted-service-checkpoint-2026-07-20.md`](docs/archive/milestones/milestone-6-hosted-service-checkpoint-2026-07-20.md).

## Milestone 7: Corpus and quality system

- [ ] Add producers from Microsoft Word, LibreOffice, Pandoc/WeasyPrint, browser print, LaTeX, design tools, scanners, mobile cameras, and major PDF libraries.
- [ ] Add permissibly redistributable Latin, Cyrillic, Persian/Arabic, CJK, bidirectional, vertical, and combining-mark fixtures.
- [ ] Add embedded full fonts, subset fonts, missing fonts, Type 3 fonts, outlined text, nested forms, transparency, clipping, and unusual transforms.
- [ ] Add image-only, mixed, rotated, deskewed, noisy, faded, textured, handwritten, and photographed scans.
- [ ] Add encrypted, signed, tagged, malformed, truncated, incremental-update, linearized, portfolio, and very large documents.
- [ ] Maintain private real-document cases as optional local fixtures and public deterministic equivalents in the repository.
- [ ] Produce machine-readable and human-readable cross-engine reports.
- [ ] Localize visual differences to regions and attach before/after/diff images.
- [ ] Establish per-operation correctness and performance budgets.
- [ ] Fail CI when a previously supported engine/corpus capability regresses.

Acceptance gate: product claims are backed by reproducible corpus evidence rather than a handful of hand-selected PDFs.

## Milestone 8: Product experience and launch hardening

- [x] Replace the generic landing hero with direct Edit, Merge, and Unlock tasks, and support drag-to-reorder page previews after merge.
- [ ] Show analysis, classification evidence, engine choice, progress stages, warnings, and fallbacks in plain language.
- [ ] Add multi-selection, find/replace, and measured text style controls on top of the shared layout model.
- [ ] Add keyboard-first selection/editing, accessible controls, focus management, screen-reader labels, and high-contrast behavior.
- [ ] Add bounded undo/redo, autosave recovery, crash recovery, and explicit source/output version handling.
- [ ] Add mobile/touch page organization and scan-repair workflows.
- [x] Add dependency vulnerability audits for Bun and locked Python packages.
- [x] Upgrade Pillow to 12.3.0 and lock setuptools 83.0.0 before exposing a Python service.
- [ ] Generate an SBOM and bundled third-party notices for every deployment profile.
- [ ] Add fuzzing, malformed-input isolation, resource limits, and parser sandbox evaluation.
- [ ] Add observability that records engine/job performance without recording document content by default.
- [ ] Document privacy, retention, deletion, self-hosting, and recovery behavior.
- [ ] Run load, cold-start, concurrency, large-document, browser-memory, and cost tests against release candidates.
- [ ] Promote the explicitly approved open dogfood deployment to a supported public launch only after corpus, license, security, retention, and rollback gates pass.

Acceptance gate: a public user can understand where processing occurs, recover from failures, and trust that the advertised privacy and quality behavior is enforced rather than aspirational.
