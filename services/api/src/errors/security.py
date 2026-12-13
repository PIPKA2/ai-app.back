class CredentialError(Exception):
    """Sanitized credential operation error."""


class CredentialIntegrityError(CredentialError):
    pass
