import { describe, expect, it } from "vitest";

import {
  defaultUnlockEngine,
  isTailnetHostname,
  resolveHostedLinuxEndpoint,
} from "../src/deployment-profile";

describe("deployment profile", () => {
  it("routes the self-hosted production build through its same-origin Linux gateway", () => {
    expect(
      resolveHostedLinuxEndpoint("/linux-engine", "pdf.peacockery.studio")
    ).toBe("/linux-engine");
    expect(
      defaultUnlockEngine("/linux-engine", "pdf.peacockery.studio", true)
    ).toBe("hosted-linux");
  });

  it("keeps ordinary local development on the loopback Linux engine", () => {
    expect(resolveHostedLinuxEndpoint("", "localhost")).toBe("/api");
    expect(defaultUnlockEngine("", "localhost", false)).toBe("local-linux");
  });

  it("recognizes the existing Tailnet preview as hosted execution", () => {
    expect(isTailnetHostname("gmk.tailbce39f.ts.net")).toBe(true);
    expect(resolveHostedLinuxEndpoint("", "gmk.tailbce39f.ts.net")).toBe(
      "/linux-engine"
    );
    expect(defaultUnlockEngine("", "gmk.tailbce39f.ts.net", false)).toBe(
      "hosted-linux"
    );
  });
});
