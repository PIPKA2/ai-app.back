class CredentialBrokerError(Exception):
    """Safe error at the credential delivery boundary."""


class CredentialClaimDenied(CredentialBrokerError):
    pass


class CredentialBrokerUnavailable(CredentialBrokerError):
    pass


class AccountAuthenticationRequired(CredentialBrokerError):
    pass
