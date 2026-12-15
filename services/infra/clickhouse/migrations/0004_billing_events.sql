CREATE TABLE IF NOT EXISTS analytics.billing_events
(
    event_id UUID,
    event_type LowCardinality(String),
    schema_version UInt16,
    occurred_at DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC') DEFAULT now64(6),
    wallet_id UUID,
    user_ref UUID,
    generation_id Nullable(UUID),
    entry_type LowCardinality(String),
    unit LowCardinality(String),
    delta_available Int64,
    delta_reserved Int64,
    available_after UInt64,
    reserved_after UInt64
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
