import { DOCUMENT_ENGINE_CONTRACT_VERSION } from "@pdf-manipulation/document-engine-contract";
import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createRequestId,
  documentUploadStrategy,
  LinuxServiceDocumentEngine,
  sha256Hex,
} from "../src/engine/linux-service-document-engine";

afterEach(() => vi.unstubAllGlobals());

describe("Linux service request IDs", () => {
  it("uses random bytes when randomUUID is unavailable on an insecure origin", () => {
    vi.stubGlobal("crypto", {
      getRandomValues(values: Uint8Array) {
        values.fill(0xab);
        return values;
      },
    });

    expect(createRequestId()).toBe("abababab-abab-4bab-abab-abababababab");
  });
});

describe("Linux service artifact hashes", () => {
  it("produces the manifest-compatible hash for downloaded bytes", async () => {
    expect(await sha256Hex(new TextEncoder().encode("derived pdf"))).toBe(
      "290c0951d6c1212ca92a9aee8c339111cb72952f501eb94f188141ee431a625e"
    );
  });

  it("keeps verification available on an insecure local development origin", async () => {
    vi.stubGlobal("crypto", {});
    expect(await sha256Hex(new TextEncoder().encode("derived pdf"))).toBe(
      "290c0951d6c1212ca92a9aee8c339111cb72952f501eb94f188141ee431a625e"
    );
  });
});

describe("hosted upload strategy", () => {
  it("uses resumable upload only above the direct Worker boundary", () => {
    const directLimit = 96 * 1024 * 1024;
    expect(documentUploadStrategy("hosted-service", directLimit)).toBe(
      "direct"
    );
    expect(documentUploadStrategy("hosted-service", directLimit + 1)).toBe(
      "multipart"
    );
    expect(documentUploadStrategy("local-service", directLimit + 1)).toBe(
      "direct"
    );
  });
});

function jsonResponse(value: unknown, status = 200): Response {
  return new Response(JSON.stringify(value), {
    headers: { "Content-Type": "application/json" },
    status,
  });
}

function requestUrl(input: string | URL | Request): string {
  if (typeof input === "string") {
    return input;
  }
  if (input instanceof URL) {
    return input.href;
  }
  return input.url;
}

function controlledDocument(revision = 0, sourceSha256 = "0".repeat(64)) {
  return {
    currentSha256: sourceSha256,
    id: "document-1",
    lane: "digital",
    name: "controlled.pdf",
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
          reasons: ["Visible digital text"],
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
    revision,
    sizeBytes: 4,
    sourceSha256,
  };
}

