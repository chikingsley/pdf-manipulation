from __future__ import annotations

import json
from pathlib import Path

import pymupdf
from pdf_linux_engine.corpus import run_linux_corpus

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_PDF = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.pdf"


def test_real_corpus_runner_mutates_verifies_and_manifests_control_pdf(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(
        json.dumps(
            {
                "cases": [
                    {
                        "directEdit": {"find": "2026", "page": 1, "replace": "2027"},
                        "expectedLane": "digital",
                        "expectedPages": 1,
                        "id": "controlled-digital",
                        "input": str(CONTROL_PDF),
                        "required": True,
                    }
                ],
                "version": 1,
            }
        )
    )
    output_directory = tmp_path / "corpus"

    report = run_linux_corpus(manifest_path, output_directory, repository_root=REPOSITORY_ROOT)

    assert report["summary"] == {
        "failed": 0,
        "inputMissing": 0,
        "passed": 1,
        "requiredFailed": 0,
        "total": 1,
    }
    result = report["results"][0]
    assert result["proof"] == {
        "directEditSucceeded": True,
        "findOccurrenceReduced": True,
        "lane": True,
        "objectCountStable": True,
        "outputVerification": True,
        "pageCount": True,
        "revisionAdvanced": True,
        "sourceBytesPreserved": True,
        "sourceVerification": True,
        "visualPixelsChanged": True,
    }
    case_directory = output_directory / "controlled-digital"
    assert (case_directory / "before.png").is_file()
    assert (case_directory / "after.png").is_file()
    output = pymupdf.open(case_directory / "output.pdf")
    assert "CLEARSCAN EDIT TEST 2027" in output[0].get_text()
    artifact_manifest = json.loads((case_directory / "manifest.json").read_text())
    assert [artifact["name"] for artifact in artifact_manifest["evidence"]] == [
        "before.png",
        "after.png",
        "inspection.json",
        "source-verification.json",
        "output-verification.json",
    ]
