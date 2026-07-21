import {
  type EngineJob,
  jobSchema,
  loadedPdfDocumentSchema,
  operationRequestSchema,
} from "@pdf-manipulation/document-engine-contract";
import { signArtifact, verifyArtifactSignature } from "./artifact-signing";
import type { AuthenticatedActor } from "./auth";
import { authenticateRequest } from "./auth";
import {
  assetForOwner,
  deleteAssetRecord,
  deleteDocumentRecord,
  documentById,
  documentForOwner,
  finishMultipartUpload,
  insertAsset,
  insertDocument,
  insertJob,
  insertMultipartUpload,
  jobForOwner,
  multipartUploadForOwner,
  reserveDailyJob,
  reserveDailyUpload,
  updateJobSnapshot,
} from "./database";
import {
  engineFetch,
  ensureAssetLoaded,
  ensureOwnedDocumentLoaded,
  referencedIds,
} from "./engine";
import {
  HttpError,
  jsonResponse,
  proxiedResponse,
  readJsonObject,
  requireContentLength,
} from "./http";
import {
  expiryDate,
  hostedPolicy,
  MAX_ASSET_BYTES,
  MAX_DIRECT_DOCUMENT_BYTES,
  MAX_DOCUMENT_BYTES,
  MAX_JSON_BYTES,
  MAX_MULTIPART_PART_BYTES,
  MAX_SIGNED_URL_SECONDS,
  RECOMMENDED_MULTIPART_PART_BYTES,
  requireSha256,
  safeUploadName,
  utcUsageDate,
} from "./policy";
import type {
  AssetRecord,
  DocumentRecord,
  JobRecord,
  MultipartUploadRecord,
  PdfJobWorkflowParams,
} from "./records";
import {
  assertPdfHeader,
  assetObjectKey,
  documentSourceKey,
  r2Metadata,
} from "./storage";

const DOCUMENT_PATH = /^\/v1\/documents\/([^/]+)(\/.*)?$/u;
const ASSET_PATH = /^\/v1\/assets\/([^/]+)$/u;
const JOB_PATH = /^\/v1\/jobs\/([^/]+)(?:\/(events|ocr-words))?$/u;
const UPLOAD_PATH = /^\/v1\/uploads\/([^/]+)(?:\/(complete|parts\/(\d+)))?$/u;
const ARTIFACT_PATH = /^\/v1\/artifacts\/([^/]+)$/u;
const JOB_EVENT_TYPES: Record<EngineJob["status"], string> = {
  canceled: "job.canceled",
  failed: "job.failed",
  queued: "job.queued",
  running: "job.started",
  succeeded: "job.completed",
};
const TERMINAL_JOB_STATUSES: ReadonlySet<EngineJob["status"]> = new Set([
  "canceled",
  "failed",
  "succeeded",
]);

function identifier(): string {
  return crypto.randomUUID().replaceAll("-", "");
}

function apiPath(url: URL): string {
  return url.pathname.slice("/api".length) || "/";
}

function enginePath(url: URL): string {
  return `${apiPath(url)}${url.search}`;
}

function requestBody(request: Request): ReadableStream {
  if (!request.body) {
    throw new HttpError(
      400,
      "upload_body_required",
      "The upload body is required."
    );
  }
  return request.body;
}

function passwordHeader(request: Request): string | null {
  const authorization = request.headers.get("Authorization");
  return authorization?.startsWith("PDF-Password ") ? authorization : null;
}

function documentRecord(options: {
  actorId: string;
  currentSha256: string;
  documentId: string;
  expiresAt: string;
  name: string;
  passwordProtected: boolean;
  sizeBytes: number;
  sourceKey: string;
  sourceSha256: string;
  timestamp: string;
}): DocumentRecord {
  return {
    created_at: options.timestamp,
    current_key: options.sourceKey,
    current_sha256: options.currentSha256,
    expires_at: options.expiresAt,
    id: options.documentId,
    name: options.name,
    owner_id: options.actorId,
    password_protected: options.passwordProtected ? 1 : 0,
    revision: 0,
    size_bytes: options.sizeBytes,
    source_key: options.sourceKey,
    source_sha256: options.sourceSha256,
    status: "active",
    updated_at: options.timestamp,
  };
}

