import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import type {
  DocumentEngine,
  EngineCapabilities,
  LoadedPdfDocument,
  RenderedPdfPage,
  SearchablePdfOptions,
  SearchablePdfResult,
  SignatureMutationPolicy,
} from "@pdf-manipulation/document-engine-contract";

import {
  type BrowserOcrProfile,
  browserOcrProfileDefinition,
  ONNX_RUNTIME_WEB_VERSION,
  PADDLE_OCR_JS_VERSION,
} from "../ocr/browser-ocr-models";
import { paddleResultToOcrPage } from "../ocr/browser-ocr-record";
import { PaddleOcrWorkerClient } from "../ocr/paddle-ocr-worker-client";
import type {
  PdfiumWorkerMethod,
  PdfiumWorkerRequest,
  PdfiumWorkerResponse,
} from "./pdfium-worker-protocol";

type PromiseMethodName = {
  [Method in keyof DocumentEngine]: DocumentEngine[Method] extends (
    ...args: never[]
  ) => Promise<unknown>
    ? Method
    : never;
}[keyof DocumentEngine];

type LocalPromiseMethodName = "createSearchablePdf" | "getCapabilities";
type RemotePromiseMethodName = Exclude<
  PromiseMethodName,
  LocalPromiseMethodName
>;

const REMOTE_METHODS = {
  addAnnotation: true,
  addHeaderFooter: true,
  addLink: true,
  addPageMargins: true,
  addPageNumbers: true,
  addSearchableTextLayer: true,
  addWatermark: true,
  applyRedactions: true,
  compareDocument: true,
  createFormField: true,
  cropPages: true,
  deleteAnnotation: true,
  deleteImage: true,
  deleteLink: true,
  deletePage: true,
  duplicatePage: true,
  extractPages: true,
  extractText: true,
  fillFormField: true,
  flattenFormFields: true,
  getDocumentModel: true,
  getInspection: true,
  getTextRuns: true,
  insertImage: true,
  insertPages: true,
  load: true,
  mergeDocuments: true,
  movePage: true,
  normalizePageBoxes: true,
  patchScanRegion: true,
  reflowText: true,
  renderPage: true,
  reorderPages: true,
  replaceImage: true,
  replaceText: true,
  resizePages: true,
  rotatePage: true,
  save: true,
  setOutline: true,
  setStructureReadingOrder: true,
  splitDocument: true,
  transformImage: true,
  unlockDocument: true,
  updateAccessibilityMetadata: true,
  updateMetadata: true,
  validateStandard: true,
} satisfies Record<RemotePromiseMethodName, true>;

export interface BrowserOcrControls {
  setBrowserOcrProfile: (profile: BrowserOcrProfile) => void;
}

export type BrowserWorkerDocumentEngine = DocumentEngine & BrowserOcrControls;

interface PendingRequest {
  reject: (reason: Error) => void;
  resolve: (value: unknown) => void;
}

export interface PdfiumWorkerTransport {
  onerror: ((event: ErrorEvent) => void) | null;
  onmessage: ((event: MessageEvent<PdfiumWorkerResponse>) => void) | null;
  postMessage: (message: PdfiumWorkerRequest) => void;
  terminate: () => void;
}

function createWorker(): PdfiumWorkerTransport {
  return new Worker(
    new URL("./pdfium-document-engine.worker.ts", import.meta.url),
    {
      name: "pdfium-document-engine",
      type: "module",
    }
  );
}

export class PdfiumWorkerDocumentEngine {
  private document: LoadedPdfDocument | null = null;

  private state: "active" | "disposed" = "active";

  private ocrClient: PaddleOcrWorkerClient | null = null;

  private ocrProfile: BrowserOcrProfile = "ppocr-v6-tiny-wasm";

  private nextRequestId = 1;

  private readonly pending = new Map<number, PendingRequest>();

  private readonly worker: PdfiumWorkerTransport;

  private constructor(worker: PdfiumWorkerTransport) {
    this.worker = worker;
    worker.onmessage = ({ data }) => {
      const pending = this.pending.get(data.id);
      if (!pending) {
        return;
      }
      this.pending.delete(data.id);
      this.document = data.document;
      if (data.error) {
        const error = new Error(data.error.message);
        error.name = data.error.name;
        error.stack = data.error.stack;
        pending.reject(error);
        return;
      }
      pending.resolve(data.result);
    };
    worker.onerror = (event) => {
      this.failPending(new Error(event.message || "PDFium worker failed"));
    };
  }

  static async create(
    workerFactory: () => PdfiumWorkerTransport = createWorker
  ): Promise<BrowserWorkerDocumentEngine> {
    const adapter = new PdfiumWorkerDocumentEngine(workerFactory());
    const engine = adapter.asDocumentEngine();
    try {
      await adapter.request("initialize", []);
      return engine;
    } catch (error) {
      adapter.shutdown();
      throw error;
    }
  }

  close(): void {
    this.document = null;
    void this.request("close", []).catch(() => undefined);
  }

  dispose(): void {
    if (this.state === "disposed") {
      return;
    }
    void this.request("dispose", [])
      .catch(() => undefined)
      .finally(() => this.shutdown());
  }

