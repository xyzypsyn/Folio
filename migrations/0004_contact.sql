CREATE TABLE IF NOT EXISTS contact_messages (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  rate_key TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  email TEXT NOT NULL,
  message TEXT NOT NULL,
  handled_at TEXT
);
CREATE INDEX IF NOT EXISTS contact_messages_created_at
  ON contact_messages(created_at DESC);
CREATE INDEX IF NOT EXISTS contact_messages_handled_at
  ON contact_messages(handled_at);