describe("Linux service binary assets", () => {
  it("verifies an image upload, uses its asset ID, and deletes it after mutation", async () => {
    const documentBytes = new Uint8Array([37, 80, 68, 70]);
    const documentSha256 = await sha256Hex(documentBytes);
    const imageBytes = new Uint8Array([1, 2, 3]);
    const imageSha256 = await sha256Hex(imageBytes);
    const operations: Record<string, unknown>[] = [];
    const deletedAssets: string[] = [];

    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = requestUrl(input);
        const method = init?.method ?? "GET";
        if (url.endsWith("/v1/capabilities") && method === "GET") {
          return jsonResponse({
            acceleration: [{ available: true, kind: "cpu" }],
            capabilities: ["document.load", "image.insert"],
            contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
            engine: {
              execution: "local-service",
              id: "linux-test",
              libraries: [
                {
                  licenseSpdx: "AGPL-3.0-or-later",
                  name: "PyMuPDF",
                  version: "1.28.0",
                },
              ],
              licenses: [
                {
                  name: "GNU Affero General Public License",
                  scope: "service",
                  spdx: "AGPL-3.0-or-later",
                },
              ],
              name: "Linux test engine",
              version: "0.6.0",
            },
            limits: {
              supportsCancellation: true,
              supportsStreamingProgress: true,
            },
            models: [],
          });
        }
        if (url.endsWith("/v1/documents") && method === "POST") {
          expect(init?.headers).toMatchObject({
            "X-Content-SHA256": documentSha256,
          });
          return jsonResponse(controlledDocument(0, documentSha256), 201);
        }
        if (url.endsWith("/v1/assets") && method === "POST") {
          expect(init?.headers).toMatchObject({
            "X-Content-SHA256": imageSha256,
          });
          return jsonResponse(
            {
              id: "asset-1",
              mediaType: "image/png",
              name: "evidence.png",
              sha256: imageSha256,
              sizeBytes: imageBytes.byteLength,
            },
            201
          );
        }
        if (
          url.endsWith("/v1/documents/document-1/jobs") &&
          method === "POST"
        ) {
          const request = JSON.parse(String(init?.body)) as Record<
            string,
            unknown
          >;
          operations.push(request);
          return jsonResponse({
            artifacts: [],
            createdAt: "2026-07-20T00:00:00Z",
            id: "job-1",
            progress: {
              completed: 1,
              phase: "verification",
              total: 1,
              unit: "steps",
            },
            request,
            result: {
              artifacts: [],
              contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
              data: { image: { xref: 17 } },
              document: controlledDocument(1, documentSha256),
              requestId: request.requestId,
              status: "succeeded",
              warnings: [],
            },
            status: "succeeded",
            updatedAt: "2026-07-20T00:00:01Z",
            warnings: [],
          });
        }
        if (url.endsWith("/v1/assets/asset-1") && method === "DELETE") {
          deletedAssets.push(url);
          return new Response(null, { status: 204 });
        }
        throw new Error(`Unexpected request: ${method} ${url}`);
      })
    );

    const engine = await LinuxServiceDocumentEngine.create({
      endpoint: "http://127.0.0.1:8768",
      execution: "local-service",
      remoteUploadConsented: false,
    });
    await engine.load(documentBytes, "controlled.pdf");
    const xref = await engine.insertImage(
      0,
      { bytes: imageBytes, mediaType: "image/png", name: "evidence.png" },
      { bottom: 220, left: 72, right: 220, top: 72 }
    );

    expect(xref).toBe(17);
    expect(operations).toHaveLength(1);
    expect(operations[0]).toMatchObject({
      capability: "image.insert",
      input: { assetId: "asset-1", pageIndex: 0 },
      quality: "reference",
    });
    expect(deletedAssets).toEqual(["http://127.0.0.1:8768/v1/assets/asset-1"]);
  });
});

describe("hosted artifact downloads", () => {
  it("uses a same-origin signed artifact URL and verifies the retained hash", async () => {
    const documentBytes = new Uint8Array([37, 80, 68, 70]);
    const documentSha256 = await sha256Hex(documentBytes);
    const requests: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn((input: string | URL | Request, init?: RequestInit) => {
        const url = requestUrl(input);
        const method = init?.method ?? "GET";
        requests.push(`${method} ${url}`);
        if (url.endsWith("/api/v1/capabilities")) {
          return jsonResponse({
            acceleration: [{ available: true, kind: "cpu" }],
            capabilities: ["document.load"],
            contractVersion: DOCUMENT_ENGINE_CONTRACT_VERSION,
            engine: {
              execution: "hosted-service",
              id: "linux-test",
              libraries: [],
              licenses: [],
              name: "Linux test engine",
              version: "0.8.0",
            },
            limits: {
              supportsCancellation: true,
              supportsStreamingProgress: true,
            },
            models: [],
          });
        }
        if (url.endsWith("/api/v1/documents") && method === "POST") {
          return jsonResponse(controlledDocument(0, documentSha256), 201);
        }
        if (
          url.endsWith("/api/v1/documents/document-1/artifact-url") &&
          method === "POST"
        ) {
          return jsonResponse({
            expiresAt: "2026-07-20T00:15:00Z",
            url: "https://pdf.example.com/api/v1/artifacts/document-1?expires=1&signature=signed",
          });
        }
        if (url.includes("/api/v1/artifacts/document-1?")) {
          expect(init?.redirect).toBe("error");
          return new Response(documentBytes, {
            headers: { "Content-Type": "application/pdf" },
          });
        }
        throw new Error(`Unexpected request: ${method} ${url}`);
      })
    );

    const engine = await LinuxServiceDocumentEngine.create({
      endpoint: "https://pdf.example.com/api",
      execution: "hosted-service",
      remoteUploadConsented: true,
    });
    await engine.load(documentBytes, "controlled.pdf");

    expect(await engine.save()).toEqual(documentBytes);
    expect(requests).not.toContain(
      "GET https://pdf.example.com/api/v1/documents/document-1/pdf"
    );
  });
});
