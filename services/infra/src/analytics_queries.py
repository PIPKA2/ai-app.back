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
