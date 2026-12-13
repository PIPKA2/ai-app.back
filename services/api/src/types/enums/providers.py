from enum import StrEnum


class ProviderAccountStatus(StrEnum):
    PENDING = 'pending'
    ACTIVE = 'active'
    DISABLED = 'disabled'
    INVALID = 'invalid'
    DRAINING = 'draining'


class ProviderAuthType(StrEnum):
    PASSWORD = 'password'
    API_KEY = 'api_key'
    CLIENT_CREDENTIALS = 'client_credentials'
