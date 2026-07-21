import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";
import {
  type AccessibilityMetadataInput,
  type AnnotationInput,
  type BinaryInput,
  type DerivedPdf,
  DOCUMENT_ENGINE_CONTRACT_VERSION,
  type DocumentComparison,
  type DocumentEngine,
  type DocumentInspection,
  type DocumentLoadOptions,
  type DocumentModel,
  type DocumentSplitOptions,
  type DocumentStandardProfile,
  documentComparisonSchema,
  documentInspectionSchema,
  documentModelSchema,
  type EditableTextRun,
  type EngineCapabilities,
  type EngineCapability,
  type EngineJob,
  editableTextRunSchema,
  engineCapabilitiesSchema,
  type FormFieldInput,
  jobSchema,
  type LinkInput,
  type LoadedPdfDocument,
  loadedPdfDocumentSchema,
  type OcrPageRecord,
  type OutlineItem,
  ocrPageRecordSchema,
  type PageMargins,
  type PdfColor,
  type PdfInput,
  type PdfRect,
  type RedactionResult,
  type RenderedPdfPage,
  type RepeatedTextOptions,
  redactionResultSchema,
  type ScanPatchOptions,
  type SearchableLayerOptions,
  type SearchableLayerResult,
  type SearchablePdfOptions,
  type SearchablePdfResult,
  type SignatureMutationPolicy,
  type StandardValidationReport,
  standardValidationReportSchema,
  type TextReflowOptions,
  type TextReflowResult,
  type TextReplacementResult,
} from "@pdf-manipulation/document-engine-contract";

import {
  assertLocalServiceEndpoint,
  assertUploadConsent,
} from "./execution-policy";

type ServiceExecution = "hosted-service" | "local-service";

interface LinuxServiceEngineOptions {
  endpoint: string;
  execution: ServiceExecution;
  remoteUploadConsented: boolean;
}

interface ErrorResponse {
  error?: { code?: string; message?: string };
}

interface UploadedAsset {
  id: string;
  mediaType: string;
  name: string;
  sha256: string;
  sizeBytes: number;
}

interface MultipartUpload {
  id: string;
  partSizeBytes: number;
}

interface UploadedPart {
  etag: string;
  partNumber: number;
}

const TRAILING_SLASHES_PATTERN = /\/+$/u;
const JOB_TIMEOUT_MS = 5 * 60 * 1000;
const MAX_DIRECT_HOSTED_DOCUMENT_BYTES = 96 * 1024 * 1024;
const MIN_MULTIPART_PART_BYTES = 5 * 1024 * 1024;
const MAX_MULTIPART_PART_BYTES = 64 * 1024 * 1024;

export function documentUploadStrategy(
  execution: ServiceExecution,
  sizeBytes: number
): "direct" | "multipart" {
  return execution === "hosted-service" &&
    sizeBytes > MAX_DIRECT_HOSTED_DOCUMENT_BYTES
    ? "multipart"
    : "direct";
}

export function createRequestId(): string {
  const nativeUuid = globalThis.crypto.randomUUID?.();
  if (nativeUuid) {
    return nativeUuid;
  }
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = ((bytes[6] ?? 0) % 16) + 64;
  bytes[8] = ((bytes[8] ?? 0) % 64) + 128;
  const hex = [...bytes].map((value) => value.toString(16).padStart(2, "0"));
  return `${hex.slice(0, 4).join("")}-${hex.slice(4, 6).join("")}-${hex.slice(6, 8).join("")}-${hex.slice(8, 10).join("")}-${hex.slice(10).join("")}`;
}

function normalizedEndpoint(value: string): string {
  return value.trim().replace(TRAILING_SLASHES_PATTERN, "");
}

async function responseError(response: Response): Promise<Error> {
  let detail: ErrorResponse | null = null;
  try {
    detail = (await response.json()) as ErrorResponse;
  } catch {
    // A non-JSON proxy error still receives a useful status message.
  }
  return new Error(
    detail?.error?.message ||
      `Linux engine request failed (${response.status} ${response.statusText})`
  );
}

async function jsonRequest(url: string, init?: RequestInit): Promise<unknown> {
  const response = await fetch(url, init);
  if (!response.ok) {
    throw await responseError(response);
  }
  return response.json();
}

