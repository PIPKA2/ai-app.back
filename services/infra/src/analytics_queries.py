"""Bounded exact queries for the canonical generation transition projection."""

# FINAL is essential: retries are not guaranteed to be physically merged yet.
# Count distinct generation IDs even if a generation has several transitions.
TERMINAL_COUNTS = """
SELECT status, uniqExact(generation_id) AS generations
FROM analytics.domain_events FINAL
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
  AND event_type IN ('generation.completed', 'generation.failed', 'generation.cancelled')
GROUP BY status
ORDER BY status
"""

# This is observed event age, NOT proof that the source backlog is empty.
# Idle periods naturally increase the age.
LATEST_OBSERVED_EVENT = """
SELECT maxOrNull(occurred_at)
FROM analytics.domain_events FINAL
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
"""


# Group by actual unit. Holds and releases change the split, not net credits.
# Int128 prevents aggregate overflow when a window contains many wallets.
BILLING_TOTALS = """
SELECT unit, entry_type, count() AS entries,
       sum(toInt128(delta_available)) AS available_delta,
       sum(toInt128(delta_reserved)) AS reserved_delta
FROM analytics.billing_events FINAL
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
GROUP BY unit, entry_type
ORDER BY unit, entry_type
"""


# Estimates, charges and adjustments are distinct measures; never sum all kinds.
PROVIDER_COST_TOTALS = """
SELECT provider_id, unit, cost_kind, count() AS entries,
       sum(toDecimal128(amount, 8)) AS total
FROM analytics.provider_cost_events FINAL
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
GROUP BY provider_id, unit, cost_kind
ORDER BY provider_id, unit, cost_kind
"""

# Tuple argMax preserves nulls from an unavailable latest observation.
PROVIDER_HEALTH_LATEST = """
SELECT provider_id, account_id,
       argMax(tuple(available, balance, unit, cooldown_until, occurred_at),
              tuple(occurred_at, event_id)) AS observation
FROM analytics.provider_health_events FINAL
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
GROUP BY provider_id, account_id
ORDER BY provider_id, account_id
"""


# Operator reconciliation is read-only and separate from the analytics writer.
# The two views are disjoint by construction. Pending outbox rows are excluded.
LEDGER_RECONCILIATION_SOURCE = """
SELECT id, created_at, payload
FROM (
    SELECT id, created_at, payload
    FROM integration.published_analytics_events
    WHERE event_type = 'billing.ledger.recorded'
      AND created_at >= :start AND created_at < :end
    UNION ALL
    SELECT id, created_at, payload
    FROM integration.legacy_ledger_analytics_events
    WHERE created_at >= :start AND created_at < :end
) AS events
ORDER BY created_at, id
LIMIT :limit
"""

# DISTINCT intentionally examines the raw deliveries, not FINAL. Identical
# duplicates collapse, but conflicting values for a single ID remain visible
# until merges. A bounded window and result limit avoid unbounded report output.
LEDGER_RECONCILIATION_TARGET = """
SELECT DISTINCT event_id, toUnixTimestamp64Micro(occurred_at),
       event_type, schema_version, wallet_id, user_ref, generation_id,
       entry_type, unit, delta_available, delta_reserved, available_after, reserved_after
FROM analytics.billing_events
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
ORDER BY event_id
LIMIT {limit:UInt32}
"""


# The event pattern is selected from a fixed set by the reconciliation operator.
# No command rows or unpublished outbox rows are read.
PUBLISHED_RECONCILIATION_SOURCE = """
SELECT id, created_at, event_type, payload
FROM integration.published_analytics_events
WHERE event_type LIKE :event_pattern
  AND created_at >= :start AND created_at < :end
ORDER BY created_at, id
LIMIT :limit
"""

GENERATION_RECONCILIATION_TARGET = """
SELECT DISTINCT event_id, toUnixTimestamp64Micro(occurred_at),
       event_type, schema_version, generation_id, attempt_id, model_id,
       operation, status, state_version, terminal_user_ref, terminal_model_id,
       terminal_provider_id, terminal_account_id, terminal_operation, quoted_credits,
       captured_credits, queue_latency_ms, duration_ms, attempt_duration_ms, terminal_error_code
FROM analytics.domain_events
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
ORDER BY event_id
LIMIT {limit:UInt32}
"""

COST_RECONCILIATION_TARGET = """
SELECT DISTINCT event_id, toUnixTimestamp64Micro(occurred_at),
       provider_id, account_id, generation_id, attempt_id, cost_kind, amount, unit
FROM analytics.provider_cost_events
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
ORDER BY event_id
LIMIT {limit:UInt32}
"""

HEALTH_RECONCILIATION_TARGET = """
SELECT DISTINCT event_id, toUnixTimestamp64Micro(occurred_at),
       provider_id, account_id, available, balance, unit,
       toUnixTimestamp64Micro(cooldown_until)
FROM analytics.provider_health_events
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
ORDER BY event_id
LIMIT {limit:UInt32}
"""


OUTBOX_BACKLOG = """
SELECT pending, ready, leased, oldest_at FROM integration.analytics_outbox_backlog
"""

# Recent occurrence window, not a complete history or a source watermark.
# Replays deliberately contribute to observed delay; no claim of exactly once.
INGESTION_OBSERVATIONS = """
SELECT family, latest_event_us, latest_insert_us, max_delay_ms
FROM (
    SELECT 'generation' AS family, maxOrNull(toUnixTimestamp64Micro(occurred_at))
        AS latest_event_us, maxOrNull(toUnixTimestamp64Micro(ingested_at))
        AS latest_insert_us, maxOrNull(dateDiff('millisecond', occurred_at, ingested_at))
        AS max_delay_ms
    FROM analytics.domain_events
    WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
      AND occurred_at < {end:DateTime64(6, 'UTC')}
    UNION ALL
    SELECT 'ledger', maxOrNull(toUnixTimestamp64Micro(occurred_at)),
        maxOrNull(toUnixTimestamp64Micro(ingested_at)),
        maxOrNull(dateDiff('millisecond', occurred_at, ingested_at))
    FROM analytics.billing_events
    WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
      AND occurred_at < {end:DateTime64(6, 'UTC')}
    UNION ALL
    SELECT 'provider-cost', maxOrNull(toUnixTimestamp64Micro(occurred_at)),
        maxOrNull(toUnixTimestamp64Micro(ingested_at)),
        maxOrNull(dateDiff('millisecond', occurred_at, ingested_at))
    FROM analytics.provider_cost_events
    WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
      AND occurred_at < {end:DateTime64(6, 'UTC')}
    UNION ALL
    SELECT 'provider-health', maxOrNull(toUnixTimestamp64Micro(occurred_at)),
        maxOrNull(toUnixTimestamp64Micro(ingested_at)),
        maxOrNull(dateDiff('millisecond', occurred_at, ingested_at))
    FROM analytics.provider_health_events
    WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
      AND occurred_at < {end:DateTime64(6, 'UTC')}
)
ORDER BY family
"""
