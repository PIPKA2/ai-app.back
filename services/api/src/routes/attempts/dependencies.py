from typing import Annotated, cast

from fastapi import Depends

from ...datasources.postgresql.repositories.attempt_claims import AttemptClaimRepository
from ...datasources.postgresql.repositories.credential_broker import PostgreSQLCredentialClaims
from ...datasources.postgresql.repositories.media import PostgreSQLMediaClaims
from ...datasources.postgresql.repositories.polling import PostgreSQLPolling
from ...datasources.postgresql.repositories.submit_intents import PostgreSQLSubmitIntents
from ...datasources.postgresql.repositories.submit_receipts import PostgreSQLSubmitReceipts
from ...datasources.redis.repositories.registry import RedisInstanceRegistry
from ...dependencies.resources import ResourcesDep
from ...errors.attempt_claims import AttemptClaimUnavailable
from ...services.attempt_claims import (
    AttemptClaimService,
    SubmitIntentService,
    SubmitReceiptService,
)
from ...services.credential_broker import CredentialBroker
from ...services.credentials import CredentialCipher
from ...services.media import MediaClaimService
from ...services.media_upload import MediaUploadService
from ...services.polling import PollService
from ...types.protocols.registry import RegistryRedis
from ..service_auth.dependencies import ServiceIdentityDep


def get_claim_service(resources: ResourcesDep) -> AttemptClaimService:
    return AttemptClaimService(
        repository=AttemptClaimRepository(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


def get_intent_service(resources: ResourcesDep) -> SubmitIntentService:
    return SubmitIntentService(
        repository=PostgreSQLSubmitIntents(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


ClaimServiceDep = Annotated[AttemptClaimService, Depends(get_claim_service)]
IntentServiceDep = Annotated[SubmitIntentService, Depends(get_intent_service)]


def get_receipt_service(resources: ResourcesDep) -> SubmitReceiptService:
    return SubmitReceiptService(
        repository=PostgreSQLSubmitReceipts(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


def get_credential_broker(resources: ResourcesDep) -> CredentialBroker:
    cipher = CredentialCipher(keys=resources.credential_keys) if resources.credential_keys else None
    return CredentialBroker(
        claims=PostgreSQLCredentialClaims(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
        cipher=cipher,
    )


ReceiptServiceDep = Annotated[SubmitReceiptService, Depends(get_receipt_service)]
CredentialBrokerDep = Annotated[CredentialBroker, Depends(get_credential_broker)]


def get_poll_service(resources: ResourcesDep) -> PollService:
    return PollService(
        repository=PostgreSQLPolling(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


PollServiceDep = Annotated[PollService, Depends(get_poll_service)]


def get_media_service(resources: ResourcesDep) -> MediaClaimService:
    return MediaClaimService(
        repository=PostgreSQLMediaClaims(sessions=resources.sessions),
        leases=RedisInstanceRegistry(redis_runtime=cast(RegistryRedis, resources.redis_runtime)),
    )


MediaClaimServiceDep = Annotated[MediaClaimService, Depends(get_media_service)]

__all__ = [
    "MediaClaimServiceDep",
    "PollServiceDep",
    "ClaimServiceDep",
    "IntentServiceDep",
    "ReceiptServiceDep",
    "CredentialBrokerDep",
    "ServiceIdentityDep",
]


def get_media_upload_service(resources: ResourcesDep) -> MediaUploadService:
    if resources.media_upload is None:
        raise AttemptClaimUnavailable()
    return resources.media_upload


MediaUploadServiceDep = Annotated[MediaUploadService, Depends(get_media_upload_service)]