function resultXref(value: unknown, kind: string): number {
  if (
    !value ||
    typeof value !== "object" ||
    !("xref" in value) ||
    typeof value.xref !== "number" ||
    !Number.isInteger(value.xref) ||
    value.xref < 0
  ) {
    throw new Error(`Linux engine returned an invalid ${kind} xref`);
  }
  return value.xref;
}

export async function sha256Hex(
  bytes: Uint8Array<ArrayBuffer>
): Promise<string> {
  if (globalThis.crypto.subtle) {
    const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
    return bytesToHex(new Uint8Array(digest));
  }
  return bytesToHex(sha256(bytes));
}

function passwordAuthorization(password: string): string {
  const bytes = new TextEncoder().encode(password);
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return `PDF-Password ${globalThis.btoa(binary)}`;
}

export class LinuxServiceDocumentEngine implements DocumentEngine {
  readonly capabilities: EngineCapabilities;
  private readonly endpoint: string;
  private activePassword: string | undefined;
  private document: LoadedPdfDocument | null = null;
  private readonly documentPasswords = new Map<string, string>();
  private readonly derivedDocumentIds = new Set<string>();
  private readonly execution: ServiceExecution;
  private readonly remoteUploadConsented: boolean;
  private signaturePolicy: SignatureMutationPolicy = "reject";

  private constructor(
    options: LinuxServiceEngineOptions,
    capabilities: EngineCapabilities
  ) {
    this.endpoint = normalizedEndpoint(options.endpoint);
    this.execution = options.execution;
    this.remoteUploadConsented = options.remoteUploadConsented;
    this.capabilities = capabilities;
  }

  static async create(
    options: LinuxServiceEngineOptions
  ): Promise<LinuxServiceDocumentEngine> {
    const endpoint = normalizedEndpoint(options.endpoint);
    if (!endpoint) {
      throw new Error("Enter a Linux engine endpoint first");
    }
    if (options.execution === "local-service") {
      assertLocalServiceEndpoint(endpoint);
    }
    const capabilities = engineCapabilitiesSchema.parse(
      await jsonRequest(`${endpoint}/v1/capabilities`)
    );
    if (capabilities.engine.execution !== options.execution) {
      throw new Error(
        `Expected ${options.execution}, but the endpoint identifies itself as ${capabilities.engine.execution}`
      );
    }
    return new LinuxServiceDocumentEngine(options, capabilities);
  }

  async setStructureReadingOrder(
    parentXref: number,
    childXrefs: number[]
  ): Promise<void> {
    await this.operation("accessibility.reading-order.set", {
      childXrefs,
      parentXref,
    });
  }

  async updateAccessibilityMetadata(
    fields: AccessibilityMetadataInput
  ): Promise<void> {
    await this.operation("accessibility.metadata.update", { fields });
  }

  async validateStandard(
    profile: DocumentStandardProfile
  ): Promise<StandardValidationReport> {
    const result = await this.operation("standard.validate", { profile });
    return standardValidationReportSchema.parse(result.standardValidation);
  }

  async addAnnotation(
    pageIndex: number,
    annotation: AnnotationInput
  ): Promise<number> {
    let assetId: string | undefined;
    try {
      let operationAnnotation: Record<string, unknown> = { ...annotation };
      if (annotation.kind === "attachment") {
        const asset = await this.uploadAsset(annotation.file);
        assetId = asset.id;
        const { file, ...fields } = annotation;
        operationAnnotation = {
          ...fields,
          assetId,
          fileName: file.name,
        };
      }
      const result = await this.operation("annotation.add", {
        annotation: operationAnnotation,
        pageIndex,
      });
      return resultXref(result.annotation, "annotation");
    } finally {
      if (assetId) {
        await this.deleteAsset(assetId);
      }
    }
  }

  async addHeaderFooter(
    position: "footer" | "header",
    text: string,
    options: RepeatedTextOptions
  ): Promise<void> {
    await this.operation("page.header-footer.add", {
      ...options,
      position,
      text,
    });
  }

  async addLink(pageIndex: number, link: LinkInput): Promise<number> {
    const result = await this.operation("link.add", {
      ...link,
      pageIndex,
    });
    return resultXref(result.link, "link");
  }

