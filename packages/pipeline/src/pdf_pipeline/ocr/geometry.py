from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

MAX_ANALYSIS_DIMENSION = 1600
MAX_DESKEW_DEGREES = 15.0
MIN_DESKEW_LINES = 3
MIN_ORIENTATION_CHARACTERS = 8
MIN_ORIENTATION_BOX_POINTS = 3
POINT_COORDINATES = 2
ORIENTATION_ANGLES = (0, 90, 180, 270)
RIGHT_ANGLE = 90
HALF_TURN = 180
VERTICAL_TEXT_PENALTY = 0.12


def estimate_deskew(input_file: Path) -> float:
    rgb = _load_rgb(input_file)
    gray = cv2.cvtColor(_bounded_image(rgb), cv2.COLOR_RGB2GRAY)
    inverted = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    kernel_width = max(15, gray.shape[1] // 40)
    line_image = cv2.morphologyEx(
        inverted,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, 1)),
    )
    lines = cv2.HoughLinesP(
        line_image,
        1,
        np.pi / 1800,
        threshold=max(40, gray.shape[1] // 10),
        minLineLength=max(20, gray.shape[1] // 8),
        maxLineGap=max(5, gray.shape[1] // 30),
    )
    if lines is None:
        return 0.0
    candidates: list[tuple[float, float]] = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        delta_x = int(x2) - int(x1)
        delta_y = int(y2) - int(y1)
        angle = math.degrees(math.atan2(delta_y, delta_x))
        if angle > RIGHT_ANGLE:
            angle -= HALF_TURN
        elif angle < -RIGHT_ANGLE:
            angle += HALF_TURN
        if abs(angle) <= MAX_DESKEW_DEGREES:
            candidates.append((angle, math.hypot(delta_x, delta_y)))
    if len(candidates) < MIN_DESKEW_LINES:
        return 0.0
    return _weighted_median(candidates)


def detect_orientation(input_file: Path, ocr: Any) -> tuple[int, float]:  # noqa: ANN401
    rgb = _bounded_image(_load_rgb(input_file))
    candidates: list[tuple[float, int, int]] = []
    for angle in ORIENTATION_ANGLES:
        candidate = np.rot90(rgb, k=angle // 90)
        result = ocr(candidate, return_word_box=False, use_cls=False)
        score, characters = orientation_score(result)
        candidates.append((score, characters, angle))
    candidates.sort(reverse=True)
    best_score, best_characters, best_angle = candidates[0]
    runner_up = candidates[1][0]
    if best_characters < MIN_ORIENTATION_CHARACTERS or best_score <= 0:
        return 0, 0.0
    margin = max(best_score - runner_up, 0) / best_score
    confidence = min(15.0, margin * 25.0)
    return best_angle, confidence


def orientation_score(result: object) -> tuple[float, int]:
    to_json = getattr(result, "to_json", None)
    values = to_json() if callable(to_json) else result
    if not isinstance(values, list):
        return 0.0, 0
    total = 0.0
    characters = 0
    for value in values:
        if not isinstance(value, dict):
            continue
        text = str(value.get("txt") or value.get("text") or "").strip()
        box = value.get("box") or value.get("bbox")
        if text == "" or not isinstance(box, list | tuple) or len(box) < MIN_ORIENTATION_BOX_POINTS:
            continue
        try:
            first = _point(box[0])
            second = _point(box[1])
            third = _point(box[2])
            confidence = max(0.0, min(float(str(value.get("score", 0))), 1.0))
        except (TypeError, ValueError):
            continue
        baseline_length = math.dist(first, second)
        cross_length = math.dist(second, third)
        direction_weight = 1.0 if baseline_length >= cross_length else VERTICAL_TEXT_PENALTY
        characters += len(text)
        total += len(text) * confidence * direction_weight
    return total, characters


def _bounded_image(rgb: np.ndarray) -> np.ndarray:
    scale = min(1.0, MAX_ANALYSIS_DIMENSION / max(rgb.shape[:2]))
    if scale == 1:
        return rgb
    return cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def _load_rgb(input_file: Path) -> np.ndarray:
    with Image.open(input_file) as image:
        return np.asarray(image.convert("RGB"))


def _point(value: object) -> tuple[float, float]:
    if not isinstance(value, list | tuple) or len(value) < POINT_COORDINATES:
        raise TypeError("OCR orientation box point is invalid")
    return float(str(value[0])), float(str(value[1]))


def _weighted_median(values: list[tuple[float, float]]) -> float:
    total = sum(weight for _value, weight in values)
    threshold = total / 2
    cumulative = 0.0
    for value, weight in sorted(values):
        cumulative += weight
        if cumulative >= threshold:
            return value
    return 0.0
