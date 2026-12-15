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


def test_api_layout_and_framework_free_values() -> None:
    api = ROOT / "services/api/src"
    for old in (
        "domain",
        "constants",
        "datasources/models",
        "datasources/repositories",
        "routes/dependencies.py",
        "dependencies.py",
        "lifespan.py",
        "uow.py",
    ):
        assert not (api / old).exists(), old
    for new in (
        "dependencies/resources.py",
        "dependencies/database.py",
        "dependencies/security.py",
        "config/lifespan.py",
        "datasources/postgresql/uow.py",
        "config/constants.py",
        "datasources/postgresql/models",
        "datasources/postgresql/repositories",
        "datasources/redis/repositories",
        "datasources/redis/scripts.py",
    ):
        assert (api / new).exists(), new
    forbidden = {"fastapi", "sqlalchemy", "redis", "aio_pika", "httpx", "pydantic"}
    for directory in (api / "types/dataclasses", api / "types/enums"):
        for path in directory.rglob("*.py"):
            # Resource containers, application wiring and secret wrappers are infrastructure types.
            if path.name not in {"resources.py", "credentials.py", "application.py"}:
                assert not imports(path) & forbidden, path
    for path in (api / "datasources/redis").rglob("*.py"):
        assert "sqlalchemy" not in imports(path), path


def test_provider_does_not_import_api() -> None:
    for path in (ROOT / "services/providers").rglob("*.py"):
        assert "ai_api" not in imports(path), path


def test_provider_sdk_has_no_service_dependencies() -> None:
    for path in (ROOT / "services/providers/common").glob("*.py"):
        assert not imports(path) & {"ai_api", "mock_upstream"}, path


def test_production_dataclasses_protocols_and_state_locations() -> None:
    roots = [ROOT / "services/api/src", ROOT / "libs", ROOT / "services/providers"]
    for root in roots:
        for path in root.rglob("*.py"):
            if "build" in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ClassDef):
                    if any(
                        (
                            isinstance(d, ast.Call)
                            and isinstance(d.func, ast.Name)
                            and d.func.id == "dataclass"
                        )
                        or (isinstance(d, ast.Name) and d.id == "dataclass")
                        for d in node.decorator_list
                    ):
                        assert "types" in path.parts and "dataclasses" in path.parts, path
                    if any(
                        isinstance(b, ast.Name)
                        and b.id == "Protocol"
                        or isinstance(b, ast.Subscript)
                        and isinstance(b.value, ast.Name)
                        and b.value.id == "Protocol"
                        for b in node.bases
                    ):
                        assert "types" in path.parts and (
                            "protocols" in path.parts or path.stem == "protocols"
                        ), path
    api = ROOT / "services/api/src"
    assert not (api / "models").exists() and not (api / "repositories").exists()
    for path in api.rglob("*.py"):
        if path.parent.name not in {"middleware", "handlers"}:
            assert ".state." not in path.read_text(), path


def test_api_types_errors_and_route_layout() -> None:
    api = ROOT / "services/api/src"
    for path in api.rglob("*.py"):
        if path.name == "__init__.py":
            assert not any(
                isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                for n in ast.parse(path.read_text()).body
            ), path
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.ClassDef):
                continue
            bases = {b.id for b in node.bases if isinstance(b, ast.Name)}
            if "StrEnum" in bases:
                assert "enums" in path.parts, path
            if any(b == "Exception" or b.endswith("Error") for b in bases):
                assert "errors" in path.parts, path
    for path in (api / "routes").iterdir():
        if path.is_dir() and not path.name.startswith("_"):
            assert all((path / f).is_file() for f in ("router.py", "dto.py", "dependencies.py")), (
                path
            )