async function enforceRateLimit(
  env: Env,
  actor: AuthenticatedActor,
  group: "api" | "job"
): Promise<void> {
  const binding = group === "job" ? env.JOB_RATE_LIMITER : env.API_RATE_LIMITER;
  const { success } = await binding.limit({ key: `${actor.id}:${group}` });
  if (!success) {
    throw new HttpError(
      429,
      "rate_limit_exceeded",
      `The hosted ${group} rate limit has been reached.`,
      { retryAfterSeconds: 60 }
    );
  }
}

async function storeDocumentUpload(
  request: Request,
  env: Env,
  actor: AuthenticatedActor
): Promise<Response> {
  const contentType = request.headers.get("Content-Type")?.toLowerCase() ?? "";
  if (!contentType.startsWith("application/pdf")) {
    throw new HttpError(
      415,
      "pdf_media_type_required",
      "Hosted document uploads require application/pdf."
    );
  }
  const sizeBytes = requireContentLength(request, {
    max: MAX_DIRECT_DOCUMENT_BYTES,
  });
  const sha256 = requireSha256(request.headers.get("X-Content-SHA256"));
  const name = safeUploadName(
    request.headers.get("X-Document-Name"),
    "document.pdf"
  );
  const policy = hostedPolicy(env);
  const now = new Date();
  await reserveDailyUpload(
    env,
    actor.id,
    utcUsageDate(now),
    sizeBytes,
    policy.maxDailyUploadBytes
  );
  const documentId = identifier();
  const sourceKey = documentSourceKey(actor.id, documentId);
  const expiresAt = expiryDate(now, policy.retentionSeconds).toISOString();
  const [engineBody, storageAndProbe] = requestBody(request).tee();
  const [storageBody, probeBody] = storageAndProbe.tee();
  await assertPdfHeader(probeBody);
  const headers = new Headers({
    "Content-Length": String(sizeBytes),
    "Content-Type": "application/pdf",
    "X-Content-SHA256": sha256,
    "X-Document-ID": documentId,
    "X-Document-Name": encodeURIComponent(name),
  });
  const password = passwordHeader(request);
  if (password) {
    headers.set("Authorization", password);
  }
  const storage = env.ARTIFACTS.put(sourceKey, storageBody, {
    customMetadata: r2Metadata({
      expiresAt,
      ownerId: actor.id,
      sha256,
      type: "source",
    }),
    httpMetadata: { contentType: "application/pdf" },
    sha256,
  });
  const engine = engineFetch(env, actor.id, "/v1/documents", {
    body: engineBody,
    headers,
    method: "POST",
  });
  const [storageResult, engineResult] = await Promise.allSettled([
    storage,
    engine,
  ]);
  if (
    storageResult.status === "rejected" ||
    engineResult.status === "rejected"
  ) {
    await Promise.allSettled([
      env.ARTIFACTS.delete(sourceKey),
      engineFetch(env, actor.id, `/v1/documents/${documentId}`, {
        method: "DELETE",
      }),
    ]);
    throw new HttpError(
      502,
      "hosted_upload_failed",
      "The PDF could not be retained consistently by R2 and the Linux engine."
    );
  }
  const stored = storageResult.value;
  const engineResponse = engineResult.value;
  if (!engineResponse.ok) {
    await env.ARTIFACTS.delete(sourceKey);
    return proxiedResponse(engineResponse);
  }
  const loaded = loadedPdfDocumentSchema.parse(await engineResponse.json());
  if (
    loaded.id !== documentId ||
    loaded.sourceSha256 !== sha256 ||
    loaded.sizeBytes !== sizeBytes
  ) {
    await Promise.all([
      env.ARTIFACTS.delete(sourceKey),
      engineFetch(env, actor.id, `/v1/documents/${documentId}`, {
        method: "DELETE",
      }),
    ]);
    throw new HttpError(
      502,
      "linux_engine_upload_mismatch",
      "The hosted Linux engine returned upload identity that differs from R2."
    );
  }
  const timestamp = now.toISOString();
  try {
    await insertDocument(
      env,
      documentRecord({
        actorId: actor.id,
        currentSha256: loaded.currentSha256 ?? sha256,
        documentId,
        expiresAt,
        name,
        passwordProtected: password !== null,
        sizeBytes: stored.size,
        sourceKey,
        sourceSha256: sha256,
        timestamp,
      })
    );
  } catch (error) {
    await Promise.all([
      env.ARTIFACTS.delete(sourceKey),
      engineFetch(env, actor.id, `/v1/documents/${documentId}`, {
        method: "DELETE",
      }),
    ]);
    throw error;
  }
  return jsonResponse(loaded, 201);
}

