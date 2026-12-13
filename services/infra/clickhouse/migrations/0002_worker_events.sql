CREATE TABLE IF NOT EXISTS analytics.worker_task_events (
    event_id UUID,
    occurred_at DateTime64(3, 'UTC'),
    generation_id UUID,
    attempt_id UUID,
    worker_instance_id UUID,
    provider LowCardinality(String),
    command LowCardinality(String),
    status LowCardinality(String),
    fence UInt64,
    error_code LowCardinality(String),
    duration_ms Nullable(UInt64),
    schema_version UInt16
) ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
