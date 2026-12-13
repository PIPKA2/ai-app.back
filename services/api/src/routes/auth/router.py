from fastapi import (
    APIRouter,
    Request,
    Response,
    status,
)

from .dependencies import (
    CurrentUserDep,
    IdentityServiceDep,
)
from .dto import (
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
async def me(user: CurrentUserDep, response: Response) -> UserResponse:
    _no_store(response)
    return UserResponse.from_domain(user.user)