async function storeAssetUpload(
  request: Request,
  env: Env,
  actor: AuthenticatedActor
): Promise<Response> {
  const sizeBytes = requireContentLength(request, { max: MAX_ASSET_BYTES });
  const sha256 = requireSha256(request.headers.get("X-Content-SHA256"));
  const name = safeUploadName(request.headers.get("X-Asset-Name"), "asset.bin");
  const mediaType =
    request.headers.get("Content-Type")?.slice(0, 255) ||
    "application/octet-stream";
  const policy = hostedPolicy(env);
  const now = new Date();
  await reserveDailyUpload(
    env,
    actor.id,
    utcUsageDate(now),
    sizeBytes,
    policy.maxDailyUploadBytes
  );
  const assetId = identifier();
  const objectKey = assetObjectKey(actor.id, assetId);
  const expiresAt = expiryDate(now, policy.retentionSeconds).toISOString();
  const [engineBody, storageBody] = requestBody(request).tee();
  const storage = env.ARTIFACTS.put(objectKey, storageBody, {
    customMetadata: r2Metadata({
      expiresAt,
      ownerId: actor.id,
      sha256,
      type: "asset",
    }),
    httpMetadata: { contentType: mediaType },
    sha256,
  });
  const engine = engineFetch(env, actor.id, "/v1/assets", {
    body: engineBody,
    headers: {
      "Content-Length": String(sizeBytes),
      "Content-Type": mediaType,
      "X-Asset-ID": assetId,
      "X-Asset-Name": encodeURIComponent(name),
      "X-Content-SHA256": sha256,
    },
    method: "POST",
  });
  const [storageResult, engineResult] = await Promise.allSettled([
    storage,
    engine,
  ]);
  if (
    storageResult.status === "rejected" ||
    engineResult.status === "rejected"
  ) {
    await Promise.allSettled([
      env.ARTIFACTS.delete(objectKey),
      engineFetch(env, actor.id, `/v1/assets/${assetId}`, {
        method: "DELETE",
      }),
    ]);
    throw new HttpError(
      502,
      "hosted_asset_upload_failed",
      "The asset could not be retained consistently by R2 and the Linux engine."
    );
  }
  const stored = storageResult.value;
  const engineResponse = engineResult.value;
  if (!engineResponse.ok) {
    await env.ARTIFACTS.delete(objectKey);
    return proxiedResponse(engineResponse);
  }
  const value = (await engineResponse.json()) as Record<string, unknown>;
  if (
    value.id !== assetId ||
    value.sha256 !== sha256 ||
    value.sizeBytes !== sizeBytes
  ) {
    await Promise.all([
      env.ARTIFACTS.delete(objectKey),
      engineFetch(env, actor.id, `/v1/assets/${assetId}`, {
        method: "DELETE",
      }),
    ]);
    throw new HttpError(
      502,
      "linux_engine_asset_mismatch",
      "The hosted Linux engine returned asset identity that differs from R2."
    );
  }
  const record: AssetRecord = {
    created_at: now.toISOString(),
    expires_at: expiresAt,
    id: assetId,
    media_type: mediaType,
    name,
    object_key: objectKey,
    owner_id: actor.id,
    sha256,
    size_bytes: stored.size,
  };
  try {
    await insertAsset(env, record);
  } catch (error) {
    await Promise.allSettled([
      env.ARTIFACTS.delete(objectKey),
      engineFetch(env, actor.id, `/v1/assets/${assetId}`, {
        method: "DELETE",
      }),
    ]);
    throw error;
  }
  return jsonResponse(value, 201);
}

async function deleteOwnedDocument(
  env: Env,
  actor: AuthenticatedActor,
  documentId: string
): Promise<Response> {
  const record = await documentForOwner(env, actor.id, documentId);
  const response = await engineFetch(
    env,
    actor.id,
    `/v1/documents/${documentId}`,
    { method: "DELETE" }
  );
  const keys = [...new Set([record.source_key, record.current_key])];
  await Promise.all([
    env.ARTIFACTS.delete(keys),
    deleteDocumentRecord(env, actor.id, documentId),
  ]);
  return response.ok
    ? new Response(null, { status: 204 })
    : proxiedResponse(response);
}

