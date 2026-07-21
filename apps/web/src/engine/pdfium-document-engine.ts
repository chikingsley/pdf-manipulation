import { init, type WrappedPdfiumModule } from "@embedpdf/pdfium";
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
  type DocumentLane,
  type DocumentLoadOptions,
  type DocumentModel,
  type DocumentSplitOptions,
  type DocumentStandardProfile,
  type EditableTextRun,
  type EngineCapabilities,
  type FormFieldInput,
  type LinkInput,
  type LoadedPdfDocument,
  type OcrPageRecord,
  type OcrWordRecord,
  type OutlineItem,
  type PageMargins,
  type PdfColor,
  type PdfInput,
  type PdfMatrix,
  type PdfPageInfo,
  type PdfRect,
  type RedactionResult,
  type RenderedPdfPage,
  type RepeatedTextOptions,
  type ScanPatchOptions,
  type SearchableLayerOptions,
  type SearchableLayerResult,
  type SearchablePdfOptions,
  type SearchablePdfResult,
  type SignatureMutationPolicy,
  type StandardValidationReport,
  type TextReflowOptions,
  type TextReflowResult,
  type TextReplacementResult,
} from "@pdf-manipulation/document-engine-contract";

const PAGE_OBJECT_TEXT = 1;
const PAGE_OBJECT_IMAGE = 3;
const PAGE_OBJECT_FORM = 5;
const REVERSE_BYTE_ORDER = 0x10;
const MIN_DIGITAL_TEXT_CHARACTERS = 20;
const FULL_PAGE_IMAGE_COVERAGE = 0.75;
const TEXT_RENDER_MODE_INVISIBLE = 3;
const ASCII_TEXT_PATTERN = /^[\x20-\x7e]*$/;
const PDF_SIGNATURE_PATTERN = /\/ByteRange\s*\[/gu;
const PDF_EXTENSION_PATTERN = /\.pdf$/iu;
const STRONG_RTL_PATTERN = /[\u0590-\u08ff]/u;
const OCCULTA_DEFAULT_GLYPH = 2;
const OCCULTA_NO_BREAK_SPACE_GLYPH = 4;
const OCCULTA_SPACE_GLYPH = 5;

function unsupportedBrowserCapability(capability: string): Promise<never> {
  return Promise.reject(
    new Error(
      `The browser engine does not advertise ${capability}; select a Linux engine`
    )
  );
}

export function countPdfSignatureByteRanges(bytes: Uint8Array): number {
  const source = new TextDecoder("latin1").decode(bytes);
  return Array.from(source.matchAll(PDF_SIGNATURE_PATTERN)).length;
}

const BROWSER_ENGINE_CAPABILITIES: EngineCapabilities = {
  acceleration: [
    { available: true, kind: "cpu" },
    { available: true, kind: "wasm" },
  ],
  capabilities: [
    "document.export",
    "document.inspect",
    "document.load",
    "document.merge",
    "ocr.searchable-layer.add",
    "page.delete",
    "page.move",
    "page.render",
    "page.rotate",
    "text.extract",
    "text.replace",
    "text.runs.list",
  ],
  contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
  engine: {
    execution: "browser",
    id: "pdfium-wasm-browser",
    libraries: [
      {
        licenseSpdx: "MIT",
        name: "@embedpdf/pdfium",
        source: "https://github.com/embedpdf/embed-pdf-viewer",
        version: "2.14.4",
      },
      {
        licenseSpdx: "BSD-3-Clause AND Apache-2.0",
        name: "PDFium WebAssembly bundle",
        source: "https://pdfium.googlesource.com/pdfium/",
        version: "@embedpdf/pdfium 2.14.4 bundle",
      },
      {
        licenseSpdx: "MIT",
        name: "pdf-lib",
        source: "https://github.com/Hopding/pdf-lib",
        version: "1.17.1",
      },
    ],
    licenses: [
      {
        name: "MIT",
        scope: "@embedpdf/pdfium JavaScript wrapper and pdf-lib",
        spdx: "MIT",
      },
      {
        name: "PDFium bundled licenses",
        scope: "PDFium WebAssembly binary",
        spdx: "BSD-3-Clause AND Apache-2.0",
      },
      {
        name: "Apache License 2.0",
        scope: "Embedded OCRmyPDF Occulta glyphless font",
        spdx: "Apache-2.0",
      },
    ],
    name: "PDFium WASM browser engine",
    version: "0.1.0",
  },
  limits: {
    maxConcurrentJobs: 1,
    supportsCancellation: false,
    supportsStreamingProgress: false,
  },
  models: [],
};

interface NativeObject {
  path: number[];
  pointer: number;
  type: number;
}

type PdfiumHeap = WrappedPdfiumModule["pdfium"] & {
  HEAPU8: Uint8Array;
  _free: (pointer: number) => void;
  _malloc: (size: number) => number;
};

function assertPointer(pointer: number, message: string): asserts pointer {
  if (!pointer) {
    throw new Error(message);
  }
}

function runId(pageIndex: number, objectPath: number[]): string {
  return `${pageIndex}:${objectPath.join(".")}`;
}

function classifyBrowserPage(
  imageCoverage: number,
  imageObjectCount: number,
  fullPageImageCount: number,
  textCharacterCount: number,
  textObjectCount: number
): Pick<PdfPageInfo, "classification" | "lane"> {
  const fullPageRaster =
    fullPageImageCount > 0 || imageCoverage >= FULL_PAGE_IMAGE_COVERAGE;
  if (fullPageRaster) {
    const reasons = ["full_page_raster", "insufficient_visible_text"];
    if (textCharacterCount >= MIN_DIGITAL_TEXT_CHARACTERS) {
      reasons.push("assumed_hidden_searchable_text");
    }
    return {
      classification: {
        confidence: Math.min(
          0.95,
          0.82 + Math.max(0, imageCoverage - 0.75) * 0.4
        ),
        evidence: {
          fullPageImageCount,
          hiddenTextCharacterCount: textCharacterCount,
          hiddenTextObjectCount: textObjectCount,
          imageCoverage,
          imageObjectCount,
          visibleTextCharacterCount: 0,
          visibleTextObjectCount: 0,
        },
        reasons,
      },
      lane: "scan",
    };
  }
  if (textCharacterCount >= MIN_DIGITAL_TEXT_CHARACTERS) {
    return {
      classification: {
        confidence: Math.min(
          0.99,
          0.82 + Math.min(textCharacterCount / 1000, 0.17)
        ),
        evidence: {
          fullPageImageCount,
          hiddenTextCharacterCount: 0,
          hiddenTextObjectCount: 0,
          imageCoverage,
          imageObjectCount,
          visibleTextCharacterCount: textCharacterCount,
          visibleTextObjectCount: textObjectCount,
        },
        reasons: imageObjectCount
          ? ["visible_digital_text", "partial_raster_content"]
          : ["visible_digital_text"],
      },
      lane: "digital",
    };
  }
  return {
    classification: {
      confidence: imageObjectCount
        ? Math.min(0.79, 0.45 + imageCoverage * 0.4)
        : 0.25,
      evidence: {
        fullPageImageCount,
        hiddenTextCharacterCount: 0,
        hiddenTextObjectCount: 0,
        imageCoverage,
        imageObjectCount,
        visibleTextCharacterCount: textCharacterCount,
        visibleTextObjectCount: textObjectCount,
      },
      reasons: imageObjectCount
        ? ["raster_content", "insufficient_visible_text"]
        : ["blank_or_unrecognized_page"],
    },
    lane: "scan",
  };
}

function ocrCodeUnits(records: OcrPageRecord[]): number[] {
  const units = new Set<number>([0x20]);
  for (const record of records) {
    for (const line of record.lines) {
      for (const word of line.words) {
        const text = word.corrected_text || word.text;
        for (let index = 0; index < text.length; index += 1) {
          units.add(text.charCodeAt(index));
        }
      }
    }
  }
  return [...units].sort((left, right) => left - right);
}

function toUnicodeCmap(codeUnits: number[]): string {
  const mappings: string[] = [];
  for (let index = 0; index < codeUnits.length; index += 100) {
    const chunk = codeUnits.slice(index, index + 100);
    mappings.push(
      `${chunk.length} beginbfchar\n${chunk
        .map((code) => {
          const hex = code.toString(16).toUpperCase().padStart(4, "0");
          return `<${hex}> <${hex}>`;
        })
        .join("\n")}\nendbfchar`
    );
  }
  return `/CIDInit /ProcSet findresource begin
12 dict begin
begincmap
/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def
/CMapName /Adobe-Identity-UCS def
/CMapType 2 def
1 begincodespacerange
<0000> <FFFF>
endcodespacerange
${mappings.join("\n")}
endcmap
CMapName currentdict /CMap defineresource pop
end
end`;
}

function occultaGlyph(code: number): number {
  if (code === 0x20) {
    return OCCULTA_SPACE_GLYPH;
  }
  if (code === 0xa0) {
    return OCCULTA_NO_BREAK_SPACE_GLYPH;
  }
  return OCCULTA_DEFAULT_GLYPH;
}

function pdfCharcodeOrder(text: string): string {
  if (!STRONG_RTL_PATTERN.test(text)) {
    return text;
  }
  return Array.from(
    new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(text),
    (part) => part.segment
  )
    .reverse()
    .join("");
}

export class PdfiumDocumentEngine implements DocumentEngine {
  private bytesPointer = 0;

  private dirty = false;

  private document: LoadedPdfDocument | null = null;
  private activePassword: string | undefined;
  private readonly documentPasswords = new Map<string, string>();
  private signatureCount = 0;
  private signaturePolicy: SignatureMutationPolicy = "reject";

  private documentPointer = 0;

  private sourceBytes: Uint8Array<ArrayBuffer> | null = null;

  private readonly module: WrappedPdfiumModule;

  private readonly heap: PdfiumHeap;

  private constructor(module: WrappedPdfiumModule) {
    this.module = module;
    this.heap = module.pdfium as PdfiumHeap;
  }

  static async create(
    wasmBinary: ArrayBuffer | Uint8Array
  ): Promise<PdfiumDocumentEngine> {
    const module = await init({ wasmBinary });
    module.PDFiumExt_Init();
    return new PdfiumDocumentEngine(module);
  }

  setStructureReadingOrder(
    _parentXref: number,
    _childXrefs: number[]
  ): Promise<void> {
    return unsupportedBrowserCapability("tagged-PDF reading-order editing");
  }

  updateAccessibilityMetadata(
    _fields: AccessibilityMetadataInput
  ): Promise<void> {
    return unsupportedBrowserCapability("accessibility metadata editing");
  }

  validateStandard(
    _profile: DocumentStandardProfile
  ): Promise<StandardValidationReport> {
    return unsupportedBrowserCapability("PDF/A or PDF/UA validation");
  }

  addAnnotation(
    _pageIndex: number,
    _annotation: AnnotationInput
  ): Promise<number> {
    return unsupportedBrowserCapability("annotation creation");
  }

  addHeaderFooter(
    _position: "footer" | "header",
    _text: string,
    _options: RepeatedTextOptions
  ): Promise<void> {
    return unsupportedBrowserCapability("header and footer editing");
  }

  addLink(_pageIndex: number, _link: LinkInput): Promise<number> {
    return unsupportedBrowserCapability("link creation");
  }

  addPageNumbers(
    _format: string,
    _position:
      | "bottom-center"
      | "bottom-left"
      | "bottom-right"
      | "top-center"
      | "top-left"
      | "top-right",
    _startAt: number,
    _options: RepeatedTextOptions
  ): Promise<void> {
    return unsupportedBrowserCapability("page-number editing");
  }

  addWatermark(
    _text: string,
    _options: {
      color?: PdfColor;
      fontSize?: number;
      opacity?: number;
      pageIndexes: number[];
      rotation?: number;
    }
  ): Promise<void> {
    return unsupportedBrowserCapability("watermark editing");
  }

  applyRedactions(
    _pageIndex: number,
    _rects: PdfRect[],
    _options?: { expectedText?: string; fillColor?: PdfColor }
  ): Promise<RedactionResult> {
    return unsupportedBrowserCapability("true redaction");
  }

  compareDocument(
    _input: PdfInput,
    _renderScale?: number
  ): Promise<DocumentComparison> {
    return unsupportedBrowserCapability("document comparison");
  }

  close(): void {
    if (this.documentPointer) {
      this.module.FPDF_CloseDocument(this.documentPointer);
      this.documentPointer = 0;
    }
    if (this.bytesPointer) {
      this.heap._free(this.bytesPointer);
      this.bytesPointer = 0;
    }
    this.document = null;
    this.dirty = false;
    this.signatureCount = 0;
    this.sourceBytes = null;
  }

  deleteAnnotation(_pageIndex: number, _xref: number): Promise<void> {
    return unsupportedBrowserCapability("annotation deletion");
  }

  deleteImage(_pageIndex: number, _xref: number): Promise<void> {
    return unsupportedBrowserCapability("image deletion");
  }

  deleteLink(_pageIndex: number, _xref: number): Promise<void> {
    return unsupportedBrowserCapability("link deletion");
  }

  addPageMargins(_pageIndexes: number[], _margins: PageMargins): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page margins")
    );
  }

  cropPages(_pageIndexes: number[], _rect: PdfRect): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page cropping")
    );
  }

  duplicatePage(_pageIndex: number, _destinationIndex?: number): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page duplication")
    );
  }

  extractPages(_pageIndexes: number[]): Promise<DerivedPdf> {
    return Promise.reject(
      new Error("The browser engine does not advertise page extraction")
    );
  }

  createFormField(_pageIndex: number, _field: FormFieldInput): Promise<number> {
    return unsupportedBrowserCapability("form field creation");
  }

  fillFormField(
    _pageIndex: number,
    _xref: number,
    _value: boolean | string
  ): Promise<void> {
    return unsupportedBrowserCapability("AcroForm filling");
  }

  flattenFormFields(): Promise<void> {
    return unsupportedBrowserCapability("AcroForm flattening");
  }

  insertPages(_input: PdfInput, _destinationIndex: number): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page insertion")
    );
  }

  insertImage(
    _pageIndex: number,
    _image: BinaryInput,
    _rect: PdfRect,
    _options?: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 }
  ): Promise<number> {
    return unsupportedBrowserCapability("image insertion");
  }

  async mergeDocuments(inputs: PdfInput[], outputName?: string): Promise<void> {
    const document = this.requireDocument();
    this.assertSignatureMutationAllowed("merging documents");
    if (inputs.length === 0) {
      throw new Error("Choose at least one additional PDF to merge");
    }
    if (this.activePassword !== undefined) {
      throw new Error(
        "Browser merge does not rewrite password-protected PDFs; unlock the PDF with the Linux engine first"
      );
    }
    const currentBytes = await this.save();
    const { PDFDocument } = await import("pdf-lib");
    const target = await PDFDocument.load(currentBytes, {
      updateMetadata: false,
    });
    const sources = await Promise.all(
      inputs.map((input) =>
        PDFDocument.load(input.bytes, { updateMetadata: false })
      )
    );
    const pageSets = await Promise.all(
      sources.map((source, index) =>
        target.copyPages(
          source,
          inputs[index]?.pageIndexes ?? source.getPageIndices()
        )
      )
    );
    for (const pages of pageSets) {
      for (const page of pages) {
        target.addPage(page);
      }
    }
    const mergedBytes = new Uint8Array(
      await target.save({ addDefaultPage: false })
    );
    await this.load(
      mergedBytes,
      outputName ??
        `${document.name.replace(PDF_EXTENSION_PATTERN, "")}-merged.pdf`
    );
  }

  unlockDocument(): Promise<void> {
    return unsupportedBrowserCapability("password removal");
  }

  normalizePageBoxes(
    _pageIndexes: number[],
    _reference: "crop" | "media" = "media"
  ): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page-box normalization")
    );
  }

  reorderPages(_pageIndexes: number[]): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise full page reordering")
    );
  }

  resizePages(
    _pageIndexes: number[],
    _width: number,
    _height: number,
    _mode: "fit" | "stretch" = "fit"
  ): Promise<void> {
    return Promise.reject(
      new Error("The browser engine does not advertise page resizing")
    );
  }

  splitDocument(_options: DocumentSplitOptions): Promise<DerivedPdf[]> {
    return Promise.reject(
      new Error("The browser engine does not advertise document splitting")
    );
  }

  createSearchablePdf(
    _options?: SearchablePdfOptions
  ): Promise<SearchablePdfResult> {
    return Promise.reject(
      new Error("The browser engine does not advertise OCR recognition yet")
    );
  }

  dispose(): void {
    this.destroy();
  }

  destroy(): void {
    this.close();
    this.activePassword = undefined;
    this.documentPasswords.clear();
    this.module.FPDF_DestroyLibrary();
  }

  async getCapabilities(): Promise<EngineCapabilities> {
    return BROWSER_ENGINE_CAPABILITIES;
  }

  async addSearchableTextLayer(
    records: OcrPageRecord[],
    options: SearchableLayerOptions = {}
  ): Promise<SearchableLayerResult> {
    this.assertSignatureMutationAllowed("adding a searchable text layer");
    const document = this.requireDocument();
    let pagesSkipped = 0;
    const pages = records.flatMap((record) => {
      const pageIndex = record.page_number - 1;
      if (pageIndex < 0 || pageIndex >= document.pageCount) {
        throw new Error(
          `OCR page ${record.page_number} is outside this ${document.pageCount}-page document`
        );
      }
      const pageInfo = document.pages[pageIndex];
      if (!pageInfo) {
        throw new Error(`Missing metadata for OCR page ${record.page_number}`);
      }
      if (!options.includePagesWithText && pageInfo.textObjectCount > 0) {
        pagesSkipped += 1;
        return [];
      }
      return [{ pageIndex, pageInfo, record }];
    });

    if (pages.length === 0) {
      return { pagesApplied: 0, pagesSkipped, wordsInserted: 0 };
    }

    const baseBytes = await this.save();
    const overlayDocumentPointer = this.module.FPDF_CreateNewDocument();
    assertPointer(
      overlayDocumentPointer,
      "PDFium could not create a searchable overlay document"
    );
    let fontPointer = 0;
    let overlayBytes: Uint8Array;
    let wordsInserted = 0;

    try {
      fontPointer = this.loadOverlayFont(
        overlayDocumentPointer,
        pages.map((page) => page.record),
        options.glyphlessFontBytes
      );
      for (const [overlayPageIndex, page] of pages.entries()) {
        wordsInserted += this.addOcrOverlayPage(
          page.record,
          page.pageInfo,
          overlayDocumentPointer,
          overlayPageIndex,
          fontPointer,
          Boolean(options.glyphlessFontBytes)
        );
      }
      overlayBytes = this.serializeDocument(overlayDocumentPointer);
    } finally {
      if (fontPointer) {
        this.module.FPDFFont_Close(fontPointer);
      }
      this.module.FPDF_CloseDocument(overlayDocumentPointer);
    }

    const { mergeSearchableOverlay } = await import("./searchable-overlay");
    const mergedBytes = await mergeSearchableOverlay(
      baseBytes,
      overlayBytes,
      pages.map((page, overlayPageIndex) => ({
        overlayPageIndex,
        targetPageIndex: page.pageIndex,
      }))
    );
    await this.load(mergedBytes, document.name);
    return { pagesApplied: pages.length, pagesSkipped, wordsInserted };
  }

  async deletePage(pageIndex: number): Promise<void> {
    this.requireDocument();
    this.assertSignatureMutationAllowed("deleting a page");
    this.assertPageIndex(pageIndex);
    this.module.FPDFPage_Delete(this.documentPointer, pageIndex);
    this.dirty = true;
    await this.refreshDocument();
  }

  async extractText(pageIndex?: number): Promise<string> {
    const document = this.requireDocument();
    const indexes =
      pageIndex === undefined
        ? document.pages.map((page) => page.index)
        : [pageIndex];
    return indexes.map((index) => this.extractPageText(index)).join("\n\n");
  }

  getDocument(): LoadedPdfDocument {
    return this.requireDocument();
  }

  getInspection(): Promise<DocumentInspection> {
    const document = this.requireDocument();
    const signedDocumentWarning =
      this.signatureCount > 0
        ? [
            {
              code: "signed_document_not_verified",
              message:
                "The browser detected a PDF signature container but cannot verify it; choose a Linux engine for cryptographic status or preservation",
              severity: "warning" as const,
            },
          ]
        : [];
    return Promise.resolve({
      accessibility: {
        displayDocumentTitle: false,
        language: "",
        markInfoMarked: false,
        markInfoSuspects: false,
        metadataTitle: "",
        readingOrder: [],
        rootXref: null,
        structureElements: [],
        tagged: false,
      },
      annotations: [],
      bookmarks: [],
      catalog: {},
      depth: "basic",
      document: {
        authentication: "none",
        encrypted: false,
        fastWebAccess: false,
        format: "PDF",
        formFieldCount: 0,
        metadata: {},
        needsPassword: false,
        pageCount: document.pageCount,
        permissions: 0,
        producer: "",
        signatureCount: this.signatureCount,
        signatureFieldCount: this.signatureCount,
        signatureFlags: 0,
        tagged: false,
        versionCount: 0,
        xfa: false,
      },
      fonts: [],
      forms: [],
      images: [],
      links: [],
      pages: document.pages.map((page) => {
        const box = {
          bottom: 0,
          left: 0,
          right: page.width,
          top: page.height,
        };
        return {
          annotationCount: 0,
          boxes: {
            art: box,
            bleed: box,
            crop: box,
            media: box,
            trim: box,
          },
          drawingCount: 0,
          fontCount: 0,
          imageCount: page.imageObjectCount,
          index: page.index,
          linkCount: 0,
          rotation: page.rotation,
          widgetCount: 0,
          xref: 0,
        };
      }),
      signatures:
        this.signatureCount > 0
          ? [
              {
                count: this.signatureCount,
                cryptographicStatus: "not-verified",
                detection: "ByteRange",
              },
            ]
          : [],
      warnings: [
        ...signedDocumentWarning,
        {
          code: "browser_inspection_basic",
          message:
            "Browser inspection reports page classification only; choose a Linux engine for PDF object inventory",
          severity: "info",
        },
      ],
    });
  }

  getDocumentModel(_pageIndexes?: number[]): Promise<DocumentModel> {
    return Promise.reject(
      new Error("The browser engine does not advertise layout analysis")
    );
  }

  async getTextRuns(pageIndex: number): Promise<EditableTextRun[]> {
    this.requireDocument();
    this.assertPageIndex(pageIndex);
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);
    const textPagePointer = this.module.FPDFText_LoadPage(pagePointer);
    assertPointer(
      textPagePointer,
      `PDFium could not load the text layer for page ${pageIndex + 1}`
    );

    try {
      const objects = this.enumerateObjects(pagePointer);
      const runs: EditableTextRun[] = [];
      for (const object of objects) {
        if (object.type !== PAGE_OBJECT_TEXT) {
          continue;
        }
        const text = this.readTextObject(object.pointer, textPagePointer);
        if (!text) {
          continue;
        }
        const bounds = this.readBounds(object.pointer);
        const matrix = this.readMatrix(object.pointer);
        const font = this.readFont(object.pointer);
        runs.push({
          bounds,
          color: this.readFillColor(object.pointer),
          fontFamily: font.family,
          fontName: font.name,
          fontSize: this.readFontSize(object.pointer),
          id: runId(pageIndex, object.path),
          matrix,
          pageIndex,
          text,
        });
      }
      return runs;
    } finally {
      this.module.FPDFText_ClosePage(textPagePointer);
      this.module.FPDF_ClosePage(pagePointer);
    }
  }

  async load(
    bytes: Uint8Array,
    name: string,
    options: DocumentLoadOptions = {}
  ): Promise<LoadedPdfDocument> {
    const inputHash = bytesToHex(sha256(bytes));
    const password = options.password ?? this.documentPasswords.get(inputHash);
    const signatureCount = countPdfSignatureByteRanges(bytes);
    this.close();
    this.bytesPointer = this.heap._malloc(bytes.byteLength);
    assertPointer(
      this.bytesPointer,
      "PDFium could not allocate memory for the document"
    );
    this.heap.HEAPU8.set(bytes, this.bytesPointer);
    this.documentPointer = this.module.FPDF_LoadMemDocument(
      this.bytesPointer,
      bytes.byteLength,
      password ?? ""
    );
    if (!this.documentPointer) {
      const errorCode = this.module.FPDF_GetLastError();
      this.close();
      throw new Error(`PDFium could not load ${name} (error ${errorCode})`);
    }
    const pageCount = this.module.FPDF_GetPageCount(this.documentPointer);
    const pages = await this.inspectPages(pageCount);
    this.sourceBytes = new Uint8Array(bytes);
    this.activePassword = password;
    this.signatureCount = signatureCount;
    if (password !== undefined) {
      this.documentPasswords.set(inputHash, password);
    }
    this.document = {
      lane: this.classifyDocument(pages),
      name,
      pageCount,
      pages,
    };
    return this.document;
  }

  async movePage(pageIndex: number, destinationIndex: number): Promise<void> {
    const document = this.requireDocument();
    this.assertSignatureMutationAllowed("moving a page");
    this.assertPageIndex(pageIndex);
    if (
      !Number.isInteger(destinationIndex) ||
      destinationIndex < 0 ||
      destinationIndex >= document.pageCount
    ) {
      throw new Error(
        `Destination page ${destinationIndex + 1} is outside this document`
      );
    }
    if (pageIndex === destinationIndex) {
      return;
    }
    const pointer = this.heap._malloc(4);
    assertPointer(pointer, "PDFium could not allocate a page-move buffer");
    try {
      this.module.pdfium.setValue(pointer, pageIndex, "i32");
      if (
        !this.module.FPDF_MovePages(
          this.documentPointer,
          pointer,
          1,
          destinationIndex
        )
      ) {
        throw new Error(`PDFium could not move page ${pageIndex + 1}`);
      }
      this.dirty = true;
    } finally {
      this.heap._free(pointer);
    }
    await this.refreshDocument();
  }

  async patchScanRegion(
    pageIndex: number,
    options: ScanPatchOptions
  ): Promise<void> {
    this.requireDocument();
    this.assertSignatureMutationAllowed("patching a scanned region");
    this.assertPageIndex(pageIndex);
    if (
      options.fontFamily !== undefined ||
      options.fontSlant !== undefined ||
      options.fontWeight !== undefined ||
      options.letterSpacing !== undefined
    ) {
      throw new Error(
        "The browser scan patch does not support manual font family, style, or spacing; select a Linux engine"
      );
    }
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);
    const { rect } = options;
    const width = rect.right - rect.left;
    const height = rect.top - rect.bottom;
    if (!(width > 0 && height > 0)) {
      this.module.FPDF_ClosePage(pagePointer);
      throw new Error(
        "The scan patch rectangle must have positive width and height"
      );
    }

    const background = options.background ?? {
      alpha: 255,
      blue: 255,
      green: 255,
      red: 255,
    };
    const textColor = options.textColor ?? {
      alpha: 255,
      blue: 0,
      green: 0,
      red: 0,
    };
    const coverPointer = this.module.FPDFPageObj_CreateNewRect(
      rect.left,
      rect.bottom,
      width,
      height
    );
    assertPointer(
      coverPointer,
      "PDFium could not create the scan patch background"
    );

    const fontPointer = this.module.FPDFText_LoadStandardFont(
      this.documentPointer,
      "Helvetica"
    );
    assertPointer(
      fontPointer,
      "PDFium could not load the Helvetica fallback font"
    );
    const fontSize = options.fontSize ?? Math.max(6, height * 0.72);
    const textPointer = this.module.FPDFPageObj_CreateTextObj(
      this.documentPointer,
      fontPointer,
      fontSize
    );
    assertPointer(textPointer, "PDFium could not create replacement scan text");

    try {
      if (
        !this.module.FPDFPageObj_SetFillColor(
          coverPointer,
          background.red,
          background.green,
          background.blue,
          background.alpha
        )
      ) {
        throw new Error("PDFium could not color the scan patch background");
      }
      if (!this.module.FPDFPath_SetDrawMode(coverPointer, 1, false)) {
        throw new Error("PDFium could not configure the scan patch background");
      }
      this.module.FPDFPage_InsertObject(pagePointer, coverPointer);

      if (
        !this.module.FPDFPageObj_SetFillColor(
          textPointer,
          textColor.red,
          textColor.green,
          textColor.blue,
          textColor.alpha
        )
      ) {
        throw new Error("PDFium could not color the scan patch text");
      }
      const textSet = this.withWideString(options.text, (pointer) =>
        this.module.FPDFText_SetText(textPointer, pointer)
      );
      if (!textSet) {
        throw new Error("PDFium could not set the replacement scan text");
      }
      const baseline =
        rect.bottom +
        Math.max(0, (height - fontSize) / 2) +
        (options.baselineOffset ?? 0);
      this.module.FPDFPageObj_Transform(
        textPointer,
        1,
        0,
        0,
        1,
        rect.left,
        baseline
      );
      this.module.FPDFPage_InsertObject(pagePointer, textPointer);
      if (!this.module.FPDFPage_GenerateContent(pagePointer)) {
        throw new Error(`PDFium could not regenerate page ${pageIndex + 1}`);
      }
      this.dirty = true;
    } finally {
      this.module.FPDFFont_Close(fontPointer);
      this.module.FPDF_ClosePage(pagePointer);
    }
    await this.refreshDocument();
  }

  async renderPage(pageIndex: number, scale = 1.5): Promise<RenderedPdfPage> {
    const document = this.requireDocument();
    this.assertPageIndex(pageIndex);
    const pageInfo = document.pages[pageIndex];
    if (!pageInfo) {
      throw new Error(`Missing page metadata for page ${pageIndex + 1}`);
    }
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);
    const width = Math.max(1, Math.round(pageInfo.width * scale));
    const height = Math.max(1, Math.round(pageInfo.height * scale));
    const bitmapPointer = this.module.FPDFBitmap_Create(width, height, 1);
    assertPointer(
      bitmapPointer,
      `PDFium could not create a bitmap for page ${pageIndex + 1}`
    );

    try {
      this.module.FPDFBitmap_FillRect(
        bitmapPointer,
        0,
        0,
        width,
        height,
        0xff_ff_ff_ff
      );
      this.module.FPDF_RenderPageBitmap(
        bitmapPointer,
        pagePointer,
        0,
        0,
        width,
        height,
        0,
        REVERSE_BYTE_ORDER
      );
      const dataPointer = this.module.FPDFBitmap_GetBuffer(bitmapPointer);
      const rgba = new Uint8ClampedArray(width * height * 4);
      rgba.set(
        this.heap.HEAPU8.subarray(dataPointer, dataPointer + rgba.byteLength)
      );
      return { height, rgba, width };
    } finally {
      this.module.FPDFBitmap_Destroy(bitmapPointer);
      this.module.FPDF_ClosePage(pagePointer);
    }
  }

  async replaceText(
    runIdentifier: string,
    text: string
  ): Promise<TextReplacementResult> {
    this.requireDocument();
    this.assertSignatureMutationAllowed("replacing text");
    const [pageText, pathText] = runIdentifier.split(":", 2);
    const pageIndex = Number.parseInt(pageText ?? "", 10);
    const objectPath = (pathText ?? "")
      .split(".")
      .filter(Boolean)
      .map((part) => Number.parseInt(part, 10));
    if (
      !Number.isInteger(pageIndex) ||
      objectPath.length === 0 ||
      objectPath.some(Number.isNaN)
    ) {
      throw new Error(`Invalid text run id: ${runIdentifier}`);
    }
    this.assertPageIndex(pageIndex);

    const beforeRuns = await this.getTextRuns(pageIndex);
    const before = beforeRuns.find((run) => run.id === runIdentifier);
    if (!before) {
      throw new Error(`Text run ${runIdentifier} no longer exists`);
    }
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);

    try {
      const objectCountBefore = this.module.FPDFPage_CountObjects(pagePointer);
      const objectPointer = this.resolveObject(pagePointer, objectPath);
      if (this.module.FPDFPageObj_GetType(objectPointer) !== PAGE_OBJECT_TEXT) {
        throw new Error(`PDF object ${runIdentifier} is not a text object`);
      }
      const changed = this.withWideString(text, (pointer) =>
        this.module.FPDFText_SetText(objectPointer, pointer)
      );
      if (!changed) {
        throw new Error(`PDFium rejected the replacement for ${runIdentifier}`);
      }
      if (!this.module.FPDFPage_GenerateContent(pagePointer)) {
        throw new Error(`PDFium could not regenerate page ${pageIndex + 1}`);
      }
      this.dirty = true;
      const objectCountAfter = this.module.FPDFPage_CountObjects(pagePointer);
      this.module.FPDF_ClosePage(pagePointer);
      const afterRuns = await this.getTextRuns(pageIndex);
      const after = afterRuns.find((run) => run.id === runIdentifier);
      if (!after) {
        throw new Error(`Edited text run ${runIdentifier} disappeared`);
      }
      return { after, before, objectCountAfter, objectCountBefore };
    } catch (error) {
      this.module.FPDF_ClosePage(pagePointer);
      throw error;
    }
  }

  replaceImage(
    _pageIndex: number,
    _xref: number,
    _image: BinaryInput
  ): Promise<void> {
    return unsupportedBrowserCapability("image replacement");
  }

  reflowText(
    _runIdentifier: string,
    _text: string,
    _options: TextReflowOptions
  ): Promise<TextReflowResult> {
    return Promise.reject(
      new Error("The browser engine does not advertise paragraph reflow")
    );
  }

  async rotatePage(pageIndex: number, quarterTurns: number): Promise<void> {
    this.requireDocument();
    this.assertSignatureMutationAllowed("rotating a page");
    this.assertPageIndex(pageIndex);
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);
    try {
      const current = this.module.FPDFPage_GetRotation(pagePointer);
      const normalized = (((current + quarterTurns) % 4) + 4) % 4;
      this.module.FPDFPage_SetRotation(pagePointer, normalized);
      this.dirty = true;
    } finally {
      this.module.FPDF_ClosePage(pagePointer);
    }
    await this.refreshDocument();
  }

  setOutline(_items: OutlineItem[]): Promise<void> {
    return unsupportedBrowserCapability("outline editing");
  }

  setSignatureMutationPolicy(policy: SignatureMutationPolicy): void {
    this.signaturePolicy = policy;
  }

  transformImage(
    _pageIndex: number,
    _xref: number,
    _rect: PdfRect,
    _options?: { keepProportion?: boolean; rotate?: 0 | 90 | 180 | 270 }
  ): Promise<void> {
    return unsupportedBrowserCapability("image transformation");
  }

  updateMetadata(
    _fields: Partial<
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
    return unsupportedBrowserCapability("metadata editing");
  }

  async save(): Promise<Uint8Array<ArrayBuffer>> {
    this.requireDocument();
    if (!(this.dirty || !this.sourceBytes)) {
      return new Uint8Array(this.sourceBytes);
    }
    const bytes = this.serializeDocument(this.documentPointer);
    this.sourceBytes = new Uint8Array(bytes);
    if (this.activePassword !== undefined) {
      this.documentPasswords.set(
        bytesToHex(sha256(bytes)),
        this.activePassword
      );
    }
    this.dirty = false;
    return bytes;
  }

  private serializeDocument(documentPointer: number): Uint8Array<ArrayBuffer> {
    const writerPointer = this.module.PDFiumExt_OpenFileWriter();
    assertPointer(writerPointer, "PDFium could not create a document writer");
    try {
      if (!this.module.PDFiumExt_SaveAsCopy(documentPointer, writerPointer)) {
        throw new Error("PDFium could not serialize the edited document");
      }
      const size = this.module.PDFiumExt_GetFileWriterSize(writerPointer);
      const dataPointer = this.heap._malloc(size);
      assertPointer(
        dataPointer,
        "PDFium could not allocate memory for the exported document"
      );
      try {
        const bytesRead = this.module.PDFiumExt_GetFileWriterData(
          writerPointer,
          dataPointer,
          size
        );
        if (bytesRead !== size) {
          throw new Error(
            `PDFium exported ${bytesRead} bytes but reported ${size}`
          );
        }
        const output = new Uint8Array(size);
        output.set(this.heap.HEAPU8.subarray(dataPointer, dataPointer + size));
        return output;
      } finally {
        this.heap._free(dataPointer);
      }
    } finally {
      this.module.PDFiumExt_CloseFileWriter(writerPointer);
    }
  }

  private assertPageIndex(pageIndex: number): void {
    const document = this.requireDocument();
    if (
      !Number.isInteger(pageIndex) ||
      pageIndex < 0 ||
      pageIndex >= document.pageCount
    ) {
      throw new Error(
        `Page ${pageIndex + 1} is outside this ${document.pageCount}-page document`
      );
    }
  }

  private assertSignatureMutationAllowed(operation: string): void {
    if (this.signatureCount === 0 || this.signaturePolicy === "invalidate") {
      return;
    }
    const preserveNote =
      this.signaturePolicy === "preserve"
        ? " The browser engine cannot prove incremental signature preservation; choose a Linux engine."
        : "";
    throw new Error(
      `This PDF has ${this.signatureCount} detected digital signature${
        this.signatureCount === 1 ? "" : "s"
      }. ${operation} is locked to avoid invalidating ${
        this.signatureCount === 1 ? "it" : "them"
      }. Choose Allow invalidation to continue.${preserveNote}`
    );
  }

  private classifyDocument(pages: PdfPageInfo[]): DocumentLane {
    const lanes = new Set(pages.map((page) => page.lane));
    return lanes.size === 1 ? (pages[0]?.lane ?? "scan") : "mixed";
  }

  private addOcrOverlayPage(
    record: OcrPageRecord,
    pageInfo: PdfPageInfo,
    overlayDocumentPointer: number,
    overlayPageIndex: number,
    fontPointer: number,
    hasGlyphlessFont: boolean
  ): number {
    if (!(record.width > 0 && record.height > 0)) {
      throw new Error(
        `OCR page ${record.page_number} has invalid raster dimensions`
      );
    }
    const pagePointer = this.module.FPDFPage_New(
      overlayDocumentPointer,
      overlayPageIndex,
      pageInfo.width,
      pageInfo.height
    );
    assertPointer(
      pagePointer,
      `PDFium could not create OCR overlay page ${record.page_number}`
    );
    try {
      const scaleX = pageInfo.width / record.width;
      const scaleY = pageInfo.height / record.height;
      const words = record.lines.flatMap((line) =>
        line.words.map((word, index) => ({
          appendSpace: index < line.words.length - 1,
          word,
        }))
      );
      const wordsInserted = words.filter(({ appendSpace, word }) =>
        this.addOcrWord(
          pagePointer,
          word,
          appendSpace,
          pageInfo,
          overlayDocumentPointer,
          fontPointer,
          hasGlyphlessFont,
          scaleX,
          scaleY
        )
      ).length;
      if (!this.module.FPDFPage_GenerateContent(pagePointer)) {
        throw new Error(
          `PDFium could not regenerate OCR page ${record.page_number}`
        );
      }
      return wordsInserted;
    } finally {
      this.module.FPDF_ClosePage(pagePointer);
    }
  }

  private addOcrWord(
    pagePointer: number,
    word: OcrWordRecord,
    appendSpace: boolean,
    pageInfo: PdfPageInfo,
    documentPointer: number,
    fontPointer: number,
    hasGlyphlessFont: boolean,
    scaleX: number,
    scaleY: number
  ): boolean {
    const sourceText = word.corrected_text || word.text;
    const text = appendSpace ? `${sourceText} ` : sourceText;
    if (!text.trim()) {
      return false;
    }
    const boxWidth = Math.max(0, (word.bbox.right - word.bbox.left) * scaleX);
    const boxHeight = Math.max(0, (word.bbox.bottom - word.bbox.top) * scaleY);
    if (!(boxWidth > 0 && boxHeight > 0)) {
      return false;
    }
    if (!(hasGlyphlessFont || ASCII_TEXT_PATTERN.test(text))) {
      throw new Error(
        `OCR word ${word.id} needs the bundled glyphless Unicode font`
      );
    }
    const fontSize = Math.min(Math.max(boxHeight * 0.78, 1), 14);
    const textPointer = this.module.FPDFPageObj_CreateTextObj(
      documentPointer,
      fontPointer,
      fontSize
    );
    assertPointer(textPointer, `PDFium could not create OCR word ${word.id}`);
    let inserted = false;
    try {
      const textSet = hasGlyphlessFont
        ? this.setTextCharcodes(textPointer, text)
        : this.withWideString(text, (pointer) =>
            this.module.FPDFText_SetText(textPointer, pointer)
          );
      if (!textSet) {
        throw new Error(`PDFium could not encode OCR word ${word.id}`);
      }
      if (
        !this.module.FPDFTextObj_SetTextRenderMode(
          textPointer,
          TEXT_RENDER_MODE_INVISIBLE
        )
      ) {
        throw new Error(`PDFium could not hide OCR word ${word.id}`);
      }
      const naturalBounds = this.readBounds(textPointer);
      const naturalWidth = Math.max(
        0,
        naturalBounds.right - naturalBounds.left
      );
      const horizontalScale = naturalWidth > 0 ? boxWidth / naturalWidth : 1;
      this.module.FPDFPageObj_Transform(
        textPointer,
        horizontalScale,
        0,
        0,
        1,
        word.bbox.left * scaleX,
        pageInfo.height - word.bbox.bottom * scaleY
      );
      this.module.FPDFPage_InsertObject(pagePointer, textPointer);
      inserted = true;
      return true;
    } finally {
      if (!inserted) {
        this.module.FPDFPageObj_Destroy(textPointer);
      }
    }
  }

  private loadOverlayFont(
    documentPointer: number,
    records: OcrPageRecord[],
    glyphlessFontBytes?: Uint8Array
  ): number {
    if (glyphlessFontBytes) {
      const codeUnits = ocrCodeUnits(records);
      if (codeUnits.length === 0) {
        throw new Error("The OCR records contain no font characters");
      }
      const maximumCode = codeUnits.at(-1) ?? 0;
      const cidToGidMap = new Uint8Array((maximumCode + 1) * 2);
      for (const code of codeUnits) {
        const glyph = occultaGlyph(code);
        cidToGidMap[code * 2] = glyph >> 8;
        cidToGidMap[code * 2 + 1] = glyph & 0xff;
      }
      const dataPointer = this.heap._malloc(glyphlessFontBytes.byteLength);
      assertPointer(
        dataPointer,
        "PDFium could not allocate the glyphless OCR font"
      );
      const mapPointer = this.heap._malloc(cidToGidMap.byteLength);
      assertPointer(
        mapPointer,
        "PDFium could not allocate the glyphless font map"
      );
      try {
        this.heap.HEAPU8.set(glyphlessFontBytes, dataPointer);
        this.heap.HEAPU8.set(cidToGidMap, mapPointer);
        const fontPointer = this.module.FPDFText_LoadCidType2Font(
          documentPointer,
          dataPointer,
          glyphlessFontBytes.byteLength,
          toUnicodeCmap(codeUnits),
          mapPointer,
          cidToGidMap.byteLength
        );
        assertPointer(
          fontPointer,
          "PDFium could not load the glyphless OCR font"
        );
        return fontPointer;
      } finally {
        this.heap._free(mapPointer);
        this.heap._free(dataPointer);
      }
    }
    const fontPointer = this.module.FPDFText_LoadStandardFont(
      documentPointer,
      "Helvetica"
    );
    assertPointer(
      fontPointer,
      "PDFium could not load the searchable-layer fallback font"
    );
    return fontPointer;
  }

  private setTextCharcodes(textPointer: number, text: string): boolean {
    const orderedText = pdfCharcodeOrder(text);
    const dataPointer = this.heap._malloc(orderedText.length * 4);
    assertPointer(dataPointer, "PDFium could not allocate OCR charcodes");
    try {
      for (let index = 0; index < orderedText.length; index += 1) {
        this.module.pdfium.setValue(
          dataPointer + index * 4,
          orderedText.charCodeAt(index),
          "i32"
        );
      }
      return this.module.FPDFText_SetCharcodes(
        textPointer,
        dataPointer,
        orderedText.length
      );
    } finally {
      this.heap._free(dataPointer);
    }
  }

  private enumerateObjects(pagePointer: number): NativeObject[] {
    const objects: NativeObject[] = [];
    const visit = (
      containerPointer: number,
      path: number[],
      isPage: boolean
    ): void => {
      const count = isPage
        ? this.module.FPDFPage_CountObjects(containerPointer)
        : this.module.FPDFFormObj_CountObjects(containerPointer);
      for (let index = 0; index < count; index += 1) {
        const pointer = isPage
          ? this.module.FPDFPage_GetObject(containerPointer, index)
          : this.module.FPDFFormObj_GetObject(containerPointer, index);
        if (!pointer) {
          continue;
        }
        const objectPath = [...path, index];
        const type = this.module.FPDFPageObj_GetType(pointer);
        objects.push({ path: objectPath, pointer, type });
        if (type === PAGE_OBJECT_FORM) {
          visit(pointer, objectPath, false);
        }
      }
    };
    visit(pagePointer, [], true);
    return objects;
  }

  private extractPageText(pageIndex: number): string {
    this.assertPageIndex(pageIndex);
    const pagePointer = this.module.FPDF_LoadPage(
      this.documentPointer,
      pageIndex
    );
    assertPointer(pagePointer, `PDFium could not load page ${pageIndex + 1}`);
    const textPagePointer = this.module.FPDFText_LoadPage(pagePointer);
    assertPointer(
      textPagePointer,
      `PDFium could not load text on page ${pageIndex + 1}`
    );
    try {
      const count = this.module.FPDFText_CountChars(textPagePointer);
      const pointer = this.heap._malloc((count + 1) * 2);
      assertPointer(pointer, "PDFium could not allocate a text buffer");
      try {
        this.module.FPDFText_GetText(textPagePointer, 0, count, pointer);
        return this.module.pdfium.UTF16ToString(pointer);
      } finally {
        this.heap._free(pointer);
      }
    } finally {
      this.module.FPDFText_ClosePage(textPagePointer);
      this.module.FPDF_ClosePage(pagePointer);
    }
  }

  private async inspectPages(pageCount: number): Promise<PdfPageInfo[]> {
    const pages: PdfPageInfo[] = [];
    for (let index = 0; index < pageCount; index += 1) {
      const pagePointer = this.module.FPDF_LoadPage(
        this.documentPointer,
        index
      );
      assertPointer(pagePointer, `PDFium could not load page ${index + 1}`);
      const objects = this.enumerateObjects(pagePointer);
      const width = this.module.FPDF_GetPageWidthF(pagePointer);
      const height = this.module.FPDF_GetPageHeightF(pagePointer);
      const pageArea = width * height;
      const imageObjects = objects.filter(
        (object) => object.type === PAGE_OBJECT_IMAGE
      );
      let fullPageImageCount = 0;
      const imageCoverage = objects.reduce((maximum, object) => {
        if (object.type !== PAGE_OBJECT_IMAGE || pageArea <= 0) {
          return maximum;
        }
        const bounds = this.readBounds(object.pointer);
        const objectWidth = Math.max(0, bounds.right - bounds.left);
        const objectHeight = Math.max(0, bounds.top - bounds.bottom);
        const coverage = Math.min(1, (objectWidth * objectHeight) / pageArea);
        if (coverage >= FULL_PAGE_IMAGE_COVERAGE) {
          fullPageImageCount += 1;
        }
        return Math.max(maximum, coverage);
      }, 0);
      const textPagePointer = this.module.FPDFText_LoadPage(pagePointer);
      const textCharacterCount = textPagePointer
        ? this.module.FPDFText_CountChars(textPagePointer)
        : 0;
      if (textPagePointer) {
        this.module.FPDFText_ClosePage(textPagePointer);
      }
      const textObjectCount = objects.filter(
        (object) => object.type === PAGE_OBJECT_TEXT
      ).length;
      const classification = classifyBrowserPage(
        imageCoverage,
        imageObjects.length,
        fullPageImageCount,
        textCharacterCount,
        textObjectCount
      );
      pages.push({
        ...classification,
        height,
        imageCoverage,
        imageObjectCount: imageObjects.length,
        index,
        rotation: this.module.FPDFPage_GetRotation(pagePointer) * 90,
        textCharacterCount,
        textObjectCount,
        width,
      });
      this.module.FPDF_ClosePage(pagePointer);
    }
    return pages;
  }

  private readBounds(objectPointer: number): PdfRect {
    const pointer = this.heap._malloc(16);
    assertPointer(pointer, "PDFium could not allocate an object-bounds buffer");
    try {
      if (
        !this.module.FPDFPageObj_GetBounds(
          objectPointer,
          pointer,
          pointer + 4,
          pointer + 8,
          pointer + 12
        )
      ) {
        return { bottom: 0, left: 0, right: 0, top: 0 };
      }
      return {
        bottom: this.module.pdfium.getValue(pointer + 4, "float"),
        left: this.module.pdfium.getValue(pointer, "float"),
        right: this.module.pdfium.getValue(pointer + 8, "float"),
        top: this.module.pdfium.getValue(pointer + 12, "float"),
      };
    } finally {
      this.heap._free(pointer);
    }
  }

  private readFillColor(objectPointer: number): PdfColor {
    const pointer = this.heap._malloc(16);
    assertPointer(pointer, "PDFium could not allocate a color buffer");
    try {
      if (
        !this.module.FPDFPageObj_GetFillColor(
          objectPointer,
          pointer,
          pointer + 4,
          pointer + 8,
          pointer + 12
        )
      ) {
        return { alpha: 255, blue: 0, green: 0, red: 0 };
      }
      return {
        alpha: this.module.pdfium.getValue(pointer + 12, "i32") & 0xff,
        blue: this.module.pdfium.getValue(pointer + 8, "i32") & 0xff,
        green: this.module.pdfium.getValue(pointer + 4, "i32") & 0xff,
        red: this.module.pdfium.getValue(pointer, "i32") & 0xff,
      };
    } finally {
      this.heap._free(pointer);
    }
  }

  private readFont(objectPointer: number): { family: string; name: string } {
    const fontPointer = this.module.FPDFTextObj_GetFont(objectPointer);
    if (!fontPointer) {
      return { family: "", name: "" };
    }
    return {
      family: this.readUtf8((pointer, length) =>
        this.module.FPDFFont_GetFamilyName(fontPointer, pointer, length)
      ),
      name: this.readUtf8((pointer, length) =>
        this.module.FPDFFont_GetBaseFontName(fontPointer, pointer, length)
      ),
    };
  }

  private readFontSize(objectPointer: number): number {
    const pointer = this.heap._malloc(4);
    assertPointer(pointer, "PDFium could not allocate a font-size buffer");
    try {
      if (!this.module.FPDFTextObj_GetFontSize(objectPointer, pointer)) {
        return 0;
      }
      return this.module.pdfium.getValue(pointer, "float");
    } finally {
      this.heap._free(pointer);
    }
  }

  private readMatrix(objectPointer: number): PdfMatrix {
    const pointer = this.heap._malloc(24);
    assertPointer(pointer, "PDFium could not allocate a matrix buffer");
    try {
      if (!this.module.FPDFPageObj_GetMatrix(objectPointer, pointer)) {
        return { a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 };
      }
      return {
        a: this.module.pdfium.getValue(pointer, "float"),
        b: this.module.pdfium.getValue(pointer + 4, "float"),
        c: this.module.pdfium.getValue(pointer + 8, "float"),
        d: this.module.pdfium.getValue(pointer + 12, "float"),
        e: this.module.pdfium.getValue(pointer + 16, "float"),
        f: this.module.pdfium.getValue(pointer + 20, "float"),
      };
    } finally {
      this.heap._free(pointer);
    }
  }

  private readTextObject(
    objectPointer: number,
    textPagePointer: number
  ): string {
    const length = this.module.FPDFTextObj_GetText(
      objectPointer,
      textPagePointer,
      0,
      0
    );
    if (length <= 1) {
      return "";
    }
    const pointer = this.heap._malloc(length * 2);
    assertPointer(pointer, "PDFium could not allocate an object-text buffer");
    try {
      this.module.FPDFTextObj_GetText(
        objectPointer,
        textPagePointer,
        pointer,
        length
      );
      return this.module.pdfium.UTF16ToString(pointer);
    } finally {
      this.heap._free(pointer);
    }
  }

  private readUtf8(
    reader: (pointer: number, length: number) => number
  ): string {
    const length = reader(0, 0);
    if (length <= 1) {
      return "";
    }
    const pointer = this.heap._malloc(length);
    assertPointer(pointer, "PDFium could not allocate a string buffer");
    try {
      reader(pointer, length);
      return this.module.pdfium.UTF8ToString(pointer);
    } finally {
      this.heap._free(pointer);
    }
  }

  private async refreshDocument(): Promise<void> {
    const document = this.requireDocument();
    const pageCount = this.module.FPDF_GetPageCount(this.documentPointer);
    const pages = await this.inspectPages(pageCount);
    this.document = {
      ...document,
      lane: this.classifyDocument(pages),
      pageCount,
      pages,
    };
  }

  private requireDocument(): LoadedPdfDocument {
    if (!(this.document && this.documentPointer)) {
      throw new Error("No PDF document is loaded");
    }
    return this.document;
  }

  private resolveObject(pagePointer: number, objectPath: number[]): number {
    let containerPointer = pagePointer;
    let pointer = 0;
    for (let depth = 0; depth < objectPath.length; depth += 1) {
      const index = objectPath[depth];
      if (index === undefined) {
        throw new Error("Invalid empty object path");
      }
      pointer =
        depth === 0
          ? this.module.FPDFPage_GetObject(containerPointer, index)
          : this.module.FPDFFormObj_GetObject(containerPointer, index);
      assertPointer(
        pointer,
        `PDF object path ${objectPath.join(".")} is no longer valid`
      );
      containerPointer = pointer;
    }
    return pointer;
  }

  private withWideString<T>(
    value: string,
    callback: (pointer: number) => T
  ): T {
    const length = (value.length + 1) * 2;
    const pointer = this.heap._malloc(length);
    assertPointer(pointer, "PDFium could not allocate a UTF-16 buffer");
    try {
      this.module.pdfium.stringToUTF16(value, pointer, length);
      return callback(pointer);
    } finally {
      this.heap._free(pointer);
    }
  }
}
