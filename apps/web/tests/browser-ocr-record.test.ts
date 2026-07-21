import type { OcrResult } from "@paddleocr/paddleocr-js";
import { ocrPageRecordSchema } from "@pdf-manipulation/document-engine-contract";
import { describe, expect, it } from "vitest";

import { paddleResultToOcrPage } from "../src/ocr/browser-ocr-record";

const RESULT: OcrResult = {
  image: { height: 200, width: 300 },
  items: [
    {
      poly: [
        [10, 20],
        [110, 20],
        [110, 40],
        [10, 40],
      ],
      score: 0.98,
      text: "Real PDF text",
    },
  ],
  metrics: {
    detectedBoxes: 1,
    detMs: 12,
    recMs: 8,
    recognizedCount: 1,
    totalMs: 25,
  },
  runtime: {
    detProvider: "wasm",
    recProvider: "wasm",
    requestedBackend: "wasm",
    webgpuAvailable: false,
  },
};

describe("browser OCR canonical record", () => {
  it("preserves measured line geometry without inventing word boxes", () => {
    const record = paddleResultToOcrPage(RESULT, {
      dpi: 300,
      pageNumber: 1,
      profile: "ppocr-v6-tiny-wasm",
      sourceImage: "scan.pdf",
      sourceSha256:
        "05b133d0e4a802bb3886e7db819d38c983f22d3e1c138ec023f49aa5b586abd9",
    });

    expect(ocrPageRecordSchema.parse(record)).toEqual(record);
    expect(record.lines[0]?.words).toHaveLength(1);
    expect(record.lines[0]?.words[0]?.bbox).toEqual(record.lines[0]?.bbox);
    expect(record.engine).toMatchObject({
      name: "PaddleOCR.js",
      runtime: "onnxruntime-web-wasm",
      runtime_version: "1.24.3",
      version: "0.4.2",
    });
    expect(record.timing?.load_and_mapping_ms).toBe(5);
    expect(record.warnings?.[0]?.code).toBe("line_level_geometry");
  });
});