async function deleteOwnedAsset(
  env: Env,
  actor: AuthenticatedActor,
  assetId: string
): Promise<Response> {
  const record = await assetForOwner(env, actor.id, assetId);
  const response = await engineFetch(env, actor.id, `/v1/assets/${assetId}`, {
    method: "DELETE",
  });
  await Promise.all([
    env.ARTIFACTS.delete(record.object_key),
    deleteAssetRecord(env, actor.id, assetId),
  ]);
  return response.ok
    ? new Response(null, { status: 204 })
    : proxiedResponse(response);
}

async function submitJob(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  documentId: string
): Promise<Response> {
  await enforceRateLimit(env, actor, "job");
  const policy = hostedPolicy(env);
  const now = new Date();
  await reserveDailyJob(env, actor.id, utcUsageDate(now), policy.maxDailyJobs);
  const value = operationRequestSchema.parse(
    await readJsonObject(request, MAX_JSON_BYTES)
  );
  if (value.documentId !== documentId) {
    throw new HttpError(
      400,
      "document_id_mismatch",
      "The operation document ID differs from its route."
    );
  }
  await ensureOwnedDocumentLoaded(env, actor.id, documentId);
  const references = referencedIds(value as Record<string, unknown>);
  await Promise.all([
    ...references.documentIds.map((referencedDocumentId) =>
      ensureOwnedDocumentLoaded(env, actor.id, referencedDocumentId)
    ),
    ...references.assetIds.map((assetId) =>
      ensureAssetLoaded(env, actor.id, assetId)
    ),
  ]);
  const engineResponse = await engineFetch(
    env,
    actor.id,
    `/v1/documents/${documentId}/jobs`,
    {
      body: JSON.stringify(value),
      headers: { "Content-Type": "application/json" },
      method: "POST",
    }
  );
  if (!engineResponse.ok) {
    return proxiedResponse(engineResponse);
  }
  const job = jobSchema.parse(await engineResponse.json());
  const expiresAt = expiryDate(now, policy.retentionSeconds).toISOString();
  const record: JobRecord = {
    created_at: job.createdAt,
    document_id: documentId,
    engine_job_id: job.id,
    error_json: null,
    expires_at: expiresAt,
    id: job.id,
    owner_id: actor.id,
    request_json: JSON.stringify(value),
    result_json: JSON.stringify(job),
    status: job.status,
    updated_at: job.updatedAt,
  };
  await insertJob(env, record);
  const params: PdfJobWorkflowParams = {
    actorId: actor.id,
    documentId,
    engineJobId: job.id,
    expiresAt,
    hostedJobId: job.id,
  };
  try {
    await env.PDF_JOB_WORKFLOW.create({
      id: job.id,
      params,
      retention: {
        errorRetention: "1 day",
        successRetention: "1 day",
      },
    });
  } catch (error) {
    await engineFetch(env, actor.id, `/v1/jobs/${job.id}`, {
      method: "DELETE",
    });
    const failed = {
      ...job,
      error: {
        code: "workflow_start_failed",
        message: error instanceof Error ? error.message : String(error),
        retryable: true,
      },
      status: "failed" as const,
      updatedAt: new Date().toISOString(),
    };
    await updateJobSnapshot(env, {
      errorJson: JSON.stringify(failed.error),
      jobId: job.id,
      resultJson: JSON.stringify(failed),
      status: "failed",
      updatedAt: failed.updatedAt,
    });
    // biome-ignore lint/style/useErrorCause: HttpError forwards causes through its fifth constructor argument.
    throw new HttpError(
      503,
      "workflow_start_failed",
      "The Linux job was canceled because its durable workflow could not start.",
      undefined,
      { cause: error }
    );
  }
  return jsonResponse(job, 202);
}

function parsedJob(record: JobRecord): EngineJob {
  if (!record.result_json) {
    throw new HttpError(
      500,
      "job_snapshot_missing",
      "The hosted job has no persisted snapshot."
    );
  }
  return jobSchema.parse(JSON.parse(record.result_json));
}

async function readJob(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  jobId: string,
  suffix: string | undefined
): Promise<Response> {
  const record = await jobForOwner(env, actor.id, jobId);
  const job = parsedJob(record);
  if (suffix === "ocr-words") {
    const data = job.result?.data;
    const records = data?.records;
    if (!Array.isArray(records)) {
      throw new HttpError(
        404,
        "ocr_words_not_found",
        "This job has no OCR word artifact."
      );
    }
    return new Response(
      `${records.map((item) => JSON.stringify(item)).join("\n")}\n`,
      {
        headers: {
          "Cache-Control": "no-store",
          "Content-Type": "application/x-ndjson; charset=utf-8",
        },
      }
    );
  }
  if (suffix === "events") {
    const event = {
      at: job.updatedAt,
      jobId: job.id,
      message: job.progress.message,
      progress: job.progress,
      sequence: 0,
      type: JOB_EVENT_TYPES[job.status],
    };
    if (request.headers.get("Accept")?.includes("text/event-stream")) {
      return new Response(`data: ${JSON.stringify(event)}\n\n`, {
        headers: {
          "Cache-Control": "no-store",
          "Content-Type": "text/event-stream; charset=utf-8",
        },
      });
    }
    return jsonResponse([event]);
  }
  return jsonResponse(job);
}

