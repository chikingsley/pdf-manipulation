# edit-pdf

Linux digital-edit prototype and benchmark reference for the unified PDF Workbench. It is not a separate product from `pdf-pipeline`; both are intended to sit behind the shared engine contract in [`../../docs/architecture.md`](../../docs/architecture.md).

This prototype uses PyMuPDF 1.28.0, which is AGPL-or-commercial. The project has selected the open-source AGPL path for the local and hosted Linux engine. Keep exact version, source, license, notice, and corresponding-source records with any shipped service.

ClearScan is for *scanned* pages (pixels, no text, no font). This lane is for **digital PDFs that already carry real text and embedded fonts** (resumes, modern docs, most forms): the Acrobat "Edit PDF / treat it like a Word doc" experience.

Key idea: we do not invent or identify glyphs. The real font is already embedded in the file, so we **extract it and edit text on top of it**, keeping the native look.

## Which lane does a PDF belong in?

```bash
uv run edit-pdf classify path/to/file.pdf
```

- DIGITAL (real text layer + embedded fonts) -> this lane.
- SCAN (image, little/no text) -> the `pdf-pipeline` ClearScan lane.

## Edit text in its own font

```bash
uv run edit-pdf edit input.pdf out.pdf --find 'May 2018' --replace 'May 2019'
```

The tool finds the text, extracts the matching embedded font, removes the old text, and re-inserts the replacement in that font at the same baseline/size/color. It reports replacement characters missing from the embedded font subset. Historical running notes are in [`../../docs/archive/experiments/edit-pdf-2026-06.md`](../../docs/archive/experiments/edit-pdf-2026-06.md).
