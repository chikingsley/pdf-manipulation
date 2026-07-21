import { describe, expect, it } from "vitest";

import { signArtifact, verifyArtifactSignature } from "./artifact-signing";
import { authenticateRequest } from "./auth";
import { HttpError } from "./http";
import { safeUploadName } from "./policy";
import { assertPdfHeader } from "./storage";

function developmentEnv(): Env {
  return { AUTH_MODE: "development" } as unknown as Env;
}

describe("hosted development authentication", () => {
  it("creates a stable pseudonymous actor only on loopback", async () => {
    const first = await authenticateRequest(
      new Request("http://127.0.0.1:8787/api/v1/capabilities"),
      developmentEnv()
    );
    const second = await authenticateRequest(
      new Request("http://localhost:8787/api/v1/capabilities"),
      developmentEnv()
    );

    expect(first.id).toBe(second.id);
    await expect(
      authenticateRequest(
        new Request("https://pdf.example.com/api/v1/capabilities"),
        developmentEnv()
      )
    ).rejects.toMatchObject({
      code: "development_auth_forbidden",
      status: 403,
    });
  });
});

describe("signed hosted artifacts", () => {
  it("accepts the exact short-lived tuple and rejects tampering", async () => {
    const secret = "a-secure-local-test-key-with-32-bytes";
    const signature = await signArtifact({
      documentId: "document-1",
      expires: 1100,
      ownerId: "owner-1",
      secret,
      sha256: "a".repeat(64),
    });

    await expect(
      verifyArtifactSignature({
        documentId: "document-1",
        expires: 1100,
        nowSeconds: 1000,
        ownerId: "owner-1",
        secret,
        sha256: "a".repeat(64),
        signature,
      })
    ).resolves.toBe(true);
    await expect(
      verifyArtifactSignature({
        documentId: "document-2",
        expires: 1100,
        nowSeconds: 1000,
        ownerId: "owner-1",
        secret,
        sha256: "a".repeat(64),
        signature,
      })
    ).resolves.toBe(false);
  });
});

describe("hosted upload guards", () => {
  it("accepts a PDF header within the prefix and rejects a disguised body", async () => {
    await expect(
      assertPdfHeader(
        new Blob([new TextEncoder().encode("comment\n%PDF-1.7\n")]).stream()
      )
    ).resolves.toBeUndefined();
    await expect(
      assertPdfHeader(
        new Blob([new TextEncoder().encode("not a PDF")]).stream()
      )
    ).rejects.toMatchObject({ code: "pdf_header_missing", status: 415 });
  });

  it("normalizes upload names without accepting path components", () => {
    expect(safeUploadName("folder%2Freport.pdf", "document.pdf")).toBe(
      "report.pdf"
    );
    expect(() => safeUploadName("%E0%A4%A", "document.pdf")).toThrow(HttpError);
  });
});
