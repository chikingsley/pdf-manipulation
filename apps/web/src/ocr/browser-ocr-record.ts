import type { OcrResult } from "@paddleocr/paddleocr-js";
import type {
  OcrPageRecord,
  OcrTimingRecord,
} from "@pdf-manipulation/document-engine-contract";

import {
  type BrowserOcrProfile,
  browserOcrProfileDefinition,
  ONNX_RUNTIME_WEB_VERSION,
  PADDLE_OCR_JS_VERSION,
} from "./browser-ocr-models";

export interface BrowserOcrRecordContext {
  dpi: number;
  pageNumber: number;
  profile: BrowserOcrProfile;
  sourceImage: string;
  sourceSha256: string;
}

function boundedExtent(
  values: number[],
  limit: number
): { maximum: number; minimum: number } {
  const minimum = Math.max(0, Math.min(limit - 0.01, ...values));
  const maximum = Math.min(limit, Math.max(minimum + 0.01, ...values));
  return { maximum, minimum };
}

export function paddleResultToOcrPage(
  result: OcrResult,
  context: BrowserOcrRecordContext
): OcrPageRecord {
  const definition = browserOcrProfileDefinition(context.profile);
  const lines = result.items.flatMap((item, index) => {
    const text = item.text.trim();
    if (!(text && item.poly.length)) {
      return [];
    }
    const horizontal = boundedExtent(
      item.poly.map(([x]) => x),
      result.image.width
    );
    const vertical = boundedExtent(
      item.poly.map(([, y]) => y),
      result.image.height
    );
    const bbox = {
      bottom: vertical.maximum,
      left: horizontal.minimum,
      right: horizontal.maximum,
      top: vertical.minimum,
    };
    const id = `p${context.pageNumber.toString().padStart(4, "0")}-l${(
      index + 1
    )
      .toString()
      .padStart(4, "0")}`;
    return [
      {
        bbox,
        confidence: item.score,
        id,
        text,
        words: [
          {
            bbox,
            confidence: item.score,
            corrected_text: null,
            id: `${id}-w0001`,
            text,
          },
        ],
      },
    ];
  });
  const mappingMs = Math.max(
    0,
    result.metrics.totalMs - result.metrics.detMs - result.metrics.recMs
  );
  const timing: OcrTimingRecord = {
    detection_ms: result.metrics.detMs,
    load_and_mapping_ms: mappingMs,
    recognition_ms: result.metrics.recMs,
    total_ms: result.metrics.totalMs,
  };

  return {
    artifact_version: "1.0.0",
    coordinate_space: {
      origin: "top-left",
      unit: "pixel",
      x_direction: "right",
      y_direction: "down",
    },
    dpi: context.dpi,
    engine: {
      models: [definition.detection, definition.recognition].map(
        ({ name, role, sha256, version }) => ({
          name,
          role,
          sha256,
          version,
        })
      ),
      name: "PaddleOCR.js",
      runtime: `onnxruntime-web-${definition.backend}`,
      runtime_version: ONNX_RUNTIME_WEB_VERSION,
      version: PADDLE_OCR_JS_VERSION,
    },
    height: result.image.height,
    lines,
    orientation: {
      applied_degrees: 0,
      confidence: 0,
      detected_degrees: 0,
    },
    page_number: context.pageNumber,
    plain_text: lines.map(({ text }) => text).join("\n"),
    source_image: context.sourceImage,
    source_sha256: context.sourceSha256,
    timing,
    warnings: [
      {
        code: "line_level_geometry",
        message:
          "PaddleOCR.js returns line polygons; each line is retained as one placement unit instead of inventing word boxes.",
      },
    ],
    width: result.image.width,
  };
}
