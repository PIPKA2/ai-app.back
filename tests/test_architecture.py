import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def imports(path: Path) -> set[str]:
    names = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_libs_do_not_depend_on_services() -> None:
    service_packages = {p.name for p in ROOT.glob("services/*/src/*") if p.is_dir()}
    for path in ROOT.glob("libs/*/src/**/*.py"):
        assert not imports(path) & service_packages, path


def test_domain_is_framework_free() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis", "aio_pika", "httpx", "pydantic"}
    for path in ROOT.glob("services/core/src/**/domain/**/*.py"):
        assert not imports(path) & forbidden, path
