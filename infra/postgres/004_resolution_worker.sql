-- Global worker batches scan across owners, unlike the browser-scoped index.
CREATE INDEX IF NOT EXISTS predictions_due_idx ON predictions (expires_at, id)
WHERE status = 'pending';
