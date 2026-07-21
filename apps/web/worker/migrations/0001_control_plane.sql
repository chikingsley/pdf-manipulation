PRAGMA foreign_keys = ON;

CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  name TEXT NOT NULL,
  source_key TEXT NOT NULL,
  current_key TEXT NOT NULL,
  source_sha256 TEXT NOT NULL,
  current_sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
  password_protected INTEGER NOT NULL DEFAULT 0 CHECK (password_protected IN (0, 1)),
  status TEXT NOT NULL CHECK (status IN ('active', 'deleting', 'deleted')),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE INDEX documents_owner_status_idx
  ON documents (owner_id, status, updated_at DESC);

CREATE INDEX documents_expiry_idx
  ON documents (status, expires_at);

CREATE TABLE assets (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  object_key TEXT NOT NULL,
  name TEXT NOT NULL,
  media_type TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  size_bytes INTEGER NOT NULL CHECK (size_bytes > 0),
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE INDEX assets_owner_idx ON assets (owner_id, created_at DESC);
CREATE INDEX assets_expiry_idx ON assets (expires_at);

CREATE TABLE jobs (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  engine_job_id TEXT,
  request_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'canceled')),
  result_json TEXT,
  error_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE INDEX jobs_owner_status_idx
  ON jobs (owner_id, status, updated_at DESC);

CREATE INDEX jobs_expiry_idx ON jobs (status, expires_at);

CREATE TABLE multipart_uploads (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL,
  object_key TEXT NOT NULL,
  r2_upload_id TEXT NOT NULL,
  name TEXT NOT NULL,
  media_type TEXT NOT NULL,
  expected_size_bytes INTEGER NOT NULL CHECK (expected_size_bytes > 0),
  expected_sha256 TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('open', 'completed', 'aborted')),
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE INDEX multipart_uploads_owner_idx
  ON multipart_uploads (owner_id, created_at DESC);

CREATE INDEX multipart_uploads_expiry_idx
  ON multipart_uploads (status, expires_at);

CREATE TABLE daily_usage (
  owner_id TEXT NOT NULL,
  usage_date TEXT NOT NULL,
  upload_bytes INTEGER NOT NULL DEFAULT 0 CHECK (upload_bytes >= 0),
  jobs_started INTEGER NOT NULL DEFAULT 0 CHECK (jobs_started >= 0),
  PRIMARY KEY (owner_id, usage_date)
);
