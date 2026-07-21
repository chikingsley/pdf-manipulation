# Milestone 4: Forms, security, and standards

Date: 2026-07-20

## Outcome

The forms, security, and standards section of Milestone 4 passed. The shared editor and Linux engine can inspect, fill, create, and flatten AcroForms; refuse XFA without mutation; open, edit, and re-encrypt password-protected files; protect signed PDFs with explicit mutation policies; inspect and conservatively repair existing tagged-PDF metadata and reading order; and validate PDF/A or PDF/UA through an optional veraPDF installation.

These features use contract version `0.7.0` and the same hosted-Linux UI, copy-on-write mutation path, history, verification, and export controls as the rest of the toolbox. Ordinary digital pages remain PDF objects. Form flattening happens only when the user presses the dedicated control.

## Forms

Deep inspection reports AcroForm field type, name, label, value, choices, flags, page, bounds, editability, scripts, and signature state. The engine supports text fields, checkboxes, combo boxes, and list boxes. It rejects read-only fields, invalid choices, duplicate names, unsupported field kinds, and out-of-page rectangles before committing.

The visible **Forms** workspace edits existing values, lets the user draw and define a new field, and exposes flattening as a separate destructive operation. Flattening bakes widget appearances into vector page content while retaining unrelated annotations. XFA detection at the catalog or AcroForm dictionary stops every AcroForm mutation and reports the unsupported boundary.

Browser dogfood filled the controlled form with `Ada Lovelace`, unchecked its checkbox, selected `Japan` and `Normal`, drew a `reference_id` text field with value `PDF-2026-07`, and flattened all five fields. The physical download is 2,436 bytes with SHA-256 `cc8c4993fdc5005b6567b13ac3d7e70093106d0d55cb9714594fa8aa7fcfe660`. Poppler reports `Form: none` and extracts `Ada Lovelace`, `Japan`, and `PDF-2026-07`; PyMuPDF, pikepdf, PDFium, QPDF, and Poppler all reopen it.

The useful frames are `outputs/milestone-4/forms-security-standards/browser-dogfood/screenshots/05-acroform-final-before-flatten.png` and `06-acroform-final-flattened.png`. The export is `outputs/milestone-4/forms-security-standards/browser-dogfood/exports/acroform-final-flattened.pdf`.

## Password-protected documents

The HTTP and frontend adapters accept a password only while opening the uploaded bytes. Passwords stay out of operation requests, artifacts, URLs, logs, persisted SQLite state, and restored sessions. The Linux document session remembers the authentication in memory and re-encrypts every edited export with the source AES-256 settings and permissions.

The real browser password prompt opened a controlled AES-256 file, changed its title to `Encrypted and edited`, language to `en-US`, and reader title preference, then downloaded a 2,450-byte encrypted PDF with SHA-256 `99e4869009505601497fe0866c84501de279e25012c01fc581a6911fcd8ddbcf`. QPDF rejects an empty password, accepts the original user password, and reports AESv3 streams, strings, and file encryption. Poppler reports `Encrypted: yes` and the edited title after authentication.

veraPDF validation refuses this document instead of putting its password on a process command line. The UI reports that boundary directly.

## Digital signatures

Inspection identifies signature fields and byte ranges while reporting pending cryptographic verification. Every mutation defaults to `reject`. A user can instead choose:

- `preserve`: eligible operations append an unsigned incremental revision and retain the exact signed prefix;
- `invalidate`: a full rewrite is allowed after explicit selection and can invalidate the prior digest.

The editor explains that preservation covers the original byte ranges while the new revision remains unsigned. Full-rewrite operations stay blocked in preserve mode.

The controlled original has SHA-256 `7c41619d906b1ea14c4a5fbb4020516d5993ed67c73d5420fff812126d5f9370`. After a preserved metadata edit, the download has SHA-256 `2063071fe2a7a79dc840f32498d2e06d22e9b80288c79f17b6d6daa3be85af72`; `pdfsig` reports a valid signature limited to the original byte ranges. A fresh explicit-invalidation edit has SHA-256 `fa1d9b86f1c76adf81d9aea7736face73b0bb119f55532177b330016fc93dfac`; `pdfsig` reports the expected `Digest Mismatch`. Both outputs remain syntactically valid and pass the five-reader verifier.

Screenshots `09-signed-locked.png`, `10-signed-preserved-revision.png`, and `15-signed-explicit-invalidation.png` show the three policies. Signing a new revision remains a separate key-management and trust milestone.

## Tagged PDF and accessibility