  async addPageNumbers(
    format: string,
    position:
      | "bottom-center"
      | "bottom-left"
      | "bottom-right"
      | "top-center"
      | "top-left"
      | "top-right",
    startAt: number,
    options: RepeatedTextOptions
  ): Promise<void> {
    await this.operation("page.number.add", {
      ...options,
      format,
      position,
      startAt,
    });
  }

  async addWatermark(
    text: string,
    options: {
      color?: PdfColor;
      fontSize?: number;
      opacity?: number;
      pageIndexes: number[];
      rotation?: number;
    }
  ): Promise<void> {
    await this.operation("page.watermark.add", { ...options, text });
  }

  async applyRedactions(
    pageIndex: number,
    rects: PdfRect[],
    options: { expectedText?: string; fillColor?: PdfColor } = {}
  ): Promise<RedactionResult> {
    const result = await this.operation("redaction.apply", {
      ...options,
      pageIndex,
      rects,
    });
    return redactionResultSchema.parse(result.redaction);
  }

  addSearchableTextLayer(
    _records: OcrPageRecord[],
    _options?: SearchableLayerOptions
  ): Promise<SearchableLayerResult> {
    return Promise.reject(
      new Error(
        "The Milestone 0 Linux adapter does not advertise searchable-layer import"
      )
    );
  }

  async addPageMargins(
    pageIndexes: number[],
    margins: PageMargins
  ): Promise<void> {
    await this.operation("page.margins.add", { ...margins, pageIndexes });
  }

  close(): void {
    const documentId = this.document?.id;
    this.document = null;
    if (documentId) {
      void fetch(`${this.endpoint}/v1/documents/${documentId}`, {
        method: "DELETE",
      });
    }
    for (const derivedDocumentId of this.derivedDocumentIds) {
      void fetch(`${this.endpoint}/v1/documents/${derivedDocumentId}`, {
        method: "DELETE",
      });
    }
    this.derivedDocumentIds.clear();
  }

  async compareDocument(
    input: PdfInput,
    renderScale = 1
  ): Promise<DocumentComparison> {
    const comparison = await this.uploadDocument(input.bytes, input.name);
    try {
      const result = await this.operation("document.compare", {
        compareDocumentId: comparison.id,
        renderScale,
      });
      return documentComparisonSchema.parse(result.comparison);
    } finally {
      await fetch(`${this.endpoint}/v1/documents/${comparison.id}`, {
        method: "DELETE",
      });
    }
  }

  async createSearchablePdf(
    options: SearchablePdfOptions = {}
  ): Promise<SearchablePdfResult> {
    const result = await this.operation("ocr.searchable-pdf.create", {
      deskew: options.deskew ?? false,
      languages: options.languages ?? ["eng"],
      pageIndexes: options.pageIndexes,
      rotatePages: options.rotatePages ?? false,
    });
    const records = ocrPageRecordSchema.array().parse(result.records);
    const pagesApplied = Number(result.pagesApplied);
    const pagesSkipped = Number(result.pagesSkipped);
    const wordsInserted = Number(result.wordsInserted);
    if (
      ![pagesApplied, pagesSkipped, wordsInserted].every(
        (value) => Number.isInteger(value) && value >= 0
      ) ||
      result.runtime !== "openvino"
    ) {
      throw new Error("Linux engine returned an invalid searchable-PDF result");
    }
    return {
      pagesApplied,
      pagesSkipped,
      records,
      runtime: "openvino",
      wordsInserted,
    };
  }

  async cropPages(pageIndexes: number[], rect: PdfRect): Promise<void> {
    await this.operation("page.crop", { pageIndexes, rect });
  }

  async deleteAnnotation(pageIndex: number, xref: number): Promise<void> {
    await this.operation("annotation.delete", { pageIndex, xref });
  }

  async deleteImage(pageIndex: number, xref: number): Promise<void> {
    await this.operation("image.delete", { pageIndex, xref });
  }

  async deleteLink(pageIndex: number, xref: number): Promise<void> {
    await this.operation("link.delete", { pageIndex, xref });
  }

  async deletePage(pageIndex: number): Promise<void> {
    await this.operation("page.delete", { pageIndex });
  }

  async duplicatePage(
    pageIndex: number,
    destinationIndex?: number
  ): Promise<void> {
    await this.operation("page.duplicate", { destinationIndex, pageIndex });
  }

  dispose(): void {
    this.close();
    this.activePassword = undefined;
    this.documentPasswords.clear();
  }

