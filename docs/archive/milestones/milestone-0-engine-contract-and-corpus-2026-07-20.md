# Milestone 0 engine contract and corpus — 2026-07-20

> Historical milestone record. For current architecture and active work, see [`../../architecture.md`](../../architecture.md) and [`../../../ROADMAP.md`](../../../ROADMAP.md).

## Verdict

Milestone 0 passed. The repository now has two real engine implementations behind one frontend contract: PDFium WASM in the browser and a PyMuPDF Linux service reachable in-process, by CLI, or through loopback HTTP. Both perform the same controlled digital edit request, and one corpus runner compares their results without backend-specific case logic.

This is an engine boundary and evidence system, not Acrobat parity. The Linux facade does not yet advertise OCR, scan patches, durable jobs, or paragraph reflow. Those omissions are reported as unsupported capabilities rather than being hidden behind placeholder behavior.

## Delivered

1. `packages/document-engine-contract/` supplies versioned Zod and JSON Schema definitions for engine identity, capabilities, documents, operations, jobs, progress, warnings, and artifacts.
1. `packages/linux-engine/` supplies one `LinuxEngineService` used by its in-process API, `pdf-linux-engine` CLI, and HTTP/job adapter. The service can load, inspect, render, extract text runs, replace text, move/rotate/delete pages, save, and return artifact manifests.
1. `apps/web/src/engine/` contains browser and Linux-service implementations of the shared `DocumentEngine`. The frontend selector keeps browser, loopback Linux, and hosted Linux execution visibly distinct.
1. Remote PDF input is disabled until explicit consent. The local profile accepts `localhost`, `127.0.0.0/8`, or `::1` and rejects non-loopback URLs.
1. `apps/web/scripts/corpus-audit.ts` creates one semantic request per case, runs it against every capable enabled backend, and records hashes, versions, timing, execution location, proof, and explicit unsupported results.
1. PaddleOCR/PaddleX and `aistudio-sdk` were removed from the active code and lockfile. RapidOCR 3.9+ is now the only word-box backend, with explicit PP-OCRv6 ONNX Runtime detector/recognizer selection. RapidOCR documents that its 3.9+ defaults use PP-OCRv6 and that word boxes are returned with `return_word_box=True` in its [official usage guide](https://rapidai.github.io/RapidOCRDocs/main/install_usage/rapidocr/usage/).

## Acceptance proof

The final corpus report is `outputs/corpus-audit/report.json`. It contains 12 backend results across six real or deterministic cases, with zero failures. The browser passes all six cases. The Linux service passes all three digital edits and the OCRmyPDF interoperability case; it truthfully reports the two scan-specific operations as unsupported.

| Digital case         | Source SHA-256                                                     | Browser output SHA-256                                             | Linux output SHA-256                                               |
| -------------------- | ------------------------------------------------------------------ | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| `controlled-digital` | `7fa630e05207363b4b465186d47f9c3f432dfd63abba0bd3c7a0922946c8da76` | `025773dbd037fbc2a6d73a7df155e61d3f1e97f75110c4fdf49e2a9a2f34e6a7` | `aba655268d4529d3c81bb128dc8835779e6312b3db76db8a878018486d85cbd1` |
| `legacy-word-resume` | `7d74939d5c3b32ca0f1af2ff3c78c2274d83ca4bbb0855bb14d4b227da3b0794` | `ace1bd00bbf0e1fdcc1f0c1188424782ce49ce0dc0febb2b8ca139d62695c2ce` | `1a4ff34ff34bf7384883c87d7409c9f0d6ac3f6b224a8d08bf8ab2c0672f56e5` |
| `modern-resume`      | `4f6c6dc34645a57fa75b07970b865e6a5051fbfe4df76fd3944d21773c71e490` | `8c572b60c8173e249f3e7a578157cc4aed27350ea6ecbf049f259a96c52091d9` | `d4caeeed78826e4b037d851aea65fb275d8d1718c18c8d398a16598c88119563` |

The capability manifests record browser PDFium wrapper 2.14.4, pdf-lib 1.17.1, Linux PyMuPDF 1.28.0, and fontTools 4.63.0. Each edited output reopens, extracts the replacement, and passes `qpdf --check`.

The current real resume was also edited through both live UIs from `May 2018` to `May 2028`. Local dogfood artifacts are under `outputs/milestone-0-dogfood/`, including:

- `screenshots/browser-before-edit.png` and `screenshots/browser-after-edit.png`;
- `screenshots/linux-resume-open.png` and `screenshots/issue-001-fixed.png`;
- `screenshots/hosted-consent-block.png` and `screenshots/hosted-consent-granted.png`;
- `browser-ui-edited.pdf` and `linux-ui-edited.pdf`;
- `report.md` and the run-selection reproduction video.

## Regressions caught from real execution

### Unembedded Base14 Helvetica

The controlled fixture uses unembedded Base14 Helvetica. The first Linux edit path treated it like an unavailable embedded font and failed over HTTP. The service now maps the Base14 aliases explicitly. The regression `test_base14_helvetica_fixture_remains_editable` performs the real edit and checks extraction and structural validity.

### Artifact hash drift

Repeated PyMuPDF serialization of the same in-memory document produced different byte streams, so a job manifest could describe a different hash from the bytes later downloaded. The service now serializes once and caches the exact artifact bytes. The regression `test_job_artifact_hash_and_engine_versions_describe_real_output` proves that the manifest hash equals the returned artifact and records exact versions.

Equivalent edits in separate sessions also acquired a fresh PDF trailer ID, and embedded-font edits used a random resource name. The writer now preserves the source ID and derives its resource name from the font bytes. The regression `test_identical_request_is_byte_deterministic_across_sessions` and two consecutive complete corpus runs produced identical browser and Linux hashes.

### Opaque run-ID reselection

After the Linux service changed `May 2018` to `May 2028`, PyMuPDF reordered text runs. The old opaque ID now belonged to `2022 to Present`, so the page was right but the inspector selected the wrong object. The editor now trusts an ID only when its text also matches and otherwise uses the operation result plus text and geometry. `run-selection.test.ts` recreates the collision. The original failure, steps, and fixed state are captured in `outputs/milestone-0-dogfood/videos/issue-001-linux-run-reselection.webm` and the adjacent screenshots.

### Hosted consent copy

The hosted file control correctly changed from disabled to enabled after consent, but its helper still claimed bytes were blocked. The helper now derives from the consent state, and `execution-policy.test.ts` locks both truthful messages as well as the actual remote-upload guard.

### Root test collection

The first combined root run found that both Python members exposed a top-level `tests` package. Pytest imported the Linux package first and then failed to find the pipeline modules within it. The package markers were removed and Ruff's intentional-namespace exception is scoped to test files. The root command now collects and passes all 34 Python tests in one run.

## Final validation

- Python: 34 tests, Ruff lint and formatting, and full-project `ty check` pass.
- Web/contract: Ultracite, TypeScript, and 19 Vitest regressions pass.
- Corpus: two consecutive six-case runs produce 12 backend results, zero failures, and identical output hashes.
- Licensing: REUSE covers 170 of 170 files; 84 Python packages, 198 JavaScript packages, and seven binary/model assets produce zero policy violations.
- Security: locked Python and Bun audits report zero known vulnerabilities.
- Packaging: the production Vite build passes; Wrangler 4.112.0 accepts all 12 static assets in dry-run mode.

## Deliberate remaining boundaries

- The Milestone 0 HTTP adapter completes jobs synchronously and advertises no streaming or cancellation. Durable execution belongs to Milestone 1.
- OCR and searchable-layer code exists in `packages/pipeline/`, but it is not yet connected to the Linux facade. Scan cases are therefore explicit `unsupported` results on Linux.
- The Linux digital edit is exact object replacement, not paragraph reflow, subset-font expansion, or collision-aware layout. Those are Milestone 2.
- The hosted adapter and consent contract exist; no remote service was deployed.

## Reproduce

```sh
uv run pdf-linux-engine serve --host 127.0.0.1 --port 8766
bun run corpus
bun run check
uv run --locked pytest -q
bun run licenses
bun run audit
bun run build
bun run deploy:dry-run
```

No deployment was made.
