import { describe, expect, it } from "vitest";

import type { BrowserDevicePreflight } from "../src/ocr/browser-device-preflight";
import { recommendBrowserOcrExecution } from "../src/ocr/browser-ocr-recommendation";

const LETTER_PAGE = { height: 792, width: 612 };

function device(
  overrides: Partial<BrowserDevicePreflight> = {}
): BrowserDevicePreflight {
  return {
    cacheStorage: true,
    crossOriginIsolated: true,
    deviceMemoryGiB: 8,
    hardwareConcurrency: 8,
    imageBitmap: true,
    offscreenCanvas: true,
    secureContext: true,
    sharedArrayBuffer: true,
    storage: {
      availableBytes: 512 * 1024 * 1024,
      quotaBytes: 1024 * 1024 * 1024,
      usageBytes: 512 * 1024 * 1024,
    },
    wasmSimd: true,
    wasmThreads: true,
    webGpu: { adapter: null, available: false, reason: "unavailable" },
    worker: true,
    ...overrides,
  };
}

describe("browser OCR execution recommendation", () => {
  it("keeps a measured ten-page fast WASM job in the browser", () => {
    const result = recommendBrowserOcrExecution({
      device: device(),
      pages: Array.from({ length: 10 }, () => LETTER_PAGE),
      profile: "ppocr-v6-tiny-wasm",
    });

    expect(result).toEqual({
      estimatedSeconds: 30,
      maxRecommendedPages: 10,
      reasons: [],
      recommendedExecution: "browser",
    });
  });

  it("recommends Linux beyond the measured model-specific page limits", () => {
    const fast = recommendBrowserOcrExecution({
      device: device(),
      pages: Array.from({ length: 11 }, () => LETTER_PAGE),
      profile: "ppocr-v6-tiny-wasm",
    });
    const large = recommendBrowserOcrExecution({
      device: device(),
      pages: Array.from({ length: 4 }, () => LETTER_PAGE),
      profile: "ppocr-v6-small-wasm",
    });

    expect(fast.recommendedExecution).toBe("linux");
    expect(fast.reasons[0]).toContain("11 scan pages");
    expect(large.maxRecommendedPages).toBe(3);
    expect(large.recommendedExecution).toBe("linux");
  });

  it("tightens the page limit on a constrained device", () => {
    const result = recommendBrowserOcrExecution({
      device: device({ deviceMemoryGiB: 2, hardwareConcurrency: 2 }),
      pages: Array.from({ length: 4 }, () => LETTER_PAGE),
      profile: "ppocr-v6-tiny-wasm",
    });

    expect(result.maxRecommendedPages).toBe(3);
    expect(result.recommendedExecution).toBe("linux");
  });

  it("rejects an unavailable WebGPU route instead of substituting WASM", () => {
    const result = recommendBrowserOcrExecution({
      device: device(),
      pages: [LETTER_PAGE],
      profile: "ppocr-v6-tiny-webgpu",
    });

    expect(result.estimatedSeconds).toBeNull();
    expect(result.reasons).toContain("no usable WebGPU adapter is available");
    expect(result.recommendedExecution).toBe("linux");
  });
});
