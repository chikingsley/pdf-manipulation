# Changelog

Completed work belongs here or in dated archive records. Active work belongs in [`ROADMAP.md`](ROADMAP.md).

## 2026-07-20: Open self-hosted dogfood deployment

- Added a reproducible Docker Compose deployment with a non-root static web gateway and the existing non-root Linux engine running in hosted-service mode.
- Added a dedicated static Vite build, same-origin Linux proxy, long-job streaming, PDF export URL bridge, cross-origin isolation headers, persistent engine state, health checks, and restart policies.
- Fixed the public Unlock workflow so a production hostname selects Hosted Linux instead of incorrectly attempting the visitor's loopback service, with a focused deployment-profile regression test.
- Clean-browser dogfooding caught a disabled public Unlock chooser after the landing-page redesign had hidden remote-upload consent; the landing screen now exposes one explicit upload checkbox without duplicating the processing status.
- Fixed a service-worker regression that cached the first mutable Linux job response and left a completed Unlock operation spinning forever; API responses now bypass the offline shell cache and carry `private, no-store` headers.
- Published the loopback-only gateway through the existing Cloudflare Tunnel at `https://pdf.peacockery.studio` without a Cloudflare Access application or password gate. Explicit in-product upload consent remains required.
- Kept the direct owner-hosted profile separate from the future Queue/R2 multi-runner control plane and from the rejected Cloudflare Container prototype.

## 2026-07-20: Direct Merge and Unlock workflows

- Replaced the duplicated landing-page hero and nested action copy with direct **Edit**, **Merge**, and **Unlock** tasks.
- Added a five-file merge staging view with filenames, sizes, removal, drag ordering, and an explicit merge action; merged documents now open directly in **Organize** with draggable page previews.
- Made editable text regions visible by default with a plain toggle and a populated guidance panel, while removing the browser-processing badge and redundant single-page navigation.
- Reduced processing feedback to one progress bar, one animated current stage, and an engine label only when the document actually leaves the browser.
- Added `document.unlock` to contract version `0.9.0` and implemented password removal in the local Linux engine through pikepdf, with password-free reopen and extractable-text verification before commit.
- Merged five real PDFs through the Tailnet preview, dragged page 2 to page 1, and confirmed the committed move in bounded document history.
- Unlocked the encrypted control fixture through the Tailnet Linux workflow, fixed its preview export adapter, downloaded the result, and independently confirmed with QPDF that the exported PDF is not encrypted.

Evidence: [`runs/ui-tools-2026-07-20/`](runs/ui-tools-2026-07-20/)

## 2026-07-20: External Linux worker architecture

- Excluded Cloudflare Containers from the target deployment architecture while retaining the completed image proof as Linux-engine evidence.
- Kept the frontend and static assets on Cloudflare Workers rather than Pages.
- Selected R2 for PDF artifacts, D1 for control metadata, Cloudflare Queues with HTTP pull consumers for external Python/Linux CPU or GPU workers, and Workflows only where durable multi-step or external-event coordination adds value.
- Kept browser-private and loopback Linux execution independent of the hosted path; neither requires Cloudflare resources.
- Replayed the current UI with the real resume and controlled scan in visible Kasm Chrome. The first lazy `pdf-lib` load exposed a Vite dependency-optimization reload that discarded the open development document; initial prebundling now prevents that reset, and the repeated searchable-PDF operation completed.

## 2026-07-20: Milestone 6 hosted service checkpoint

- Added the Cloudflare Worker control plane with Access JWT validation, owner-scoped D1/R2 state, direct and multipart uploads, exact content hashes, quotas, signed artifacts, rate limits, deletion, expiry cleanup, and explicit remote-upload consent.
- Reused the exact Linux service contract in a non-root, network-disabled Cloudflare Container image with locked English and Persian PP-OCRv6 model caches.
- Added durable Workflow polling, output archival before success, stable public job IDs, and document/asset/job recovery after Container state loss.
- Proved the image physically with a real `2026` to `2031` digital edit and a complete offline searchable-PDF OCR job. Both passed independent readers and fresh output-hash verification.
- Corrected a false-positive deployment dry run that targeted a stale asset-only config. The dry run now validates and uses the emitted hosted Worker config and lists every Container, D1, R2, Workflow, rate-limit, asset, and secret binding.
- Isolated Wrangler's remaining local Container failure from the PDF image by reproducing the same workerd timeout with a minimal BusyBox HTTP image. A private Cloudflare deployment is now required for remote durability, performance, and cost evidence.

