import {
  deleteAssetRecord,
  deleteClosedExpiredUploads,
  deleteDocumentRecord,
  deleteExpiredJobs,
  deleteMultipartUploadRecord,
  deleteOldDailyUsage,
  expiredAssets,
  expiredDocuments,
  expiredUploads,
} from "./database";
import { MAX_CLEANUP_ROWS } from "./policy";

const USAGE_HISTORY_DAYS = 90;

export interface CleanupResult {
  assets: number;
  documents: number;
  jobs: number;
  oldUsageRecords: number;
  uploads: number;
}

export async function cleanupExpiredState(
  env: Env,
  now = new Date()
): Promise<CleanupResult> {
  const nowIso = now.toISOString();
  const [documents, assets, uploads] = await Promise.all([
    expiredDocuments(env, nowIso, MAX_CLEANUP_ROWS),
    expiredAssets(env, nowIso, MAX_CLEANUP_ROWS),
    expiredUploads(env, nowIso, MAX_CLEANUP_ROWS),
  ]);
  await Promise.all(
    documents.map(async (document) => {
      await env.ARTIFACTS.delete([
        ...new Set([document.source_key, document.current_key]),
      ]);
      await deleteDocumentRecord(env, document.owner_id, document.id);
    })
  );
  await Promise.all(
    assets.map(async (asset) => {
      await env.ARTIFACTS.delete(asset.object_key);
      await deleteAssetRecord(env, asset.owner_id, asset.id);
    })
  );
  await Promise.all(
    uploads.map(async (upload) => {
      const multipart = env.ARTIFACTS.resumeMultipartUpload(
        upload.object_key,
        upload.r2_upload_id
      );
      await Promise.allSettled([
        multipart.abort(),
        env.ARTIFACTS.delete(upload.object_key),
      ]);
      await deleteMultipartUploadRecord(env, upload.id);
    })
  );
  const oldUsageDate = new Date(now);
  oldUsageDate.setUTCDate(oldUsageDate.getUTCDate() - USAGE_HISTORY_DAYS);
  const [jobs, closedUploads, oldUsageRecords] = await Promise.all([
    deleteExpiredJobs(env, nowIso, MAX_CLEANUP_ROWS),
    deleteClosedExpiredUploads(env, nowIso, MAX_CLEANUP_ROWS),
    deleteOldDailyUsage(env, oldUsageDate.toISOString().slice(0, 10)),
  ]);
  return {
    assets: assets.length,
    documents: documents.length,
    jobs,
    oldUsageRecords,
    uploads: uploads.length + closedUploads,
  };
}
