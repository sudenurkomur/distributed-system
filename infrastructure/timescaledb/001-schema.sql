BEGIN;
CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE TABLE devices (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    device_id text UNIQUE NOT NULL,
    device_type text NOT NULL,
    edge_id text NOT NULL,
    status text NOT NULL,
    data_source text NOT NULL CHECK (data_source IN ('BATTERY_DATASET_REPLAY', 'SYNTHETIC_DEMO')),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL
);
CREATE TABLE telemetry (
    time timestamptz NOT NULL,
    device_id text NOT NULL REFERENCES devices(device_id),
    sequence_number bigint NOT NULL CHECK (sequence_number >= 0),
    voltage_v double precision NOT NULL,
    current_a double precision NOT NULL,
    temperature_c double precision NOT NULL,
    soc_percent double precision NOT NULL CHECK (soc_percent BETWEEN 0 AND 100),
    soh_percent double precision NOT NULL CHECK (soh_percent BETWEEN 0 AND 100),
    requested_power_kw numeric NOT NULL CHECK (requested_power_kw >= 0),
    message_id uuid NOT NULL,
    correlation_id uuid NOT NULL,
    data_source text NOT NULL CHECK (data_source IN ('BATTERY_DATASET_REPLAY', 'SYNTHETIC_DEMO')),
    PRIMARY KEY (time, device_id, message_id)
);
SELECT create_hypertable('telemetry', 'time');
CREATE INDEX ON telemetry (device_id, time DESC);
CREATE TABLE allocations (
    allocation_id uuid PRIMARY KEY,
    device_id text NOT NULL REFERENCES devices(device_id),
    requested_power_kw numeric NOT NULL CHECK (requested_power_kw >= 0),
    allocated_power_kw numeric NOT NULL CHECK (allocated_power_kw BETWEEN 0 AND requested_power_kw),
    applied_power_kw numeric CHECK (applied_power_kw BETWEEN 0 AND allocated_power_kw),
    priority_score numeric NOT NULL CHECK (priority_score >= 0),
    reason_codes text[] NOT NULL,
    issued_at timestamptz NOT NULL,
    valid_until timestamptz NOT NULL CHECK (valid_until > issued_at),
    algorithm_version text NOT NULL
);
CREATE INDEX ON allocations (device_id, issued_at DESC);
CREATE TABLE experiments (
    experiment_id uuid PRIMARY KEY,
    scenario text NOT NULL,
    parameters jsonb NOT NULL,
    started_at timestamptz NOT NULL,
    ended_at timestamptz CHECK (ended_at >= started_at),
    status text NOT NULL,
    git_commit_sha text NOT NULL
);
CREATE TABLE network_metrics (
    time timestamptz NOT NULL,
    source text NOT NULL,
    destination text NOT NULL,
    latency_ms double precision CHECK (latency_ms >= 0),
    rtt_ms double precision CHECK (rtt_ms >= 0),
    jitter_ms double precision CHECK (jitter_ms >= 0),
    packet_loss_percent double precision CHECK (packet_loss_percent BETWEEN 0 AND 100),
    experiment_id uuid REFERENCES experiments(experiment_id)
);
SELECT create_hypertable('network_metrics', 'time');
CREATE INDEX ON network_metrics (experiment_id, time DESC);
CREATE TABLE security_scans (
    scan_id uuid PRIMARY KEY,
    target_subnet cidr NOT NULL,
    started_at timestamptz NOT NULL,
    ended_at timestamptz CHECK (ended_at >= started_at),
    status text NOT NULL,
    raw_result_path text
);
CREATE TABLE security_findings (
    scan_id uuid NOT NULL REFERENCES security_scans(scan_id),
    host inet NOT NULL,
    port integer NOT NULL CHECK (port BETWEEN 1 AND 65535),
    protocol text NOT NULL,
    service text,
    expected boolean NOT NULL,
    severity text NOT NULL,
    PRIMARY KEY (scan_id, host, port, protocol)
);
CREATE TABLE model_versions (
    version text PRIMARY KEY,
    training_date timestamptz NOT NULL,
    metrics jsonb NOT NULL,
    feature_schema jsonb NOT NULL,
    artifact_path text NOT NULL,
    git_commit_sha text NOT NULL,
    active boolean NOT NULL DEFAULT false
);
CREATE UNIQUE INDEX one_active_model ON model_versions (active) WHERE active;
SELECT add_retention_policy('telemetry', INTERVAL '30 days');
SELECT add_retention_policy('network_metrics', INTERVAL '90 days');
COMMIT;
