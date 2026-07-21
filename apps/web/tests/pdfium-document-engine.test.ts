import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import {
  DOCUMENT_ENGINE_CONTRACT_VERSION,
  type OcrPageRecord,
} from "@pdf-manipulation/document-engine-contract";

import { beforeAll, describe, expect, it } from "vitest";

import {
  countPdfSignatureByteRanges,
  PdfiumDocumentEngine,
} from "../src/engine/pdfium-document-engine";
import { occultaFontBytes } from "../src/ocr/occulta-font";
import { parseOcrJsonl } from "../src/ocr/parse-jsonl";

const CONTROL_PDF_BASE64 =
  "JVBERi0xLjcKJcK1wrYKJSBXcml0dGVuIGJ5IE11UERGIDEuMjcuMgoKMSAwIG9iago8PC9UeXBlL0NhdGFsb2cvUGFnZXMgMiAwIFIvSW5mbzw8L1Byb2R1Y2VyKE11UERGIDEuMjcuMik+Pj4+CmVuZG9iagoKMiAwIG9iago8PC9UeXBlL1BhZ2VzL0NvdW50IDEvS2lkc1s0IDAgUl0+PgplbmRvYmoKCjMgMCBvYmoKPDwvRm9udDw8L2hlbHYgNSAwIFI+Pj4+CmVuZG9iagoKNCAwIG9iago8PC9UeXBlL1BhZ2UvTWVkaWFCb3hbMCAwIDYxMiA3OTJdL1JvdGF0ZSAwL1Jlc291cmNlcyAzIDAgUi9QYXJlbnQgMiAwIFIvQ29udGVudHNbNiAwIFIgNyAwIFJdPj4KZW5kb2JqCgo1IDAgb2JqCjw8L1R5cGUvRm9udC9TdWJ0eXBlL1R5cGUxL0Jhc2VGb250L0hlbHZldGljYS9FbmNvZGluZy9XaW5BbnNpRW5jb2Rpbmc+PgplbmRvYmoKCjYgMCBvYmoKPDwvTGVuZ3RoIDEwMC9GaWx0ZXIvRmxhdGVEZWNvZGU+PgpzdHJlYW0KeNotyTsKgDAQBNB+T7E3MNlPRBALQQQ7JZ1YSdRCCy08v6vIMPCGgRPqCB6dxWNOGKzxgGxL+41sXr7P4dD+uFYcS2GZRcUrKZu9JHK2RQoVcgZVfsXEb0M1xQ6aCD08bZMYSAplbmRzdHJlYW0KZW5kb2JqCgo3IDAgb2JqCjw8L0xlbmd0aCAxMTMvRmlsdGVyL0ZsYXRlRGVjb2RlPj4Kc3RyZWFtCnjaLYs9CgJRDIT7nCI3MIl5ExfEYkEEOyWdWMlTCy208PxmV5lmfr6hF41JylJSDmOYcD5pce+PD6tzXudN+Lj7m/eNT+vmWKGZoMExhJuEQ8MQaFOqbjl3PwoY0KG4lC++qOnTN+fc0zbpQF+wdB1ACmVuZHN0cmVhbQplbmRvYmoKCnhyZWYKMCA4CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDA0MiAwMDAwMCBuIAowMDAwMDAwMTIwIDAwMDAwIG4gCjAwMDAwMDAxNzIgMDAwMDAgbiAKMDAwMDAwMDIxMyAwMDAwMCBuIAowMDAwMDAwMzI2IDAwMDAwIG4gCjAwMDAwMDA0MTUgMDAwMDAgbiAKMDAwMDAwMDU4NCAwMDAwMCBuIAoKdHJhaWxlcgo8PC9TaXplIDgvUm9vdCAxIDAgUi9JRFs8QzM4M0MzQjFDM0E3QzJBQTc1MzMxNjU3QzJBRjA1QzM+PDE4RjJFNTZFMzczQTE2NjY2RjBFMTc0REU4Q0ExODI3Pl0+PgpzdGFydHhyZWYKNzY2CiUlRU9GCg==";

interface PageSize {
  height: number;
  width: number;
}

const encoder = new TextEncoder();
let wasmBinary: Uint8Array;

function concatenate(chunks: Uint8Array[]): Uint8Array {
  const size = chunks.reduce((total, chunk) => total + chunk.byteLength, 0);
  const output = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    output.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return output;
}