Evidence: [`docs/archive/milestones/milestone-6-hosted-service-checkpoint-2026-07-20.md`](docs/archive/milestones/milestone-6-hosted-service-checkpoint-2026-07-20.md)

## 2026-07-20: Milestone 5 browser parity and on-device limits

- Moved PDF rendering and English PP-OCRv6 inference into dedicated workers, added scheduled/lazy rendering with bounded caches, and replaced unbounded undo snapshots with capped operation history and IndexedDB spillover.
- Integrated PaddleOCR.js 0.4.2 on ONNX Runtime Web 1.24.3 with explicit Fast/Large and WASM/WebGPU choices, integrity-pinned model storage, device preflight, and no silent runtime switching.
- Qualified Fast/WASM as the browser default. On the real scanned page, Fast completed in 3.857 seconds while Large took 9.803 seconds and returned the same visible text.
- Preserved every rendered source pixel on controlled and real searchable-PDF exports. Browser OCR correctly read the real `iii` footer that Linux OpenVINO read as `ii`, while Linux retained the decisive 93-word-box geometry advantage over the browser's 13 line placements.
- Added conservative measured page/raster/storage limits that recommend Linux without changing execution location, plus an installable service-worker application that physically completed OCR after its preview server was stopped.
- Caught and fixed a cross-origin-isolated nested-worker threading hang, false WebGPU availability based only on API presence, and unusable model-cache controls on insecure origins with focused regressions.

Evidence: [`docs/archive/milestones/milestone-5-browser-parity-and-on-device-limits-2026-07-20.md`](docs/archive/milestones/milestone-5-browser-parity-and-on-device-limits-2026-07-20.md)

## 2026-07-20: Milestone 4 forms, security, and standards

- Added AcroForm inspection, fill, create, and explicit flatten operations; honest XFA rejection; password-protected load/edit/export; and memory-only password sessions through contract version `0.7.0`.
- Added signed-document mutation policies that reject by default, preserve eligible changes as an unsigned incremental revision, or invalidate only after explicit selection. Real `pdfsig` fixtures prove valid preserved ranges and the expected digest mismatch after invalidation.
- Added tagged-PDF inspection, title/language/DisplayDocTitle repair, and conservative reordering of existing pure structure-element sibling lists without inventing semantic tags.
- Integrated optional veraPDF 1.30.2 PDF/A and PDF/UA validation with structured reports. Measured Ghostscript conversion passed PDF/A-2b on five fixtures but removed forms, signatures, and tags, so automatic conversion is deliberately withheld.
- Dogfooded all four lanes through the hosted-Linux UI and physically verified the downloaded PDFs with QPDF, Poppler, and the five-reader verifier.
- Fixed a rapid-form-edit race that could display uncommitted choice values. Overlapping mutations are now synchronously rejected with a visible error, choice controls remain tied to inspected PDF state, and focused regressions cover the gate plus flattened choice appearance.

Evidence: [`docs/archive/milestones/milestone-4-forms-security-and-standards-2026-07-20.md`](docs/archive/milestones/milestone-4-forms-security-and-standards-2026-07-20.md)

## 2026-07-20: Milestone 4 content and review

- Added real annotations, links, binary attachments, image lifecycle operations, metadata, outlines, headers, footers, page numbers, watermarks, document comparison, and true redaction through contract version `0.6.0`.
- Added deep painted-image occurrence inspection, safe rejection of shared image mutations, short-lived verified binary assets, and serialized copy-on-write reopening between operations.
- Added a restrained **Review** workspace with page-area selection, real object inventory, image replacement/repositioning, metadata/bookmark/page-mark controls, and visual/text comparison.
- Dogfooded the hosted-Linux adapter in Chrome, physically downloaded and independently reopened an edited PDF, and proved a second redacted download contains no target text in extraction, raw bytes, or decompressed streams.
- Fixed stale page state, false image occurrences, masked deletion placeholders, missing-page comparison counts, PyMuPDF 1.28 fixture drift, and whole-editor scrolling caused by hidden Review file inputs, with focused regressions.

