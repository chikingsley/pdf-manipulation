import { HttpError } from "./http";
import type {
  AssetRecord,
  DocumentRecord,
  JobRecord,
  MultipartUploadRecord,
} from "./records";

function changed(result: D1Result): boolean {
  return Number(result.meta.changes ?? 0) > 0;
}

export async function reserveDailyUpload(
  env: Env,
  actorId: string,
  usageDate: string,
  bytes: number,
  maximum: number
): Promise<void> {
  const results = await env.CONTROL_DB.batch([
    env.CONTROL_DB.prepare(
      `INSERT INTO daily_usage (owner_id, usage_date, upload_bytes, jobs_started)
       VALUES (?, ?, 0, 0)
       ON CONFLICT (owner_id, usage_date) DO NOTHING`
    ).bind(actorId, usageDate),
    env.CONTROL_DB.prepare(
      `UPDATE daily_usage
       SET upload_bytes = upload_bytes + ?
       WHERE owner_id = ? AND usage_date = ? AND upload_bytes + ? <= ?`
    ).bind(bytes, actorId, usageDate, bytes, maximum),
  ]);
  const [, reservation] = results;
  if (!(reservation && changed(reservation))) {
    throw new HttpError(
      429,
      "daily_upload_quota_exceeded",
      "This account has reached its hosted upload allowance for today.",
      { maximumBytes: maximum }
    );
  }
}

export async function reserveDailyJob(
  env: Env,
  actorId: string,
  usageDate: string,
  maximum: number
): Promise<void> {
  const results = await env.CONTROL_DB.batch([
    env.CONTROL_DB.prepare(
      `INSERT INTO daily_usage (owner_id, usage_date, upload_bytes, jobs_started)
       VALUES (?, ?, 0, 0)
       ON CONFLICT (owner_id, usage_date) DO NOTHING`
    ).bind(actorId, usageDate),
    env.CONTROL_DB.prepare(
      `UPDATE daily_usage
       SET jobs_started = jobs_started + 1
       WHERE owner_id = ? AND usage_date = ? AND jobs_started + 1 <= ?`
    ).bind(actorId, usageDate, maximum),
  ]);
  const [, reservation] = results;
  if (!(reservation && changed(reservation))) {
    throw new HttpError(
      429,
      "daily_job_quota_exceeded",
      "This account has reached its hosted job allowance for today.",
      { maximumJobs: maximum }
    );
  }
}

