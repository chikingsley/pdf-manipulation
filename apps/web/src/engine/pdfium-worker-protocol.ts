import type {
  DocumentEngine,
  LoadedPdfDocument,
} from "@pdf-manipulation/document-engine-contract";

export type PdfiumWorkerMethod = "initialize" | keyof DocumentEngine;

export interface PdfiumWorkerRequest {
  args: unknown[];
  id: number;
  method: PdfiumWorkerMethod;
}

export interface SerializedWorkerError {
  message: string;
  name: string;
  stack?: string;
}

export interface PdfiumWorkerResponse {
  document: LoadedPdfDocument | null;
  error?: SerializedWorkerError;
  id: number;
  result?: unknown;
}
