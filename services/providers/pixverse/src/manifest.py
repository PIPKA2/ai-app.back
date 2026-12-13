from importlib.resources import files

from ai_types.dtos.v1.manifest import ProviderManifest


def load_manifest() -> ProviderManifest:
    return ProviderManifest.model_validate_json(
        files(__package__).joinpath("manifest.json").read_text(encoding="utf-8"),
    )
