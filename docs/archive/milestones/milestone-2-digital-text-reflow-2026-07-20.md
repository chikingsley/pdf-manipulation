# Milestone 2: Digital text editing and reflow

Date: 2026-07-20

## Outcome

Milestone 2 passed. The Linux engine can replace a real PDF text object, measure the replacement with the font that will paint it, choose an explicit fit policy, wrap within inferred layout constraints, move dependent text, verify the resulting PDF, and report the exact visual delta. The same operation is available from the visible editor through the shared service contract.

The text engine leaves structural paths and images in place. A reflow that encounters either one stops with an object-movement requirement. Object and image movement remain in Milestone 4. Multi-selection, document-wide find and replace, and style controls remain product UX work in Milestone 8.

## Real resume acceptance

The source is the current two-page Pandoc and WeasyPrint resume at `/home/simon/github/jobkit/job-search/resumes/pdfs/Chibuzor Ejimofor - Resume.pdf`.

The edit changed:

> Senior Project Manager - Site Engineering and Construction

to:

> Senior Project Manager - Global Site Engineering, Construction, Commissioning, and Capital Project Delivery

The engine rendered two lines:

1. `Senior Project Manager - Global Site Engineering, Construction, Commissioning, and Capital`
1. `Project Delivery`

The second line required an 11.800018 point flow shift. The `2022 to Present` anchor retained its original bounds. The following bullets and work-history blocks moved inside the detected body column, and the last content remained above the 18 point bottom safety margin.

| Artifact         | SHA-256                                                            |
| ---------------- | ------------------------------------------------------------------ |
| Source           | `4f6c6dc34645a57fa75b07970b865e6a5051fbfe4df76fd3944d21773c71e490` |
| Host output      | `51907acf2b737a32fe4e2203351cb38fb719086fc7c1de1c16944ce2f038fad8` |
| Container output | `30e97ce3b91ecfe4428350d2afe16d7fe21c746da19031b74158f7cc6e38be00` |

The host and Debian container PDFs differ at the byte level because their Liberation Sans 2.1.5 font files have different bytes. The result now records this provenance explicitly:

| Runtime          | Exact font SHA-256                                                 | Font path                                                        |
| ---------------- | ------------------------------------------------------------------ | ---------------------------------------------------------------- |
| Arch Linux host  | `8649cf5f2cbe4727549d78b714a3a7ee540718a13557769c4612fea105294c7e` | `/usr/share/fonts/liberation/LiberationSans-Italic.ttf`          |
| Debian container | `93ff5260834141b6f9d8f2b846d427f3a5dc492dbdce8ebdad406e38a38f34bb` | `/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf` |

At 288 DPI, the host and container page renders differ by zero pixels. Poppler extracts identical text from both outputs. The recorded font hashes make the byte difference attributable while the output remains visually and semantically equivalent.

## Layout and font behavior

- Page traversal retains container xrefs for text inside nested form XObjects.
- The model emits text runs, lines, paragraphs, list items, columns, regions, alignments, writing modes, and confidence values.
- Aligned glyph-sized vector paths without a text layer are reported as outlined-text candidates and routed to reconstruction.
- The writer preflights the embedded subset before mutation. It reuses the subset when it has every glyph, embeds a metrically exact permitted full font when available, or reports a compatible Liberation or Noto fallback.
- Every chosen font reports family, style, license, path, version, and SHA-256.
- Centered and right-aligned targets retain their alignment after their text changes. Same-line right anchors, columns, and bullet indentation remain fixed unless they are part of the declared dependency flow.
- Ambiguous columns, unsafe bottom overflow, rotated or vertical dependencies, downstream paths, and downstream images stop instead of silently flattening or colliding content.

## Script and writing-mode coverage

HarfBuzz measures kerning, ligatures, glyph clusters, bidirectional runs, Arabic shaping, Indic shaping, and combining marks. Grapheme-safe wrapping keeps combining sequences and zero-width-joiner clusters intact.

Pure Arabic, Devanagari, ligature, and combining-mark replacements extract correctly through PDFium and Poppler. Mixed left-to-right and right-to-left text is shaped correctly and retains all directional content, but some readers return directional runs in visual order. The engine emits `mixed_bidi_extraction_order` for that case rather than claiming universal logical-order extraction.

Rotated and vertical fixtures are classified through the layout model. Direct reflow rejects both and sends them to reconstruction because horizontal object mutation would be unsafe.

## Visual-delta gate

The reusable command is:

```sh
uv run --locked --package pdf-linux-engine pdf-linux-engine visual-diff before.pdf after.pdf \
  --page 1 \
  --expected-bounds 59.040000915527344 36.3531494140625 552.951171875 604.6228637695312 \
  --output-dir outputs/milestone-2/acceptance/visual-diff
```

At a 2x render scale, the resume edit changed 343,488 of 1,938,816 pixels. Its measured PDF bounds were left 59, bottom 36, right 553, and top 603 points. Zero changed pixels fell outside the declared change bounds plus one point of rasterization tolerance. The command exits unsuccessfully when an unexpected pixel appears outside the allowed region.

Evidence is under `outputs/milestone-2/`:

- `acceptance/job.json`, `output.pdf`, and `visual-diff/` contain the reproducible in-process result;
- `ui/resume-editor-before.png`, `resume-editor-after.png`, `resume-editor-export.pdf`, and `resume-editor-verification.json` contain the visible editor run;
- `container-smoke/job.json`, `output.pdf`, and `host-container-diff/` contain the production-image run and host-to-container comparison.

## Independent verification

The output passes all five required checks:

1. PyMuPDF reopens the complete document and renders every selected page.
1. pikepdf reopens the bytes and inventories pages, encryption, and the declared PDF version.
1. PDFium reopens each selected page, renders it, and extracts its normalized text.
1. QPDF validates syntax, object streams, encryption state, and recoverable warnings.
1. Poppler reopens the document, checks its page count, and extracts normalized page text.

The host run used PyMuPDF 1.28.0, pikepdf 10.9.1, pypdfium2 5.10.1, QPDF 12.3.2, and Poppler 26.06.0. The production image used QPDF 12.2.0 and Poppler 25.03.0 and passed the same operation and reader checks.

## Container regression caught during dogfooding

The production image was built with `uv sync --no-dev`, but its original entrypoint used an ordinary `uv run`. On first start, uv synchronized the workspace and downloaded Ruff, ty, REUSE, D-Slop, and their dependencies into the container layer. The entrypoint now uses `uv run --no-sync`, so runtime startup uses only the environment installed during the locked image build and performs no package download.

The rebuilt local image is `sha256:a2f20e69752fe6ae25a8fa10042efbc1153c926978dc65f36c4bce976829d231` and is 220,340,660 bytes. Its startup log contains only the service listener. The real resume job then succeeded through the running container without any runtime dependency synchronization.

## Validation

- Python workspace: 60 tests pass, including the final alignment regressions.
- Linux engine: Ruff formatting and lint pass; `ty` passes.
- Web and contract: Ultracite and TypeScript pass; 25 Vitest tests pass.
- Visible browser: the current resume was edited through the hosted-Linux selector in persistent Kasm Chrome, and the exported PDF matches the deterministic host acceptance output byte for byte.

## Next boundary

Milestone 3 is active. It connects the existing PP-OCRv6 word-box work to the Linux service contract, classifies each page independently, measures the available CPU and accelerated recognizer paths on real scans, and separates pixel-preserving searchable overlays from visible scan repair.
