from enum import StrEnum


class PixverseEndpoint(StrEnum):
    """Relative paths of the documented PixVerse Platform API v2.

    Paths from the legacy creative_platform client are not runtime endpoints.
    The enum alone does not enable any provider capability.
    """

    TEXT = "/openapi/v2/video/text/generate"
    IMAGE = "/openapi/v2/video/img/generate"
    UPLOAD_IMAGE = "/openapi/v2/image/upload"
    UPLOAD_VIDEO = "/openapi/v2/media/upload"
    STATUS = "/openapi/v2/video/result/{video_id}"
    BALANCE = "/openapi/v2/account/balance"
    RESTYLE = "/openapi/v2/video/restyle/generate"
    RESTYLE_TEMPLATE = "/openapi/v2/video/restyle/list"
    TEMPLATES = "/openapi/v2/video/effects/templates/list"
    EXTEND = "/openapi/v2/video/extend/generate"
    TRANSITION = "/openapi/v2/video/transition/generate"
    MULTI_TRANSITION = "/openapi/v2/video/multi_transition/generate"