Evidence: [`docs/archive/milestones/milestone-4-content-and-review-2026-07-20.md`](docs/archive/milestones/milestone-4-content-and-review-2026-07-20.md)

## 2026-07-20: Milestone 4 page and file operations

- Added object-preserving merge, split, extract, duplicate, reorder, rotate, delete, insert, crop, and page-box normalization through pikepdf, with vector resize and margins through PyMuPDF.
- Added all five split strategies, deterministic names, source/output hashes, batch manifests, verified derived-document sessions, and explicit download records.
- Benchmarked 88 isolated library/input combinations across standard, 25 MB scan, encrypted, and truncated cases. Pikepdf was selected for reference structural work because it retained raw scan streams; PyMuPDF remains the measured fastest large-scan reorder candidate.
- Turned **Organize** into a real product surface and dogfooded merge, insert, reorder, delete, crop, resize, margins, split, undo, redo, and physical output download against the current resume.
- Fixed atomic filename history after merge and cleared page selections made invalid by page-count changes, with regression tests.

Evidence: [`docs/archive/milestones/milestone-4-page-and-file-operations-2026-07-20.md`](docs/archive/milestones/milestone-4-page-and-file-operations-2026-07-20.md)

## 2026-07-20: Milestone 3 scan OCR, searchable layers, and visible repair

- Added per-page digital, scan, and mixed classification with confidence and human-readable evidence to the shared document contract and editor.
- Connected RapidOCR PP-OCR word boxes and OCRmyPDF's raster stages to the Linux service, then grafted text-only OCR Forms onto the original PDF without changing encoded image streams or rendered pixels.
- Benchmarked ONNX Runtime CPU, OpenVINO CPU, Paddle GPU, MNN, and Torch on controlled English and real ten-page Persian scans. Paddle GPU was the fastest complete profile; OpenVINO became the complete CPU-only Linux service default.
- Added runtime/model preflight with explicit unsupported results. Torch lacks the selected Arabic recognizer route, and RapidOCR 3.9.1 publishes no TensorRT routes for the selected PP-OCRv6 combinations; neither silently falls back.
- Added crop-box, rotation, mixed-resolution, orientation, deskew, and malformed-box coverage with canonical geometry and raw-stream preservation.
- Added a fully local canonical JSONL correction path alongside optional Mistral/Sonnet review, with corrected text rebuilding against unchanged word boxes.
- Added localized visible scan repair with background classification, classical inpainting, measured font/style/color/baseline/spacing matching, manual typography corrections, and explicit joined/historical-type behavior.
- Changed only 2,246 pixels for the controlled final-digit repair, with zero changes outside the declared region and exact corrected extraction through PDFium and Poppler.
- Dogfooded searchable OCR and visible repair through the persistent browser UI and saved before/after evidence.

Evidence: [`docs/archive/milestones/milestone-3-scan-ocr-visible-repair-2026-07-20.md`](docs/archive/milestones/milestone-3-scan-ocr-visible-repair-2026-07-20.md)

## 2026-07-20: Milestone 2 digital text editing and reflow

- Upgraded the document engine contract and Linux engine to 0.3.0 with a measured `text.reflow` operation and explicit preserve-size, tracking, size-reduction, wrapping, frame-expansion, and warned-overflow policies.
- Added stable nested-form traversal, text runs, lines, paragraphs, list items, columns, layout regions, confidence scores, and conservative outlined-text detection.
- Added embedded-subset preflight, exact installed-font matching, licensed Liberation/Noto fallback, HarfBuzz shaping, grapheme-safe wrapping, and exact font-file hashes and versions in every reflow result.
- Added explicit cases for kerning, ligatures, combining marks, Arabic, Devanagari, mixed bidirectional text, vertical writing, rotated text, two-column flow, centered text, and right-aligned text.
- Wrapped the long title in the current resume, preserved the right-aligned date, shifted only its dependent flow, and passed PyMuPDF, pikepdf, PDFium, QPDF, and Poppler verification.
- Added a reusable visual-diff command. The acceptance edit changed 343,488 pixels inside its declared region and zero pixels outside it at 144 DPI.
- Proved the same edit through the visible hosted-Linux editor and exported the exact deterministic PDF used by the in-process acceptance run.
- Added Liberation and Noto fonts to the production container. Container dogfooding caught and fixed a runtime dependency synchronization that had downloaded development tools despite the production-only build.

