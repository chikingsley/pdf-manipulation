import {
  type EngineJob,
  loadedPdfDocumentSchema,
} from "@pdf-manipulation/document-engine-contract";

import { actorContainer } from "./container";
import {
  assetForOwner,
  documentForOwner,
  updateDocumentRevision,
  upsertDerivedDocument,
} from "./database";
import { HttpError } from "./http";
import type { AssetRecord, DocumentRecord } from "./records";
import {
  concatenateStreams,
  documentCurrentKey,
  documentSourceKey,
  r2Metadata,
} from "./storage";

const ENGINE_ORIGIN = "http://pdf-linux-engine";
const SHA256_PATTERN = /^[a-f0-9]{64}$/u;

function engineRequest(path: string, init: RequestInit = {}): Request {
  return new Request(new URL(path, ENGINE_ORIGIN), init);
}

export function engineFetch(
  env: Env,
  actorId: string,
  path: string,
  init: RequestInit = {}
): Promise<Response> {
  return actorContainer(env, actorId).fetch(engineRequest(path, init));
}

async function r2Object(env: Env, key: string): Promise<R2ObjectBody> {
  const object = await env.ARTIFACTS.get(key);
  if (!object?.body) {
    throw new HttpError(
      410,
      "artifact_expired",
      "The hosted artifact has expired or was deleted."
    );
  }
  return object;
}

export async function ensureDocumentLoaded(
  env: Env,
  actorId: string,
  record: DocumentRecord
): Promise<void> {
  const existing = await engineFetch(
    env,
    actorId,
    `/v1/documents/${record.id}`
  );
  if (existing.ok) {
    existing.body?.cancel();
    return;
  }
  existing.body?.cancel();
  if (existing.status !== 404) {
    throw new HttpError(
      502,
      "linux_engine_unavailable",
      "The hosted Linux engine rejected the document-state check."
    );
  }
  if (record.password_protected === 1) {
    throw new HttpError(
      409,
      "password_required_after_restart",
      "The isolated Linux container restarted. Reopen the encrypted PDF and provide its password again."
    );
  }
  const [source, current] = await Promise.all([
    r2Object(env, record.source_key),
    r2Object(env, record.current_key),
  ]);
  const body = concatenateStreams([source.body, current.body]);
  const response = await engineFetch(
    env,
    actorId,
    `/v1/documents/${record.id}/restore`,
    {
      body,
      headers: {
        "Content-Length": String(source.size + current.size),
        "Content-Type": "application/octet-stream",
        "X-Current-Length": String(current.size),
        "X-Current-SHA256": record.current_sha256,
        "X-Document-Name": encodeURIComponent(record.name),
        "X-Revision": String(record.revision),
        "X-Source-Length": String(source.size),
        "X-Source-SHA256": record.source_sha256,
      },
      method: "POST",
    }
  );
  if (!response.ok) {
    const message = await response.text();
    throw new HttpError(
      502,
      "document_restore_failed",
      "The hosted Linux engine could not restore the retained document state.",
      { engineStatus: response.status, message: message.slice(0, 500) }
    );
  }
  const restored = loadedPdfDocumentSchema.parse(await response.json());
  if (
    restored.id !== record.id ||
    restored.revision !== record.revision ||
    restored.sourceSha256 !== record.source_sha256 ||
    restored.currentSha256 !== record.current_sha256
  ) {
    throw new HttpError(
      502,
      "document_restore_mismatch",
      "The restored Linux document does not match the retained R2 state."
    );
  }
}

export async function ensureOwnedDocumentLoaded(
  env: Env,
  actorId: string,
  documentId: string
): Promise<DocumentRecord> {
  const record = await documentForOwner(env, actorId, documentId);
  await ensureDocumentLoaded(env, actorId, record);
  return record;
}

export async function ensureAssetLoaded(
  env: Env,
  actorId: string,
  assetId: string
): Promise<AssetRecord> {
  const record = await assetForOwner(env, actorId, assetId);
  const object = await r2Object(env, record.object_key);
  const response = await engineFetch(env, actorId, "/v1/assets", {
    body: object.body,
    headers: {
      "Content-Length": String(object.size),
      "Content-Type": record.media_type,
      "X-Asset-ID": record.id,
      "X-Asset-Name": encodeURIComponent(record.name),
      "X-Content-SHA256": record.sha256,
    },
    method: "POST",
  });
  if (!response.ok) {
    response.body?.cancel();
    throw new HttpError(
      502,
      "asset_restore_failed",
      "The hosted Linux engine could not restore the retained operation asset."
    );
  }
  response.body?.cancel();
  return record;
}

