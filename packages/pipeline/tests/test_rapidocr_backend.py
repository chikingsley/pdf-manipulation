from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import Any

import pytest
from pdf_pipeline.ocr.backends import rapidocr


def test_rapidocr_engine_is_reused_within_but_not_across_worker_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    barrier = Barrier(2)
    created: list[object] = []

    def fake_rapidocr(*, params: dict[str, Any]) -> object:
        del params
        value = object()
        created.append(value)
        return value

    def get_twice() -> tuple[object, object]:
        first = rapidocr._get_rapidocr(engine="openvino", recognition_language="arabic")  # noqa: SLF001
        barrier.wait()
        second = rapidocr._get_rapidocr(engine="openvino", recognition_language="arabic")  # noqa: SLF001
        return first, second

    monkeypatch.setattr(rapidocr, "RapidOCR", fake_rapidocr)
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: get_twice(), range(2)))

    assert len(created) == 2
    assert all(first is second for first, second in results)
    assert results[0][0] is not results[1][0]


@pytest.mark.parametrize(
    ("engine", "parameter"),
    [
        ("paddle", "EngineConfig.paddle.use_cuda"),
        ("torch", "EngineConfig.torch.use_cuda"),
    ],
)
def test_gpu_profiles_explicitly_require_cuda(
    engine: rapidocr.RapidOcrEngineName,
    parameter: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_rapidocr(*, params: dict[str, Any]) -> object:
        captured.update(params)
        return object()

    monkeypatch.setattr(rapidocr, "RapidOCR", fake_rapidocr)

    rapidocr._create_rapidocr(engine=engine, recognition_language=None)  # noqa: SLF001

    assert captured[parameter] is True


def test_paddle_model_provenance_hashes_the_model_directory(tmp_path: Path) -> None:
    model = tmp_path / "PP-OCRv6_det_small"
    model.mkdir()
    (model / "inference.json").write_text("graph", encoding="utf-8")
    (model / "inference.pdiparams").write_bytes(b"weights")
    config = SimpleNamespace(
        lang_type=SimpleNamespace(value="ch"),
        model_root_dir=tmp_path,
        model_type=SimpleNamespace(value="small"),
        ocr_version=SimpleNamespace(value="PP-OCRv6"),
    )

    first = rapidocr._model_record(config, "text-detection", "paddle")  # noqa: SLF001
    second = rapidocr._model_record(config, "text-detection", "paddle")  # noqa: SLF001

    assert first.name == model.name
    assert first.sha256 == second.sha256


def test_profile_support_reports_the_versioned_torch_persian_gap() -> None:
    assert rapidocr.profile_support(engine="mnn", languages=("fas",)) == (True, None)

    supported, reason = rapidocr.profile_support(engine="torch", languages=("fas",))

    assert supported is False
    assert reason is not None
    assert "does not publish" in reason
    assert "torch" in reason
    assert "languages=fas" in reason
    assert "arabic_PP-OCRv5_rec_mobile" in reason
