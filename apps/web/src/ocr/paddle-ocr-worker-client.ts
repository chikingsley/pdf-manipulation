import type {
  NormalizedPipelineConfig,
  OcrResult,
} from "@paddleocr/paddleocr-js";

import { prepareBrowserOcrModels } from "./browser-ocr-model-cache";
import {
  type BrowserOcrProfile,
  browserOcrProfileDefinition,
  ONNX_RUNTIME_WEB_VERSION,
} from "./browser-ocr-models";
import type {
  BrowserOcrInitialization,
  BrowserOcrRasterInput,
  PaddleOcrRecognition,
  PaddleOcrWorkerMethod,
  PaddleOcrWorkerRequest,
  PaddleOcrWorkerResponse,
} from "./paddle-ocr-worker-protocol";

interface PendingRequest {
  reject: (reason: Error) => void;
  resolve: (value: unknown) => void;
}

export interface PaddleOcrWorkerTransport {
  onerror: ((event: ErrorEvent) => void) | null;
  onmessage: ((event: MessageEvent<PaddleOcrWorkerResponse>) => void) | null;
  postMessage: (
    message: PaddleOcrWorkerRequest,
    transfer: Transferable[]
  ) => void;
  terminate: () => void;
}

function createWorker(): PaddleOcrWorkerTransport {
  return new Worker(
    new URL(
      "../../node_modules/@paddleocr/paddleocr-js/dist/assets/worker-entry-C9UNuyOJ.js",
      import.meta.url
    ),
    { name: "paddle-ocr", type: "module" }
  );
}

function pipelineConfig(
  profile: BrowserOcrProfile,
  detectionUrl: string,
  recognitionUrl: string
): NormalizedPipelineConfig {
  const definition = browserOcrProfileDefinition(profile);
  return {
    assets: {
      det: { url: detectionUrl },
      rec: { url: recognitionUrl },
    },
    modelSelection: {
      textDetectionModelName: definition.detectionModelName,
      textRecognitionModelName: definition.recognitionModelName,
    },
    pipelineBatchSize: 1,
    pipelineName: "OCR",
    raw: {},
    runtimeDefaults: {
      text_det_box_thresh: 0.6,
      text_det_limit_side_len: 64,
      text_det_limit_type: "min",
      text_det_max_side_limit: 4000,
      text_det_thresh: 0.3,
      text_det_unclip_ratio: 1.5,
      text_rec_score_thresh: 0,
    },
    textDetectionBatchSize: 1,
    textRecognitionBatchSize: 6,
    unsupportedFeatures: [],
    warnings: [],
  };
}

export function browserOcrOrtOptions(profile: BrowserOcrProfile): {
  backend: "wasm" | "webgpu";
  disableWasmProxy: true;
  numThreads: 1;
  proxy: false;
  simd: true;
  wasmPaths: string;
} {
  return {
    backend: browserOcrProfileDefinition(profile).backend,
    disableWasmProxy: true,
    numThreads: 1,
    proxy: false,
    simd: true,
    wasmPaths: `https://cdn.jsdelivr.net/npm/onnxruntime-web@${ONNX_RUNTIME_WEB_VERSION}/dist/`,
  };
}

export class PaddleOcrWorkerClient {
  private nextRequestId = 1;

  private readonly pending = new Map<number, PendingRequest>();

  private readonly profile: BrowserOcrProfile;

  private state: "active" | "disposed" = "active";

  private readonly worker: PaddleOcrWorkerTransport;

  private constructor(
    profile: BrowserOcrProfile,
    worker: PaddleOcrWorkerTransport
  ) {
    this.profile = profile;
    this.worker = worker;
    worker.onmessage = ({ data }) => {
      const pending = this.pending.get(data.requestId);
      if (!pending) {
        return;
      }
      this.pending.delete(data.requestId);
      if (data.status === "error") {
        const error = new Error(data.error?.message ?? "Browser OCR failed");
        error.name = data.error?.name ?? "Error";
        error.stack = data.error?.stack;
        pending.reject(error);
      } else {
        pending.resolve(data.payload);
      }
    };
    worker.onerror = (event) => {
      this.failPending(new Error(event.message || "Browser OCR worker failed"));
    };
  }

  static async create(
    profile: BrowserOcrProfile,
    workerFactory: () => PaddleOcrWorkerTransport = createWorker
  ): Promise<{
    client: PaddleOcrWorkerClient;
    initialization: BrowserOcrInitialization;
  }> {
    const prepared = await prepareBrowserOcrModels(profile);
    const client = new PaddleOcrWorkerClient(profile, workerFactory());
    try {
      const payload = (await client.request("init", {
        options: {
          ortOptions: browserOcrOrtOptions(profile),
          pipelineConfig: pipelineConfig(
            profile,
            prepared.detectionUrl,
            prepared.recognitionUrl
          ),
        },
      })) as { summary: BrowserOcrInitialization["runtime"] };
      return {
        client,
        initialization: {
          cache: prepared.cache,
          crossOriginIsolated,
          hardwareConcurrency: navigator.hardwareConcurrency || 1,
          profile,
          runtime: payload.summary,
        },
      };
    } catch (error) {
      client.shutdown();
      throw error;
    } finally {
      prepared.revoke();
    }
  }

  dispose(): void {
    if (this.state === "disposed") {
      return;
    }
    void this.request("dispose", {})
      .catch(() => undefined)
      .finally(() => this.shutdown());
  }

  async recognize(input: BrowserOcrRasterInput): Promise<PaddleOcrRecognition> {
    const bitmap = await createImageBitmap(
      new ImageData(input.rgba, input.width, input.height)
    );
    const results = (await this.request(
      "predict",
      {
        params: {},
        sources: [{ imageBitmap: bitmap, kind: "imageBitmap" }],
      },
      [bitmap]
    )) as OcrResult[];
    const [result] = results;
    if (!result) {
      throw new Error("PaddleOCR.js returned no result for the page raster.");
    }
    return { profile: this.profile, result };
  }

  private failPending(error: Error): void {
    for (const pending of this.pending.values()) {
      pending.reject(error);
    }
    this.pending.clear();
  }

  private request(
    type: PaddleOcrWorkerMethod,
    payload: unknown,
    transfer: Transferable[] = []
  ): Promise<unknown> {
    if (this.state === "disposed") {
      return Promise.reject(new Error("The browser OCR worker was closed"));
    }
    const requestId = this.nextRequestId;
    this.nextRequestId += 1;
    return new Promise((resolve, reject) => {
      this.pending.set(requestId, { reject, resolve });
      this.worker.postMessage(
        {
          kind: "worker-transport-request",
          payload,
          requestId,
          type,
        },
        transfer
      );
    });
  }

  private shutdown(): void {
    if (this.state === "disposed") {
      return;
    }
    this.state = "disposed";
    this.worker.terminate();
    this.failPending(new Error("The browser OCR worker was closed"));
  }
}
