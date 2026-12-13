class IdentityError(Exception):
    pass


class InvalidCredentials(IdentityError):
    pass


class InvalidSession(IdentityError):
    pass


class IdentityConflict(IdentityError):
    pass


class AuthUnavailable(IdentityError):
    pass


class RateLimited(IdentityError):
    pass
