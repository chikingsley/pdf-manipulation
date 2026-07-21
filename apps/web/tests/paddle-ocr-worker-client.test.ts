import { describe, expect, it } from "vitest";

import { browserOcrOrtOptions } from "../src/ocr/paddle-ocr-worker-client";

describe("PaddleOCR.js worker options", () => {
  it("keeps nested ONNX Runtime WASM inference single-threaded", () => {
    expect(browserOcrOrtOptions("ppocr-v6-tiny-wasm")).toMatchObject({
      backend: "wasm",
      disableWasmProxy: true,
      numThreads: 1,
      proxy: false,
      simd: true,
    });
  });

  it("requests WebGPU explicitly without changing the thread policy", () => {
    expect(browserOcrOrtOptions("ppocr-v6-small-webgpu")).toMatchObject({
      backend: "webgpu",
      numThreads: 1,
    });
  });
});