Evidence: [`docs/archive/milestones/milestone-2-digital-text-reflow-2026-07-20.md`](docs/archive/milestones/milestone-2-digital-text-reflow-2026-07-20.md)

## 2026-07-20: Milestone 1 Linux document engine

- Upgraded the shared document-engine contract to 0.2.0 with document revisions, current hashes, independent verification, durable-job limits, and cache-manifest identity.
- Added a measured Linux library matrix across PyMuPDF, PDFium, pikepdf/libqpdf, QPDF, and Poppler, including cold and warm latency, peak memory, encrypted and truncated inputs, output hashes, and object, metadata, root, page, and encryption preservation.
- Preserved immutable upload bytes and added copy-on-write revisions that commit only after five-reader verification; failed or canceled mutations restore the previous revision.
- Added deep inspection for fonts, images, forms, annotations, bookmarks, page boxes, encryption, signatures, tags, XFA, and producer metadata.
- Added restart-safe SQLite documents, revisions, jobs, idempotency records, and progress events, with asynchronous HTTP polling, server-sent events, cancellation, and structured errors.
- Added CPU/GPU and ONNX-provider detection plus hashed PDFium and model-cache manifests to the capability handshake.
- Added a Python-only corpus command that inspected, rendered, mutated, verified, and manifested all six available corpus PDFs without the web UI. All six passed, including the real Persian scan and OCRmyPDF interoperability output.
- Added a digest-pinned, multi-architecture, non-root Debian Trixie container. The rebuilt image passed health and all five independent readers with QPDF 12.2.0 and Poppler 25.03.0.
- Corrected the structural inventory after the real control PDF exposed that Base-14 Helvetica's `n/a` extension was being misreported as an embedded font, and retained the PDF as the regression case.
- Renamed the editor's ambiguous **Pages** tool to **Organize** and refreshed the real-resume browser evidence.

Evidence: [`docs/archive/milestones/milestone-1-linux-document-engine-2026-07-20.md`](docs/archive/milestones/milestone-1-linux-document-engine-2026-07-20.md)

## 2026-07-20: Milestone 0 engine contract and corpus

- Added `packages/linux-engine/` with one `LinuxEngineService` behind in-process, CLI, and loopback HTTP/job adapters. The service advertises only its implemented inspection, rendering, text replacement, page, and export operations.
- Added browser, local-Linux, and hosted-Linux adapters behind one frontend selector. Local service URLs are restricted to loopback; hosted PDF input remains disabled until explicit upload consent.
- Replaced the PaddleOCR/PaddleX/`aistudio-sdk` path with RapidOCR 3.9+ using explicit PP-OCRv6 ONNX Runtime models, and removed the obsolete extra and transitive packages from `uv.lock`.
- Rebuilt the corpus audit around one backend-neutral operation request. Browser and Linux results now include source/output hashes, request hashes, exact engine/library/model versions, structural proof, duration, and execution location.
- Made Linux output byte-deterministic across equivalent sessions by preserving the source trailer ID and deriving embedded-font resource names from font bytes. Consecutive corpus runs now emit identical output hashes.
- Passed the controlled edit on the controlled fixture, legacy Word resume, and current Liberation Sans resume through both engines. Scan/searchable-layer cases remain browser-only and are reported as unsupported by the Linux facade instead of being simulated.
- Dogfooding found and fixed a stale opaque-run-ID reselection bug and contradictory post-consent helper text. Both failures now have focused regression tests; the original run-selection failure has a reproduction video and before/fixed screenshots.
- Removed colliding top-level `tests` packages so the root `pytest` command collects the Linux and pipeline regressions together.

Evidence: [`docs/archive/milestones/milestone-0-engine-contract-and-corpus-2026-07-20.md`](docs/archive/milestones/milestone-0-engine-contract-and-corpus-2026-07-20.md)

## 2026-07-19: AGPL transition and executable license gate

