# Milestone 4: Content and review

Date: 2026-07-20

## Outcome

The content-and-review section of Milestone 4 passed. The Linux engine and the shared editor can create, inspect, and delete annotations and links; insert, replace, reposition, and delete images; update metadata and bookmarks; add headers, footers, page numbers, and watermarks; compare PDFs; and apply true redactions whose serialized output is checked for recoverable text.

The browser engine remains honest about its limit: it reports basic page inspection only. Annotation, link, form, and image inventory comes from Linux deep inspection, and content mutation reaches the same frontend through that backend-neutral contract.

## Shared contract and inspection

Contract version `0.6.0` adds operations for:

- highlights, underlines, strikeouts, free text, shapes, stamps, comments, and file attachments;
- URI and intra-document links;
- image insertion, replacement, transformation, and deletion;
- metadata and outline replacement;
- headers, footers, page numbers, and watermarks;
- visual and textual document comparison;
- true redaction with a structured verification result.

Deep inspection reports the real page occurrence and bounds of every painted image rather than treating an image listed in a page resource dictionary as a visible occurrence. Images painted once are editable. Shared or multiply painted image resources are reported as non-editable and rejected before mutation so one user action cannot silently alter several placements.

Binary image and attachment inputs use short-lived service assets. The web adapter verifies the uploaded byte count and SHA-256, passes only the opaque asset ID into an operation request, and deletes the asset after success or failure.

## Editor behavior

The **Review** workspace uses the visual baseline approved for the editor. Its tool strip is icon-only, with a quiet underline for the active tool rather than a bordered selected card. A user drags directly over the page, then applies the selected operation. The inspector shows the actual annotations, links, and images on the active page and exposes deletion, image replacement, and image repositioning where the engine says the object is safe to edit.

Metadata, bookmarks, page marks, and comparison remain in compact disclosure sections. The bookmark editor uses a visible `level | page | title` format. Page selections remain one-based in the UI and become zero-based only at the contract boundary.

## Physical browser proof

An isolated Chrome worker used the real hosted-Linux adapter at contract version `0.6.0`. The source was the repository's controlled digital PDF, `experiments/fixtures/control/control_source.pdf`, with SHA-256 `7fa630e05207363b4b465186d47f9c3f432dfd63abba0bd3c7a0922946c8da76`.

The browser performed this sequence through visible controls:

1. highlighted `CLEARSCAN EDIT TEST 2026`;
1. added a URI link over the second line;
1. changed the title to `Content review proof` and author to `PDF Workbench`;
1. added a `Controlled page` bookmark;
1. added a diagonal `DRAFT` watermark and `Page 1 of 1` footer number;
1. inserted a real 96 by 64 pixel PNG and repositioned it through the object inventory;
1. compared the mutated document with the original.

The comparison reported one changed page, 87 percent text similarity, and no page-count delta. Chrome then physically downloaded `content-review-edited.pdf`: 9,047 bytes with SHA-256 `bdfad491e755b8830e6c38c1feb9ddcca73db016b9b8a73d88379301b705890c`.

Reopening that exact download proved:

- QPDF found no syntax or stream-encoding errors;
- the title, author, bookmark, highlight, URI, page number, watermark, and image remained present;
- the image inventory reported one editable occurrence at its actual painted bounds;
- PyMuPDF, pikepdf, PDFium, QPDF, and Poppler all passed the independent verifier.

The localized visual report is `outputs/milestone-4/content-review/browser-dogfood/visual-diff/report.json`. It records 134,376 changed pixels, a 6.93 percent changed fraction, and the source/output hashes. The broad change region is expected because the test deliberately adds page-spanning review content rather than making one localized text replacement.

## True-redaction proof

A second fresh browser session selected the exact first-line text. The editor automatically populated `CLEARSCAN EDIT TEST 2026` as the value that must be removed and refused an unconfirmed redaction. The Linux engine applied the redaction to a copy, serialized and reopened it, then required all three verification flags before committing:

- extracted text clear;
- raw bytes clear;
- decompressed content streams clear.

Chrome physically downloaded `redaction-control-redacted.pdf`: 945 bytes with SHA-256 `0af9342938490be52d43ad81610aaa6428a4a1bda222689761e3a0328cfe178e`. Independent checks decompressed every object stream with QPDF and searched both the original serialized bytes and the QDF output; both were clear of `CLEARSCAN` and the complete target, Poppler extracted only the untouched second line, and the five-reader verifier passed the redacted download.

## Regressions caught

Implementation and dogfooding found and retained coverage for these defects:

- PyMuPDF markup annotations require a real quad rather than constructing one from a rectangle with an incompatible call shape;
- a mutation must reopen its serialized candidate before the next operation, or a cached page can expose stale annotation and link state;
- resource dictionaries can mention an image despite the page having zero painted occurrences, so editability must be based on actual placements;
- PyMuPDF image deletion leaves a one-pixel masked placeholder, which inspection now filters from the user-editable inventory;
- comparison must count a missing page as a full rendered change;
- PyMuPDF 1.28.0 removed the keyword form of the Pixmap alpha argument used by an older fixture;
- Review file inputs inherited their static location at the bottom of a long inspector and could scroll the whole editor when focused. Hidden inputs are now pinned to the origin, with a focused regression test and a replay that keeps root scroll at zero while only the inspector moves.

## Validation

- The full Python workspace passes 112 tests.
- The Linux content suite passes all six focused tests, including every annotation variant, links, image lifecycle, shared-image rejection, metadata, bookmarks, page marks, comparison, redaction, and failed-redaction rollback.
- `bun run check` regenerates all contract schemas and passes Ultracite, TypeScript, and 44 Vitest tests across ten files.
- `uv lock --check` and Ruff pass for the Linux engine, pipeline, tests, and tools.
- The physical edited and redacted downloads pass QPDF and the five-reader Linux verifier.

Screenshots are under `outputs/milestone-4/content-review/browser-dogfood/`. The most useful frames are `01-highlight.png`, `02-content-review.png`, `04-compare-fixed-scroll.png`, `05-redaction-selection.png`, and `06-redaction-applied.png`.

## Next boundary

Milestone 4 remains active. The next capability group is forms, security, and standards: AcroForm fill/edit/create/flatten, XFA reporting, encrypted-document handling, signature mutation warnings and preservation rules, tagged-PDF reading order, and an optional measured PDF/A profile. Signing itself remains out of scope for this toolbox milestone.
