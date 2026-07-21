import type { PdfPageInfo } from "@pdf-manipulation/document-engine-contract";

import type { BrowserDevicePreflight } from "./browser-device-preflight";
import {
  type BrowserOcrProfile,
  browserOcrProfileDefinition,
} from "./browser-ocr-models";

const OCR_DPI = 300;
const LARGE_RASTER_PIXELS = 16_000_000;
const MODEL_STORAGE_MARGIN_BYTES = 16 * 1024 * 1024;
const NORMAL_PAGE_LIMIT = { small: 3, tiny: 10 } as const;
const CONSTRAINED_PAGE_LIMIT = { small: 1, tiny: 3 } as const;
const WASM_SECONDS_PER_PAGE = { small: 8.7, tiny: 3 } as const;

export interface BrowserOcrRecommendation {
  estimatedSeconds: number | null;
  maxRecommendedPages: number;
  reasons: string[];
  recommendedExecution: "browser" | "linux";
}

function rasterPixels(page: Pick<PdfPageInfo, "height" | "width">): number {
  const scale = OCR_DPI / 72;
  return Math.ceil(page.width * scale) * Math.ceil(page.height * scale);
}

export function recommendBrowserOcrExecution(options: {
  device: BrowserDevicePreflight;
  pages: Pick<PdfPageInfo, "height" | "width">[];
  profile: BrowserOcrProfile;
}): BrowserOcrRecommendation {
  const { device, pages, profile } = options;
  const definition = browserOcrProfileDefinition(profile);
  const constrainedDevice =
    device.hardwareConcurrency < 4 ||
    (device.deviceMemoryGiB !== null && device.deviceMemoryGiB < 4);
  const pageLimit = (
    constrainedDevice ? CONSTRAINED_PAGE_LIMIT : NORMAL_PAGE_LIMIT
  )[definition.tier];
  const reasons: string[] = [];

  if (!(device.worker && device.imageBitmap && device.wasmSimd)) {
    reasons.push(
      "this browser is missing a required worker, image, or WASM SIMD feature"
    );
  }
  if (definition.backend === "webgpu" && !device.webGpu.available) {
    reasons.push("no usable WebGPU adapter is available");
  }
  if (pages.length > pageLimit) {
    reasons.push(
      `${pages.length} scan pages exceed the measured ${pageLimit}-page ${definition.tier} model limit`
    );
  }
  if (pages.some((page) => rasterPixels(page) > LARGE_RASTER_PIXELS)) {
    reasons.push("at least one 300 DPI page raster exceeds 16 megapixels");
  }

  const modelBytes =
    definition.detection.sizeBytes + definition.recognition.sizeBytes;
  const availableStorage = device.storage.availableBytes;
  if (
    availableStorage !== null &&
    availableStorage < modelBytes + MODEL_STORAGE_MARGIN_BYTES
  ) {
    reasons.push(
      "browser storage cannot hold the selected model and safety margin"
    );
  }

  return {
    estimatedSeconds:
      definition.backend === "wasm"
        ? Number(
            (pages.length * WASM_SECONDS_PER_PAGE[definition.tier]).toFixed(1)
          )
        : null,
    maxRecommendedPages: pageLimit,
    reasons,
    recommendedExecution: reasons.length === 0 ? "browser" : "linux",
  };
}
