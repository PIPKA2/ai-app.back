from ...types.enums.analytics import ReportKind

# Fixed query map. Bounds are bound as ClickHouse parameters, never interpolated.
WINDOW = """
WHERE occurred_at >= {start:DateTime64(6, 'UTC')}
  AND occurred_at < {end:DateTime64(6, 'UTC')}
"""
LIMIT = "LIMIT {limit:UInt32}"

REPORT_QUERIES = {
    ReportKind.GENERATIONS: f"""
        SELECT status, uniqExact(generation_id) AS generations
        FROM analytics.domain_events FINAL
        {WINDOW}
          AND event_type IN ('generation.completed', 'generation.failed', 'generation.cancelled')
        GROUP BY status ORDER BY status {LIMIT}
    """,
    ReportKind.BILLING: f"""
        SELECT unit, entry_type, count() AS entries,
               toString(sum(toInt128(delta_available))) AS available_delta,
               toString(sum(toInt128(delta_reserved))) AS reserved_delta
        FROM analytics.billing_events FINAL
        {WINDOW}
        GROUP BY unit, entry_type ORDER BY unit, entry_type {LIMIT}
    """,
    ReportKind.PROVIDER_COSTS: f"""
        SELECT provider_id, unit, cost_kind, count() AS entries,
               sum(toDecimal128(amount, 8)) AS total
        FROM analytics.provider_cost_events FINAL
        {WINDOW}
        GROUP BY provider_id, unit, cost_kind ORDER BY provider_id, unit, cost_kind {LIMIT}
    """,
    ReportKind.PROVIDER_HEALTH: f"""
        SELECT provider_id, account_id,
               tupleElement(observation, 1) AS available,
               tupleElement(observation, 2) AS balance,
               tupleElement(observation, 3) AS unit,
               toUnixTimestamp64Micro(tupleElement(observation, 4)) AS cooldown_until,
               toUnixTimestamp64Micro(tupleElement(observation, 5)) AS observed_at
        FROM (
            SELECT provider_id, account_id,
                   argMax(tuple(available, balance, unit, cooldown_until, occurred_at),
                          tuple(occurred_at, event_id)) AS observation
            FROM analytics.provider_health_events FINAL
            {WINDOW}
            GROUP BY provider_id, account_id
        )
        ORDER BY provider_id, account_id {LIMIT}
    """,
}
