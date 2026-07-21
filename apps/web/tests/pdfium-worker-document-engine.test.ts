import type {
  EngineCapabilities,
  LoadedPdfDocument,
} from "@pdf-manipulation/document-engine-contract";
import { DOCUMENT_ENGINE_CONTRACT_VERSION } from "@pdf-manipulation/document-engine-contract";
import { describe, expect, it } from "vitest";

import {
  PdfiumWorkerDocumentEngine,
  type PdfiumWorkerTransport,
} from "../src/engine/pdfium-worker-document-engine";
import type {
  PdfiumWorkerRequest,
  PdfiumWorkerResponse,
} from "../src/engine/pdfium-worker-protocol";

const DOCUMENT: LoadedPdfDocument = {
  lane: "digital",
  name: "worker.pdf",
  pageCount: 1,
  pages: [
    {
      classification: {
        confidence: 1,
        evidence: {
          fullPageImageCount: 0,
          hiddenTextCharacterCount: 0,
          hiddenTextObjectCount: 0,
          imageCoverage: 0,
          imageObjectCount: 0,
          visibleTextCharacterCount: 10,
          visibleTextObjectCount: 1,
        },
        reasons: ["visible_digital_text"],
      },
      height: 792,
      imageCoverage: 0,
      imageObjectCount: 0,
      index: 0,
      lane: "digital",
      rotation: 0,
      textCharacterCount: 10,
      textObjectCount: 1,
      width: 612,
    },
  ],
};

const CAPABILITIES = {
  acceleration: [{ available: true, kind: "wasm" }],
  capabilities: ["document.load", "page.render"],
  contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
  engine: {
    execution: "browser",
    id: "test-worker",
    libraries: [],
    licenses: [],
    name: "Test worker",
    version: "1",
  },
  limits: {
    maxConcurrentJobs: 1,
    supportsCancellation: false,
    supportsStreamingProgress: false,
  },
  models: [],
} satisfies EngineCapabilities;

class FakeWorker implements PdfiumWorkerTransport {
  onerror: ((event: ErrorEvent) => void) | null = null;

  onmessage: ((event: MessageEvent<PdfiumWorkerResponse>) => void) | null =
    null;

  readonly requests: PdfiumWorkerRequest[] = [];

  terminated = false;

  postMessage(message: PdfiumWorkerRequest): void {
    this.requests.push(message);
    queueMicrotask(() => {
      let document: LoadedPdfDocument | null = null;
      let result: unknown;
      if (message.method === "getCapabilities") {
        result = CAPABILITIES;
      } else if (message.method === "load") {
        document = DOCUMENT;
        result = DOCUMENT;
      } else if (message.method === "renderPage") {
        document = DOCUMENT;
        result = {
          height: 1,
          rgba: new Uint8ClampedArray([1, 2, 3, 4]),
          width: 1,
        };
      }
      this.onmessage?.(
        new MessageEvent("message", {
          data: { document, id: message.id, result },
        })
      );
    });
  }

  terminate(): void {
    this.terminated = true;
  }
}

describe("PDFium worker document engine", () => {
  it("proxies the contract and keeps synchronous document state current", async () => {
    const worker = new FakeWorker();
    const engine = await PdfiumWorkerDocumentEngine.create(() => worker);

    expect((await engine.getCapabilities()).engine.id).toBe("test-worker");
    await engine.load(new Uint8Array([1, 2, 3]), "worker.pdf");
    expect(engine.getDocument()).toEqual(DOCUMENT);
    expect(await engine.renderPage(0, 1)).toMatchObject({
      height: 1,
      width: 1,
    });
    expect(worker.requests.map(({ method }) => method)).toEqual([
      "initialize",
      "getCapabilities",
      "load",
      "renderPage",
    ]);
  });

  it("preserves setter ordering before a mutation and terminates on dispose", async () => {
    const worker = new FakeWorker();
    const engine = await PdfiumWorkerDocumentEngine.create(() => worker);

    engine.setSignatureMutationPolicy("invalidate");
    await engine.load(new Uint8Array([1]), "worker.pdf");
    expect(worker.requests.map(({ method }) => method)).toEqual([
      "initialize",
      "setSignatureMutationPolicy",
      "load",
    ]);

    engine.dispose();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(worker.terminated).toBe(true);
  });
});
