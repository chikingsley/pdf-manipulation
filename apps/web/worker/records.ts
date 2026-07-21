export interface DocumentRecord {
  created_at: string;
  current_key: string;
  current_sha256: string;
  expires_at: string;
  id: string;
  name: string;
  owner_id: string;
  password_protected: number;
  revision: number;
  size_bytes: number;
  source_key: string;
  source_sha256: string;
  status: "active" | "deleted" | "deleting";
  updated_at: string;
}

export interface AssetRecord {
  created_at: string;
  expires_at: string;
  id: string;
  media_type: string;
  name: string;
  object_key: string;
  owner_id: string;
  sha256: string;
  size_bytes: number;
}

export interface JobRecord {
  created_at: string;
  document_id: string;
  engine_job_id: string | null;
  error_json: string | null;
  expires_at: string;
  id: string;
  owner_id: string;
  request_json: string;
  result_json: string | null;
  status: "canceled" | "failed" | "queued" | "running" | "succeeded";
  updated_at: string;
}

export interface MultipartUploadRecord {
  created_at: string;
  expected_sha256: string;
  expected_size_bytes: number;
  expires_at: string;
  id: string;
  media_type: string;
  name: string;
  object_key: string;
  owner_id: string;
  r2_upload_id: string;
  status: "aborted" | "completed" | "open";
}

export interface PdfJobWorkflowParams {
  actorId: string;
  documentId: string;
  engineJobId: string;
  expiresAt: string;
  hostedJobId: string;
}
