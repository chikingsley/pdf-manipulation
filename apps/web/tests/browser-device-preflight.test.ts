import { describe, expect, it } from "vitest";

import {
  type BrowserDeviceEnvironment,
  inspectBrowserDevice,
} from "../src/ocr/browser-device-preflight";

function environment(
  overrides: Partial<BrowserDeviceEnvironment> = {}
): BrowserDeviceEnvironment {
  return {
    cacheStorage: true,
    crossOriginIsolated: true,
    imageBitmap: true,
    navigator: {
      deviceMemory: 8,
      gpu: {
        requestAdapter: async () => ({
          info: { architecture: "test-arch", vendor: "test-vendor" },
        }),
      },
      hardwareConcurrency: 8,
      storage: {
        estimate: async () => ({ quota: 1_000_000, usage: 250_000 }),
      },
    },
    offscreenCanvas: true,
    secureContext: true,
    sharedArrayBuffer: true,
    wasmSimd: true,
    worker: true,
    ...overrides,
  };
}

describe("browser device preflight", () => {
  it("reports measured acceleration, storage, and threading facts", async () => {
    const report = await inspectBrowserDevice(environment());

    expect(report).toMatchObject({
      cacheStorage: true,
      deviceMemoryGiB: 8,
      hardwareConcurrency: 8,
      storage: {
        availableBytes: 750_000,
        quotaBytes: 1_000_000,
        usageBytes: 250_000,
      },
      wasmSimd: true,
      wasmThreads: true,
      webGpu: {
        adapter: "test-vendor · test-arch",
        available: true,
        reason: null,
      },
    });
  });

  it("does not probe WebGPU in an insecure context", async () => {
    let adapterRequests = 0;
    const report = await inspectBrowserDevice(
      environment({
        crossOriginIsolated: false,
        navigator: {
          gpu: {
            requestAdapter: () => {
              adapterRequests += 1;
              return Promise.resolve({});
            },
          },
          hardwareConcurrency: 4,
        },
        secureContext: false,
        sharedArrayBuffer: false,
      })
    );

    expect(adapterRequests).toBe(0);
    expect(report.wasmThreads).toBe(false);
    expect(report.webGpu).toEqual({
      adapter: null,
      available: false,
      reason: "WebGPU requires HTTPS or localhost.",
    });
  });

  it("keeps blocked storage estimates explicit without failing preflight", async () => {
    const report = await inspectBrowserDevice(
      environment({
        navigator: {
          hardwareConcurrency: 2,
          storage: {
            estimate: () => Promise.reject(new Error("blocked")),
          },
        },
      })
    );

    expect(report.storage).toEqual({
      availableBytes: null,
      quotaBytes: null,
      usageBytes: null,
    });
  });
});
