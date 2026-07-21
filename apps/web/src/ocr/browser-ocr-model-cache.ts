import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

import {
  type BrowserOcrModelArtifact,
  type BrowserOcrProfile,
  browserOcrModelArtifacts,
  browserOcrProfileDefinition,
} from "./browser-ocr-models";
import type {
  BrowserOcrCacheEntry,
  BrowserOcrCacheInfo,
} from "./paddle-ocr-worker-protocol";

export const BROWSER_OCR_CACHE_NAME = "pdf-workbench-ocr-models-v1";

export interface PreparedBrowserOcrModels {
  cache: BrowserOcrCacheInfo;
  detectionUrl: string;
  recognitionUrl: string;
  revoke: () => void;
}

function hexDigest(bytes: ArrayBuffer): string {
  return bytesToHex(sha256(new Uint8Array(bytes)));
}

async function openModelCache(): Promise<{
  cache: Cache | null;
  warning: string | null;
}> {
  if (!("caches" in globalThis)) {
    return {
      cache: null,
      warning: "Cache Storage is unavailable in this browser context.",
    };
  }
  try {
    return { cache: await caches.open(BROWSER_OCR_CACHE_NAME), warning: null };
  } catch (error) {
    return {
      cache: null,
      warning: error instanceof Error ? error.message : String(error),
    };
  }
}

async function verifiedModelBlob(
  artifact: BrowserOcrModelArtifact,
  cache: Cache | null
): Promise<{ blob: Blob; cached: boolean }> {
  const cached = await cache?.match(artifact.url);
  if (cached?.headers.get("x-pdf-workbench-sha256") === artifact.sha256) {
    return { blob: await cached.blob(), cached: true };
  }
  if (cached) {
    await cache?.delete(artifact.url);
  }
  const response = await fetch(artifact.url);
  if (!response.ok) {
    throw new Error(`Could not download ${artifact.name} (${response.status})`);
  }
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength !== artifact.sizeBytes) {
    throw new Error(
      `${artifact.name} is ${bytes.byteLength} bytes; expected ${artifact.sizeBytes}`
    );
  }
  const digest = hexDigest(bytes);
  if (digest !== artifact.sha256) {
    throw new Error(
      `${artifact.name} failed its SHA-256 integrity check (${digest})`
    );
  }
  const headers = new Headers(response.headers);
  headers.set("content-length", bytes.byteLength.toString());
  headers.set("x-pdf-workbench-sha256", digest);
  const verified = new Response(bytes, { headers });
  await cache?.put(artifact.url, verified.clone());
  return { blob: await verified.blob(), cached: false };
}

export async function browserOcrCacheInfo(): Promise<BrowserOcrCacheInfo> {
  const { cache, warning } = await openModelCache();
  const entries = await Promise.all(
    browserOcrModelArtifacts().map(async (artifact) => ({
      cached:
        (await cache?.match(artifact.url))?.headers.get(
          "x-pdf-workbench-sha256"
        ) === artifact.sha256,
      name: artifact.name,
      sha256: artifact.sha256,
      sizeBytes: artifact.sizeBytes,
    }))
  );
  return cacheInfoFromEntries(entries, cache !== null, warning);
}

export async function clearBrowserOcrCache(): Promise<BrowserOcrCacheInfo> {
  if ("caches" in globalThis) {
    await caches.delete(BROWSER_OCR_CACHE_NAME);
  }
  return browserOcrCacheInfo();
}

export async function prepareBrowserOcrModels(
  profile: BrowserOcrProfile
): Promise<PreparedBrowserOcrModels> {
  const definition = browserOcrProfileDefinition(profile);
  const { cache, warning } = await openModelCache();
  const [detection, recognition] = await Promise.all([
    verifiedModelBlob(definition.detection, cache),
    verifiedModelBlob(definition.recognition, cache),
  ]);
  const detectionUrl = URL.createObjectURL(detection.blob);
  const recognitionUrl = URL.createObjectURL(recognition.blob);
  const entries: BrowserOcrCacheEntry[] = [
    {
      cached: cache !== null,
      name: definition.detection.name,
      sha256: definition.detection.sha256,
      sizeBytes: definition.detection.sizeBytes,
    },
    {
      cached: cache !== null,
      name: definition.recognition.name,
      sha256: definition.recognition.sha256,
      sizeBytes: definition.recognition.sizeBytes,
    },
  ];
  return {
    cache: cacheInfoFromEntries(entries, cache !== null, warning),
    detectionUrl,
    recognitionUrl,
    revoke: () => {
      URL.revokeObjectURL(detectionUrl);
      URL.revokeObjectURL(recognitionUrl);
    },
  };
}

function cacheInfoFromEntries(
  entries: BrowserOcrCacheEntry[],
  available: boolean,
  warning: string | null
): BrowserOcrCacheInfo {
  return {
    available,
    cacheName: BROWSER_OCR_CACHE_NAME,
    entries,
    totalCachedBytes: entries
      .filter(({ cached }) => cached)
      .reduce((total, { sizeBytes }) => total + sizeBytes, 0),
    warning,
  };
}
