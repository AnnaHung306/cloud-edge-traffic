CREATE INDEX IF NOT EXISTS events_type_run_id
ON events(event_type, json_extract(payload, '$.run_id'), id DESC);