async function cancelJob(
  env: Env,
  actor: AuthenticatedActor,
  jobId: string
): Promise<Response> {
  const record = await jobForOwner(env, actor.id, jobId);
  const instance = await env.PDF_JOB_WORKFLOW.get(jobId);
  const status = await instance.status();
  if (
    !["complete", "errored", "terminated", "unknown"].includes(status.status)
  ) {
    await instance.terminate();
  }
  const engineResponse = await engineFetch(
    env,
    actor.id,
    `/v1/jobs/${record.engine_job_id ?? jobId}`,
    { method: "DELETE" }
  );
  if (!engineResponse.ok) {
    if (engineResponse.status === 404) {
      engineResponse.body?.cancel();
      const current = parsedJob(record);
      const job: EngineJob = TERMINAL_JOB_STATUSES.has(current.status)
        ? current
        : {
            ...current,
            id: jobId,
            progress: { ...current.progress, message: "Canceled" },
            status: "canceled",
            updatedAt: new Date().toISOString(),
          };
      await updateJobSnapshot(env, {
        jobId,
        resultJson: JSON.stringify(job),
        status: job.status,
        updatedAt: job.updatedAt,
      });
      return jsonResponse(job);
    }
    return proxiedResponse(engineResponse);
  }
  const engineJob = jobSchema.parse(await engineResponse.json());
  const job: EngineJob =
    engineJob.id === jobId ? engineJob : { ...engineJob, id: jobId };
  await updateJobSnapshot(env, {
    jobId,
    resultJson: JSON.stringify(job),
    status: job.status,
    updatedAt: job.updatedAt,
  });
  return jsonResponse(job);
}

function multipartInput(value: Record<string, unknown>): {
  expectedSha256: string;
  expectedSizeBytes: number;
  mediaType: string;
  name: string;
} {
  const name = typeof value.name === "string" ? value.name : null;
  const mediaType =
    typeof value.mediaType === "string" ? value.mediaType : "application/pdf";
  const expectedSizeBytes = Number(value.expectedSizeBytes);
  if (
    !Number.isSafeInteger(expectedSizeBytes) ||
    expectedSizeBytes < 1 ||
    expectedSizeBytes > MAX_DOCUMENT_BYTES
  ) {
    throw new HttpError(
      400,
      "multipart_size_invalid",
      `expectedSizeBytes must be from 1 through ${MAX_DOCUMENT_BYTES}.`
    );
  }
  if (mediaType.toLowerCase() !== "application/pdf") {
    throw new HttpError(
      415,
      "pdf_media_type_required",
      "Multipart document uploads require application/pdf."
    );
  }
  return {
    expectedSha256: requireSha256(
      typeof value.expectedSha256 === "string" ? value.expectedSha256 : null
    ),
    expectedSizeBytes,
    mediaType,
    name: safeUploadName(name, "document.pdf"),
  };
}

async function createMultipartUpload(
  request: Request,
  env: Env,
  actor: AuthenticatedActor
): Promise<Response> {
  const input = multipartInput(await readJsonObject(request));
  const policy = hostedPolicy(env);
  const now = new Date();
  await reserveDailyUpload(
    env,
    actor.id,
    utcUsageDate(now),
    input.expectedSizeBytes,
    policy.maxDailyUploadBytes
  );
  const id = identifier();
  const objectKey = documentSourceKey(actor.id, id);
  const expiresAt = expiryDate(now, policy.retentionSeconds).toISOString();
  const upload = await env.ARTIFACTS.createMultipartUpload(objectKey, {
    customMetadata: r2Metadata({
      expiresAt,
      ownerId: actor.id,
      sha256: input.expectedSha256,
      type: "source",
    }),
    httpMetadata: { contentType: "application/pdf" },
  });
  const record: MultipartUploadRecord = {
    created_at: now.toISOString(),
    expected_sha256: input.expectedSha256,
    expected_size_bytes: input.expectedSizeBytes,
    expires_at: expiresAt,
    id,
    media_type: input.mediaType,
    name: input.name,
    object_key: objectKey,
    owner_id: actor.id,
    r2_upload_id: upload.uploadId,
    status: "open",
  };
  try {
    await insertMultipartUpload(env, record);
  } catch (error) {
    await upload.abort();
    throw error;
  }
  return jsonResponse(
    {
      expiresAt,
      id,
      maxDocumentBytes: MAX_DOCUMENT_BYTES,
      partSizeBytes: RECOMMENDED_MULTIPART_PART_BYTES,
      uploadId: upload.uploadId,
    },
    201
  );
}

