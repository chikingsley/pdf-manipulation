export const PADDLE_OCR_JS_VERSION = "0.4.2";
export const ONNX_RUNTIME_WEB_VERSION = "1.24.3";

export type BrowserOcrBackend = "wasm" | "webgpu";
export type BrowserOcrTier = "small" | "tiny";
export type BrowserOcrProfile =
  `ppocr-v6-${BrowserOcrTier}-${BrowserOcrBackend}`;

export interface BrowserOcrModelArtifact {
  name: string;
  role: "text-detection" | "text-recognition";
  sha256: string;
  sizeBytes: number;
  url: string;
  version: string;
}

export interface BrowserOcrProfileDefinition {
  backend: BrowserOcrBackend;
  detection: BrowserOcrModelArtifact;
  detectionModelName: string;
  recognition: BrowserOcrModelArtifact;
  recognitionModelName: string;
  tier: BrowserOcrTier;
}

const MODEL_ROOT =
  "https://paddle-model-ecology.bj.bcebos.com/paddlex/official_inference_model/paddle3.0.0";

const MODELS = {
  small: {
    detection: {
      name: "PP-OCRv6_small_det_onnx_infer.tar",
      role: "text-detection",
      sha256:
        "d218f6fbf0f1c23d2161bd6ac7f5eaa6104fa89955c09290497e31008e2618e4",
      sizeBytes: 9_891_840,
      url: `${MODEL_ROOT}/PP-OCRv6_small_det_onnx_infer.tar`,
      version: "PP-OCRv6 small",
    },
    detectionModelName: "PP-OCRv6_small_det",
    recognition: {
      name: "PP-OCRv6_small_rec_onnx_infer.tar",
      role: "text-recognition",
      sha256:
        "d267ab077a44a0eedb1ea8f8c542d263f211de8e9d7a029bf9fcfff7e5a88fb1",
      sizeBytes: 21_319_680,
      url: `${MODEL_ROOT}/PP-OCRv6_small_rec_onnx_infer.tar`,
      version: "PP-OCRv6 small",
    },
    recognitionModelName: "PP-OCRv6_small_rec",
  },
  tiny: {
    detection: {
      name: "PP-OCRv6_tiny_det_onnx_infer.tar",
      role: "text-detection",
      sha256:
        "ff6ab415b0a6e0c488550f2fb5d5046f1719848df220b2dc21b56402a65bc05d",
      sizeBytes: 1_792_000,
      url: `${MODEL_ROOT}/PP-OCRv6_tiny_det_onnx_infer.tar`,
      version: "PP-OCRv6 tiny",
    },
    detectionModelName: "PP-OCRv6_tiny_det",
    recognition: {
      name: "PP-OCRv6_tiny_rec_onnx_infer.tar",
      role: "text-recognition",
      sha256:
        "1e13b22717b1edd89d4cde4fda272b6c17d5b505c97c2baea99da1a3a2d54b29",
      sizeBytes: 4_526_080,
      url: `${MODEL_ROOT}/PP-OCRv6_tiny_rec_onnx_infer.tar`,
      version: "PP-OCRv6 tiny",
    },
    recognitionModelName: "PP-OCRv6_tiny_rec",
  },
} as const satisfies Record<
  BrowserOcrTier,
  Omit<BrowserOcrProfileDefinition, "backend" | "tier">
>;

const PROFILES = {
  "ppocr-v6-small-wasm": {
    ...MODELS.small,
    backend: "wasm",
    tier: "small",
  },
  "ppocr-v6-small-webgpu": {
    ...MODELS.small,
    backend: "webgpu",
    tier: "small",
  },
  "ppocr-v6-tiny-wasm": {
    ...MODELS.tiny,
    backend: "wasm",
    tier: "tiny",
  },
  "ppocr-v6-tiny-webgpu": {
    ...MODELS.tiny,
    backend: "webgpu",
    tier: "tiny",
  },
} as const satisfies Record<BrowserOcrProfile, BrowserOcrProfileDefinition>;

export function browserOcrProfileDefinition(
  profile: BrowserOcrProfile
): BrowserOcrProfileDefinition {
  return PROFILES[profile];
}

export function browserOcrModelArtifacts(): BrowserOcrModelArtifact[] {
  return [
    MODELS.small.detection,
    MODELS.small.recognition,
    MODELS.tiny.detection,
    MODELS.tiny.recognition,
  ];
}
