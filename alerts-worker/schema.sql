-- D1 schema for NYC Fun Events personalized neighborhood alerts.
-- Apply with:
--   npx wrangler d1 execute nyc-events-alerts --remote --file=schema.sql

CREATE TABLE IF NOT EXISTS subscribers (
  email TEXT PRIMARY KEY,
  neighborhoods TEXT NOT NULL DEFAULT '[]',  -- JSON array of area/borough slugs
  categories TEXT NOT NULL DEFAULT '[]',     -- JSON array of category keys (empty = all)
  cadence TEXT NOT NULL DEFAULT 'weekend',   -- 'weekend' | 'weekday' | 'weekly'
  free_only INTEGER NOT NULL DEFAULT 0,      -- 0 or 1
  status TEXT NOT NULL DEFAULT 'active',     -- 'pending' | 'active' | 'unsubscribed'
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_subscribers_active_cadence
  ON subscribers (status, cadence);
