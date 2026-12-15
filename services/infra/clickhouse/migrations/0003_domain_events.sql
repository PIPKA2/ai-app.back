CREATE TABLE IF NOT EXISTS analytics.domain_events
(
    event_id UUID,
    event_type LowCardinality(String),
    schema_version UInt16,
    occurred_at DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC') DEFAULT now64(6),
    generation_id UUID,
    attempt_id Nullable(UUID),
    model_id Nullable(UUID),
    operation LowCardinality(String),
    status LowCardinality(String),
    state_version UInt64
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