function imageOnlyPdf(pageSizes: PageSize[]): Uint8Array {
  const pageStart = 3;
  const contentStart = pageStart + pageSizes.length;
  const imageId = contentStart + pageSizes.length;
  const kids = pageSizes
    .map((_, index) => `${pageStart + index} 0 R`)
    .join(" ");
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    `<< /Type /Pages /Count ${pageSizes.length} /Kids [${kids}] >>`,
    ...pageSizes.map(
      (page, index) =>
        `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${page.width} ${page.height}] /Resources << /XObject << /Im0 ${imageId} 0 R >> >> /Contents ${contentStart + index} 0 R >>`
    ),
    ...pageSizes.map((page) => {
      const stream = `q\n${page.width} 0 0 ${page.height} 0 0 cm\n/Im0 Do\nQ\n`;
      return `<< /Length ${encoder.encode(stream).byteLength} >>\nstream\n${stream}endstream`;
    }),
    "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /ASCIIHexDecode /Length 7 >>\nstream\nFFFFFF>\nendstream",
  ];

  const header = encoder.encode("%PDF-1.7\n%PDFium fixture\n");
  const chunks = [header];
  const offsets = [0];
  let byteOffset = header.byteLength;
  for (const [index, body] of objects.entries()) {
    offsets.push(byteOffset);
    const object = encoder.encode(`${index + 1} 0 obj\n${body}\nendobj\n`);
    chunks.push(object);
    byteOffset += object.byteLength;
  }

  const xrefOffset = byteOffset;
  const xref = [
    `xref\n0 ${objects.length + 1}\n`,
    "0000000000 65535 f \n",
    ...offsets
      .slice(1)
      .map((offset) => `${offset.toString().padStart(10, "0")} 00000 n \n`),
    `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`,
  ].join("");
  chunks.push(encoder.encode(xref));
  return concatenate(chunks);
}

function createEngine(): Promise<PdfiumDocumentEngine> {
  return PdfiumDocumentEngine.create(wasmBinary);
}

beforeAll(async () => {
  wasmBinary = await readFile(
    fileURLToPath(import.meta.resolve("@embedpdf/pdfium/pdfium.wasm"))
  );
});

