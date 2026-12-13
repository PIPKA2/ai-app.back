# Generation admission API v1 (Stage 08, part 1)

Gateway only. All routes require user Bearer authentication or a scoped user API key.
`generation:read` for catalog/status/history, `generation:write` for quote/create.

| Method | Path | Contract |
|---|---|---|
| GET | `/v1/providers` | Approved, configured provider slugs; not an online guarantee |
| GET | `/v1/models` | Approved text routes, safe input schemas and fixed prices |
| POST | `/v1/generations/quote` | Validate payload, resolve current price and compatible authorized live workers |
| POST | `/v1/generations` | 202 Accepted and Location; atomic creation/hold/ledger/event/outbox |
| GET | `/v1/generations/{generation_id}` | Owner-scoped status and accepted price |
| GET | `/v1/generations` | Owner-scoped descending cursor pagination (`before_at`, `before_id`, `limit`) |

## Request and price acceptance

```json
{"model":"example-video","operation":"text-to-video","provider":"auto","prompt":"A calm sunset","parameters":{"duration":5}}
```

`provider: null`, omitted and `"auto"` mean automatic compatible provider selection.
Only text-to-image/text-to-video with approved flat scalar schemas are admitted in this iteration.
No raw URLs or input references/assets as media parameters. No external schema references, regex,
combinators or nested parameter objects. Prompt whitespace is preserved; JSON keys are sorted for
idempotency; numeric representation `1` and `1.0` is intentionally distinct. Maximum 4,000 prompt
characters, 32 parameters, 16 KiB normalized payload, and 200 catalog routes per query (overflow fails closed).

Pricing is `billing.price_rules.pricing = {"credits": 30}` with a nonnegative integer (including zero).
Overlapping active price rules or unsupported pricing are not resolved silently. Quote is a non-reserving
snapshot with `price_rule_id`, `price_version`, `credits`, `valid_until` (nullable), and matching provider slugs.
Create accepts the same request plus `price_rule_id` and `credits`; both must match the current rule.
A changed price returns 409 `QUOTE_CHANGED`; request another quote. No signed quote token or separate
quote TTL in this iteration; rule validity is checked on create. The API does not guarantee future capacity.

## Atomic creation

Required header `Idempotency-Key` (1–128 printable non-space ASCII characters). Scope is user + key.
A matching existing request returns the existing generation with 202 and Location before live catalog checks;
changed request returns 409. New request: find current approved route with matching discovered manifest,
active associated account/credential, and live authorized worker. Readiness checks run outside the write
transaction. Lock user and wallet, recheck replay, active user, price, exact approved route snapshot and limits.
Store queued generation, price/route/digest snapshot, hold, ledger, generation.created event and outbox in one
PostgreSQL transaction. No remote submit. Default admission limits if no user_limits row: 20 nonterminal
requests and 10,000 quoted credits per UTC day (including failed/cancelled admission to bound abuse).
Active execution limit, fresh account balances, slots and account reservations belong to dispatcher.
The queued deadline is one hour. Registry or database failure returns 503. Insufficient credits 409;
unsupported schema/model 422; queue/day limit 429; foreign generation 404. API responses do not expose
prompts, credentials, internal account IDs or upstream task IDs. Cursor timestamps must include timezone.

## Remaining work

Mock manifest version 2 accepts the public `prompt` contract. The shared submit envelope carries a nested `payload` object; old test-only `input_ref` requests are incompatible. Administrators can provision catalog entries and publish prices through the catalog administration API. Dispatcher mapping and live account activation are still required before end-to-end dispatch. Asset admission and ownership, dynamic
pricing, filters, cancellation, final result metadata, dispatcher, outbox publisher, RabbitMQ consumers,
real account health/credential grants, and Apphud synchronization are not implemented in this iteration.
An outbox row is durable but not yet published. No real PostgreSQL or Redis test environment is assumed.