- Adopted `AGPL-3.0-or-later` for the project while preserving the inherited pipeline as `MPL-2.0 OR AGPL-3.0-or-later` with its original contributor attribution.
- Added REUSE 3.3 source coverage and canonical AGPL, MPL, and Apache license texts.
- Added one locked inventory for installed Python and JavaScript packages with exact versions, normalized SPDX expressions, override evidence, and hashes of installed license files.
- Added an explicit open-source allowlist that fails on missing, invalid, denied, or unreviewed license identifiers.
- Added byte verification for the embedded Occulta font and PDFium WASM, plus discovery and per-file hashing for local PaddleX model caches.
- Corrected the browser capability handshake and notices so the MIT wrapper, PDFium's bundled licenses, and Occulta's upstream Apache-2.0 license are reported separately.
- Found that `aistudio-sdk 0.3.8` has no declared license or source link and moved PaddleOCR/PaddleX out of the default Linux install into a deliberately non-shippable `paddle` extra; RapidOCR remains the default backend.
- Upgraded Pillow from vulnerable 12.2.0 to 12.3.0, locked setuptools 83.0.0, and added one `bun run audit` command for the locked Python and JavaScript dependency sets.
- Standardized product terminology on two implementations: the browser engine in `apps/web/src/engine/` and the Python Linux engine, whose future facade belongs in `packages/linux-engine/`.

## 2026-07-19: Shared engine contract and current-resume proof

- Approved the open-source PyMuPDF/AGPL dependency path and upgraded PyMuPDF from 1.27.2.3 to the current 1.28.0 release.
- Added `packages/document-engine-contract/` with a backend-neutral `DocumentEngine`, capability groups, and versioned schemas for documents, operations, results, jobs, progress events, warnings, and artifacts.
- Removed the public PDFium object-path field; text-run IDs are now opaque adapter identifiers.
- Added a browser capability handshake with execution profile, operations, limits, acceleration, library versions, and licenses.
- Renamed the old Franklin Gothic case to `legacy-word-resume` and added the current Pandoc/WeasyPrint Liberation Sans resume as `modern-resume`.
- Proved `May 2018` → `May 2028` through the actual browser UI while retaining the embedded Liberation Sans object and a stable page-object count.
- Delayed export blob-URL cleanup so automated and slower downloads can acquire the exported bytes reliably.

## 2026-07-19: Browser editor foundation

- Proved direct mutation of real PDF text objects through PDFium WASM.
- Preserved the selected object identity, font metadata, and page-object count on a real Microsoft Word resume case.
- Added browser rendering, object selection, undo/redo, export, page movement, rotation, and deletion.
- Added scanned-region patches and PP-OCR word-box import.
- Added a glyphless Unicode searchable layer that preserves Persian extraction in PDFium, Poppler, and PyMuPDF.
- Preserved the original scan bytes while appending the overlay; the real Persian case remained pixel-identical at 150 DPI.
- Added five-case corpus and browser dogfood evidence.
- Passed Vite/Cloudflare asset-only build and Wrangler dry-run without deploying.

Evidence: [`docs/archive/milestones/browser-editor-spike-2026-07-18.md`](docs/archive/milestones/browser-editor-spike-2026-07-18.md)

## 2026-06-26: OCR and ClearScan research consolidation

- Established RapidOCR ONNX as the default tested local word-box backend and PaddleOCR/PaddleX as a fallback.
- Separated word placement, semantic sidecars, reconciliation, and PDF writing.
- Proved faithful searchable ClearScan-style rendering across Latin, Cyrillic, and Persian fixtures.
- Added optional reconciliation, stroke matching, multi-page assembly, and TOC extraction.
- Proved a scan-derived editable-font path for limited clean Latin/Cyrillic cases and documented its fidelity ceiling.
- Restructured the repository into the `pdf-pipeline` and `edit-pdf` uv workspace packages.

Evidence:

- [`docs/archive/research/ocr-backend-experiments-2026-06.md`](docs/archive/research/ocr-backend-experiments-2026-06.md)
- [`docs/archive/experiments/clearscan-log-2026-06.md`](docs/archive/experiments/clearscan-log-2026-06.md)
- [`docs/ocr-decisions.md`](docs/ocr-decisions.md)
