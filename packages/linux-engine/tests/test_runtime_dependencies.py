from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

import cv2
import pytest


def test_ocr_runtime_uses_headless_opencv_without_openvino_telemetry() -> None:
    """Regression: the slim service must not require libGL or fork a telemetry sender."""
    assert cv2.__version__ == version("opencv-python-headless").rsplit(".", maxsplit=1)[0]
    with pytest.raises(PackageNotFoundError):
        version("opencv-python")
    with pytest.raises(PackageNotFoundError):
        version("openvino-telemetry")
