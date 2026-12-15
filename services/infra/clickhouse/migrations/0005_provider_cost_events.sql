CREATE TABLE IF NOT EXISTS analytics.provider_cost_events
(
    event_id UUID,
    occurred_at DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC') DEFAULT now64(6),
    provider_id UUID,
    account_id UUID,
    generation_id UUID,
    attempt_id UUID,
    cost_kind LowCardinality(String),
    amount Decimal(24, 8),
    unit LowCardinality(String)
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
