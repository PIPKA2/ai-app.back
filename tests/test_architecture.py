import ast
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_libs_do_not_depend_on_services() -> None:
    service_packages = set()
    for manifest in (ROOT / "services").rglob("pyproject.toml"):
        config = tomllib.loads(manifest.read_text())
        service_packages.update(config["tool"]["setuptools"]["package-dir"])
    # Shared provider SDK is also above libs in the dependency graph.
    assert {"ai_api", "mock_upstream"} <= service_packages
    for path in (ROOT / "libs").rglob("*.py"):
        if "build" not in path.parts:
            assert not imports(path) & service_packages, path


def test_domain_is_framework_free() -> None:
    forbidden = {"fastapi", "sqlalchemy", "redis", "aio_pika", "httpx", "pydantic"}
    paths = list((ROOT / "services/api/src/domain").rglob("*.py"))
    assert paths
    for path in paths:
        assert not imports(path) & forbidden, path


def test_provider_does_not_import_api() -> None:
    for path in (ROOT / "services/providers").rglob("*.py"):
        assert "ai_api" not in imports(path), path


def test_provider_sdk_has_no_service_dependencies() -> None:
    for path in (ROOT / "services/providers/common").glob("*.py"):
        assert not imports(path) & {"ai_api", "mock_upstream"}, path