Accessibility inspection reports document language, metadata title, `DisplayDocTitle`, `MarkInfo`, `StructTreeRoot`, roles, titles, `ActualText`, alternate text, page references, parent and child xrefs, and exact sibling groups. Metadata repair updates the info dictionary and XMP title, language, reader-title preference, and `MarkInfo` only when a real structure tree exists.

Reading-order mutation accepts only an exact permutation of a known parent’s existing pure structure-element children. It checks child identity, parent backlinks, duplicates, and mixed MCID or dictionary kids. Mixed or ambiguous content is refused atomically. Role inference and semantic accessibility claims remain outside this operation.

The real tagged fixture changed title to `Tagged document remediated`, language to `en-GB`, and child order from `[11, 12]` to `[12, 11]`. The exported PDF remains tagged with three structure elements and renders with zero changed pixels at 144 DPI. Its SHA-256 is `d5a2c9bced8dd6660e63e405b12f1a47cf4b12019170a5f5785cfd44cd6ee2cc`; all five independent readers pass. The zero-delta report is `outputs/milestone-4/forms-security-standards/browser-dogfood/tagged-visual-diff/report.json`.

## PDF/A and PDF/UA validation

The optional validator integration uses veraPDF 1.30.2 from an installer with SHA-256 `6cc6341cb1af644044054b81f00a6590a7918abb18f762243de115258bcad838`. Its detached signature verified against fingerprint `13DD102B4DD69354D12DE5A83184863278B17FE7`; the published key is expired, while the signature remains valid and the expired-key condition remains recorded.

`standard.validate` is advertised only when the executable resolves from `VERAPDF_PATH` or `PATH`. A validation job is read-only and returns the profile, source hash, validator version, duration, passed and failed rule/check counts, and structured failures. The UI exposes PDF/A-1b, 2b, 2u, 3b, 3u, 4 and PDF/UA-1 and 2.

The five original fixtures all failed PDF/A-2b. Ghostscript 10.05.1 produced a conforming PDF/A-2b file for all five, but the measured results make conversion an explicit future export rather than an automatic fix:

| Fixture        |      Original to converted | Rendering and text                                      | Preserved or lost                    |
| -------------- | -------------------------: | ------------------------------------------------------- | ------------------------------------ |
| AcroForm       |       3,952 to 9,089 bytes | 0 changed pixels; 98.28 percent text similarity         | Four fields became zero              |
| Digital resume |     94,723 to 23,752 bytes | 7.19 and 4.53 percent page-pixel change; identical text | All ten bookmarks remained           |
| 25 MB scan     | 25,248,560 to 75,849 bytes | 0 changed pixels; identical text                        | Visible content remained             |
| Signed PDF     |       4,820 to 7,152 bytes | Visible content and text remained                       | One signature became zero            |
| Tagged PDF     |       2,232 to 7,370 bytes | 0 changed pixels; identical text                        | Three structure elements became zero |

Screenshots `12-tagged-pdfa-fail.png` and `14-pdfa-pass-but-tags-lost.png` show the product truth: the original tagged file fails three PDF/A-2b rules, while the converted file passes all 144 rules but is visibly reported as untagged. Automatic conversion is withheld until an export can preview and require consent for every feature loss.

## Regression caught during dogfood

The first rapid form replay changed three controls before the hosted mutation finished. The inspector briefly showed later choice values even though only the first operation committed; flattening then correctly baked the older PDF values. Frontend concurrency caused the defect; form appearance generation was correct.

The editor now uses a synchronous operation gate before React’s asynchronous busy render, rejects an overlapping mutation with a visible field-specific error, and keeps choice controls bound to inspected PDF state. The replay now leaves rejected choices at the true committed values. A focused web regression covers the gate, and the Linux form regression proves that a sequential `Japan` fill is present after flattening while `France` is absent.

## Validation

- The complete Python workspace passes 125 tests.
- Contract generation, Ultracite, TypeScript, and 46 Vitest tests across ten files pass.
- Ruff passes the standards, accessibility, security, forms, inspection, service, and regression files.
- `uv lock --check` passes.
- REUSE covers all 283 source files with zero violations; the dependency inventory covers 86 Python packages, 199 JavaScript packages, and seven assets with zero violations.
- Every physical browser export above passes QPDF and the applicable independent readers.

## Next boundary

Milestone 4 is complete. Milestone 5 moves heavy browser work off the UI thread, bounds history and render caches, measures browser OCR candidates against the Linux reference, and defines explicit device thresholds before recommending another execution profile.
