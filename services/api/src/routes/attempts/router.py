from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse

from ...errors.credential_broker import CredentialBrokerUnavailable
from ...types.dataclasses.credential_broker import CredentialClaim
from ...types.enums.credential_broker import CredentialPhase

from .dependencies import ClaimServiceDep, IntentServiceDep, ServiceIdentityDep, ReceiptServiceDep, CredentialBrokerDep
from .dto import (
    ClaimRequest, ClaimResponse, SubmitIntentRequest, SubmitIntentResponse,
    SubmitCredentialRequest, SubmitCredentialResponse, SubmitReceiptRequest, SubmitReceiptResponse,
)


router = APIRouter(prefix='/internal/v1/attempts', tags=['Generation attempts'])


@router.post('/claim')
async def claim(body: ClaimRequest, identity: ServiceIdentityDep, service: ClaimServiceDep,
                response: Response) -> ClaimResponse:
    result = await service.accept(identity=identity, instance_id=body.instance_id, command=body.command)
    response.headers['Cache-Control'] = 'no-store'
    return ClaimResponse(disposition=result)


@router.post('/submit-intent')
async def submit_intent(body: SubmitIntentRequest, identity: ServiceIdentityDep,
                        service: IntentServiceDep, response: Response) -> SubmitIntentResponse:
    result = await service.begin(identity=identity, request=body)
    response.headers['Cache-Control'] = 'no-store'
    return result


@router.post('/submit-credentials', response_model=SubmitCredentialResponse)
async def submit_credentials(body: SubmitCredentialRequest, identity: ServiceIdentityDep,
                             broker: CredentialBrokerDep) -> Response:
    grant = await broker.issue(identity=identity, claim=CredentialClaim(
        attempt_id=body.attempt_id, instance_id=body.instance_id, fence=body.fence,
        phase=CredentialPhase.SUBMIT))
    key = grant.secrets.api_key
    if key is None:
        raise CredentialBrokerUnavailable()
    # SecretStr remains masked everywhere except this explicitly authorized response.
    return JSONResponse({'account_id': str(grant.account_id), 'credential_version': grant.credential_version,
                         'api_key': key.get_secret_value()}, headers={'Cache-Control': 'no-store'})


@router.post('/submit-receipt')
async def submit_receipt(body: SubmitReceiptRequest, identity: ServiceIdentityDep,
                         service: ReceiptServiceDep, response: Response) -> SubmitReceiptResponse:
    result = await service.record(identity=identity, request=body)
    response.headers['Cache-Control'] = 'no-store'
    return result
