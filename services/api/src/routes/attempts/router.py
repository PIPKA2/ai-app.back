from fastapi import APIRouter, Response

from .dependencies import ClaimServiceDep, IntentServiceDep, ServiceIdentityDep
from .dto import ClaimRequest, ClaimResponse, SubmitIntentRequest, SubmitIntentResponse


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
