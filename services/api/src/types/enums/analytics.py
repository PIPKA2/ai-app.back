from enum import StrEnum


class ReportKind(StrEnum):
    GENERATIONS = "generations"
    BILLING = "billing"
    PROVIDER_COSTS = "provider-costs"
    PROVIDER_HEALTH = "provider-health"
    FRESHNESS = "freshness"
    TERMINAL_PERFORMANCE = "terminal-performance"
