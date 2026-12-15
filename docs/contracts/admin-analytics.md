# Admin analytics API v1

Read-only Gateway endpoints under /admin/v1/analytics; admin user session required
(no user API keys or provider service tokens). The primary application does not
depend on ClickHouse readiness. Disabled/unavailable reader returns sanitized 503.

GET /generations, /billing, /provider-costs, /provider-health.
Required query parameters start and end: timezone-aware ISO 8601 timestamps,
half-open interval, no future end, maximum 31 days. Optional limit 1..1000
(default 100); an oversized aggregate returns 422 instead of partial totals.
All successful responses have Cache-Control: no-store and contain start, end,
items. Empty reports return an empty items array, not an outage indicator.
All queries are bounded and deduplicated with FINAL. Credits and costs are
separate units; signed credit totals and Decimal amounts are exact JSON strings.
Generation counts cover only recorded completed/failed/cancelled transitions.
Health is the latest observation per account in the selected window, not current
spendable balance. The projection is asynchronous and may be incomplete.
No raw event payloads, credentials, user references or signed URLs are exposed.
