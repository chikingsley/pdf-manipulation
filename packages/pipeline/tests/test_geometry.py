from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from pdf_pipeline.ocr.backends.rapidocr import orientation_engine
from pdf_pipeline.ocr.geometry import detect_orientation, estimate_deskew, orientation_score
from pdf_pipeline.ocr.schema import PageRecord
from PIL import Image
from pydantic import ValidationError

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
CONTROL_IMAGE = REPOSITORY_ROOT / "experiments/fixtures/control/control_source.png"


class FakeOrientationResult:
    def to_json(self) -> list[dict[str, object]]:
        return [
            {
                "box": [[10, 10], [110, 10], [110, 30], [10, 30]],
                "score": 0.9,
                "txt": "horizontal text",
            },
            {
                "box": [[150, 10], [170, 10], [170, 110], [150, 110]],
                "score": 0.9,
                "txt": "vertical text",
            },
        ]


def test_orientation_score_penalizes_vertical_text_lines() -> None:
    score, characters = orientation_score(FakeOrientationResult())

    expected = len("horizontal text") * 0.9 + len("vertical text") * 0.9 * 0.12
    assert score == pytest.approx(expected)
    assert characters == len("horizontal textvertical text")


def test_deskew_estimator_returns_the_correction_angle(tmp_path: Path) -> None:
    skewed = tmp_path / "skewed.png"
    with Image.open(CONTROL_IMAGE) as image:
        image.convert("RGB").rotate(-5, fillcolor="white").save(skewed)

    assert estimate_deskew(skewed) == pytest.approx(5, abs=0.75)


def test_real_pp_ocr_orientation_detects_clockwise_quarter_turn(tmp_path: Path) -> None:
    rotated = tmp_path / "rotated.png"
    with Image.open(CONTROL_IMAGE) as image:
        image.convert("RGB").rotate(-90, expand=True, fillcolor="white").save(rotated)
    engine = orientation_engine(SimpleNamespace(languages=["eng"], rapidocr_engine="openvino"))

    angle, confidence = detect_orientation(rotated, engine)

    assert angle == 90
    assert confidence >= 14


def test_canonical_page_record_rejects_a_box_outside_its_raster() -> None:
    with pytest.raises(ValidationError, match="exceeds the raster dimensions"):
        PageRecord.model_validate(
            {
                "dpi": 300,
                "height": 100,
                "lines": [
                    {
                        "bbox": {"bottom": 40, "left": 10, "right": 110, "top": 20},
                        "id": "p0001-l0001",
                        "text": "outside",
                        "words": [],
                    }
                ],
                "page_number": 1,
                "plain_text": "outside",
                "source_image": "page.png",
                "width": 100,
            }
        )
