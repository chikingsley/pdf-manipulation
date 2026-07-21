import { describe, expect, it } from "vitest";

import {
  assertLocalServiceEndpoint,
  assertUploadConsent,
  isLoopbackEndpoint,
  remoteUploadNotice,
} from "../src/engine/execution-policy";

const EXPLICIT_CONSENT_PATTERN = /Explicit upload consent/u;

describe("Linux service upload boundary", () => {
  it.each([
    "http://localhost:8766",
    "http://127.0.0.1:8766",
    "http://127.42.0.9:8766",
    "http://[::1]:8766",
  ])("treats %s as on-device loopback", (endpoint) => {
    expect(isLoopbackEndpoint(endpoint)).toBe(true);
    expect(() => assertLocalServiceEndpoint(endpoint)).not.toThrow();
    expect(() => assertUploadConsent(endpoint, false)).not.toThrow();
  });

  it.each([
    "https://pdf.example.com",
    "http://192.168.1.20:8766",
    "http://0.0.0.0:8766",
  ])("blocks remote PDF bytes for %s until explicit consent", (endpoint) => {
    expect(isLoopbackEndpoint(endpoint)).toBe(false);
    expect(() => assertUploadConsent(endpoint, false)).toThrow(
      EXPLICIT_CONSENT_PATTERN
    );
    expect(() => assertUploadConsent(endpoint, true)).not.toThrow();
  });

  it("reports the hosted upload boundary truthfully before and after consent", () => {
    expect(remoteUploadNotice(false)).toBe(
      "remote bytes stay blocked until you consent"
    );
    expect(remoteUploadNotice(true)).toBe(
      "remote upload approved for this endpoint"
    );
  });
});
