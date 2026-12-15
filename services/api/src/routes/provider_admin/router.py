from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response

from ...config.constants import PROVIDER_ACCOUNT_MAX_PAGE_SIZE
from .dependencies import AdminDep, ProviderAdminDep
from .dto import (
    AccountResponse,
    AccountsResponse,
    AccountStatusRequest,
    CreateAccountRequest,
    CredentialMetadataPage,
    CredentialMetadataResponse,
    CredentialRequest,
    CredentialVersionResponse,
    ImportAccountsRequest,
    ImportAccountsResponse,
    ImportRowResponse,
    ModelAccessRequest,
)

router = APIRouter(prefix="/admin/v1", tags=["Admin provider accounts"])
ProviderSlug = Annotated[str, Path(pattern=r"^[a-z0-9][a-z0-9_-]{0,62}$")]


@router.post("/providers/{provider}/accounts", status_code=201)
async def create_account(
    provider: ProviderSlug,
    body: CreateAccountRequest,
    actor: AdminDep,
    service: ProviderAdminDep,
    response: Response,
) -> AccountResponse:
    value = await service.create(
        actor=actor,
        provider=provider,
        label=body.label,
        max_concurrent_tasks=body.max_concurrent_tasks,
        auth_type=body.credential.auth_type,
        secrets=body.credential.secrets(),
    )
    response.headers["Cache-Control"] = "no-store"
    return AccountResponse.from_snapshot(value)


@router.post("/providers/{provider}/accounts/import")
async def import_accounts(
    provider: ProviderSlug,
    body: ImportAccountsRequest,
    actor: AdminDep,
    service: ProviderAdminDep,
    response: Response,
) -> ImportAccountsResponse:
    results = await service.import_accounts(
        actor=actor, provider=provider, items=body.to_items(), dry_run=body.dry_run
    )
    response.headers["Cache-Control"] = "no-store"
    return ImportAccountsResponse(
        dry_run=body.dry_run,
        items=tuple(
            ImportRowResponse(index=row.index, status=row.status, account_id=row.account_id)
            for row in results
        ),
    )


@router.get("/providers/{provider}/accounts")
async def list_accounts(
    provider: ProviderSlug,
    actor: AdminDep,
    service: ProviderAdminDep,
    response: Response,
    after: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=PROVIDER_ACCOUNT_MAX_PAGE_SIZE)] = 50,
) -> AccountsResponse:
    values = await service.list_accounts(actor=actor, provider=provider, after=after, limit=limit)
    response.headers["Cache-Control"] = "no-store"
    return AccountsResponse(
        items=tuple(AccountResponse.from_snapshot(value) for value in values),
        next_after=values[-1].id if len(values) == limit else None,
    )


@router.post("/provider-accounts/{account_id}/credentials/rotate")
async def rotate(
    account_id: UUID,
    body: CredentialRequest,
    actor: AdminDep,
    service: ProviderAdminDep,
    response: Response,
) -> CredentialVersionResponse:
    version = await service.rotate(
        actor=actor, account_id=account_id, auth_type=body.auth_type, secrets=body.secrets()
    )
    response.headers["Cache-Control"] = "no-store"
    return CredentialVersionResponse(version=version)


@router.patch("/provider-accounts/{account_id}/status", status_code=204, response_class=Response)
async def set_status(
    account_id: UUID, body: AccountStatusRequest, actor: AdminDep, service: ProviderAdminDep
) -> Response:
    await service.set_status(actor=actor, account_id=account_id, status=body.status)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.put(
    "/provider-accounts/{account_id}/models/{provider_model_id}",
    status_code=204,
    response_class=Response,
)
async def set_model_access(
    account_id: UUID,
    provider_model_id: UUID,
    body: ModelAccessRequest,
    actor: AdminDep,
    service: ProviderAdminDep,
) -> Response:
    await service.set_model_access(
        actor=actor,
        account_id=account_id,
        provider_model_id=provider_model_id,
        enabled=body.enabled,
    )
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@router.get("/provider-accounts/{account_id}/credentials")
async def credentials(
    account_id: UUID,
    actor: AdminDep,
    service: ProviderAdminDep,
    response: Response,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=PROVIDER_ACCOUNT_MAX_PAGE_SIZE)] = 50,
) -> CredentialMetadataPage:
    values = await service.credentials(
        actor=actor, account_id=account_id, before=before, limit=limit
    )
    response.headers["Cache-Control"] = "no-store"
    return CredentialMetadataPage(
        items=tuple(
            CredentialMetadataResponse(
                id=item.id, version=item.version, auth_type=item.auth_type,
                status=item.status, created_at=item.created_at, expires_at=item.expires_at,
            )
            for item in values
        ),
        next_before=values[-1].version if len(values) == limit else None,
    )


@router.post(
    "/provider-accounts/{account_id}/credentials/{credential_id}/revoke",
    status_code=204,
    response_class=Response,
)
async def revoke(
    account_id: UUID, credential_id: UUID, actor: AdminDep, service: ProviderAdminDep
) -> Response:
    await service.revoke(actor=actor, account_id=account_id, credential_id=credential_id)
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
