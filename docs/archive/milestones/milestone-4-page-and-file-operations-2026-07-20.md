# Milestone 4: Page and file operations

Date: 2026-07-20

## Outcome

The page-and-file section of Milestone 4 passed. The Linux engine can merge, split, extract, duplicate, reorder, rotate, delete, insert, crop, resize, normalize page boxes, and add margins without rasterizing ordinary digital or scanned pages. Every operation uses the shared document-engine contract, copy-on-write mutation, five-reader verification, deterministic output naming, SHA-256 manifests, and the same undo/redo path used by text and scan editing.

The visible **Organize** workspace now exposes the implemented operations rather than placeholder tools. A page selection can drive batch rotation, extraction, duplication, crop, resize, margins, and box normalization. Document-level merge and all five split strategies produce verified output records with explicit download links.

## Structural engine decision

The reference path uses pikepdf/libqpdf for object-preserving page assembly, selection, merge, split, crop, and box normalization. PyMuPDF is used only when a vector page must be recomposed for resize or margins because it provides measured content placement and link transformation.

Resize and margin operations reject rotated pages, annotations, and form widgets until those objects can be transformed safely. The rejection reports the unsupported limitation before mutation and preserves every affected object.

The final structural benchmark ran 88 isolated measurements against PDFium 5.10.1, Poppler 26.06.0, PyMuPDF 1.28.0, pikepdf 10.9.1, and QPDF 12.3.2. It covered the controlled digital PDF, the current two-page resume, the 25,248,570-byte controlled scan, password encryption, and a truncated input.

| Reorder case   | Candidate | Warm median | Peak memory |      Output size | Raw page streams |
| -------------- | --------- | ----------: | ----------: | ---------------: | ---------------- |
| Current resume | pikepdf   |     6.81 ms |    155.7 MB |     26,135 bytes | Preserved        |
| Current resume | PyMuPDF   |     7.16 ms |    155.7 MB |     25,802 bytes | Preserved        |
| Current resume | QPDF      |    18.26 ms |    155.1 MB |     21,785 bytes | Preserved        |
| 25 MB scan     | pikepdf   |   110.24 ms |    258.0 MB | 25,248,597 bytes | Preserved        |
| 25 MB scan     | PyMuPDF   |    82.07 ms |    255.9 MB | 25,248,538 bytes | Preserved        |
| 25 MB scan     | QPDF      |   126.89 ms |    229.3 MB |     59,166 bytes | Rewritten        |

PyMuPDF was the fastest aggregate reorder candidate because it led on the large scan. Pikepdf was selected for the reference structural path because it preserved that scan's encoded image and page-content streams byte-for-byte while remaining within 28.2 ms and 2.1 MB of PyMuPDF on that case. The reference engine therefore prioritizes pikepdf's byte preservation while the benchmark continues to report PyMuPDF as the fastest option.

All three candidates preserved page order, page boxes, links, metadata, readable text, and encryption on the applicable reorder cases. Pikepdf, PyMuPDF, and QPDF repaired and reordered the truncated input. PDFium rejected that malformed input during inspection and verification; those two failures remain recorded instead of being converted into a silent fallback. The complete machine-readable report is under `outputs/milestone-4/structural-benchmark/`.

## Split and manifest behavior

The engine supports:

- inclusive page ranges;
- selected page groups, including noncontiguous groups;
- bookmark boundaries at a requested outline level;
- a maximum output byte size;
- rendered blank-page detection with configurable ink and white thresholds.

Names are deterministic and sanitized. Outputs use ordered `part-001` labels plus the selected page range or bookmark title. Every result manifest records the operation, source document ID, source name, selected page indexes, source hash and size, output name, output page indexes, output hash, and output size.

The real browser split produced `m4-source-resume.part-001.page-1.pdf` and `m4-source-resume.part-002.page-2.pdf`. A physical Chrome download of the first output was 22,805 bytes with SHA-256 `8c50abcb550f5f916a64c6467560a8b54438e893b4722547dd3ee0a5cd7c3f40`. QPDF reported no syntax or stream errors, Poppler reported one 612 × 792 point page, and Poppler text extraction began with the expected resume name and contact block.

## Product dogfood

The persistent Kasm Chrome session exercised the hosted-Linux adapter against the current resume and controlled digital fixture:

- merge changed two pages to three and changed the document name; undo restored both the original two-page bytes and original name, and redo restored both merged states;
- insertion placed the controlled PDF after page one and exposed its expected `CLEARSCAN EDIT TEST 2026` text on page two;
- reorder `2, 1` moved the original first-page content to page two;
- two-step deletion reduced the document from two pages to one and cleared the now-invalid page selection;
- crop changed 612 × 792 point pages to 592 × 772, resize changed the selected page to 500 × 792, and 18-point margins changed it to 648 × 828; every undo restored 612 × 792;
- range and page-group split strategies both produced two verified download records;
- merge, insert, reorder, delete, crop, resize, and margins all remained on the same atomic history path.

Screenshots are under `outputs/milestone-4/browser-dogfood/screenshots/`, including `merge-redo-history-fixed.png`, `inserted-controlled-page.png`, `reordered-page-two-is-original-page-one.png`, `cropped-pages-592x772.png`, and `resized-page-500x792.png`.

## Regressions caught

Dogfooding caught two state defects:

- merge history initially restored the PDF bytes but retained the merged filename after undo; history now stores the before and after document names with the corresponding bytes;
- deleting a page could leave a selection outside the new page count; refresh now retains only selections valid for the current document.

Both behaviors have focused regression coverage, and the merge sequence was replayed in the visible app after the fix.

## Validation

- Python workspace: 106 tests pass, including structural candidate preservation, every split strategy, merge/insert/reorder/duplicate, real scan stream preservation, box transforms, links, service manifests, derived-document hashes, and explicit transform rejection.
- Linux engine: Ruff formatting and lint pass; `ty` passes.
- Web and contract: generated schemas are current; Ultracite and TypeScript pass; 35 Vitest tests pass.
- Benchmark: 86 of 88 measurements pass; the two PDFium truncated-input rejections retain exact errors as expected evidence.
- Independent output: the physically downloaded split PDF passes QPDF syntax verification, Poppler metadata inspection, and Poppler text extraction.

## Next boundary

Milestone 4 remains active. The next capability group is content and review: annotations, links, images, bookmarks, metadata, headers and footers, page numbers, watermarks, verified redaction, and document comparison. Forms, encryption, signatures, tagged PDF, and PDF/A follow through the same inspection and operation contracts.
