from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

OCR_ARTIFACT_VERSION = "1.0.0"


class BBox(BaseModel):
    model_config = ConfigDict(frozen=True)

    left: float = Field(ge=0)
    top: float = Field(ge=0)
    right: float = Field(ge=0)
    bottom: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_extent(self) -> Self:
        if self.right <= self.left:
            raise ValueError("OCR box right must be greater than left")
        if self.bottom <= self.top:
            raise ValueError("OCR box bottom must be greater than top")
        return self

    @property
    def width(self) -> float:
        return max(self.right - self.left, 0.0)

    @property
    def height(self) -> float:
        return max(self.bottom - self.top, 0.0)


class WordRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    text: str
    bbox: BBox
    confidence: float | None = Field(default=None, ge=0, le=1)
    corrected_text: str | None = None


class LineRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    text: str
    bbox: BBox
    confidence: float | None = Field(default=None, ge=0, le=1)
    words: list[WordRecord] = Field(default_factory=list)


class CoordinateSpace(BaseModel):
    model_config = ConfigDict(frozen=True)

    origin: Literal["top-left"] = "top-left"
    unit: Literal["pixel"] = "pixel"
    x_direction: Literal["right"] = "right"
    y_direction: Literal["down"] = "down"


class OcrModelRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    role: Literal["text-detection", "text-recognition"]
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    version: str


class OcrEngineRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = "RapidOCR"
    runtime: str
    runtime_version: str
    version: str
    models: list[OcrModelRecord] = Field(default_factory=list)


class OcrOrientationRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    applied_degrees: Literal[0, 90, 180, 270] = 0
    confidence: float = Field(default=0, ge=0, le=1)
    detected_degrees: Literal[0, 90, 180, 270] = 0


class OcrTimingRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    detection_ms: float = Field(ge=0)
    load_and_mapping_ms: float = Field(ge=0)
    recognition_ms: float = Field(ge=0)
    total_ms: float = Field(ge=0)


class OcrWarning(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    message: str


class PageRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    artifact_version: Literal["1.0.0"] = OCR_ARTIFACT_VERSION
    coordinate_space: CoordinateSpace = Field(default_factory=CoordinateSpace)
    source_image: str
    page_number: int
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    dpi: float = Field(gt=0)
    plain_text: str
    lines: list[LineRecord] = Field(default_factory=list)
    engine: OcrEngineRecord | None = None
    orientation: OcrOrientationRecord = Field(default_factory=OcrOrientationRecord)
    source_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    timing: OcrTimingRecord | None = None
    warnings: list[OcrWarning] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_boxes_inside_page(self) -> Self:
        for line in self.lines:
            boxes = [line.bbox, *(word.bbox for word in line.words)]
            for box in boxes:
                if box.right > self.width or box.bottom > self.height:
                    message = f"OCR box on page {self.page_number} exceeds the raster dimensions"
                    raise ValueError(message)
        return self

    @property
    def words(self) -> list[WordRecord]:
        return [word for line in self.lines for word in line.words]


class OverlayBox(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    bbox: BBox
    label: str | None = None
    text: str | None = None
    confidence: float | None = None


class OverlayPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    page_number: int
    width: float
    height: float
    boxes: list[OverlayBox] = Field(default_factory=list)


class ReconcileCorrection(BaseModel):
    model_config = ConfigDict(frozen=True)

    word_id: str
    text: str
    reason: str | None = None


class ReconcileResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    page_number: int
    corrections: list[ReconcileCorrection] = Field(default_factory=list)
