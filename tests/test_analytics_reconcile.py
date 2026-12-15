from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from ai_infra.analytics_reconcile import FactKind, compare, fact_row, ledger_row
from ai_types.dtos.v1.analytics import (
    BillingEvent,
    GenerationEvent,
    ProviderCostEvent,
    ProviderHealthEvent,
)


@pytest.fixture
def fact():
    return BillingEvent(
        schema_version=1,
        event_id=uuid4(),
        event_type="billing.ledger.recorded",
        occurred_at=datetime(2026, 1, 1, 0, 0, 0, 123456, tzinfo=UTC),
        wallet_id=uuid4(),
        user_ref=uuid4(),
        generation_id=uuid4(),
        entry_type="capture",
        unit="CREDIT",
        delta_available=0,
        delta_reserved=-30,
        available_after=70,
        reserved_after=0,
    )


def test_exact_reconciliation_ignores_identical_redelivery(fact):
    row = ledger_row(fact)
    assert row[1] % 1_000_000 == 123456
    assert compare([row], [row, row], limit=10).matched


def test_reconciliation_reports_missing_unexpected_and_conflicting_facts(fact):
    source = ledger_row(fact)
    missing = ledger_row(fact.model_copy(update={"event_id": uuid4()}))
    unexpected = ledger_row(fact.model_copy(update={"event_id": uuid4()}))
    changed = ledger_row(fact.model_copy(update={"delta_reserved": -31}))
    result = compare([source, missing], [source, changed, unexpected], limit=10)
    assert not result.matched
    assert (result.expected, result.observed) == (2, 2)
    assert (result.missing, result.unexpected, result.mismatched) == (1, 1, 1)


def test_changed_timestamp_is_not_a_match(fact):
    changed = fact.model_copy(
        update={"occurred_at": fact.occurred_at.replace(microsecond=123457)}
    )
    result = compare([ledger_row(fact)], [ledger_row(changed)], limit=10)
    assert not result.matched
    assert result.mismatched == 1


def test_reconciliation_rejects_truncation_and_duplicate_source(fact):
    row = ledger_row(fact)
    with pytest.raises(ValueError, match="limit"):
        compare([row], [row, row], limit=1)
    with pytest.raises(ValueError, match="Duplicate"):
        compare([row, row], [row], limit=10)
    with pytest.raises(ValueError, match="limit"):
        compare([], [], limit=10001)


def test_empty_reconciliation_is_not_an_error():
    result = compare([], [], limit=10)
    assert result.matched
    assert result.expected == result.observed == 0


def test_generation_projection_detects_state_version_mismatch(fact):
    event = GenerationEvent(
        schema_version=1,
        event_id=uuid4(),
        occurred_at=fact.occurred_at,
        event_type="generation.completed",
        generation_id=uuid4(),
        attempt_id=uuid4(),
        status="completed",
        state_version=5,
    )
    expected = fact_row(event, FactKind.GENERATION)
    assert expected[7] == ""
    changed = fact_row(event.model_copy(update={"state_version": 6}), FactKind.GENERATION)
    assert compare([expected], [changed], limit=10).mismatched == 1
    with pytest.raises(ValueError, match="kind"):
        fact_row(event, FactKind.PROVIDER_COST)


def test_provider_cost_projection_preserves_decimal_precision(fact):
    event = ProviderCostEvent(
        schema_version=1,
        event_id=uuid4(),
        occurred_at=fact.occurred_at,
        event_type="provider.cost.recorded",
        provider_id=uuid4(),
        account_id=uuid4(),
        generation_id=uuid4(),
        attempt_id=uuid4(),
        cost_kind="estimate",
        amount=Decimal("0.00000001"),
        unit="VENDOR",
    )
    expected = fact_row(event, FactKind.PROVIDER_COST)
    assert expected[7] == Decimal("0.00000001")
    changed = event.model_copy(update={"amount": Decimal("0.00000002")})
    result = compare([expected], [fact_row(changed, FactKind.PROVIDER_COST)], limit=10)
    assert result.mismatched == 1


def test_health_projection_preserves_nulls_and_cooldown_precision(fact):
    event = ProviderHealthEvent(
        schema_version=1,
        event_id=uuid4(),
        occurred_at=fact.occurred_at,
        event_type="provider.health.observed",
        provider_id=uuid4(),
        account_id=uuid4(),
        available=False,
        cooldown_until=fact.occurred_at + timedelta(seconds=60),
    )
    expected = fact_row(event, FactKind.PROVIDER_HEALTH)
    assert expected[4:7] == (False, None, None)
    assert expected[-1] % 1_000_000 == 123456
    changed = event.model_copy(update={"cooldown_until": None})
    result = compare([expected], [fact_row(changed, FactKind.PROVIDER_HEALTH)], limit=10)
    assert result.mismatched == 1
