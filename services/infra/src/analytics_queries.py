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
