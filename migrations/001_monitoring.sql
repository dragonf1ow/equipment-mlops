BEGIN;
CREATE TABLE IF NOT EXISTS schema_migrations(version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS event_inbox (
    id text PRIMARY KEY, payload jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','completed','error')),
    attempts integer NOT NULL DEFAULT 0, last_error text, updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS inbox_status_idx ON event_inbox(status, updated_at);
CREATE TABLE IF NOT EXISTS predictions (
    event_id uuid PRIMARY KEY, equipment_id varchar(64) NOT NULL,
    features jsonb NOT NULL, prediction smallint NOT NULL CHECK(prediction IN (0,1)),
    failure_probability double precision NOT NULL CHECK(failure_probability BETWEEN 0 AND 1),
    risk text NOT NULL CHECK(risk IN ('normal','warning','critical')),
    model_version text NOT NULL, event_timestamp timestamptz NOT NULL,
    received_at timestamptz NOT NULL, processed_at timestamptz NOT NULL,
    processing_ms double precision NOT NULL CHECK(processing_ms>=0),
    mode text NOT NULL CHECK(mode IN ('normal','drift','recovery')),
    status text NOT NULL DEFAULT 'success', error jsonb, workflow_execution_id text NOT NULL
);
CREATE INDEX IF NOT EXISTS predictions_processed_idx ON predictions(processed_at DESC,event_id);
CREATE INDEX IF NOT EXISTS predictions_equipment_idx ON predictions(equipment_id,processed_at DESC);
CREATE TABLE IF NOT EXISTS outbox (
    id text PRIMARY KEY, topic text NOT NULL CHECK(topic IN ('equipment.predictions','equipment.errors')),
    payload jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), published_at timestamptz,
    lease_until timestamptz, lease_token text, attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS outbox_pending_idx ON outbox(created_at) WHERE published_at IS NULL;
CREATE TABLE IF NOT EXISTS processing_errors (
    id text PRIMARY KEY, event_id text, payload jsonb NOT NULL, error jsonb NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(), workflow_execution_id text NOT NULL
);
CREATE TABLE IF NOT EXISTS drift_reports (
    id bigserial PRIMARY KEY, checked_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL CHECK(status IN ('ok','insufficient_data','error')),
    window_start timestamptz, window_end timestamptz, sample_size integer NOT NULL,
    drift_detected boolean, drift_share double precision, results jsonb NOT NULL, html_path text
);
CREATE INDEX IF NOT EXISTS drift_checked_idx ON drift_reports(checked_at DESC);
INSERT INTO schema_migrations(version) VALUES(1) ON CONFLICT DO NOTHING;
COMMIT;
