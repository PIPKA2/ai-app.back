class RequestError(Exception):
    """Safe transport error; remote outcome may be unknown."""


class ResponseError(Exception):
    def __init__(self, *, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"Upstream HTTP status {status_code}")
