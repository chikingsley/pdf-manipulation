export interface BrowserDevicePreflight {
  cacheStorage: boolean;
  crossOriginIsolated: boolean;
  deviceMemoryGiB: number | null;
  hardwareConcurrency: number;
  imageBitmap: boolean;
  offscreenCanvas: boolean;
  secureContext: boolean;
  sharedArrayBuffer: boolean;
  storage: {
    availableBytes: number | null;
    quotaBytes: number | null;
    usageBytes: number | null;
  };
  wasmSimd: boolean;
  wasmThreads: boolean;
  webGpu: {
    adapter: string | null;
    available: boolean;
    reason: string | null;
  };
  worker: boolean;
}

interface BrowserStorageEstimate {
  quota?: number;
  usage?: number;
}

interface BrowserGpuAdapter {
  info?: {
    architecture?: string;
    description?: string;
    device?: string;
    vendor?: string;
  };
}

interface BrowserNavigator {
  deviceMemory?: number;
  gpu?: {
    requestAdapter: () => Promise<BrowserGpuAdapter | null>;
  };
  hardwareConcurrency?: number;
  storage?: {
    estimate: () => Promise<BrowserStorageEstimate>;
  };
}

export interface BrowserDeviceEnvironment {
  cacheStorage: boolean;
  crossOriginIsolated: boolean;
  imageBitmap: boolean;
  navigator: BrowserNavigator;
  offscreenCanvas: boolean;
  secureContext: boolean;
  sharedArrayBuffer: boolean;
  wasmSimd: boolean;
  worker: boolean;
}

// A minimal module containing i8x16.splat. Validation does not compile or run it.
const WASM_SIMD_PROBE = new Uint8Array([
  0, 97, 115, 109, 1, 0, 0, 0, 1, 4, 1, 96, 0, 0, 3, 2, 1, 0, 10, 9, 1, 7, 0,
  65, 0, 253, 15, 26, 11,
]);

function currentEnvironment(): BrowserDeviceEnvironment {
  return {
    cacheStorage: "caches" in globalThis,
    crossOriginIsolated: globalThis.crossOriginIsolated,
    imageBitmap: "createImageBitmap" in globalThis,
    navigator: globalThis.navigator as BrowserNavigator,
    offscreenCanvas: "OffscreenCanvas" in globalThis,
    secureContext: globalThis.isSecureContext,
    sharedArrayBuffer: "SharedArrayBuffer" in globalThis,
    wasmSimd: WebAssembly.validate(WASM_SIMD_PROBE),
    worker: "Worker" in globalThis,
  };
}

function adapterLabel(adapter: BrowserGpuAdapter): string | null {
  const parts = [
    adapter.info?.vendor,
    adapter.info?.architecture,
    adapter.info?.device,
    adapter.info?.description,
  ].filter((value): value is string => Boolean(value?.trim()));
  return parts.length > 0 ? [...new Set(parts)].join(" · ") : null;
}

export async function inspectBrowserDevice(
  environment: BrowserDeviceEnvironment = currentEnvironment()
): Promise<BrowserDevicePreflight> {
  const hardwareConcurrency = Math.max(
    1,
    Math.floor(environment.navigator.hardwareConcurrency ?? 1)
  );
  let quotaBytes: number | null = null;
  let usageBytes: number | null = null;
  try {
    if (environment.navigator.storage) {
      const estimate = await environment.navigator.storage.estimate();
      quotaBytes = estimate.quota ?? null;
      usageBytes = estimate.usage ?? null;
    }
  } catch {
    // Storage estimates are advisory and may be blocked in privacy modes.
  }

  let adapter: BrowserGpuAdapter | null = null;
  let webGpuReason: string | null = null;
  if (!environment.secureContext) {
    webGpuReason = "WebGPU requires HTTPS or localhost.";
  } else if (environment.navigator.gpu) {
    try {
      adapter = await environment.navigator.gpu.requestAdapter();
      if (!adapter) {
        webGpuReason = "No compatible WebGPU adapter was found.";
      }
    } catch (error) {
      webGpuReason = error instanceof Error ? error.message : String(error);
    }
  } else {
    webGpuReason = "This browser does not expose WebGPU.";
  }

  return {
    cacheStorage: environment.cacheStorage,
    crossOriginIsolated: environment.crossOriginIsolated,
    deviceMemoryGiB: environment.navigator.deviceMemory ?? null,
    hardwareConcurrency,
    imageBitmap: environment.imageBitmap,
    offscreenCanvas: environment.offscreenCanvas,
    secureContext: environment.secureContext,
    sharedArrayBuffer: environment.sharedArrayBuffer,
    storage: {
      availableBytes:
        quotaBytes === null || usageBytes === null
          ? null
          : Math.max(0, quotaBytes - usageBytes),
      quotaBytes,
      usageBytes,
    },
    wasmSimd: environment.wasmSimd,
    wasmThreads:
      environment.crossOriginIsolated &&
      environment.sharedArrayBuffer &&
      hardwareConcurrency > 1,
    webGpu: {
      adapter: adapter ? adapterLabel(adapter) : null,
      available: adapter !== null,
      reason: webGpuReason,
    },
    worker: environment.worker,
  };
}
