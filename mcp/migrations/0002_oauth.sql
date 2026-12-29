CREATE TABLE IF NOT EXISTS oauth_clients (
  id TEXT PRIMARY KEY,
  redirects TEXT NOT NULL,
  auth_method TEXT NOT NULL,
  secret_hash TEXT,
  created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_grants (
  id TEXT PRIMARY KEY,
  client_id TEXT NOT NULL REFERENCES oauth_clients(id),
  redirect_uri TEXT NOT NULL,
  challenge TEXT NOT NULL,
  resource TEXT NOT NULL,
  scope TEXT NOT NULL,
  owner_key TEXT NOT NULL,
  code_hash TEXT UNIQUE,
  code_exp INTEGER NOT NULL,
  access_hash TEXT UNIQUE,
  access_exp INTEGER,
  refresh_hash TEXT UNIQUE,
  refresh_exp INTEGER
);
CREATE TABLE IF NOT EXISTS oauth_registration_limits (
  bucket TEXT PRIMARY KEY,
  attempts INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