export async function insertDocument(
  env: Env,
  record: DocumentRecord
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `INSERT INTO documents (
       id, owner_id, name, source_key, current_key, source_sha256,
       current_sha256, size_bytes, revision, password_protected, status,
       created_at, updated_at, expires_at
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(
      record.id,
      record.owner_id,
      record.name,
      record.source_key,
      record.current_key,
      record.source_sha256,
      record.current_sha256,
      record.size_bytes,
      record.revision,
      record.password_protected,
      record.status,
      record.created_at,
      record.updated_at,
      record.expires_at
    )
    .run();
}

export async function upsertDerivedDocument(
  env: Env,
  record: DocumentRecord
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `INSERT INTO documents (
       id, owner_id, name, source_key, current_key, source_sha256,
       current_sha256, size_bytes, revision, password_protected, status,
       created_at, updated_at, expires_at
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(id) DO UPDATE SET
       name = excluded.name,
       source_key = excluded.source_key,
       current_key = excluded.current_key,
       source_sha256 = excluded.source_sha256,
       current_sha256 = excluded.current_sha256,
       size_bytes = excluded.size_bytes,
       revision = excluded.revision,
       status = excluded.status,
       updated_at = excluded.updated_at,
       expires_at = excluded.expires_at
     WHERE documents.owner_id = excluded.owner_id`
  )
    .bind(
      record.id,
      record.owner_id,
      record.name,
      record.source_key,
      record.current_key,
      record.source_sha256,
      record.current_sha256,
      record.size_bytes,
      record.revision,
      record.password_protected,
      record.status,
      record.created_at,
      record.updated_at,
      record.expires_at
    )
    .run();
}

export async function documentForOwner(
  env: Env,
  actorId: string,
  documentId: string
): Promise<DocumentRecord> {
  const record = await env.CONTROL_DB.prepare(
    `SELECT * FROM documents
     WHERE id = ? AND owner_id = ? AND status = 'active'`
  )
    .bind(documentId, actorId)
    .first<DocumentRecord>();
  if (!record) {
    throw new HttpError(
      404,
      "document_not_found",
      "The hosted document was not found."
    );
  }
  return record;
}

export function documentById(
  env: Env,
  documentId: string
): Promise<DocumentRecord | null> {
  return env.CONTROL_DB.prepare(
    `SELECT * FROM documents
     WHERE id = ? AND status = 'active'`
  )
    .bind(documentId)
    .first<DocumentRecord>();
}

export async function updateDocumentRevision(
  env: Env,
  options: {
    currentKey: string;
    currentSha256: string;
    documentId: string;
    expiresAt: string;
    revision: number;
    sizeBytes: number;
    updatedAt: string;
  }
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `UPDATE documents
     SET current_key = ?, current_sha256 = ?, revision = ?, size_bytes = ?,
         updated_at = ?, expires_at = ?
     WHERE id = ? AND status = 'active'`
  )
    .bind(
      options.currentKey,
      options.currentSha256,
      options.revision,
      options.sizeBytes,
      options.updatedAt,
      options.expiresAt,
      options.documentId
    )
    .run();
}

export async function deleteDocumentRecord(
  env: Env,
  actorId: string,
  documentId: string
): Promise<void> {
  await env.CONTROL_DB.prepare(
    "DELETE FROM documents WHERE id = ? AND owner_id = ?"
  )
    .bind(documentId, actorId)
    .run();
}

export async function insertAsset(
  env: Env,
  record: AssetRecord
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `INSERT INTO assets (
       id, owner_id, object_key, name, media_type, sha256, size_bytes,
       created_at, expires_at
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(
      record.id,
      record.owner_id,
      record.object_key,
      record.name,
      record.media_type,
      record.sha256,
      record.size_bytes,
      record.created_at,
      record.expires_at
    )
    .run();
}

export async function assetForOwner(
  env: Env,
  actorId: string,
  assetId: string
): Promise<AssetRecord> {
  const record = await env.CONTROL_DB.prepare(
    "SELECT * FROM assets WHERE id = ? AND owner_id = ?"
  )
    .bind(assetId, actorId)
    .first<AssetRecord>();
  if (!record) {
    throw new HttpError(
      404,
      "asset_not_found",
      "The hosted asset was not found."
    );
  }
  return record;
}

export async function deleteAssetRecord(
  env: Env,
  actorId: string,
  assetId: string
): Promise<void> {
  await env.CONTROL_DB.prepare(
    "DELETE FROM assets WHERE id = ? AND owner_id = ?"
  )
    .bind(assetId, actorId)
    .run();
}

export async function insertJob(env: Env, record: JobRecord): Promise<void> {
  await env.CONTROL_DB.prepare(
    `INSERT INTO jobs (
       id, owner_id, document_id, engine_job_id, request_json, status,
       result_json, error_json, created_at, updated_at, expires_at
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(
      record.id,
      record.owner_id,
      record.document_id,
      record.engine_job_id,
      record.request_json,
      record.status,
      record.result_json,
      record.error_json,
      record.created_at,
      record.updated_at,
      record.expires_at
    )
    .run();
}

export async function jobForOwner(
  env: Env,
  actorId: string,
  jobId: string
): Promise<JobRecord> {
  const record = await env.CONTROL_DB.prepare(
    "SELECT * FROM jobs WHERE id = ? AND owner_id = ?"
  )
    .bind(jobId, actorId)
    .first<JobRecord>();
  if (!record) {
    throw new HttpError(404, "job_not_found", "The hosted job was not found.");
  }
  return record;
}

export async function updateJobSnapshot(
  env: Env,
  options: {
    errorJson?: string | null;
    jobId: string;
    resultJson: string;
    status: JobRecord["status"];
    updatedAt: string;
  }
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `UPDATE jobs
     SET status = ?, result_json = ?, error_json = ?, updated_at = ?
     WHERE id = ?`
  )
    .bind(
      options.status,
      options.resultJson,
      options.errorJson ?? null,
      options.updatedAt,
      options.jobId
    )
    .run();
}

export async function updateJobEngineId(
  env: Env,
  options: {
    engineJobId: string;
    jobId: string;
    updatedAt: string;
  }
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `UPDATE jobs
     SET engine_job_id = ?, updated_at = ?
     WHERE id = ?`
  )
    .bind(options.engineJobId, options.updatedAt, options.jobId)
    .run();
}

export async function insertMultipartUpload(
  env: Env,
  record: MultipartUploadRecord
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `INSERT INTO multipart_uploads (
       id, owner_id, object_key, r2_upload_id, name, media_type,
       expected_size_bytes, expected_sha256, status, created_at, expires_at
     ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`
  )
    .bind(
      record.id,
      record.owner_id,
      record.object_key,
      record.r2_upload_id,
      record.name,
      record.media_type,
      record.expected_size_bytes,
      record.expected_sha256,
      record.status,
      record.created_at,
      record.expires_at
    )
    .run();
}

export async function multipartUploadForOwner(
  env: Env,
  actorId: string,
  uploadId: string
): Promise<MultipartUploadRecord> {
  const record = await env.CONTROL_DB.prepare(
    `SELECT * FROM multipart_uploads
     WHERE id = ? AND owner_id = ? AND status = 'open'`
  )
    .bind(uploadId, actorId)
    .first<MultipartUploadRecord>();
  if (!record) {
    throw new HttpError(
      404,
      "upload_not_found",
      "The multipart upload was not found."
    );
  }
  return record;
}

export async function finishMultipartUpload(
  env: Env,
  actorId: string,
  uploadId: string,
  status: "aborted" | "completed"
): Promise<void> {
  await env.CONTROL_DB.prepare(
    `UPDATE multipart_uploads SET status = ?
     WHERE id = ? AND owner_id = ? AND status = 'open'`
  )
    .bind(status, uploadId, actorId)
    .run();
}

export async function deleteMultipartUploadRecord(
  env: Env,
  uploadId: string
): Promise<void> {
  await env.CONTROL_DB.prepare("DELETE FROM multipart_uploads WHERE id = ?")
    .bind(uploadId)
    .run();
}

export async function expiredDocuments(
  env: Env,
  nowIso: string,
  limit: number
): Promise<DocumentRecord[]> {
  const result = await env.CONTROL_DB.prepare(
    `SELECT * FROM documents
     WHERE status = 'active' AND expires_at <= ?
     ORDER BY expires_at LIMIT ?`
  )
    .bind(nowIso, limit)
    .all<DocumentRecord>();
  return result.results;
}

export async function expiredAssets(
  env: Env,
  nowIso: string,
  limit: number
): Promise<AssetRecord[]> {
  const result = await env.CONTROL_DB.prepare(
    "SELECT * FROM assets WHERE expires_at <= ? ORDER BY expires_at LIMIT ?"
  )
    .bind(nowIso, limit)
    .all<AssetRecord>();
  return result.results;
}

export async function expiredUploads(
  env: Env,
  nowIso: string,
  limit: number
): Promise<MultipartUploadRecord[]> {
  const result = await env.CONTROL_DB.prepare(
    `SELECT * FROM multipart_uploads
     WHERE status = 'open' AND expires_at <= ?
     ORDER BY expires_at LIMIT ?`
  )
    .bind(nowIso, limit)
    .all<MultipartUploadRecord>();
  return result.results;
}

export async function deleteExpiredJobs(
  env: Env,
  nowIso: string,
  limit: number
): Promise<number> {
  const records = await env.CONTROL_DB.prepare(
    `SELECT id FROM jobs
     WHERE expires_at <= ? AND status IN ('canceled', 'failed', 'succeeded')
     ORDER BY expires_at LIMIT ?`
  )
    .bind(nowIso, limit)
    .all<{ id: string }>();
  if (records.results.length === 0) {
    return 0;
  }
  await env.CONTROL_DB.batch(
    records.results.map(({ id }) =>
      env.CONTROL_DB.prepare("DELETE FROM jobs WHERE id = ?").bind(id)
    )
  );
  return records.results.length;
}

export async function deleteClosedExpiredUploads(
  env: Env,
  nowIso: string,
  limit: number
): Promise<number> {
  const records = await env.CONTROL_DB.prepare(
    `SELECT id FROM multipart_uploads
     WHERE expires_at <= ? AND status IN ('aborted', 'completed')
     ORDER BY expires_at LIMIT ?`
  )
    .bind(nowIso, limit)
    .all<{ id: string }>();
  if (records.results.length === 0) {
    return 0;
  }
  await env.CONTROL_DB.batch(
    records.results.map(({ id }) =>
      env.CONTROL_DB.prepare("DELETE FROM multipart_uploads WHERE id = ?").bind(
        id
      )
    )
  );
  return records.results.length;
}

export async function deleteOldDailyUsage(
  env: Env,
  oldestDate: string
): Promise<number> {
  const result = await env.CONTROL_DB.prepare(
    "DELETE FROM daily_usage WHERE usage_date < ?"
  )
    .bind(oldestDate)
    .run();
  return Number(result.meta.changes ?? 0);
}
