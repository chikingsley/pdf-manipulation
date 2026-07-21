import { HttpError } from "./http";
import { MAX_SIGNED_URL_SECONDS } from "./policy";

const BASE64_PADDING_PATTERN = /[=]+$/u;
const BASE64_URL_PATTERN = /^[A-Za-z0-9_-]+$/u;

function base64Url(bytes: Uint8Array<ArrayBuffer>): string {
  let binary = "";
  for (const byte of bytes) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary)
    .replaceAll("+", "-")
    .replaceAll("/", "_")
    .replace(BASE64_PADDING_PATTERN, "");
}

function base64UrlBytes(value: string): Uint8Array<ArrayBuffer> | null {
  if (!BASE64_URL_PATTERN.test(value)) {
    return null;
  }
  const normalized = value.replaceAll("-", "+").replaceAll("_", "/");
  const padded = normalized.padEnd(
    normalized.length + ((4 - (normalized.length % 4)) % 4),
    "="
  );
  try {
    const binary = atob(padded);
    return Uint8Array.from(binary, (character) => character.charCodeAt(0));
  } catch {
    return null;
  }
}

function signingKey(secret: string): Promise<CryptoKey> {
  if (secret.length < 32) {
    throw new HttpError(
      503,
      "artifact_signing_not_configured",
      "ARTIFACT_SIGNING_KEY must contain at least 32 characters."
    );
  }
  return crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { hash: "SHA-256", name: "HMAC" },
    false,
    ["sign", "verify"]
  );
}

function payload(options: {
  documentId: string;
  expires: number;
  ownerId: string;
  sha256: string;
}): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(
    new TextEncoder().encode(
      [
        options.documentId,
        options.ownerId,
        options.sha256,
        options.expires,
      ].join("\n")
    )
  );
}

export async function signArtifact(options: {
  documentId: string;
  expires: number;
  ownerId: string;
  secret: string;
  sha256: string;
}): Promise<string> {
  const signature = await crypto.subtle.sign(
    "HMAC",
    await signingKey(options.secret),
    payload(options)
  );
  return base64Url(new Uint8Array(signature));
}

export async function verifyArtifactSignature(options: {
  documentId: string;
  expires: number;
  nowSeconds: number;
  ownerId: string;
  secret: string;
  sha256: string;
  signature: string;
}): Promise<boolean> {
  if (
    !Number.isSafeInteger(options.expires) ||
    options.expires < options.nowSeconds ||
    options.expires > options.nowSeconds + MAX_SIGNED_URL_SECONDS
  ) {
    return false;
  }
  const signature = base64UrlBytes(options.signature);
  if (!signature) {
    return false;
  }
  return crypto.subtle.verify(
    "HMAC",
    await signingKey(options.secret),
    signature,
    payload(options)
  );
}
