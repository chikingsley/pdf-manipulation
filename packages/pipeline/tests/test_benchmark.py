from __future__ import annotations

from pathlib import Path

import pytest
from pdf_pipeline.ocr import benchmark


def test_benchmark_rejects_zero_page_workers(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="page workers must be at least one"):
        benchmark.run_ocr_benchmark(tmp_path / "missing.json", tmp_path / "output", page_workers=0)


def test_interval_union_counts_concurrent_ocr_once() -> None:
    intervals = [
        (1_000_000, 5_000_000),
        (3_000_000, 7_000_000),
        (10_000_000, 12_000_000),
    ]

    assert benchmark._interval_union_ms(intervals) == 8.0  # noqa: SLF001


def test_character_error_rate_covers_exact_substitution_and_empty_reference() -> None:
    assert benchmark._character_error_rate("scan", "scan") == 0  # noqa: SLF001
    assert benchmark._character_error_rate("scan", "span") == 0.25  # noqa: SLF001
    assert benchmark._character_error_rate("", "text") == 1  # noqa: SLF001


def test_summary_does_not_reward_an_engine_for_unsupported_cases() -> None:
    def profile(engine: str, milliseconds: float) -> dict[str, object]:
        return {
            "engine": {"runtime": engine},
            "encodedImageStreamsPreserved": True,
            "expectedTextFound": True,
            "imageContentPreserved": True,
            "pagePixelsPreserved": True,
            "pipeline": {"totalMs": milliseconds},
            "quality": {"exactText": True},
        }

    cases = [
        {
            "id": "english",
            "profiles": [profile("openvino", 10), profile("torch", 1)],
            "unsupportedProfiles": [],
            "geometryEquivalentAcrossEngines": True,
            "textEquivalentAcrossEngines": True,
        },
        {
            "id": "persian",
            "profiles": [profile("openvino", 10)],
            "unsupportedProfiles": [{"engine": "torch"}],
            "geometryEquivalentAcrossEngines": True,
            "textEquivalentAcrossEngines": True,
        },
    ]

    summary = benchmark._summary(cases, ("openvino", "torch"))  # noqa: SLF001

    assert summary["fastestCompletePipeline"] == "openvino"
    assert summary["fastestPipelineByCase"] == {"english": "torch", "persian": "openvino"}
    assert summary["byEngine"]["torch"]["unsupportedCases"] == ["persian"]
