class RegistryError(Exception):
    pass


class RegistryConflict(RegistryError):
    pass


class RegistryUnavailable(RegistryError):
    pass


class RegistryPermissionDenied(RegistryError):
    pass


class RegistryLeaseExpired(RegistryError):
    pass


class InvalidManifest(RegistryError):
    pass
