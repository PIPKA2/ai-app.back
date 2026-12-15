from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import ClientDisconnect

from ...errors.attempt_claims import InvalidMediaUpload
from ...errors.credential_broker import CredentialBrokerUnavailable
from ...types.dataclasses.credential_broker import CredentialClaim, CredentialGrant
from ...types.enums.credential_broker import CredentialPhase
from .dependencies import (
    ClaimServiceDep,
    CredentialBrokerDep,
    IntentServiceDep,
    MediaClaimServiceDep,
    MediaUploadServiceDep,
    PollServiceDep,
    ReceiptServiceDep,
    ServiceIdentityDep,
)
from .dto import (
    ClaimRequest,
    ClaimResponse,
    MediaClaimRequest,
    MediaClaimResponse,
    MediaStageResponse,
    PollClaimRequest,
    PollClaimResponse,
    PollReceiptRequest,
    PollReceiptResponse,
    SubmitCredentialRequest,
    SubmitCredentialResponse,
    SubmitIntentRequest,
    SubmitIntentResponse,
    SubmitReceiptRequest,
    SubmitReceiptResponse,
)

router = APIRouter(prefix="/internal/v1/attempts", tags=["Generation attempts"])


def _credential_response(grant: CredentialGrant) -> Response:
    key = grant.secrets.api_key
    if key is None:
        raise CredentialBrokerUnavailable()
    # SecretStr remains masked everywhere except this explicitly authorized response.
    return JSONResponse(
        {
            "account_id": str(grant.account_id),
            "credential_version": grant.credential_version,
            "api_key": key.get_secret_value(),
        },
        headers={"Cache-Control": "no-store"},
    )


@router.post("/claim")
async def claim(
    body: ClaimRequest, identity: ServiceIdentityDep, service: ClaimServiceDep, response: Response
) -> ClaimResponse:
    result = await service.accept(
        identity=identity, instance_id=body.instance_id, command=body.command
    )
    response.headers["Cache-Control"] = "no-store"
    return ClaimResponse(disposition=result)


@router.post("/submit-intent")
async def submit_intent(
    body: SubmitIntentRequest,
    identity: ServiceIdentityDep,
    service: IntentServiceDep,
    response: Response,
) -> SubmitIntentResponse:
    result = await service.begin(identity=identity, request=body)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/submit-credentials", response_model=SubmitCredentialResponse)
async def submit_credentials(
    body: SubmitCredentialRequest, identity: ServiceIdentityDep, broker: CredentialBrokerDep
) -> Response:
    grant = await broker.issue(
        identity=identity,
        claim=CredentialClaim(
            attempt_id=body.attempt_id,
            instance_id=body.instance_id,
            fence=body.fence,
            phase=CredentialPhase.SUBMIT,
        ),
    )
    return _credential_response(grant)


@router.post("/submit-receipt")
async def submit_receipt(
    body: SubmitReceiptRequest,
    identity: ServiceIdentityDep,
    service: ReceiptServiceDep,
    response: Response,
) -> SubmitReceiptResponse:
    result = await service.record(identity=identity, request=body)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/poll-claim")
async def poll_claim(
    body: PollClaimRequest,
    identity: ServiceIdentityDep,
    service: PollServiceDep,
    response: Response,
) -> PollClaimResponse:
    result = await service.claim(identity=identity, request=body)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/poll-credentials", response_model=SubmitCredentialResponse)
async def poll_credentials(
    body: SubmitCredentialRequest, identity: ServiceIdentityDep, broker: CredentialBrokerDep
) -> Response:
    grant = await broker.issue(
        identity=identity,
        claim=CredentialClaim(
            attempt_id=body.attempt_id,
            instance_id=body.instance_id,
            fence=body.fence,
            phase=CredentialPhase.POLL,
        ),
    )
    return _credential_response(grant)


@router.post("/poll-receipt")
async def poll_receipt(
    body: PollReceiptRequest,
    identity: ServiceIdentityDep,
    service: PollServiceDep,
    response: Response,
) -> PollReceiptResponse:
    result = await service.record(identity=identity, request=body)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/media-claim")
async def media_claim(
    body: MediaClaimRequest,
    identity: ServiceIdentityDep,
    service: MediaClaimServiceDep,
    response: Response,
) -> MediaClaimResponse:
    result = await service.claim(identity=identity, request=body)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/media-credentials", response_model=SubmitCredentialResponse)
async def media_credentials(
    body: SubmitCredentialRequest, identity: ServiceIdentityDep, broker: CredentialBrokerDep
) -> Response:
    grant = await broker.issue(
        identity=identity,
        claim=CredentialClaim(
            attempt_id=body.attempt_id,
            instance_id=body.instance_id,
            fence=body.fence,
            phase=CredentialPhase.MEDIA,
        ),
    )
    return _credential_response(grant)


@router.post(
    "/media-stage",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "image/png": {"schema": {"type": "string", "format": "binary"}},
                "video/mp4": {"schema": {"type": "string", "format": "binary"}},
            },
        }
    },
)
async def media_stage(
    request: Request,
    response: Response,
    identity: ServiceIdentityDep,
    service: MediaUploadServiceDep,
    generation_id: UUID,
    attempt_id: UUID,
    instance_id: UUID,
    fence: Annotated[int, Query(ge=1, le=2**63 - 1)],
) -> MediaStageResponse:
    headers = request.headers
    required = ("content-length", "content-type", "x-media-lengths")
    if (
        any(len(headers.getlist(name)) != 1 for name in required)
        or "transfer-encoding" in headers
        or headers.get("content-encoding", "identity") != "identity"
    ):
        raise InvalidMediaUpload()
    lengths = service.lengths(
        declared=headers["x-media-lengths"], content_length=headers["content-length"]
    )
    binding = SubmitIntentRequest(
        generation_id=generation_id, attempt_id=attempt_id, instance_id=instance_id, fence=fence
    )
    try:
        recorded = await service.upload(
            identity=identity,
            request=binding,
            lengths=lengths,
            content_type=headers["content-type"],
            stream=request.stream(),
        )
    except ClientDisconnect:
        raise InvalidMediaUpload() from None
    response.headers["Cache-Control"] = "no-store"
    return MediaStageResponse(recorded=recorded)
