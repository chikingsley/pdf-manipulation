import {
  CAPABILITY_GROUPS,
  DOCUMENT_ENGINE_CONTRACT_VERSION,
  documentComparisonSchema,
  documentInspectionSchema,
  ENGINE_CAPABILITY_NAMES,
  engineCapabilitiesSchema,
  operationRequestSchema,
  redactionResultSchema,
  standardValidationReportSchema,
} from "@pdf-manipulation/document-engine-contract";
import { describe, expect, it } from "vitest";

describe("document engine contract", () => {
  it("assigns every capability to exactly one logical group", () => {
    const grouped = Object.values(CAPABILITY_GROUPS).flat();
    expect(new Set(grouped).size).toBe(grouped.length);
    expect([...grouped].sort()).toEqual([...ENGINE_CAPABILITY_NAMES].sort());
  });

  it("validates a backend-neutral text replacement request", () => {
    const request = operationRequestSchema.parse({
      capability: "text.replace",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document"],
      input: { runId: "opaque-run-id", text: "May 2028" },
      quality: "reference",
      requestId: "request-1",
    });

    expect(request.capability).toBe("text.replace");
    expect(request.input).toEqual({
      runId: "opaque-run-id",
      text: "May 2028",
    });
  });

  it("validates an explicit text reflow policy", () => {
    const request = operationRequestSchema.parse({
      capability: "text.reflow",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document", "report"],
      input: {
        fallbackPolicy: "exact-only",
        fitPolicy: "wrap-frame",
        runId: "page-0-title",
        text: "Senior Project Manager - Global Site Engineering",
      },
      quality: "reference",
      requestId: "request-reflow-1",
    });

    expect(request.capability).toBe("text.reflow");
    expect(request.input).toMatchObject({
      fallbackPolicy: "exact-only",
      fitPolicy: "wrap-frame",
      runId: "page-0-title",
    });
  });

  it("rejects incomplete capability-specific parameters", () => {
    const result = operationRequestSchema.safeParse({
      capability: "page.move",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      input: { pageIndex: 0 },
      requestId: "request-2",
    });

    expect(result.success).toBe(false);
  });

  it("validates deterministic structural split and merge requests", () => {
    const split = operationRequestSchema.parse({
      capability: "document.split",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document"],
      input: {
        ranges: [
          { endPageIndex: 2, name: "Opening", startPageIndex: 0 },
          { endPageIndex: 6, name: "Closing", startPageIndex: 3 },
        ],
        strategy: "ranges",
      },
      quality: "reference",
      requestId: "split-request",
    });
    const merge = operationRequestSchema.parse({
      capability: "document.merge",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document"],
      input: {
        outputName: "combined.pdf",
        sources: [
          { documentId: "document-1" },
          { documentId: "document-2", pageIndexes: [0, 2] },
        ],
      },
      quality: "reference",
      requestId: "merge-request",
    });

    expect(split.capability).toBe("document.split");
    expect(merge.capability).toBe("document.merge");
    if (split.capability !== "document.split") {
      throw new Error("Split request did not retain its discriminant");
    }
    if (merge.capability !== "document.merge") {
      throw new Error("Merge request did not retain its discriminant");
    }
    expect(split.input.strategy).toBe("ranges");
    expect(merge.input.sources).toHaveLength(2);
    expect(
      operationRequestSchema.safeParse({
        ...split,
        input: { ranges: [], strategy: "ranges" },
      }).success
    ).toBe(false);
  });

  it("models password removal as an explicit document mutation", () => {
    const request = operationRequestSchema.parse({
      capability: "document.unlock",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "encrypted-document",
      expectedArtifacts: ["document"],
      input: {},
      quality: "reference",
      requestId: "unlock-request",
    });

    expect(request.capability).toBe("document.unlock");
    expect(request.input).toEqual({});
  });

  it("validates the content and review operation family", () => {
    const envelope = {
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document"],
      quality: "reference",
    } as const;
    const rect = { bottom: 140, left: 72, right: 240, top: 110 };
    const requests = [
      {
        ...envelope,
        capability: "accessibility.metadata.update",
        input: {
          fields: {
            displayDocumentTitle: true,
            language: "en-US",
            title: "Controlled PDF",
          },
        },
        requestId: "accessibility-metadata",
      },
      {
        ...envelope,
        capability: "accessibility.reading-order.set",
        input: { childXrefs: [12, 14], parentXref: 10 },
        requestId: "accessibility-reading-order",
      },
      {
        ...envelope,
        capability: "annotation.add",
        input: {
          annotation: { kind: "highlight", rects: [rect] },
          pageIndex: 0,
        },
        requestId: "annotation",
      },
      {
        ...envelope,
        capability: "document.compare",
        expectedArtifacts: ["report"],
        input: { compareDocumentId: "document-2", renderScale: 2 },
        requestId: "comparison",
      },
      {
        ...envelope,
        capability: "image.insert",
        input: { assetId: "asset-1", pageIndex: 0, rect },
        requestId: "image",
      },
      {
        ...envelope,
        capability: "link.add",
        input: {
          kind: "uri",
          pageIndex: 0,
          rect,
          uri: "https://example.com/evidence",
        },
        requestId: "link",
      },
      {
        ...envelope,
        capability: "metadata.update",
        input: { fields: { author: "PDF Manipulation", title: null } },
        requestId: "metadata",
      },
      {
        ...envelope,
        capability: "outline.set",
        input: {
          items: [{ level: 1, pageIndex: 0, title: "Evidence" }],
        },
        requestId: "outline",
      },
      {
        ...envelope,
        capability: "page.header-footer.add",
        input: { pageIndexes: [0], position: "header", text: "Controlled" },
        requestId: "header",
      },
      {
        ...envelope,
        capability: "page.number.add",
        input: {
          format: "{page} / {pages}",
          pageIndexes: [0],
          position: "bottom-center",
          startAt: 1,
        },
        requestId: "numbers",
      },
      {
        ...envelope,
        capability: "page.watermark.add",
        input: { pageIndexes: [0], text: "DRAFT" },
        requestId: "watermark",
      },
      {
        ...envelope,
        capability: "redaction.apply",
        input: { expectedText: "SECRET", pageIndex: 0, rects: [rect] },
        requestId: "redaction",
      },
      {
        ...envelope,
        capability: "standard.validate",
        expectedArtifacts: ["report"],
        input: { profile: "pdfa-2b" },
        requestId: "standard-validation",
      },
    ];

    expect(
      requests.map(
        (request) => operationRequestSchema.parse(request).capability
      )
    ).toEqual(requests.map((request) => request.capability));
  });

  it("rejects an unverifiable or empty redaction request", () => {
    const base = {
      capability: "redaction.apply",
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      documentId: "document-1",
      expectedArtifacts: ["document"],
      quality: "reference",
      requestId: "redaction",
    } as const;

    expect(
      operationRequestSchema.safeParse({
        ...base,
        input: { expectedText: "", pageIndex: 0, rects: [] },
      }).success
    ).toBe(false);
  });

  it("validates deep inspection, comparison, and secure redaction results", () => {
    const rect = { bottom: 140, left: 72, right: 240, top: 110 };
    const inspection = documentInspectionSchema.parse({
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
      depth: "deep",
      document: {
        authentication: "none",
        encrypted: false,
        fastWebAccess: false,
        format: "PDF 1.7",
        formFieldCount: 0,
        metadata: {},
        needsPassword: false,
        pageCount: 1,
        permissions: -4,
        producer: "PyMuPDF",
        signatureCount: 0,
        signatureFieldCount: 0,
        signatureFlags: 0,
        tagged: false,
        versionCount: 1,
        xfa: false,
      },
      fonts: [],
      forms: [],
      images: [
        {
          bitsPerComponent: 8,
          colorSpace: "DeviceRGB",
          editable: true,
          filter: "FlateDecode",
          height: 20,
          name: "fzImg0",
          occurrences: [{ pageIndex: 0, rect }],
          pageIndexes: [0],
          softMaskXref: 0,
          width: 20,
          xref: 12,
        },
      ],
      links: [],
      pages: [
        {
          annotationCount: 0,
          boxes: {
            art: rect,
            bleed: rect,
            crop: rect,
            media: rect,
            trim: rect,
          },
          drawingCount: 0,
          fontCount: 0,
          imageCount: 1,
          index: 0,
          linkCount: 0,
          rotation: 0,
          widgetCount: 0,
          xref: 4,
        },
      ],
      signatures: [],
      warnings: [],
    });
    const comparison = documentComparisonSchema.parse({
      pages: [
        {
          changedPixelBounds: rect,
          changedPixelCount: 120,
          changedPixelRatio: 0.01,
          dimensionsMatch: true,
          pageIndex: 0,
          textSimilarity: 0.95,
        },
      ],
      source: { pageCount: 1, sha256: "a".repeat(64) },
      summary: {
        changedPages: 1,
        meanTextSimilarity: 0.95,
        pageCountDelta: 0,
      },
      target: { pageCount: 1, sha256: "b".repeat(64) },
    });
    const redaction = redactionResultSchema.parse({
      expectedText: "SECRET",
      pageIndex: 0,
      rectCount: 1,
      verification: {
        contentStreamsClear: true,
        extractedTextClear: true,
        rawBytesClear: true,
      },
    });
    const standardValidation = standardValidationReportSchema.parse({
      compliant: false,
      durationMs: 120,
      failedChecks: 2,
      failedRules: 1,
      failures: [
        {
          clause: "6.2.11.7",
          description:
            "The document metadata shall identify PDF/A conformance.",
          examples: [
            { context: "catalog", message: "Missing PDF/A identification" },
          ],
          failedChecks: 2,
          specification: "ISO 19005-2:2011",
          testNumber: 1,
        },
      ],
      passedChecks: 18,
      passedRules: 9,
      profile: "pdfa-2b",
      profileName: "PDF/A-2b validation profile",
      sourceSha256: "c".repeat(64),
      statement:
        "PDF file is not compliant with Validation Profile requirements.",
      validator: { name: "veraPDF", version: "1.30.2" },
    });

    expect(inspection.images[0]?.occurrences[0]?.rect).toEqual(rect);
    expect(comparison.summary.changedPages).toBe(1);
    expect(Object.values(redaction.verification).every(Boolean)).toBe(true);
    expect(standardValidation.compliant).toBe(false);
  });

  it("validates an engine identity, limits, versions, and licenses", () => {
    const result = engineCapabilitiesSchema.safeParse({
      acceleration: [{ available: true, kind: "wasm" }],
      capabilities: ["document.load", "text.replace"],
      contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
      engine: {
        execution: "browser",
        id: "browser-test",
        libraries: [
          {
            licenseSpdx: "MIT",
            name: "@embedpdf/pdfium",
            version: "2.14.4",
          },
        ],
        licenses: [{ name: "MIT", scope: "browser", spdx: "MIT" }],
        name: "Browser test engine",
        version: "0.1.0",
      },
      limits: {
        supportsCancellation: false,
        supportsStreamingProgress: false,
      },
      models: [],
    });

    expect(result.success).toBe(true);
  });
});
