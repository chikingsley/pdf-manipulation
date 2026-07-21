import pdfiumWasmUrl from "@embedpdf/pdfium/pdfium.wasm?url";
import type { LoadedPdfDocument } from "@pdf-manipulation/document-engine-contract";

import { PdfiumDocumentEngine } from "./pdfium-document-engine";
import type {
  PdfiumWorkerRequest,
  PdfiumWorkerResponse,
  SerializedWorkerError,
} from "./pdfium-worker-protocol";

interface PdfiumWorkerScope {
  onmessage: ((event: MessageEvent<PdfiumWorkerRequest>) => void) | null;
  postMessage: (
    message: PdfiumWorkerResponse,
    transfer: Transferable[]
  ) => void;
}

const workerScope = self as unknown as PdfiumWorkerScope;
let engine: PdfiumDocumentEngine | null = null;
let sequence = Promise.resolve();

function currentDocument(): LoadedPdfDocument | null {
  if (!engine) {
    return null;
  }
  try {
    return engine.getDocument();
  } catch {
    return null;
  }
}

function serializedError(error: unknown): SerializedWorkerError {
  if (error instanceof Error) {
    return {
      message: error.message,
      name: error.name,
      stack: error.stack,
    };
  }
  return {
    message: String(error),
    name: "Error",
  };
}

function resultTransferables(value: unknown): Transferable[] {
  const buffers = new Set<ArrayBuffer>();
  const visited = new WeakSet<object>();

  const visit = (candidate: unknown): void => {
    if (candidate instanceof ArrayBuffer) {
      buffers.add(candidate);
      return;
    }
    if (ArrayBuffer.isView(candidate)) {
      if (candidate.buffer instanceof ArrayBuffer) {
        buffers.add(candidate.buffer);
      }
      return;
    }
    if (!(candidate && typeof candidate === "object")) {
      return;
    }
    if (visited.has(candidate)) {
      return;
    }
    visited.add(candidate);
    for (const nested of Object.values(candidate)) {
      visit(nested);
    }
  };

  visit(value);
  return [...buffers];
}

async function initialize(): Promise<void> {
  const response = await fetch(pdfiumWasmUrl);
  if (!response.ok) {
    throw new Error(
      `Could not load the local PDFium engine (${response.status})`
    );
  }
  engine = await PdfiumDocumentEngine.create(await response.arrayBuffer());
}

async function invoke({
  args,
  id,
  method,
}: PdfiumWorkerRequest): Promise<void> {
  try {
    let result: unknown;
    if (method === "initialize") {
      await initialize();
    } else {
      if (!engine) {
        throw new Error("The PDFium worker is not initialized");
      }
      const operation = engine[method] as unknown;
      if (typeof operation !== "function") {
        throw new Error(`Unknown PDFium worker method: ${method}`);
      }
      result = await Reflect.apply(operation, engine, args);
      if (method === "dispose") {
        engine = null;
      }
    }
    workerScope.postMessage(
      { document: currentDocument(), id, result },
      resultTransferables(result)
    );
  } catch (error) {
    workerScope.postMessage(
      {
        document: currentDocument(),
        error: serializedError(error),
        id,
      },
      []
    );
  }
}

workerScope.onmessage = ({ data }) => {
  sequence = sequence.then(
    () => invoke(data),
    () => invoke(data)
  );
};
