ALTER TABLE submissions ADD COLUMN handled_at TEXT;
CREATE INDEX IF NOT EXISTS submissions_handled_at ON submissions(handled_at);
