# Editor corpus

`manifest.json` mixes deterministic fixtures with optional real documents that exercise modern embedded fonts, degraded scans, Persian RTL text, malformed OCR boxes, and interoperability with OCRmyPDF output.

Run the executable audit from the repository root:

```sh
bun run corpus
```

It writes edited PDFs and `report.json` under `outputs/corpus-audit/`. Optional private/copyrighted inputs are never copied into the repository; a missing optional case is reported as skipped. Rebuild the controlled PDFs with:

```sh
uv run experiments/make_fixture.py experiments/fixtures/control
```