  async extractText(pageIndex?: number): Promise<string> {
    const document = this.requireDocument();
    const query = pageIndex === undefined ? "" : `?pageIndex=${pageIndex}`;
    const result = (await jsonRequest(
      `${this.endpoint}/v1/documents/${document.id}/text${query}`
    )) as { text?: unknown };
    if (typeof result.text !== "string") {
      throw new Error("Linux engine returned an invalid text result");
    }
    return result.text;
  }

  async extractPages(pageIndexes: number[]): Promise<DerivedPdf> {
    const result = await this.operation("page.extract", { pageIndexes });
    const outputs = await this.downloadDerivedPdfs(result.outputs);
    const [output] = outputs;
    if (!output || outputs.length !== 1) {
      throw new Error(
        "Linux engine returned an invalid page-extraction result"
      );
    }
    return output;
  }

  async createFormField(
    pageIndex: number,
    field: FormFieldInput
  ): Promise<number> {
    const result = await this.operation("form.create", { field, pageIndex });
    return resultXref(result.form, "form field");
  }

  async fillFormField(
    pageIndex: number,
    xref: number,
    value: boolean | string
  ): Promise<void> {
    await this.operation("form.fill", { pageIndex, value, xref });
  }

  async flattenFormFields(): Promise<void> {
    await this.operation("form.flatten", {});
  }

  getCapabilities(): Promise<EngineCapabilities> {
    return Promise.resolve(this.capabilities);
  }

  getDocument(): LoadedPdfDocument {
    return this.requireDocument();
  }

  async getInspection(): Promise<DocumentInspection> {
    const document = this.requireDocument();
    return documentInspectionSchema.parse(
      await jsonRequest(
        `${this.endpoint}/v1/documents/${document.id}/inspection`
      )
    );
  }

  async getDocumentModel(pageIndexes?: number[]): Promise<DocumentModel> {
    const document = this.requireDocument();
    const query = new URLSearchParams();
    for (const pageIndex of pageIndexes ?? []) {
      query.append("pageIndex", String(pageIndex));
    }
    const suffix = query.size > 0 ? `?${query}` : "";
    return documentModelSchema.parse(
      await jsonRequest(
        `${this.endpoint}/v1/documents/${document.id}/model${suffix}`
      )
    );
  }

  async getTextRuns(pageIndex: number): Promise<EditableTextRun[]> {
    const document = this.requireDocument();
    const value = await jsonRequest(
      `${this.endpoint}/v1/documents/${document.id}/text-runs?pageIndex=${pageIndex}`
    );
    return editableTextRunSchema.array().parse(value);
  }

  async load(
    bytes: Uint8Array,
    name: string,
    options: DocumentLoadOptions = {}
  ): Promise<LoadedPdfDocument> {
    assertUploadConsent(this.endpoint, this.remoteUploadConsented);
    const inputHash = await sha256Hex(new Uint8Array(bytes));
    const password = options.password ?? this.documentPasswords.get(inputHash);
    this.close();
    const document = await this.uploadPdfBytes(
      bytes,
      name,
      inputHash,
      password
    );
    this.document = document;
    this.activePassword = password;
    if (password !== undefined) {
      this.documentPasswords.set(inputHash, password);
    }
    return document;
  }

  async insertPages(input: PdfInput, destinationIndex: number): Promise<void> {
    const source = await this.uploadDocument(input.bytes, input.name);
    try {
      await this.operation("page.insert", {
        destinationIndex,
        sourceDocumentId: source.id,
        sourcePageIndexes: input.pageIndexes,
      });
    } finally {
      if (source.id) {
        await fetch(`${this.endpoint}/v1/documents/${source.id}`, {
          method: "DELETE",
        });
      }
    }
  }

