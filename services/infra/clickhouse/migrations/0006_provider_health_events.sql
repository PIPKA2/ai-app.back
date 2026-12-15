CREATE TABLE IF NOT EXISTS analytics.provider_health_events
(
    event_id UUID,
    occurred_at DateTime64(6, 'UTC'),
    ingested_at DateTime64(6, 'UTC') DEFAULT now64(6),
    provider_id UUID,
    account_id UUID,
    available Bool,
    balance Nullable(Decimal(24, 8)),
    unit Nullable(String),
    cooldown_until Nullable(DateTime64(6, 'UTC'))
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
