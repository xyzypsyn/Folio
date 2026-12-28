CREATE TABLE IF NOT EXISTS guestbook_entries (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  name TEXT NOT NULL,
  message TEXT NOT NULL,
  visibility TEXT NOT NULL CHECK (visibility IN ('public', 'private')),
  hidden INTEGER NOT NULL DEFAULT 0,
  handled_at TEXT,
  rate_key TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS guestbook_public_order
  ON guestbook_entries(visibility, hidden, created_at DESC);
CREATE INDEX IF NOT EXISTS guestbook_private_handled
  ON guestbook_entries(visibility, handled_at);