  async insertImage(
    pageIndex: number,
    image: BinaryInput,
    rect: PdfRect,
    options: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 } = {}
  ): Promise<number> {
    const asset = await this.uploadAsset(image);
    try {
      const result = await this.operation("image.insert", {
        assetId: asset.id,
        keepProportion: options.keepProportion ?? true,
        pageIndex,
        rect,
        rotate: options.rotate ?? 0,
      });
      return resultXref(result.image, "image");
    } finally {
      await this.deleteAsset(asset.id);
    }
  }

  async mergeDocuments(inputs: PdfInput[], outputName?: string): Promise<void> {
    const current = this.requireDocument();
    let uploaded: Array<LoadedPdfDocument & { id: string }> = [];
    try {
      uploaded = await Promise.all(
        inputs.map((input) => this.uploadDocument(input.bytes, input.name))
      );
      await this.operation("document.merge", {
        outputName,
        sources: [
          { documentId: current.id },
          ...uploaded.map((document, index) => ({
            documentId: document.id,
            pageIndexes: inputs[index]?.pageIndexes,
          })),
        ],
      });
    } finally {
      await Promise.all(
        uploaded.flatMap((document) =>
          document.id
            ? [
                fetch(`${this.endpoint}/v1/documents/${document.id}`, {
                  method: "DELETE",
                }),
              ]
            : []
        )
      );
    }
  }

  async unlockDocument(): Promise<void> {
    await this.operation("document.unlock", {});
    this.activePassword = undefined;
  }

  async movePage(pageIndex: number, destinationIndex: number): Promise<void> {
    await this.operation("page.move", { destinationIndex, pageIndex });
  }

  async normalizePageBoxes(
    pageIndexes: number[],
    reference: "crop" | "media" = "media"
  ): Promise<void> {
    await this.operation("page.boxes.normalize", { pageIndexes, reference });
  }

  async patchScanRegion(
    pageIndex: number,
    options: ScanPatchOptions
  ): Promise<void> {
    await this.operation("scan.patch", {
      background: options.background,
      baselineOffset: options.baselineOffset,
      fontFamily: options.fontFamily,
      fontSize: options.fontSize,
      fontSlant: options.fontSlant,
      fontWeight: options.fontWeight,
      letterSpacing: options.letterSpacing,
      pageIndex,
      rect: options.rect,
      sourceText: options.sourceText,
      text: options.text,
      textColor: options.textColor,
    });
  }

  async renderPage(pageIndex: number, scale = 1): Promise<RenderedPdfPage> {
    const document = this.requireDocument();
    const response = await fetch(
      `${this.endpoint}/v1/documents/${document.id}/render?pageIndex=${pageIndex}&scale=${scale}`
    );
    if (!response.ok) {
      throw await responseError(response);
    }
    const width = Number.parseInt(
      response.headers.get("X-Render-Width") ?? "",
      10
    );
    const height = Number.parseInt(
      response.headers.get("X-Render-Height") ?? "",
      10
    );
    if (!(width > 0 && height > 0)) {
      throw new Error("Linux engine returned invalid render dimensions");
    }
    const rgba = new Uint8ClampedArray(await response.arrayBuffer());
    if (rgba.byteLength !== width * height * 4) {
      throw new Error("Linux engine returned an invalid RGBA render");
    }
    return { height, rgba, width };
  }

  async replaceText(
    runId: string,
    text: string
  ): Promise<TextReplacementResult> {
    const result = await this.operation("text.replace", { runId, text });
    const replacement = result.replacement as TextReplacementResult | undefined;
    if (!replacement) {
      throw new Error("Linux engine returned no text-replacement result");
    }
    return replacement;
  }

  async replaceImage(
    pageIndex: number,
    xref: number,
    image: BinaryInput
  ): Promise<void> {
    const asset = await this.uploadAsset(image);
    try {
      await this.operation("image.replace", {
        assetId: asset.id,
        pageIndex,
        xref,
      });
    } finally {
      await this.deleteAsset(asset.id);
    }
  }

  async reorderPages(pageIndexes: number[]): Promise<void> {
    await this.operation("page.reorder", { pageIndexes });
  }

  async resizePages(
    pageIndexes: number[],
    width: number,
    height: number,
    mode: "fit" | "stretch" = "fit"
  ): Promise<void> {
    await this.operation("page.resize", {
      height,
      mode,
      pageIndexes,
      width,
    });
  }

  async reflowText(
    runId: string,
    text: string,
    options: TextReflowOptions
  ): Promise<TextReflowResult> {
    const result = await this.operation("text.reflow", {
      fallbackPolicy: options.fallbackPolicy ?? "compatible",
      fitPolicy: options.fitPolicy,
      frame: options.frame,
      maxTrackingReduction: options.maxTrackingReduction,
      minFontSize: options.minFontSize,
      runId,
      text,
    });
    const reflow = result.reflow as TextReflowResult | undefined;
    if (!reflow) {
      throw new Error("Linux engine returned no text-reflow result");
    }
    return reflow;
  }

  async rotatePage(pageIndex: number, quarterTurns: number): Promise<void> {
    await this.operation("page.rotate", { pageIndex, quarterTurns });
  }

  async setOutline(items: OutlineItem[]): Promise<void> {
    await this.operation("outline.set", { items });
  }

  setSignatureMutationPolicy(policy: SignatureMutationPolicy): void {
    this.signaturePolicy = policy;
  }

  async save(): Promise<Uint8Array<ArrayBuffer>> {
    const document = this.requireDocument();
    const response = await this.downloadDocument(document.id);
    const bytes = new Uint8Array(await response.arrayBuffer());
    if (
      document.currentSha256 &&
      (await sha256Hex(bytes)) !== document.currentSha256
    ) {
      throw new Error(
        "Downloaded PDF hash does not match the current revision"
      );
    }
    if (this.activePassword !== undefined) {
      this.documentPasswords.set(await sha256Hex(bytes), this.activePassword);
    }
    return bytes;
  }

  async splitDocument(options: DocumentSplitOptions): Promise<DerivedPdf[]> {
    const result = await this.operation("document.split", options);
    return this.downloadDerivedPdfs(result.outputs);
  }

  async transformImage(
    pageIndex: number,
    xref: number,
    rect: PdfRect,
    options: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 } = {}
  ): Promise<void> {
    await this.operation("image.transform", {
      keepProportion: options.keepProportion ?? true,
      pageIndex,
      rect,
      rotate: options.rotate ?? 0,
      xref,
    });
  }

  async updateMetadata(
    fields: Partial<
      Record<
        | "author"
        | "creationDate"
        | "creator"
        | "keywords"
        | "modDate"
        | "producer"
        | "subject"
        | "title"
        | "trapped",
        string | null
      >
    >
  ): Promise<void> {
    await this.operation("metadata.update", { fields });
  }

  private async operation(
    capability: EngineCapability,
    input: Record<string, unknown>
  ): Promise<Record<string, unknown>> {
    const document = this.requireDocument();
    let expectedArtifacts: Array<"document" | "ocr-words" | "report"> = [
      "document",
    ];
    if (
      capability === "document.compare" ||
      capability === "standard.validate"
    ) {
      expectedArtifacts = ["report"];
    } else if (capability === "ocr.searchable-pdf.create") {
      expectedArtifacts = ["document", "ocr-words"];
    }
    const request = {
      capability,
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: document.id,
      expectedArtifacts,
      input,
      quality: "reference",
      requestId: createRequestId(),
      signaturePolicy: this.signaturePolicy,
      sourceSha256: document.sourceSha256,
    };
    let job = jobSchema.parse(
      await jsonRequest(`${this.endpoint}/v1/documents/${document.id}/jobs`, {
        body: JSON.stringify(request),
        headers: { "Content-Type": "application/json" },
        method: "POST",
      })
    ) as EngineJob;
    if (job.status === "queued" || job.status === "running") {
      job = await this.waitForJob(job.id);
    }
    if (job.status !== "succeeded" || job.result?.status !== "succeeded") {
      throw new Error(
        job.error?.message ||
          job.result?.error?.message ||
          "Linux engine operation failed"
      );
    }
    if (job.result.document) {
      this.document = job.result.document;
    }
    return job.result.data ?? {};
  }

  private async waitForJob(
    jobId: string,
    started = performance.now()
  ): Promise<EngineJob> {
    if (performance.now() - started >= JOB_TIMEOUT_MS) {
      throw new Error("Linux engine operation timed out");
    }
    const job = jobSchema.parse(
      await jsonRequest(`${this.endpoint}/v1/jobs/${jobId}`)
    ) as EngineJob;
    if (!["queued", "running"].includes(job.status)) {
      return job;
    }
    await new Promise((resolve) => setTimeout(resolve, 75));
    return this.waitForJob(jobId, started);
  }

  private downloadDerivedPdfs(value: unknown): Promise<DerivedPdf[]> {
    if (!Array.isArray(value)) {
      throw new Error("Linux engine returned no derived PDF outputs");
    }
    return Promise.all(
      value.map(async (item) => {
        if (
          !item ||
          typeof item !== "object" ||
          !("documentId" in item) ||
          !("name" in item) ||
          !("pageCount" in item) ||
          !("pageIndexes" in item) ||
          !("sha256" in item) ||
          !("sizeBytes" in item) ||
          typeof item.documentId !== "string" ||
          typeof item.name !== "string" ||
          typeof item.pageCount !== "number" ||
          !Array.isArray(item.pageIndexes) ||
          typeof item.sha256 !== "string" ||
          typeof item.sizeBytes !== "number"
        ) {
          throw new Error(
            "Linux engine returned an invalid derived PDF record"
          );
        }
        const response = await this.downloadDocument(item.documentId);
        const bytes = new Uint8Array(await response.arrayBuffer());
        if (bytes.byteLength !== item.sizeBytes) {
          throw new Error(
            "Linux engine derived PDF size does not match its manifest"
          );
        }
        if ((await sha256Hex(bytes)) !== item.sha256.toLowerCase()) {
          throw new Error(
            "Linux engine derived PDF hash does not match its manifest"
          );
        }
        this.derivedDocumentIds.add(item.documentId);
        return {
          bytes,
          name: item.name,
          pageCount: item.pageCount,
          pageIndexes: item.pageIndexes.map(Number),
          sha256: item.sha256,
          sizeBytes: item.sizeBytes,
        };
      })
    );
  }

  private async deleteAsset(assetId: string): Promise<void> {
    const response = await fetch(`${this.endpoint}/v1/assets/${assetId}`, {
      method: "DELETE",
    });
    if (!response.ok) {
      throw await responseError(response);
    }
  }

  private async uploadAsset(input: BinaryInput): Promise<UploadedAsset> {
    assertUploadConsent(this.endpoint, this.remoteUploadConsented);
    const inputSha256 = await sha256Hex(new Uint8Array(input.bytes));
    const value = await jsonRequest(`${this.endpoint}/v1/assets`, {
      body: new Uint8Array(input.bytes).buffer,
      headers: {
        "Content-Type": input.mediaType,
        "X-Asset-Name": encodeURIComponent(input.name),
        "X-Content-SHA256": inputSha256,
      },
      method: "POST",
    });
    if (
      !value ||
      typeof value !== "object" ||
      !("id" in value) ||
      !("mediaType" in value) ||
      !("name" in value) ||
      !("sha256" in value) ||
      !("sizeBytes" in value) ||
      typeof value.id !== "string" ||
      typeof value.mediaType !== "string" ||
      typeof value.name !== "string" ||
      typeof value.sha256 !== "string" ||
      typeof value.sizeBytes !== "number"
    ) {
      throw new Error("Linux engine returned an invalid uploaded asset");
    }
    if (value.sizeBytes !== input.bytes.byteLength) {
      throw new Error("Linux engine asset size does not match the upload");
    }
    if (value.sha256 !== inputSha256) {
      throw new Error("Linux engine asset hash does not match the upload");
    }
    return value as UploadedAsset;
  }

  private async uploadDocument(
    bytes: Uint8Array,
    name: string
  ): Promise<LoadedPdfDocument & { id: string }> {
    assertUploadConsent(this.endpoint, this.remoteUploadConsented);
    const inputSha256 = await sha256Hex(new Uint8Array(bytes));
    const document = await this.uploadPdfBytes(bytes, name, inputSha256);
    if (!document.id) {
      throw new Error("Linux engine upload returned no document ID");
    }
    return document as LoadedPdfDocument & { id: string };
  }

  private async uploadPdfBytes(
    bytes: Uint8Array,
    name: string,
    inputSha256: string,
    password?: string
  ): Promise<LoadedPdfDocument & { id: string }> {
    const document =
      documentUploadStrategy(this.execution, bytes.byteLength) === "multipart"
        ? await this.uploadHostedMultipart(bytes, name, inputSha256, password)
        : loadedPdfDocumentSchema.parse(
            await jsonRequest(`${this.endpoint}/v1/documents`, {
              body: new Uint8Array(bytes).buffer,
              headers: {
                ...(password === undefined
                  ? {}
                  : { Authorization: passwordAuthorization(password) }),
                "Content-Type": "application/pdf",
                "X-Content-SHA256": inputSha256,
                "X-Document-Name": encodeURIComponent(name),
              },
              method: "POST",
            })
          );
    if (!document.id) {
      throw new Error("Linux engine upload returned no document ID");
    }
    if (document.sourceSha256 !== inputSha256) {
      throw new Error("Linux engine document hash does not match the upload");
    }
    if (document.sizeBytes !== bytes.byteLength) {
      throw new Error("Linux engine document size does not match the upload");
    }
    return document as LoadedPdfDocument & { id: string };
  }

  private async uploadHostedMultipart(
    bytes: Uint8Array,
    name: string,
    inputSha256: string,
    password?: string
  ): Promise<LoadedPdfDocument> {
    const value = await jsonRequest(`${this.endpoint}/v1/uploads`, {
      body: JSON.stringify({
        expectedSha256: inputSha256,
        expectedSizeBytes: bytes.byteLength,
        mediaType: "application/pdf",
        name,
      }),
      headers: { "Content-Type": "application/json" },
      method: "POST",
    });
    if (
      !(
        value &&
        typeof value === "object" &&
        "id" in value &&
        "partSizeBytes" in value
      ) ||
      typeof value.id !== "string" ||
      !Number.isSafeInteger(value.partSizeBytes) ||
      Number(value.partSizeBytes) < MIN_MULTIPART_PART_BYTES ||
      Number(value.partSizeBytes) > MAX_MULTIPART_PART_BYTES
    ) {
      throw new Error(
        "Hosted service returned invalid multipart upload policy"
      );
    }
    const upload: MultipartUpload = {
      id: value.id,
      partSizeBytes: Number(value.partSizeBytes),
    };
    const parts: UploadedPart[] = [];
    try {
      for (
        let offset = 0, partNumber = 1;
        offset < bytes.byteLength;
        offset += upload.partSizeBytes, partNumber += 1
      ) {
        const body = new Uint8Array(
          bytes.subarray(offset, offset + upload.partSizeBytes)
        ).buffer;
        // biome-ignore lint/performance/noAwaitInLoops: Parts are uploaded in order to bound browser memory and apply backpressure.
        const part = await jsonRequest(
          `${this.endpoint}/v1/uploads/${upload.id}/parts/${partNumber}`,
          {
            body,
            headers: { "Content-Type": "application/octet-stream" },
            method: "PUT",
          }
        );
        if (
          !(
            part &&
            typeof part === "object" &&
            "etag" in part &&
            "partNumber" in part
          ) ||
          typeof part.etag !== "string" ||
          part.partNumber !== partNumber
        ) {
          throw new Error("Hosted service returned an invalid multipart part");
        }
        parts.push({ etag: part.etag, partNumber });
      }
      return loadedPdfDocumentSchema.parse(
        await jsonRequest(`${this.endpoint}/v1/uploads/${upload.id}/complete`, {
          body: JSON.stringify({ parts }),
          headers: {
            ...(password === undefined
              ? {}
              : { Authorization: passwordAuthorization(password) }),
            "Content-Type": "application/json",
          },
          method: "POST",
        })
      );
    } catch (error) {
      await fetch(`${this.endpoint}/v1/uploads/${upload.id}`, {
        method: "DELETE",
      });
      throw error;
    }
  }

  private async downloadDocument(documentId: string): Promise<Response> {
    let url = `${this.endpoint}/v1/documents/${documentId}/pdf`;
    if (this.execution === "hosted-service") {
      const value = await jsonRequest(
        `${this.endpoint}/v1/documents/${documentId}/artifact-url`,
        { method: "POST" }
      );
      if (
        !(value && typeof value === "object" && "url" in value) ||
        typeof value.url !== "string"
      ) {
        throw new Error("Hosted service returned an invalid artifact URL");
      }
      const base =
        typeof globalThis.location === "undefined"
          ? this.endpoint
          : globalThis.location.href;
      const endpointUrl = new URL(this.endpoint, base);
      const artifactUrl = new URL(value.url, endpointUrl);
      if (artifactUrl.origin !== endpointUrl.origin) {
        throw new Error("Hosted artifact URL changed origin");
      }
      url = artifactUrl.href;
    }
    const response = await fetch(url, { redirect: "error" });
    if (!response.ok) {
      throw await responseError(response);
    }
    return response;
  }

  private requireDocument(): LoadedPdfDocument & { id: string } {
    if (!this.document?.id) {
      throw new Error("No PDF is open in the Linux engine");
    }
    return this.document as LoadedPdfDocument & { id: string };
  }
}
