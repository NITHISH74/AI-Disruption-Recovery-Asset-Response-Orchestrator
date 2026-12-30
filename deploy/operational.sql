CREATE TABLE IF NOT EXISTS feed_cursor (
  stream text PRIMARY KEY, observed text NOT NULL, event_id text NOT NULL);
CREATE TABLE IF NOT EXISTS ticket_journal (
  ref text PRIMARY KEY, incident text NOT NULL, status text NOT NULL, receipt text);
CREATE TABLE IF NOT EXISTS notification_delivery_status (
  ref text PRIMARY KEY, incident text NOT NULL, passenger text NOT NULL, lang text NOT NULL,
  channel text NOT NULL, status text NOT NULL, attempts integer NOT NULL DEFAULT 0,
  due bigint NOT NULL DEFAULT 0, provider_id text, updated bigint NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS delivery_due ON notification_delivery_status(status,due);
CREATE TABLE IF NOT EXISTS alert_contacts (
  passenger text NOT NULL, channel text NOT NULL, destination text NOT NULL,
  opted_in integer NOT NULL DEFAULT 0, PRIMARY KEY(passenger,channel));
CREATE TABLE IF NOT EXISTS field_samples (
  id text PRIMARY KEY, kind text NOT NULL, cohort text NOT NULL, measured bigint NOT NULL,
  errors integer NOT NULL, units integer NOT NULL, details text NOT NULL);
-- PostgreSQL
ALTER TABLE feed_cursor ENABLE ROW LEVEL SECURITY;
ALTER TABLE ticket_journal ENABLE ROW LEVEL SECURITY;
ALTER TABLE notification_delivery_status ENABLE ROW LEVEL SECURITY;
ALTER TABLE alert_contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE field_samples ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON feed_cursor,ticket_journal,notification_delivery_status,alert_contacts,field_samples FROM anon,authenticated;
