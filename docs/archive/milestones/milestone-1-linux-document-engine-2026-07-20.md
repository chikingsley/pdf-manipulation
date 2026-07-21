# Milestone 1: Linux document engine

Date: 2026-07-20

## Outcome

Milestone 1 passed. One Python implementation now serves the in-process API, direct CLI, durable loopback or hosted HTTP job adapter, and Linux container. It can inspect, render, mutate, verify, and report on every available corpus document without importing the React application or relying on browser state.

The engine foundation is complete. Exact object replacement remains the current digital-edit behavior, and the scan corpus uses a structural page mutation at this gate. Paragraph layout belongs to Milestone 2; PP-OCRv6 word placement and visible scan repair belong to Milestone 3.

## Engine boundary

- Contract version: `0.2.0`.
- Linux engine version: `0.2.0`.
- One `LinuxEngineService` owns operations. The CLI and HTTP handlers only adapt transports.
- Every session retains immutable source bytes, a current revision, a source SHA-256, a current SHA-256, and an integer revision.
- A mutation runs on a cloned revision. Verification happens before commit. An exception or cancellation restores the previous document and revision.
- Durable mode stores source and current bytes, jobs, request hashes, idempotency keys, and ordered progress events in SQLite. The manual HTTP smoke restored the same document revision and completed job after a service restart.
- Jobs support queued and running states, stage progress, page-addressed requests, safe cancellation, idempotent retry, server-sent events, and machine-readable errors.

## Operation-by-operation library matrix

The complete machine report is [`outputs/milestone-1/library-matrix/report.json`](../../../outputs/milestone-1/library-matrix/report.json); its SHA-256 is `a0dfc2d13e11c6524e199b35743ad207ee34c516097d57893d34914bf592ed22`. The adjacent Markdown report is the readable summary.

The run contains 73 isolated measurements: 71 passed. The two failures remain visible evidence: PDFium rejected the deliberately truncated fixture during inspection and verification while QPDF, pikepdf, and PyMuPDF repaired or diagnosed it.

| Operation | Fastest measured candidate | Mean warm median | Reference-quality path                                                   |
| --------- | -------------------------- | ---------------: | ------------------------------------------------------------------------ |
| Extract   | PDFium                     |          2.25 ms | PyMuPDF extraction with PDFium and Poppler consensus during verification |
| Inspect   | PDFium                     |          0.08 ms | PyMuPDF's richer object inventory plus pikepdf structural review         |
| Render    | PyMuPDF                    |         25.27 ms | PyMuPDF service render plus an independent PDFium render                 |
| Rotate    | PyMuPDF                    |         28.25 ms | Preservation-sensitive structural work is reserved for pikepdf or QPDF   |
| Verify    | pikepdf                    |          0.21 ms | QPDF syntax plus pikepdf, PDFium, Poppler, and PyMuPDF reopen checks     |

The raw fastest and best-preservation choices differ for structural writes. On the modern resume, pikepdf and QPDF retained all 39 objects; PyMuPDF's garbage-collecting serialization retained 37. PyMuPDF won the aggregate warm rotation timing in the final run because the 25 MB scan dominates the mean. Reflow can proceed with PyMuPDF's content-object access. Milestone 4 must choose the structural write policy explicitly when merge, split, and page operations become product capabilities.

The tested host was Linux `7.0.14-arch1-1` on `x86_64`. The report records each candidate's installed version, source, license, integration mode, upstream maintenance review date, cold and warm timing, peak process memory, output size and hash, and preservation facts. The selected upstream interfaces match the documented roles: QPDF exposes checking and transformation operations, pikepdf uses QPDF for structural page jobs, pypdfium2 wraps PDFium rendering and extraction, and PyMuPDF exposes direct document/page mutation.

