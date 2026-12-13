class ServiceAuthError(Exception):
    pass


class InvalidServiceCredentials(ServiceAuthError):
    pass


class InvalidServiceSession(ServiceAuthError):
    pass


class ServiceAuthUnavailable(ServiceAuthError):
    pass


class ServiceRateLimited(ServiceAuthError):
    pass


class ServiceIdentityConflict(ServiceAuthError):
    pass


class ServiceIdentityNotFound(ServiceAuthError):
    pass
