-- Daily totals only: no row per visitor or per click, and nothing that says who clicked.
-- kind: open (details panel opened) and link (went to the organizer's or ticket site), with name = the event;
--       open_page and link_page, name = the page it happened on; link_host, name = the site the link goes to;
--       view_page, name = the page viewed (a page group); visit_source (reddit, google, direct...) and
--       visit_device (phone or desktop), counted for page views that came from outside the site.
CREATE TABLE IF NOT EXISTS totals (
  day  TEXT NOT NULL,     -- New York date, YYYY-MM-DD
  site TEXT NOT NULL,     -- nyc or boston
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  n    INTEGER NOT NULL,
  PRIMARY KEY (day, site, kind, name)
) WITHOUT ROWID;
