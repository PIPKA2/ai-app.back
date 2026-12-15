ALTER TABLE analytics.domain_events
    ADD COLUMN IF NOT EXISTS terminal_user_ref Nullable(UUID),
    ADD COLUMN IF NOT EXISTS terminal_model_id Nullable(UUID),
    ADD COLUMN IF NOT EXISTS terminal_provider_id Nullable(UUID),
    ADD COLUMN IF NOT EXISTS terminal_account_id Nullable(UUID),
    ADD COLUMN IF NOT EXISTS terminal_operation Nullable(String),
    ADD COLUMN IF NOT EXISTS quoted_credits Nullable(UInt64),
    ADD COLUMN IF NOT EXISTS captured_credits Nullable(UInt64),
    ADD COLUMN IF NOT EXISTS queue_latency_ms Nullable(UInt64),
    ADD COLUMN IF NOT EXISTS duration_ms Nullable(UInt64),
    ADD COLUMN IF NOT EXISTS attempt_duration_ms Nullable(UInt64),
    ADD COLUMN IF NOT EXISTS terminal_error_code Nullable(String);