async function uploadMultipartPart(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  uploadId: string,
  partNumber: number
): Promise<Response> {
  if (
    !(
      Number.isSafeInteger(partNumber) &&
      partNumber >= 1 &&
      partNumber <= 10_000
    )
  ) {
    throw new HttpError(
      400,
      "part_number_invalid",
      "Multipart part numbers range from 1 through 10,000."
    );
  }
  requireContentLength(request, { max: MAX_MULTIPART_PART_BYTES });
  const record = await multipartUploadForOwner(env, actor.id, uploadId);
  const upload = env.ARTIFACTS.resumeMultipartUpload(
    record.object_key,
    record.r2_upload_id
  );
  const part = await upload.uploadPart(partNumber, requestBody(request));
  return jsonResponse(part, 201);
}

function uploadedParts(value: Record<string, unknown>): R2UploadedPart[] {
  if (!Array.isArray(value.parts) || value.parts.length === 0) {
    throw new HttpError(
      400,
      "multipart_parts_required",
      "Complete a multipart upload with at least one uploaded part."
    );
  }
  const parts = value.parts.map((part) => {
    if (!(part && typeof part === "object" && !Array.isArray(part))) {
      throw new HttpError(
        400,
        "multipart_part_invalid",
        "A multipart part is invalid."
      );
    }
    const fields = part as Record<string, unknown>;
    if (
      !Number.isSafeInteger(fields.partNumber) ||
      Number(fields.partNumber) < 1 ||
      typeof fields.etag !== "string" ||
      fields.etag.length === 0
    ) {
      throw new HttpError(
        400,
        "multipart_part_invalid",
        "A multipart part is invalid."
      );
    }
    return { etag: fields.etag, partNumber: Number(fields.partNumber) };
  });
  const unique = new Set(parts.map(({ partNumber }) => partNumber));
  if (unique.size !== parts.length) {
    throw new HttpError(
      400,
      "multipart_part_duplicate",
      "Each multipart part number must be unique."
    );
  }
  return parts.sort((left, right) => left.partNumber - right.partNumber);
}

async function completeMultipartUpload(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  uploadId: string
): Promise<Response> {
  const record = await multipartUploadForOwner(env, actor.id, uploadId);
  const parts = uploadedParts(await readJsonObject(request));
  const upload = env.ARTIFACTS.resumeMultipartUpload(
    record.object_key,
    record.r2_upload_id
  );
  const completed = await upload.complete(parts);
  if (completed.size !== record.expected_size_bytes) {
    await env.ARTIFACTS.delete(record.object_key);
    await finishMultipartUpload(env, actor.id, uploadId, "aborted");
    throw new HttpError(
      400,
      "multipart_size_mismatch",
      "The completed upload size differs from expectedSizeBytes."
    );
  }
  const probe = await env.ARTIFACTS.get(record.object_key, {
    range: { length: 1024, offset: 0 },
  });
  if (!probe?.body) {
    throw new HttpError(
      502,
      "multipart_probe_failed",
      "R2 returned no upload body."
    );
  }
  await assertPdfHeader(probe.body);
  const object = await env.ARTIFACTS.get(record.object_key);
  if (!object?.body) {
    throw new HttpError(
      502,
      "multipart_read_failed",
      "R2 returned no upload body."
    );
  }
  const engineHeaders = new Headers({
    "Content-Length": String(object.size),
    "Content-Type": "application/pdf",
    "X-Content-SHA256": record.expected_sha256,
    "X-Document-ID": record.id,
    "X-Document-Name": encodeURIComponent(record.name),
  });
  const password = passwordHeader(request);
  if (password) {
    engineHeaders.set("Authorization", password);
  }
  const engineResponse = await engineFetch(env, actor.id, "/v1/documents", {
    body: object.body,
    headers: engineHeaders,
    method: "POST",
  });
  if (!engineResponse.ok) {
    return proxiedResponse(engineResponse);
  }
  const loaded = loadedPdfDocumentSchema.parse(await engineResponse.json());
  if (loaded.sourceSha256 !== record.expected_sha256) {
    await Promise.allSettled([
      env.ARTIFACTS.delete(record.object_key),
      engineFetch(env, actor.id, `/v1/documents/${record.id}`, {
        method: "DELETE",
      }),
    ]);
    throw new HttpError(
      400,
      "multipart_sha256_mismatch",
      "The Linux engine SHA-256 differs from expectedSha256."
    );
  }
  try {
    await insertDocument(
      env,
      documentRecord({
        actorId: actor.id,
        currentSha256: loaded.currentSha256 ?? record.expected_sha256,
        documentId: record.id,
        expiresAt: record.expires_at,
        name: record.name,
        passwordProtected: password !== null,
        sizeBytes: completed.size,
        sourceKey: record.object_key,
        sourceSha256: record.expected_sha256,
        timestamp: new Date().toISOString(),
      })
    );
  } catch (error) {
    await Promise.allSettled([
      env.ARTIFACTS.delete(record.object_key),
      engineFetch(env, actor.id, `/v1/documents/${record.id}`, {
        method: "DELETE",
      }),
    ]);
    await finishMultipartUpload(env, actor.id, uploadId, "aborted");
    throw error;
  }
  await finishMultipartUpload(env, actor.id, uploadId, "completed");
  return jsonResponse(loaded, 201);
}

