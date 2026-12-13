import ast
from pathlib import Path
from uuid import uuid4

from sqlalchemy.dialects.postgresql import dialect

from ai_api.datasources.postgresql import queries


def test_all_explicit_postgresql_statements_are_in_queries_module() -> None:
    root = Path(__file__).resolve().parents[1] / 'services/api/src/datasources/postgresql/repositories'
    builders = {'text', 'select', 'insert', 'update', 'delete', 'bindparam'}
    for path in root.glob('*.py'):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in builders, path


def test_query_parameters_locks_and_model_upsert() -> None:
    statement = queries.INSERT_SERVICE_IDENTITY.compile(dialect=dialect())
    assert set(statement.params) == {'id', 'provider', 'name', 'hash'}
    account = uuid4()
    locked = queries.lock_provider_account(account).compile(dialect=dialect())
    assert 'FOR UPDATE' in str(locked) and account in locked.params.values()
    assert 'FOR UPDATE' not in str(queries.user_by_id(uuid4(), for_update=False))
    assert 'FOR UPDATE' in str(queries.user_by_id(uuid4(), for_update=True))
    provider, model = uuid4(), uuid4()
    stmt = queries.upsert_account_model_access(account_id=account, provider_model_id=model,
                                              provider_id=provider, enabled=False).compile(dialect=dialect())
    assert 'ON CONFLICT' in str(stmt)
    assert provider in stmt.params.values() and model in stmt.params.values()
