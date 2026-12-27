CREATE TABLE IF NOT EXISTS boards (
  id TEXT PRIMARY KEY,
  token_hash TEXT NOT NULL,
  state_json TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);