describe("PdfiumDocumentEngine", () => {
  it("advertises the versioned browser capability handshake", async () => {
    const engine = await createEngine();
    try {
      const capabilities = await engine.getCapabilities();
      expect(capabilities.contractVersion).toBe(
        DOCUMENT_ENGINE_CONTRACT_VERSION
      );
      expect(capabilities.engine.execution).toBe("browser");
      expect(capabilities.engine.libraries).toContainEqual(
        expect.objectContaining({
          licenseSpdx: "MIT",
          name: "@embedpdf/pdfium",
          version: "2.14.4",
        })
      );
      expect(capabilities.capabilities).toContain("text.replace");
      expect(capabilities.capabilities).toContain("ocr.searchable-layer.add");
      expect(capabilities.capabilities).not.toContain("scan.patch");
    } finally {
      engine.destroy();
    }
  });

  it("reports honest basic inspection without inventing PDF objects", async () => {
    const engine = await createEngine();
    try {
      const source = new Uint8Array(Buffer.from(CONTROL_PDF_BASE64, "base64"));
      const document = await engine.load(source, "controlled-digital.pdf");
      const inspection = await engine.getInspection();

      expect(inspection.depth).toBe("basic");
      expect(inspection.document.pageCount).toBe(document.pageCount);
      expect(inspection.pages).toHaveLength(document.pageCount);
      expect(inspection.pages[0]).toMatchObject({
        imageCount: document.pages[0]?.imageObjectCount,
        index: 0,
        rotation: document.pages[0]?.rotation,
        xref: 0,
      });
      expect(inspection.annotations).toEqual([]);
      expect(inspection.images).toEqual([]);
      expect(inspection.warnings).toContainEqual(
        expect.objectContaining({ code: "browser_inspection_basic" })
      );
    } finally {
      engine.destroy();
    }
  });

  it("detects signed PDFs and requires explicit invalidation before mutation", async () => {
    const engine = await createEngine();
    try {
      const source = concatenate([
        new Uint8Array(Buffer.from(CONTROL_PDF_BASE64, "base64")),
        encoder.encode("\n% /ByteRange [0 100 200 300]\n"),
      ]);
      expect(countPdfSignatureByteRanges(source)).toBe(1);

      await engine.load(source, "controlled-signed.pdf");
      const inspection = await engine.getInspection();
      expect(inspection.document.signatureCount).toBe(1);
      expect(inspection.signatures).toEqual([
        {
          count: 1,
          cryptographicStatus: "not-verified",
          detection: "ByteRange",
        },
      ]);
      expect(inspection.warnings).toContainEqual(
        expect.objectContaining({ code: "signed_document_not_verified" })
      );

      await expect(engine.rotatePage(0, 1)).rejects.toThrow(
        "locked to avoid invalidating it"
      );
      engine.setSignatureMutationPolicy("preserve");
      await expect(engine.rotatePage(0, 1)).rejects.toThrow(
        "choose a Linux engine"
      );
      engine.setSignatureMutationPolicy("invalidate");
      await expect(engine.rotatePage(0, 1)).resolves.toBeUndefined();
    } finally {
      engine.destroy();
    }
  });

  it("mutates an existing digital text object and preserves its identity", async () => {
    const engine = await createEngine();
    try {
      const source = new Uint8Array(Buffer.from(CONTROL_PDF_BASE64, "base64"));
      const document = await engine.load(source, "controlled-digital.pdf");
      expect(document.lane).toBe("digital");
      expect(document.pages[0]?.imageCoverage).toBe(0);

      const target = (await engine.getTextRuns(0)).find((run) =>
        run.text.includes("CLEARSCAN EDIT TEST 2026")
      );
      expect(target).toBeDefined();
      if (!target) {
        return;
      }

      const result = await engine.replaceText(
        target.id,
        "CLEARSCAN EDIT TEST 2027"
      );
      expect(result.objectCountAfter).toBe(result.objectCountBefore);
      expect(result.after.id).toBe(result.before.id);
      expect(result.after.fontName).toBe(result.before.fontName);
      expect(result.after.fontSize).toBe(result.before.fontSize);
      expect(result.after.matrix).toEqual(result.before.matrix);

      const output = await engine.save();
      await engine.load(output, "controlled-digital-edited.pdf");
      const reopened = (await engine.getTextRuns(0)).find(
        (run) => run.id === target.id
      );
      expect(reopened?.text).toBe("CLEARSCAN EDIT TEST 2027");
      expect(await engine.extractText()).toContain("CLEARSCAN EDIT TEST 2027");
    } finally {
      engine.destroy();
    }
  });

  it("merges real PDF pages locally and keeps their text readable", async () => {
    const engine = await createEngine();
    try {
      const source = new Uint8Array(Buffer.from(CONTROL_PDF_BASE64, "base64"));
      await engine.load(source, "first.pdf");

      await engine.mergeDocuments(
        [{ bytes: source, name: "second.pdf" }],
        "combined.pdf"
      );

      expect(engine.getDocument()).toMatchObject({
        name: "combined.pdf",
        pageCount: 2,
      });
      expect(
        (await engine.getTextRuns(1)).some((run) => run.text.length > 0)
      ).toBe(true);
      const output = await engine.save();
      await engine.load(output, "combined-reopened.pdf");
      expect(engine.getDocument().pageCount).toBe(2);
    } finally {
      engine.destroy();
    }
  });

  it("keeps a full-page image in the scan lane after adding searchable text", async () => {
    const engine = await createEngine();
    try {
      const source = imageOnlyPdf([{ height: 792, width: 612 }]);
      const before = await engine.load(source, "controlled-scan.pdf");
      expect(before.lane).toBe("scan");
      expect(before.pages[0]?.imageCoverage).toBe(1);

      await engine.patchScanRegion(0, {
        fontSize: 32,
        rect: { bottom: 660, left: 72, right: 520, top: 708 },
        text: "CLEARSCAN EDIT TEST 2027",
      });
      const patched = engine.getDocument();
      expect(patched.lane).toBe("scan");
      expect(patched.pages[0]?.imageCoverage).toBe(1);
      expect(patched.pages[0]?.textObjectCount).toBe(1);

      const output = await engine.save();
      const reopened = await engine.load(output, "controlled-scan-edited.pdf");
      expect(reopened.lane).toBe("scan");
      expect(await engine.extractText()).toContain("CLEARSCAN EDIT TEST 2027");
    } finally {
      engine.destroy();
    }
  });

  it("turns PP-OCRv6 word boxes into invisible searchable PDF objects", async () => {
    const engine = await createEngine();
    try {
      const record: OcrPageRecord = {
        dpi: 72,
        height: 792,
        lines: [
          {
            id: "p0001-l0001",
            text: "CLEARSCAN EDIT",
            words: [
              {
                bbox: { bottom: 132, left: 72, right: 250, top: 86 },
                confidence: 0.99,
                corrected_text: null,
                id: "p0001-l0001-w0001",
                text: "CLEARSCAN",
              },
              {
                bbox: { bottom: 132, left: 270, right: 350, top: 86 },
                confidence: 0.98,
                corrected_text: null,
                id: "p0001-l0001-w0002",
                text: "EDIT",
              },
            ],
          },
        ],
        page_number: 1,
        plain_text: "CLEARSCAN EDIT",
        source_image: "controlled-scan.pdf",
        width: 612,
      };
      const parsed = parseOcrJsonl(JSON.stringify(record));
      expect(parsed).toEqual([record]);

      const source = imageOnlyPdf([{ height: 792, width: 612 }]);
      await engine.load(source, "controlled-ocr.pdf");
      expect(
        Buffer.compare(Buffer.from(source), Buffer.from(await engine.save()))
      ).toBe(0);
      const beforeRender = await engine.renderPage(0, 150 / 72);
      const result = await engine.addSearchableTextLayer(parsed, {
        glyphlessFontBytes: occultaFontBytes(),
      });
      expect(result).toEqual({
        pagesApplied: 1,
        pagesSkipped: 0,
        wordsInserted: 2,
      });
      expect(engine.getDocument().lane).toBe("scan");
      expect(
        (await engine.getTextRuns(0)).map((run) => run.text.trim())
      ).toEqual(["CLEARSCAN", "EDIT"]);
      const afterRender = await engine.renderPage(0, 150 / 72);
      expect(
        Buffer.compare(
          Buffer.from(beforeRender.rgba),
          Buffer.from(afterRender.rgba)
        )
      ).toBe(0);

      const duplicate = await engine.addSearchableTextLayer(parsed, {
        glyphlessFontBytes: occultaFontBytes(),
      });
      expect(duplicate).toEqual({
        pagesApplied: 0,
        pagesSkipped: 1,
        wordsInserted: 0,
      });
      const output = await engine.save();
      await engine.load(output, "controlled-ocr-edited.pdf");
      expect(await engine.extractText()).toContain("CLEARSCAN");
      expect(engine.getDocument().lane).toBe("scan");
    } finally {
      engine.destroy();
    }
  });

  it("moves, rotates, deletes, saves, and reopens pages", async () => {
    const engine = await createEngine();
    try {
      await engine.load(
        imageOnlyPdf([
          { height: 792, width: 612 },
          { height: 500, width: 400 },
        ]),
        "controlled-pages.pdf"
      );
      await engine.movePage(0, 1);
      expect(engine.getDocument().pages.map((page) => page.width)).toEqual([
        400, 612,
      ]);

      await engine.rotatePage(0, 1);
      expect(engine.getDocument().pages[0]?.rotation).toBe(90);
      await engine.rotatePage(0, 1);
      expect(engine.getDocument().pages[0]?.rotation).toBe(180);
      await engine.rotatePage(0, -1);
      expect(engine.getDocument().pages[0]?.rotation).toBe(90);
      await engine.deletePage(1);
      expect(engine.getDocument().pageCount).toBe(1);

      const output = await engine.save();
      const reopened = await engine.load(output, "controlled-pages-edited.pdf");
      expect(reopened.pageCount).toBe(1);
      expect(reopened.pages[0]?.width).toBe(500);
      expect(reopened.pages[0]?.height).toBe(400);
      expect(reopened.pages[0]?.rotation).toBe(90);
    } finally {
      engine.destroy();
    }
  });

  it("preserves Persian OCR text through a glyphless CID font", async () => {
    const engine = await createEngine();
    try {
      await engine.load(
        imageOnlyPdf([{ height: 792, width: 612 }]),
        "controlled-persian-ocr.pdf"
      );
      const result = await engine.addSearchableTextLayer(
        [
          {
            dpi: 72,
            height: 792,
            lines: [
              {
                id: "p0001-l0001",
                text: "سلام",
                words: [
                  {
                    bbox: { bottom: 132, left: 72, right: 180, top: 86 },
                    confidence: 0.99,
                    corrected_text: "درود",
                    id: "p0001-l0001-w0001",
                    text: "سلام",
                  },
                ],
              },
            ],
            page_number: 1,
            plain_text: "سلام",
            source_image: "controlled-persian-ocr.pdf",
            width: 612,
          },
        ],
        {
          glyphlessFontBytes: occultaFontBytes(),
        }
      );
      expect(result.wordsInserted).toBe(1);
      const output = await engine.save();
      await engine.load(output, "controlled-persian-ocr-edited.pdf");
      expect(
        Array.from(await engine.extractText(), (character) =>
          character.codePointAt(0)
        )
      ).toEqual(Array.from("درود", (character) => character.codePointAt(0)));
    } finally {
      engine.destroy();
    }
  });
});
