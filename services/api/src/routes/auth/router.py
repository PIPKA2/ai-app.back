from uuid import UUID

from fastapi import (
    APIRouter,
    Request,
    Response,
    status,
)

from .dependencies import (
    APIKeyServiceDep,
    CurrentUserDep,
    ProfileDep,
    IdentityServiceDep,
)
from .dto import (
    APIKeyRequest,
    APIKeyResponse,
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)


router = APIRouter(prefix="/v1", tags=["Identity"])


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, request: Request, service: IdentityServiceDep) -> UserResponse:
    user = await service.register(email=str(body.email), password=body.password.get_secret_value(),
                                  ip=_ip(request))
    return UserResponse.from_domain(user)


@router.post("/auth/login")
async def login(body: LoginRequest, request: Request, response: Response,
                service: IdentityServiceDep) -> TokenResponse:
    pair = await service.login(email=str(body.email), password=body.password.get_secret_value(),
                               ip=_ip(request))
    _no_store(response)
    return TokenResponse.from_pair(pair)


@router.post("/auth/refresh")
async def refresh(body: RefreshRequest, request: Request, response: Response,
                  service: IdentityServiceDep) -> TokenResponse:
    pair = await service.refresh(token=body.refresh_token.get_secret_value(), ip=_ip(request))
    _no_store(response)
    return TokenResponse.from_pair(pair)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
async def logout(user: CurrentUserDep, service: IdentityServiceDep) -> Response:
    await service.logout(user)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/me")
async def me(user: ProfileDep, response: Response) -> UserResponse:
    _no_store(response)
    return UserResponse.from_domain(user.user)


@router.post("/me/api-keys", status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: APIKeyRequest, response: Response, user: CurrentUserDep, service: APIKeyServiceDep,
) -> APIKeyResponse:
    issued = await service.issue(actor=user, scopes=frozenset(body.scopes),
                                 expires_in_days=body.expires_in_days)
    _no_store(response)
    return APIKeyResponse.from_issued(issued)


@router.delete("/me/api-keys/{key_id}", status_code=204, response_class=Response)
async def revoke_api_key(key_id: UUID, user: CurrentUserDep, service: APIKeyServiceDep) -> Response:
    await service.revoke(actor=user, key_id=key_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