Upstream references: [QPDF CLI](https://qpdf.readthedocs.io/en/12.0/cli.html), [pikepdf page jobs](https://pikepdf.readthedocs.io/en/latest/topics/jobs.html), [pypdfium2](https://pypdfium2-team.github.io/pypdfium2/readme.html), and [PyMuPDF documents](https://pymupdf.readthedocs.io/en/latest/document.html).

## Inspection and verification

Deep inspection now reports:

- document metadata, producer, PDF format, permissions, encryption and password state, fast-web status, incremental version count, signature flags, tag tree, XFA, and catalog entries;
- media, crop, bleed, trim, and art boxes plus rotation, drawings, links, annotations, widgets, fonts, and images per page;
- document-wide font and image inventories with xrefs and page use;
- forms, signature widgets, annotations, and bookmarks with destinations.

Every committed mutation must pass all five independent hooks:

1. PyMuPDF reopen and thumbnail render.
1. pikepdf reopen and low-level page inventory.
1. PDFium reopen, render, and text extraction.
1. QPDF syntax and stream check.
1. Poppler `pdfinfo` and `pdftotext` reopen.

The verifier also records exact reader versions, page-count agreement, selected-page text similarity, duration, peak memory, input size, and SHA-256.

## Real corpus proof

The Python-only command was:

```sh
uv run --locked pdf-linux-engine corpus --output-dir outputs/milestone-1/corpus
```

All six local inputs were available and passed. Digital cases changed a real text object. Cases without a direct-edit request rotated a real page, so a pass never means only opening and re-saving the file. Every case emitted before and after PNGs, inspection JSON, source and output verification JSON, an output PDF, and a contract-valid artifact manifest.

| Case                      | Mutation                             | Source SHA-256                                                     | Output SHA-256                                                     |
| ------------------------- | ------------------------------------ | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| controlled-digital        | `2026` to `2027`                     | `7fa630e05207363b4b465186d47f9c3f432dfd63abba0bd3c7a0922946c8da76` | `aba655268d4529d3c81bb128dc8835779e6312b3db76db8a878018486d85cbd1` |
| legacy-word-resume        | `2018` to `2019`                     | `7d74939d5c3b32ca0f1af2ff3c78c2274d83ca4bbb0855bb14d4b227da3b0794` | `1a4ff34ff34bf7384883c87d7409c9f0d6ac3f6b224a8d08bf8ab2c0672f56e5` |
| modern-resume             | `2018` to `2028`                     | `4f6c6dc34645a57fa75b07970b865e6a5051fbfe4df76fd3944d21773c71e490` | `d4caeeed78826e4b037d851aea65fb275d8d1718c18c8d398a16598c88119563` |
| controlled-scan           | rotate page 1                        | `05b133d0e4a802bb3886e7db819d38c983f22d3e1c138ec023f49aa5b586abd9` | `cd68692b37cdcf2a1907d96b8c06af5dbfe3bb7228289643ef8d88c367005c69` |
| real-persian-scan         | rotate page 7                        | `03dfa725ba8ba5eb3afccf6fbbe5a2476f799c24b7e45b8f2409a91aa442a165` | `801374fe735bf5e0a67b78ff7c428c860dd9b69b7db7d07819eee6afc5c97aea` |
| ocrmypdf-interoperability | rotate page 7 and re-extract Persian | `414751bca8ce7cb82f7cca2a93983a7922564e4e95e9c1f1dda478f852fb816a` | `93b7377ca22d671795531cd7edd40b45f5aa72b880aa27a3bb04e3f57358d3a9` |

The corpus report SHA-256 is `3ff07fa6b612c2e51d7b74f4b92623fb763e964d606aae149f5cc80ce50d183f`. All six artifact manifests parse against the generated 0.2.0 schema.

## Reproducible runtime and container

The capability handshake reports detected CPU, GPU, and ONNX Runtime providers and hashes installed native/model assets. On the current CPU container, the cache manifest identifies `libpdfium.so` 5.10.1 as 7,647,712 bytes with SHA-256 `cb59522bf0c48a6408fd2adc8c87120a1418bacbda193f898e8cdccda7d5ca27`; its complete manifest hash is `22783903c7d617c75006a3894c7d00646e29ab6a1e86faaf8167aa0d46e60294`.

The production image:

- uses digest-pinned `ghcr.io/astral-sh/uv:python3.12-trixie-slim`;
- installs locked Python dependencies without development extras or editable packages;
- runs as UID 10001;
- stores durable state under `/data`;
- includes a real HTTP health check;
- supplies QPDF 12.2.0 and Poppler 25.03.0 from Debian Trixie;
- has local image ID `sha256:76e94d7fac7aa26aeb04d49266126da08743e29a8dde422f9002d0c40377a92c` and size 195,744,775 bytes.

The container smoke uploaded the controlled PDF over HTTP and passed PyMuPDF 1.28.0, pikepdf 10.9.1, pypdfium2 5.10.1, QPDF 12.2.0, and Poppler 25.03.0. Evidence is under [`outputs/milestone-1/container-smoke/`](../../../outputs/milestone-1/container-smoke/).

## Failures converted into evidence

The controlled Base-14 PDF exposed one real inspection error: its Helvetica font reports extension `n/a`, which the first inventory treated as embedded because a nonempty string is truthy. The inspector now classifies `n/a` as unembedded, and the existing controlled PDF asserts that behavior alongside the edit and verification path.

The benchmark deliberately preserves PDFium's two truncated-file failures. Strict rejection provides one independent signal, while QPDF or pikepdf can supply repair under an explicit future capability.

## Validation

- Python: 39 tests passed across the workspace.
- Linux engine: Ruff format and lint clean; `ty` clean.
- Web and contract: Ultracite clean, TypeScript clean, 23 Vitest tests passed.
- Security: `uv audit --locked` and `bun audit` found no known vulnerabilities.
- Licensing: REUSE 3.3 passed; 84 Python packages, 198 JavaScript packages, and seven assets produced zero inventory violations.
- Design detector: no findings in `apps/web/src`.
- Visible browser: the current two-page resume was opened in persistent Kasm Chrome, and Edit, selected-object, and Organize states were recaptured under [`outputs/impeccable-redesign/screenshots/`](../../../outputs/impeccable-redesign/screenshots/).

## Next boundary

Milestone 2 is active. Its first proof must turn a long title in the current Liberation Sans resume into a measured paragraph edit that wraps around the right-aligned date, moves only dependent content, reopens in all independent readers, and localizes its visual delta to the expected layout region.
