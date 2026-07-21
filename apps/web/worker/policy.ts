import { HttpError } from "./http";

export const MAX_DIRECT_DOCUMENT_BYTES = 96 * 1024 * 1024;
export const MAX_DOCUMENT_BYTES = 256 * 1024 * 1024;
export const MAX_ASSET_BYTES = 64 * 1024 * 1024;
export const MAX_MULTIPART_PART_BYTES = 64 * 1024 * 1024;
export const MIN_MULTIPART_PART_BYTES = 5 * 1024 * 1024;
export const RECOMMENDED_MULTIPART_PART_BYTES = 8 * 1024 * 1024;
export const MAX_JSON_BYTES = 1024 * 1024;
export const MAX_SIGNED_URL_SECONDS = 15 * 60;
export const MAX_CLEANUP_ROWS = 100;

const SHA256_PATTERN = /^[a-f0-9]{64}$/u;

function boundedInteger(
  raw: string,
  name: string,
  minimum: number,
  maximum: number
): number {
  const value = Number(raw);
  if (!(Number.isSafeInteger(value) && value >= minimum && value <= maximum)) {
    throw new HttpError(
      503,
      "hosted_policy_invalid",
      `${name} must be an integer from ${minimum} through ${maximum}.`
    );
  }
  return value;
}

export interface HostedPolicy {
  maxDailyJobs: number;
  maxDailyUploadBytes: number;
  retentionSeconds: number;
}

export function hostedPolicy(env: Env): HostedPolicy {
  return {
    maxDailyJobs: boundedInteger(
      env.MAX_DAILY_JOBS,
      "MAX_DAILY_JOBS",
      1,
      100_000
    ),
    maxDailyUploadBytes: boundedInteger(
      env.MAX_DAILY_UPLOAD_BYTES,
      "MAX_DAILY_UPLOAD_BYTES",
      MAX_DOCUMENT_BYTES,
      1024 * 1024 * 1024 * 1024
    ),
    retentionSeconds: boundedInteger(
      env.RETENTION_SECONDS,
      "RETENTION_SECONDS",
      5 * 60,
      24 * 60 * 60
    ),
  };
}

export function requireSha256(value: string | null): string {
  const normalized = value?.trim().toLowerCase() ?? "";
  if (!SHA256_PATTERN.test(normalized)) {
    throw new HttpError(
      400,
      "sha256_required",
      "X-Content-SHA256 must contain the lowercase SHA-256 of the upload."
    );
  }
  return normalized;
}

export function safeUploadName(value: string | null, fallback: string): string {
  let decoded = value?.trim() || fallback;
  try {
    decoded = decodeURIComponent(decoded);
  } catch (cause) {
    // biome-ignore lint/style/useErrorCause: HttpError forwards causes through its fifth constructor argument.
    throw new HttpError(
      400,
      "upload_name_invalid",
      "The encoded upload name is invalid.",
      undefined,
      { cause }
    );
  }
  const basename = decoded.replaceAll("\\", "/").split("/").at(-1)?.trim();
  if (!(basename && basename.length <= 255 && !basename.includes("\0"))) {
    throw new HttpError(
      400,
      "upload_name_invalid",
      "The upload name must contain 1 through 255 safe filename characters."
    );
  }
  return basename;
}

export function expiryDate(now: Date, retentionSeconds: number): Date {
  return new Date(now.getTime() + retentionSeconds * 1000);
}

export function utcUsageDate(now: Date): string {
  return now.toISOString().slice(0, 10);
}