  async createSearchablePdf(
    options: SearchablePdfOptions = {}
  ): Promise<SearchablePdfResult> {
    if (options.languages?.some((language) => language !== "eng")) {
      throw new Error(
        "The measured browser PP-OCRv6 profile supports English and Latin-script pages only; choose a Linux engine for Persian OCR."
      );
    }
    const document = this.getDocument();
    const pageIndexes =
      options.pageIndexes ?? document.pages.map(({ index }) => index);
    const sourceBytes = (await this.request("save", [])) as Uint8Array;
    const sourceSha256 = bytesToHex(sha256(sourceBytes));
    const client = await this.ensureOcrClient();
    const records: SearchablePdfResult["records"] = [];
    const dpi = 300;

    const recognizeAt = async (position: number): Promise<void> => {
      const pageIndex = pageIndexes[position];
      if (pageIndex === undefined) {
        return;
      }
      const rendered = (await this.request("renderPage", [
        pageIndex,
        dpi / 72,
      ])) as RenderedPdfPage;
      const recognition = await client.recognize({
        height: rendered.height,
        rgba: rendered.rgba,
        width: rendered.width,
      });
      records.push(
        paddleResultToOcrPage(recognition.result, {
          dpi,
          pageNumber: pageIndex + 1,
          profile: recognition.profile,
          sourceImage: document.name,
          sourceSha256,
        })
      );
      await recognizeAt(position + 1);
    };

    await recognizeAt(0);
    const layer = (await this.request("addSearchableTextLayer", [
      records,
    ])) as Omit<SearchablePdfResult, "records" | "runtime">;
    return {
      ...layer,
      records,
      runtime: `onnxruntime-web-${browserOcrProfileDefinition(this.ocrProfile).backend}`,
    };
  }

  async getCapabilities(): Promise<EngineCapabilities> {
    const capabilities = (await this.request(
      "getCapabilities",
      []
    )) as EngineCapabilities;
    const definition = browserOcrProfileDefinition(this.ocrProfile);
    return {
      ...capabilities,
      acceleration: [
        ...capabilities.acceleration,
        {
          available: "gpu" in navigator,
          kind: "webgpu",
          version: ONNX_RUNTIME_WEB_VERSION,
        },
      ],
      capabilities: [...capabilities.capabilities, "ocr.searchable-pdf.create"],
      engine: {
        ...capabilities.engine,
        libraries: [
          ...capabilities.engine.libraries,
          {
            licenseSpdx: "Apache-2.0",
            name: "@paddleocr/paddleocr-js",
            source:
              "https://github.com/PaddlePaddle/PaddleOCR/tree/main/paddleocr-js",
            version: PADDLE_OCR_JS_VERSION,
          },
          {
            licenseSpdx: "MIT",
            name: "onnxruntime-web",
            source: "https://github.com/microsoft/onnxruntime",
            version: ONNX_RUNTIME_WEB_VERSION,
          },
          {
            licenseSpdx: "Apache-2.0",
            name: "@techstark/opencv-js",
            source: "https://github.com/TechStark/opencv-js",
            version: "4.10.0-release.1",
          },
        ],
        licenses: [
          ...capabilities.engine.licenses,
          {
            name: "Apache License 2.0",
            scope: "PaddleOCR.js and OpenCV.js browser OCR pipeline",
            spdx: "Apache-2.0",
          },
          {
            name: "MIT",
            scope: "ONNX Runtime Web browser inference runtime",
            spdx: "MIT",
          },
        ],
      },
      limits: {
        ...capabilities.limits,
        maxOcrPageWorkers: 1,
      },
      models: [definition.detection, definition.recognition].map(
        ({ name, role, sha256: modelSha256, version }) => ({
          name,
          role,
          runtime: `onnxruntime-web-${definition.backend}`,
          sha256: modelSha256,
          version,
        })
      ),
    };
  }

  getDocument(): LoadedPdfDocument {
    if (!this.document) {
      throw new Error("No PDF is loaded");
    }
    return this.document;
  }

  setSignatureMutationPolicy(policy: SignatureMutationPolicy): void {
    void this.request("setSignatureMutationPolicy", [policy]).catch(
      () => undefined
    );
  }

  setBrowserOcrProfile(profile: BrowserOcrProfile): void {
    browserOcrProfileDefinition(profile);
    if (profile === this.ocrProfile) {
      return;
    }
    this.ocrClient?.dispose();
    this.ocrClient = null;
    this.ocrProfile = profile;
  }

  private asDocumentEngine(): BrowserWorkerDocumentEngine {
    return new Proxy(this, {
      get: (target, property, receiver) => {
        if (
          typeof property === "string" &&
          Object.hasOwn(REMOTE_METHODS, property)
        ) {
          return (...args: unknown[]) =>
            target.request(property as RemotePromiseMethodName, args);
        }
        const value = Reflect.get(target, property, receiver);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }) as unknown as BrowserWorkerDocumentEngine;
  }

  private failPending(error: Error): void {
    for (const pending of this.pending.values()) {
      pending.reject(error);
    }
    this.pending.clear();
  }

  private async ensureOcrClient(): Promise<PaddleOcrWorkerClient> {
    if (this.ocrClient) {
      return this.ocrClient;
    }
    const { client } = await PaddleOcrWorkerClient.create(this.ocrProfile);
    this.ocrClient = client;
    return client;
  }

  private request(
    method: PdfiumWorkerMethod,
    args: unknown[]
  ): Promise<unknown> {
    if (this.state === "disposed") {
      return Promise.reject(new Error("The PDFium worker is no longer active"));
    }
    const id = this.nextRequestId;
    this.nextRequestId += 1;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { reject, resolve });
      this.worker.postMessage({ args, id, method });
    });
  }

  private shutdown(): void {
    if (this.state === "disposed") {
      return;
    }
    this.state = "disposed";
    this.ocrClient?.dispose();
    this.ocrClient = null;
    this.worker.terminate();
    this.failPending(new Error("The PDFium worker was closed"));
  }
}
