class ProviderAccountError(Exception):
    pass


class ProviderAccountNotFound(ProviderAccountError):
    pass


class ProviderAccountConflict(ProviderAccountError):
    pass


class InvalidProviderAccount(ProviderAccountError):
    pass


class ProviderAccountUnavailable(ProviderAccountError):
    pass
