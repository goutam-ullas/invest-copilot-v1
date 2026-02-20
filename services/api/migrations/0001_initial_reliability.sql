-- Initial reliability migration

CREATE TABLE IF NOT EXISTS schema_migrations (
  version TEXT PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS analyst_config (
  id INT PRIMARY KEY DEFAULT 1,
  min_evidence_docs INT,
  evidence_max_docs INT,
  evidence_excerpt_chars INT,
  facts_enabled BOOLEAN,
  facts_max_periods INT,
  facts_min_points INT,
  facts_target_unit TEXT,
  facts_require_unit BOOLEAN,
  llm_disabled BOOLEAN,
  updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS doc_ingestion_control (
  id INTEGER PRIMARY KEY,
  enabled BOOLEAN NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS worker_run_state (
  id UUID PRIMARY KEY,
  job_name TEXT NOT NULL,
  status TEXT NOT NULL,
  attempt INT NOT NULL DEFAULT 1,
  max_attempts INT NOT NULL DEFAULT 1,
  queued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  error TEXT,
  payload_json JSONB,
  result_json JSONB
);

CREATE INDEX IF NOT EXISTS ix_worker_run_state_job_name ON worker_run_state(job_name);
CREATE INDEX IF NOT EXISTS ix_worker_run_state_status ON worker_run_state(status);
