from enum import StrEnum
from importlib.resources import files

from ai_provider_sdk.endpoints import EndpointRegistry


class PixverseEndpoint(StrEnum):
    """Local symbolic keys; HTTP methods and URIs live in endpoints.json."""

    AUTH = "auth"
    TEXT = "text"
    IMAGE = "image"
    UPLOAD_IMAGE = "upload_image"
    UPLOAD_VIDEO = "upload_video"
    LAST_FRAME = "last_frame"
    UPLOAD_TOKEN = "upload_token"
    STATUS = "status"
    TOKEN = "token"
    RESTYLE = "restyle"
    RESTYLE_TEMPLATE = "restyle_template"
    TEMPLATES = "templates"
    EXTEND = "extend"
    TRANSITION = "transition"


def load_endpoints() -> EndpointRegistry[PixverseEndpoint]:
    return EndpointRegistry.from_json(
        files(__package__).joinpath("endpoints.json").read_text(encoding="utf-8"),
        key_type=PixverseEndpoint,
    )
