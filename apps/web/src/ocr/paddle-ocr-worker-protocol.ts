import type { InitializationSummary, OcrResult } from "@paddleocr/paddleocr-js";

import type { BrowserOcrProfile } from "./browser-ocr-models";

export type PaddleOcrWorkerMethod = "dispose" | "init" | "predict";

export interface BrowserOcrCacheEntry {
  cached: boolean;
  name: string;
  sha256: string;
  sizeBytes: number;
}

export interface BrowserOcrCacheInfo {
  available: boolean;
  cacheName: string;
  entries: BrowserOcrCacheEntry[];
  totalCachedBytes: number;
  warning: string | null;
}

export interface BrowserOcrInitialization {
  cache: BrowserOcrCacheInfo;
  crossOriginIsolated: boolean;
  hardwareConcurrency: number;
  profile: BrowserOcrProfile;
  runtime: InitializationSummary;
}

export interface BrowserOcrRasterInput {
  height: number;
  rgba: Uint8ClampedArray<ArrayBuffer>;
  width: number;
}

export interface PaddleOcrWorkerRequest {
  kind: "worker-transport-request";
  payload: unknown;
  requestId: number;
  type: PaddleOcrWorkerMethod;
}

export interface PaddleOcrWorkerResponse {
  error?: {
    message: string;
    name: string;
    stack?: string;
  };
  kind: "worker-transport-response";
  payload?: unknown;
  requestId: number;
  status: "error" | "success";
}

export interface PaddleOcrRecognition {
  profile: BrowserOcrProfile;
  result: OcrResult;
}
