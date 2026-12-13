from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.dialects.postgresql import dialect

from ai_api.datasources.postgresql import queries
from ai_api.datasources.postgresql.repositories.catalog_admin import CatalogAdminRepository
from ai_api.datasources.postgresql.repositories.identity import UserRepository
from ai_api.errors.catalog_admin import CatalogConflict, InvalidCatalogOperation
from ai_api.errors.identity import PermissionDenied, ResourceNotFound
from ai_api.services.catalog_admin import CatalogAdminService
from ai_api.types.dataclasses.authenticated_user import AuthenticatedUser
from ai_api.types.dataclasses.user import UserAccount
from ai_api.types.dataclasses.user_sessions import SessionIdentity
from ai_api.types.enums.catalog_admin import CatalogResource


def admin() -> AuthenticatedUser:
    user = UserAccount(id=uuid4(), email='fixture@example.invalid', role='admin', status='active')
    return AuthenticatedUser(user=user, session=SessionIdentity(user_id=user.id, session_id=uuid4(), auth_version=0))


@pytest.mark.asyncio
async def test_catalog_service_rejects_user_and_bad_price() -> None:
    repo = AsyncMock()
    service = CatalogAdminService(catalog=repo)
    actor = admin()
    params = dict(model_id=uuid4(), operation='text-to-video', credits=30)
    with pytest.raises(PermissionDenied):
        await service.publish_price(actor=replace(actor, user=replace(actor.user, role='user')), **params)
    for bad in (-1, True, 2**63):
        with pytest.raises(InvalidCatalogOperation):
            await service.publish_price(actor=actor, **{**params, 'credits': bad})
    with pytest.raises(InvalidCatalogOperation):
        await service.approve(actor=actor, provider_id=uuid4(), model_id=uuid4(),
                              manifest_version=1, external_model_id='fixture', operation='image-to-video')
    repo.publish_price.assert_not_awaited()
    repo.approve.assert_not_awaited()
    await service.publish_price(actor=actor, **params)
    repo.publish_price.assert_awaited_once_with(actor=actor, **params)


@pytest.fixture
def transaction(monkeypatch):
    actor = admin()
    session = MagicMock()
    events = []
    @asynccontextmanager
    async def open_tx():
        events.append('begin')
        try:
            yield session
        except BaseException:
            events.append('rollback')
            raise
        else:
            events.append('commit')
    sessions = MagicMock(transaction=open_tx)
    monkeypatch.setattr(UserRepository, 'get', AsyncMock(return_value=actor.user))
    session.execute = AsyncMock()
    return actor, session, events, CatalogAdminRepository(sessions=sessions)


def scalar(value):
    result = MagicMock()
    result.scalar_one_or_none.return_value = value
    result.scalar_one.return_value = value
    return result


def rows(values):
    result = MagicMock()
    mapping = result.mappings.return_value
    mapping.all.return_value = values
    mapping.first.return_value = values[0] if values else None
    mapping.one.return_value = values[0] if values else None
    mapping.one_or_none.return_value = values[0] if values else None
    return result


@pytest.mark.asyncio
async def test_approval_uses_discovered_schema_and_starts_disabled(transaction):
    actor, session, events, repo = transaction
    provider, model, route = uuid4(), uuid4(), uuid4()
    schema = {'type': 'object', 'properties': {'prompt': {'type': 'string'}}, 'required': ['prompt'], 'additionalProperties': False}
    manifest = {'provider': 'mock', 'protocol_version': 1, 'manifest_version': 2,
        'models': [{'external_model_id': 'fixture', 'operation': 'text-to-video',
                    'input_schema': schema, 'output_schema': {}, 'supports_idempotency': True}]}
    session.execute.side_effect = [scalar(provider), scalar(model), scalar(manifest), rows([{'id': route, 'enabled': False}]), MagicMock()]
    kwargs = dict(actor=actor, provider_id=provider, model_id=model, manifest_version=2,
                  external_model_id='fixture', operation='text-to-video')
    result = await repo.approve(**kwargs)
    assert result.id == route and not result.enabled
    calls = session.execute.await_args_list
    assert calls[3].args[0] is queries.INSERT_CATALOG_ROUTE
    assert calls[3].args[1]['input_schema'] == schema
    assert calls[3].args[1]['capabilities']['supports_idempotency'] is True
    assert calls[3].args[1]['version'] == 2
    assert calls[4].args[0] is queries.AUDIT_CATALOG
    assert events == ['begin', 'commit']
    session.execute.reset_mock(side_effect=True)
    session.execute.side_effect = [scalar(provider), scalar(model), scalar(None)]
    with pytest.raises(ResourceNotFound):
        await repo.approve(**kwargs)
    assert events[-2:] == ['begin', 'rollback']


@pytest.mark.asyncio
@pytest.mark.parametrize('case', ['new', 'same', 'overlap', 'future', 'initial'])
async def test_price_version_and_transaction(transaction, case):
    actor, session, events, repo = transaction
    model, prior = uuid4(), uuid4()
    now = datetime.now(UTC)
    existing = {'id': prior, 'version': 7, 'pricing': {'credits': 20},
                'valid_from': now - timedelta(days=1), 'valid_until': None}
    opened = [existing]
    if case == 'overlap':
        opened.append({**existing, 'id': uuid4(), 'version': 6})
    elif case == 'future':
        opened = [{**existing, 'valid_from': now + timedelta(days=1)}]
    elif case == 'initial':
        opened = []
    session.execute.side_effect = [scalar(model), scalar(now), rows([existing] if case != 'initial' else []),
                                   rows(opened), MagicMock(), MagicMock(), MagicMock()]
    credits = 20 if case == 'same' else 30
    kwargs = dict(actor=actor, model_id=model, operation='text-to-video', credits=credits)
    if case in ('overlap', 'future'):
        with pytest.raises(CatalogConflict):
            await repo.publish_price(**kwargs)
        assert events[-1] == 'rollback' and session.execute.await_count == 4
        return
    result = await repo.publish_price(**kwargs)
    assert events[-1] == 'commit'
    if case == 'same':
        assert result.id == prior and result.version == 7 and session.execute.await_count == 4
    else:
        assert result.version == (1 if case == 'initial' else 8)
        calls = session.execute.await_args_list
        if case == 'new':
            assert calls[4].args == (queries.CLOSE_CATALOG_PRICE, {'id': prior, 'at': now})
        insert = calls[-2]
        assert insert.args[0] is queries.INSERT_CATALOG_PRICE
        assert insert.args[1]['pricing'] == {'credits': 30} and insert.args[1]['at'] == now
        assert calls[-1].args[0] is queries.AUDIT_CATALOG


@pytest.mark.asyncio
async def test_stale_admin_denied_before_sql(transaction):
    actor, session, events, repo = transaction
    UserRepository.get.return_value = replace(actor.user, auth_version=1)
    with pytest.raises(PermissionDenied):
        await repo.create(actor=actor, resource=CatalogResource.MODEL, slug='test', display_name='Test')
    session.execute.assert_not_awaited()
    assert events == ['begin', 'rollback']


def test_catalog_lock_and_no_mutable_route_schema():
    assert 'FOR UPDATE' in str(queries.LOCK_CATALOG_MODEL.compile(dialect=dialect()))
    assert 'false' in str(queries.INSERT_CATALOG_ROUTE.compile(dialect=dialect()))
    assert set(queries.SET_CATALOG_ROUTE_ENABLED.compile(dialect=dialect()).params) == {'id', 'enabled'}
