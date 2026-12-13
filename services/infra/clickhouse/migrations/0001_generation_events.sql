CREATE TABLE IF NOT EXISTS analytics.generation_events (
    event_id UUID,
    occurred_at DateTime64(3, 'UTC'),
    generation_id UUID,
    user_ref UUID,
    attempt_id Nullable(UUID),
    provider LowCardinality(String),
    model LowCardinality(String),
    operation LowCardinality(String),
    status LowCardinality(String),
    error_code LowCardinality(String),
    duration_ms Nullable(UInt64),
    schema_version UInt16
) ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
