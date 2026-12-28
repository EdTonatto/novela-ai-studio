CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY,
 request_key TEXT UNIQUE NOT NULL,
 story TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','imported','rejected')),
 project_id TEXT,
 error TEXT,
 created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
 updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX IF NOT EXISTS jobs_pending ON jobs(status,created_at);