async function abortMultipartUpload(
  env: Env,
  actor: AuthenticatedActor,
  uploadId: string
): Promise<Response> {
  const record = await multipartUploadForOwner(env, actor.id, uploadId);
  const upload = env.ARTIFACTS.resumeMultipartUpload(
    record.object_key,
    record.r2_upload_id
  );
  await upload.abort();
  await finishMultipartUpload(env, actor.id, uploadId, "aborted");
  return new Response(null, { status: 204 });
}

async function createArtifactUrl(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  documentId: string
): Promise<Response> {
  const record = await documentForOwner(env, actor.id, documentId);
  const expires =
    Math.floor(Date.now() / 1000) + Math.min(10 * 60, MAX_SIGNED_URL_SECONDS);
  const signature = await signArtifact({
    documentId,
    expires,
    ownerId: actor.id,
    secret: env.ARTIFACT_SIGNING_KEY,
    sha256: record.current_sha256,
  });
  const url = new URL(`/api/v1/artifacts/${documentId}`, request.url);
  url.searchParams.set("expires", String(expires));
  url.searchParams.set("signature", signature);
  return jsonResponse({
    expiresAt: new Date(expires * 1000).toISOString(),
    url: url.href,
  });
}

async function downloadSignedArtifact(
  request: Request,
  env: Env,
  documentId: string
): Promise<Response> {
  const url = new URL(request.url);
  const record = await documentById(env, documentId);
  if (!record) {
    throw new HttpError(
      404,
      "artifact_not_found",
      "The artifact was not found."
    );
  }
  const expires = Number(url.searchParams.get("expires"));
  const signature = url.searchParams.get("signature") ?? "";
  const valid = await verifyArtifactSignature({
    documentId,
    expires,
    nowSeconds: Math.floor(Date.now() / 1000),
    ownerId: record.owner_id,
    secret: env.ARTIFACT_SIGNING_KEY,
    sha256: record.current_sha256,
    signature,
  });
  if (!valid) {
    throw new HttpError(
      403,
      "artifact_signature_invalid",
      "The artifact URL is expired or invalid."
    );
  }
  const object = await env.ARTIFACTS.get(record.current_key);
  if (!object?.body) {
    throw new HttpError(410, "artifact_expired", "The artifact has expired.");
  }
  return new Response(object.body, {
    headers: {
      "Cache-Control": "private, no-store",
      "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(record.name)}`,
      "Content-Length": String(object.size),
      "Content-Type": "application/pdf",
      "X-Content-SHA256": record.current_sha256,
    },
  });
}