export function referencedIds(request: Record<string, unknown>): {
  assetIds: string[];
  documentIds: string[];
} {
  const { input } = request;
  if (!(input && typeof input === "object" && !Array.isArray(input))) {
    return { assetIds: [], documentIds: [] };
  }
  const record = input as Record<string, unknown>;
  const assetIds = new Set<string>();
  const documentIds = new Set<string>();
  for (const [key, value] of Object.entries(record)) {
    if (key === "assetId" && typeof value === "string") {
      assetIds.add(value);
    }
    if (
      (key === "compareDocumentId" || key === "sourceDocumentId") &&
      typeof value === "string"
    ) {
      documentIds.add(value);
    }
    if (
      key === "annotation" &&
      value &&
      typeof value === "object" &&
      !Array.isArray(value)
    ) {
      const annotationAssetId = (value as Record<string, unknown>).assetId;
      if (typeof annotationAssetId === "string") {
        assetIds.add(annotationAssetId);
      }
    }
  }
  return {
    assetIds: [...assetIds],
    documentIds: [...documentIds],
  };
}

export async function archiveCurrentDocument(
  env: Env,
  actorId: string,
  document: NonNullable<EngineJob["result"]>["document"],
  expiresAt: string
): Promise<void> {
  if (!(document?.id && document.currentSha256)) {
    return;
  }
  const response = await engineFetch(
    env,
    actorId,
    `/v1/documents/${document.id}/pdf`
  );
  if (!(response.ok && response.body)) {
    response.body?.cancel();
    throw new HttpError(
      502,
      "output_archive_failed",
      "The hosted Linux engine produced no retrievable PDF output."
    );
  }
  const key = documentCurrentKey(actorId, document.id);
  const stored = await env.ARTIFACTS.put(key, response.body, {
    customMetadata: r2Metadata({
      expiresAt,
      ownerId: actorId,
      sha256: document.currentSha256,
      type: "current",
    }),
    httpMetadata: { contentType: "application/pdf" },
    sha256: document.currentSha256,
  });
  await updateDocumentRevision(env, {
    currentKey: key,
    currentSha256: document.currentSha256,
    documentId: document.id,
    expiresAt,
    revision: document.revision ?? 0,
    sizeBytes: stored.size,
    updatedAt: new Date().toISOString(),
  });
}

interface DerivedOutput {
  documentId: string;
  name: string;
  pageCount: number;
  sha256: string;
  sizeBytes: number;
}

function derivedOutputs(job: EngineJob): DerivedOutput[] {
  const outputs = job.result?.data?.outputs;
  if (outputs === undefined) {
    return [];
  }
  if (!Array.isArray(outputs)) {
    throw new HttpError(
      502,
      "derived_output_invalid",
      "The Linux engine returned an invalid derived-output collection."
    );
  }
  return outputs.map((output) => {
    if (!(output && typeof output === "object" && !Array.isArray(output))) {
      throw new HttpError(
        502,
        "derived_output_invalid",
        "The Linux engine returned an invalid derived-output record."
      );
    }
    const record = output as Record<string, unknown>;
    if (
      typeof record.documentId !== "string" ||
      record.documentId.length === 0 ||
      typeof record.name !== "string" ||
      record.name.length === 0 ||
      !Number.isSafeInteger(record.pageCount) ||
      Number(record.pageCount) < 1 ||
      typeof record.sha256 !== "string" ||
      !SHA256_PATTERN.test(record.sha256) ||
      !Number.isSafeInteger(record.sizeBytes) ||
      Number(record.sizeBytes) < 1
    ) {
      throw new HttpError(
        502,
        "derived_output_invalid",
        "The Linux engine returned an invalid derived-output record."
      );
    }
    return {
      documentId: record.documentId,
      name: record.name,
      pageCount: Number(record.pageCount),
      sha256: record.sha256,
      sizeBytes: Number(record.sizeBytes),
    };
  });
}

export async function archiveDerivedDocuments(
  env: Env,
  actorId: string,
  job: EngineJob,
  expiresAt: string
): Promise<void> {
  for (const output of derivedOutputs(job)) {
    // biome-ignore lint/performance/noAwaitInLoops: Sequential writes provide backpressure for large split jobs.
    const response = await engineFetch(
      env,
      actorId,
      `/v1/documents/${output.documentId}/pdf`
    );
    if (!(response.ok && response.body)) {
      response.body?.cancel();
      throw new HttpError(
        502,
        "derived_output_archive_failed",
        "The Linux engine produced no retrievable derived PDF output."
      );
    }
    const key = documentSourceKey(actorId, output.documentId);
    const stored = await env.ARTIFACTS.put(key, response.body, {
      customMetadata: r2Metadata({
        expiresAt,
        ownerId: actorId,
        sha256: output.sha256,
        type: "source",
      }),
      httpMetadata: { contentType: "application/pdf" },
      sha256: output.sha256,
    });
    if (stored.size !== output.sizeBytes) {
      await env.ARTIFACTS.delete(key);
      throw new HttpError(
        502,
        "derived_output_size_mismatch",
        "The retained derived PDF size differs from the Linux engine result."
      );
    }
    const timestamp = new Date().toISOString();
    await upsertDerivedDocument(env, {
      created_at: timestamp,
      current_key: key,
      current_sha256: output.sha256,
      expires_at: expiresAt,
      id: output.documentId,
      name: output.name,
      owner_id: actorId,
      password_protected: 0,
      revision: 0,
      size_bytes: output.sizeBytes,
      source_key: key,
      source_sha256: output.sha256,
      status: "active",
      updated_at: timestamp,
    });
  }
}
