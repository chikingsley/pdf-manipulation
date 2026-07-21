# Experiments

This directory contains runnable prototypes and deterministic fixture tools. It is not an active product package. Historical narrative has moved to [`../docs/archive/experiments/`](../docs/archive/experiments/).

- `make_fixture.py`: rebuild deterministic controlled PDF fixtures.
- `rebuild_page.py`: deduplicated scan-derived font prototype with a known fidelity ceiling.
- `scanfont_edit.py`: limited scan-derived editable-font proof.
- `simple_visible_edit.py`: early visible scan patch proof.
- `targets.toml`: local experiment target configuration.

Keep generated PDFs, images, JSONL, reports, and model artifacts under `runs/` or `outputs/`, not beside these scripts.