async function proxyDocumentRoute(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  url: URL,
  documentId: string,
  suffix: string
): Promise<Response> {
  if (request.method === "POST" && suffix === "/jobs") {
    return submitJob(request, env, actor, documentId);
  }
  if (request.method === "POST" && suffix === "/artifact-url") {
    return createArtifactUrl(request, env, actor, documentId);
  }
  if (request.method === "DELETE" && suffix === "") {
    return deleteOwnedDocument(env, actor, documentId);
  }
  await ensureOwnedDocumentLoaded(env, actor.id, documentId);
  const headers = new Headers(request.headers);
  headers.delete("Cookie");
  headers.delete("Cf-Access-Jwt-Assertion");
  const response = await engineFetch(env, actor.id, enginePath(url), {
    body:
      request.method === "GET" || request.method === "HEAD"
        ? null
        : request.body,
    headers,
    method: request.method,
  });
  return proxiedResponse(response);
}

function routeJobRequest(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  match: RegExpExecArray
): Promise<Response> {
  const [, jobId, suffix] = match;
  if (!jobId) {
    throw new HttpError(404, "job_not_found", "The hosted job was not found.");
  }
  if (request.method === "GET") {
    return readJob(request, env, actor, jobId, suffix);
  }
  if (request.method === "DELETE" && !suffix) {
    return cancelJob(env, actor, jobId);
  }
  throw new HttpError(
    405,
    "method_not_allowed",
    "This hosted job route does not support the requested method."
  );
}

function routeUploadRequest(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  match: RegExpExecArray
): Promise<Response> {
  const [, uploadId, suffix, partNumber] = match;
  if (!uploadId) {
    throw new HttpError(
      404,
      "upload_not_found",
      "The multipart upload was not found."
    );
  }
  if (request.method === "PUT" && partNumber) {
    return uploadMultipartPart(
      request,
      env,
      actor,
      uploadId,
      Number(partNumber)
    );
  }
  if (request.method === "POST" && suffix === "complete") {
    return completeMultipartUpload(request, env, actor, uploadId);
  }
  if (request.method === "DELETE" && !suffix) {
    return abortMultipartUpload(env, actor, uploadId);
  }
  throw new HttpError(
    405,
    "method_not_allowed",
    "This multipart-upload route does not support the requested method."
  );
}

async function routeAuthenticatedRequest(
  request: Request,
  env: Env,
  actor: AuthenticatedActor,
  url: URL,
  path: string
): Promise<Response> {
  if (request.method === "GET" && path === "/v1/capabilities") {
    const response = await engineFetch(env, actor.id, "/v1/capabilities");
    return proxiedResponse(response);
  }
  if (request.method === "POST" && path === "/v1/documents") {
    return storeDocumentUpload(request, env, actor);
  }
  if (request.method === "POST" && path === "/v1/assets") {
    return storeAssetUpload(request, env, actor);
  }
  if (request.method === "POST" && path === "/v1/uploads") {
    return createMultipartUpload(request, env, actor);
  }
  const documentMatch = DOCUMENT_PATH.exec(path);
  if (documentMatch?.[1]) {
    return proxyDocumentRoute(
      request,
      env,
      actor,
      url,
      documentMatch[1],
      documentMatch[2] ?? ""
    );
  }
  const assetMatch = ASSET_PATH.exec(path);
  if (assetMatch?.[1]) {
    if (request.method === "DELETE") {
      return deleteOwnedAsset(env, actor, assetMatch[1]);
    }
    throw new HttpError(
      405,
      "method_not_allowed",
      "This hosted asset route only supports deletion."
    );
  }
  const jobMatch = JOB_PATH.exec(path);
  if (jobMatch) {
    return routeJobRequest(request, env, actor, jobMatch);
  }
  const uploadMatch = UPLOAD_PATH.exec(path);
  if (uploadMatch) {
    return routeUploadRequest(request, env, actor, uploadMatch);
  }
  throw new HttpError(404, "route_not_found", `No hosted route for ${path}.`);
}

export async function routeRequest(
  request: Request,
  env: Env
): Promise<Response> {
  const url = new URL(request.url);
  const path = apiPath(url);
  if (request.method === "GET" && path === "/health") {
    return jsonResponse({
      contractVersion: "0.9.0",
      ok: true,
      service: "pdf-workbench-control-plane",
    });
  }
  const artifactMatch = ARTIFACT_PATH.exec(path);
  if (request.method === "GET" && artifactMatch?.[1]) {
    return downloadSignedArtifact(request, env, artifactMatch[1]);
  }
  const actor = await authenticateRequest(request, env);
  await enforceRateLimit(env, actor, "api");
  return routeAuthenticatedRequest(request, env, actor, url, path);
}
