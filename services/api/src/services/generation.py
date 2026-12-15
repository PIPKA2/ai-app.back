import hashlib
import json
import math
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from ..config.constants import (
    GENERATION_DEADLINE_SECONDS,
    GENERATION_MAX_PAGE_SIZE,
    GENERATION_MAX_PARAMETERS,
    GENERATION_MAX_PAYLOAD_BYTES,
    GENERATION_MAX_PROMPT_LENGTH,
    GENERATION_TEXT_OPERATIONS,
    MAX_CREDIT_BALANCE,
    MAX_IDEMPOTENCY_KEY_LENGTH,
    REGISTRY_SCHEMA_MAX_NODES,
)
from ..errors.generation import (
    GenerationConflict,
    GenerationUnavailable,
    InvalidGeneration,
    QuoteChanged,
)
from ..errors.identity import PermissionDenied, ResourceNotFound
from ..errors.registry import RegistryError
from ..types.dataclasses.generation import (
    CatalogRoute,
    GenerationCursor,
    GenerationQuote,
    GenerationRecord,
    GenerationRequest,
)
from ..types.dataclasses.registry import ServiceIdentity
from ..types.enums.generation import GenerationStatus
from ..types.protocols.registry import InstanceRegistry, RegistryCatalog
from ..types.protocols.uow import UnitOfWorkProtocol
from .billing import WalletService


class GenerationService:
    def __init__(
        self,
        *,
        uow: UnitOfWorkProtocol,
        registry: InstanceRegistry,
        registry_catalog: RegistryCatalog,
    ) -> None:
        self._uow = uow
        self._registry = registry
        self._registry_catalog = registry_catalog

    @staticmethod
    def _normalize(request: GenerationRequest) -> GenerationRequest:
        payload = request.payload
        prompt = payload.get("prompt")
        if (
            request.operation not in GENERATION_TEXT_OPERATIONS
            or not isinstance(prompt, str)
            or not prompt.strip()
            or len(prompt) > GENERATION_MAX_PROMPT_LENGTH
            or len(payload) > GENERATION_MAX_PARAMETERS + 1
        ):
            raise InvalidGeneration()
        # The first admission contract is text + flat scalar parameters only.
        # Do not accept remote references or assets before the ownership flow exists.
        for key, value in payload.items():
            if (
                not isinstance(key, str)
                or not 1 <= len(key) <= 64
                or key in {"input_ref", "input_url", "asset_id", "asset_ids", "url"}
                or type(value) not in (str, int, float, bool, type(None))
                or (type(value) is float and not math.isfinite(value))
                or (
                    isinstance(value, str)
                    and ("\x00" in value or any(0xD800 <= ord(c) <= 0xDFFF for c in value))
                )
            ):
                raise InvalidGeneration()
        try:
            if (
                len(
                    json.dumps(payload, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()
                )
                > GENERATION_MAX_PAYLOAD_BYTES
            ):
                raise InvalidGeneration()
        except (ValueError, TypeError, OverflowError):
            raise InvalidGeneration() from None
        return replace(
            request,
            provider=None if request.provider == "auto" else request.provider,
            payload=dict(payload),
        )

    @staticmethod
    def _hash(request: GenerationRequest, *, rule_id: UUID, credits: int) -> bytes:
        canonical = json.dumps(
            {
                "model": request.model,
                "operation": request.operation,
                "provider": request.provider,
                "payload": request.payload,
                "price_rule_id": str(rule_id),
                "credits": credits,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        return hashlib.sha256(canonical.encode()).digest()

    @staticmethod
    def _supported_schema(route: CatalogRoute) -> bool:
        # Allow a conservative, bounded flat-object schema subset. No references,
        # regex, combinators, nested objects or schema-defined URL fetches.
        schema = route.input_schema
        properties = schema.get("properties")
        if (
            schema.get("type") != "object"
            or schema.get("additionalProperties") is not False
            or not isinstance(properties, dict)
            or "prompt" not in properties
            or len(properties) > GENERATION_MAX_PARAMETERS + 1
            or set(schema)
            - {
                "type",
                "properties",
                "required",
                "additionalProperties",
                "title",
                "description",
                "minProperties",
                "maxProperties",
            }
        ):
            return False
        allowed = {
            "type",
            "enum",
            "const",
            "minimum",
            "maximum",
            "exclusiveMinimum",
            "exclusiveMaximum",
            "minLength",
            "maxLength",
            "multipleOf",
            "default",
            "title",
            "description",
        }
        for spec in properties.values():
            if (
                not isinstance(spec, dict)
                or set(spec) - allowed
                or spec.get("type") not in ("string", "number", "integer", "boolean", "null")
            ):
                return False
        stack: list[object] = [schema]
        nodes = 0
        while stack:
            value = stack.pop()
            nodes += 1
            if nodes > REGISTRY_SCHEMA_MAX_NODES:
                return False
            if isinstance(value, dict):
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
        try:
            Draft202012Validator.check_schema(schema)
            return True
        except (SchemaError, ValueError, TypeError, ArithmeticError, RecursionError):
            return False

    @classmethod
    def _matches_schema(cls, route: CatalogRoute, payload: dict[str, object]) -> bool:
        if not cls._supported_schema(route):
            return False
        try:
            return bool(Draft202012Validator(route.input_schema).is_valid(payload))
        except (ValueError, TypeError, ArithmeticError, RecursionError):
            return False

    @classmethod
    def _quote(cls, rows: tuple[CatalogRoute, ...], request: GenerationRequest) -> GenerationQuote:
        if not rows:
            raise InvalidGeneration()
        # Overlapping price rules are an administrative configuration error,
        # not permission to silently choose the cheapest or latest rule.
        first = rows[0]
        if any(
            r.price_rule_id != first.price_rule_id
            or r.pricing != first.pricing
            or r.price_version != first.price_version
            for r in rows
        ):
            raise GenerationUnavailable()
        credits = first.pricing.get("credits")
        if (
            set(first.pricing) != {"credits"}
            or type(credits) is not int
            or not 0 <= credits <= MAX_CREDIT_BALANCE
        ):
            raise GenerationUnavailable()
        routes = tuple(r for r in rows if cls._matches_schema(r, request.payload))
        if not routes:
            raise InvalidGeneration()
        return GenerationQuote(
            price_rule_id=first.price_rule_id,
            price_version=first.price_version,
            credits=credits,
            valid_until=first.valid_until,
            routes=routes,
        )

    async def _read_quote(self, request: GenerationRequest) -> GenerationQuote:
        async with self._uow.open() as tx:
            rows = await tx.generations.catalog(
                at=datetime.now(UTC),
                model=request.model,
                operation=request.operation,
                provider=request.provider,
            )
        return self._quote(rows, request)

    async def _live(self, quote: GenerationQuote) -> GenerationQuote:
        ready: dict[tuple[UUID, str], bool] = {}
        for route in quote.routes:
            key = (route.provider_id, route.manifest_digest)
            if key in ready:
                continue
            ready[key] = False
            leases = await self._registry.ready(
                provider=route.provider, manifest_digest=route.manifest_digest
            )
            for lease in leases:
                if await self._registry_catalog.authorize(
                    ServiceIdentity(
                        id=lease.service_id,
                        provider_id=route.provider_id,
                        provider=route.provider,
                        auth_version=lease.auth_version,
                    )
                ):
                    ready[key] = True
                    break
        routes = tuple(r for r in quote.routes if ready[(r.provider_id, r.manifest_digest)])
        if not routes:
            raise GenerationUnavailable()
        return replace(quote, routes=routes)

    async def catalog(self) -> tuple[CatalogRoute, ...]:
        try:
            async with self._uow.open() as tx:
                rows = await tx.generations.catalog(at=datetime.now(UTC))
                # Omit ambiguous or unsupported catalog entries instead of advertising
                # a route that cannot be quoted by the current admission contract.
                grouped: dict[tuple[UUID, str], list[CatalogRoute]] = {}
                for row in rows:
                    grouped.setdefault((row.model_id, row.operation), []).append(row)
                return tuple(
                    r
                    for group in grouped.values()
                    if len({g.price_rule_id for g in group}) == 1
                    for r in group
                    if self._supported_schema(r)
                    and set(r.pricing) == {"credits"}
                    and type(r.pricing["credits"]) is int
                    and 0 <= r.pricing["credits"] <= MAX_CREDIT_BALANCE
                )
        except SQLAlchemyError:
            raise GenerationUnavailable() from None

    async def quote(self, request: GenerationRequest) -> GenerationQuote:
        request = self._normalize(request)
        try:
            return await self._live(await self._read_quote(request))
        except (SQLAlchemyError, RegistryError):
            raise GenerationUnavailable() from None

    @staticmethod
    def _replay(record: GenerationRecord, digest: bytes) -> GenerationRecord:
        if record.request_hash != digest:
            raise GenerationConflict()
        return record

    async def create(
        self,
        *,
        user_id: UUID,
        request: GenerationRequest,
        key: str,
        price_rule_id: UUID,
        credits: int,
    ) -> GenerationRecord:
        request = self._normalize(request)
        if (
            not 1 <= len(key) <= MAX_IDEMPOTENCY_KEY_LENGTH
            or any(not 33 <= ord(c) <= 126 for c in key)
            or type(credits) is not int
            or not 0 <= credits <= MAX_CREDIT_BALANCE
        ):
            raise InvalidGeneration()
        digest = self._hash(request, rule_id=price_rule_id, credits=credits)
        try:
            async with self._uow.open() as tx:
                previous = await tx.generations.by_key(user_id=user_id, key=key)
                if previous is not None:
                    return self._replay(previous, digest)
            quote = await self._read_quote(request)
            if quote.price_rule_id != price_rule_id or quote.credits != credits:
                raise QuoteChanged()
            live = await self._live(quote)  # no Redis/network I/O inside the write transaction
            async with self._uow.open() as tx:
                # User then wallet is consistent with administrative billing.
                user = await tx.users.get(user_id, for_update=True)
                if user is None or user.status != "active":
                    raise PermissionDenied()
                wallet = WalletService(transaction=tx)
                await wallet.lock_wallet(user_id=user_id)
                previous = await tx.generations.by_key(user_id=user_id, key=key)
                if previous is not None:
                    return self._replay(previous, digest)
                now = datetime.now(UTC)
                rows = await tx.generations.catalog(
                    at=now,
                    model=request.model,
                    operation=request.operation,
                    provider=request.provider,
                )
                current = self._quote(rows, request)
                if current.price_rule_id != price_rule_id or current.credits != credits:
                    raise QuoteChanged()
                # Revalidate exact approved route snapshots; admission readiness
                # is a snapshot, not a promise of future worker availability.
                routes = tuple(r for r in current.routes if r in live.routes)
                if not routes:
                    raise GenerationUnavailable()
                current = replace(current, routes=routes)
                await tx.generations.check_limits(user_id=user_id, credits=credits, at=now)
                record = GenerationRecord(
                    id=uuid4(),
                    user_id=user_id,
                    model_id=routes[0].model_id,
                    operation=request.operation,
                    requested_provider_id=routes[0].provider_id if request.provider else None,
                    price_rule_id=price_rule_id,
                    quoted_price=credits,
                    status=GenerationStatus.QUEUED,
                    created_at=now,
                    deadline_at=now + timedelta(seconds=GENERATION_DEADLINE_SECONDS),
                    request_hash=digest,
                )
                await tx.generations.create(record=record, request=request, quote=current, key=key)
                await wallet.reserve(user_id=user_id, generation_id=record.id)
                await tx.generations.created_event(record)
                return record
        except IntegrityError:
            # The uniqueness constraint is the final defense; only return a
            # committed row if the request hash matches. Never retry the writes.
            try:
                async with self._uow.open() as tx:
                    previous = await tx.generations.by_key(user_id=user_id, key=key)
                    if previous is not None:
                        return self._replay(previous, digest)
            except SQLAlchemyError:
                raise GenerationUnavailable() from None
            raise GenerationUnavailable() from None
        except (SQLAlchemyError, RegistryError):
            raise GenerationUnavailable() from None

    async def get(self, *, user_id: UUID, generation_id: UUID) -> GenerationRecord:
        try:
            async with self._uow.open() as tx:
                record = await tx.generations.get(user_id=user_id, generation_id=generation_id)
                if record is None:
                    raise ResourceNotFound()
                return record
        except SQLAlchemyError:
            raise GenerationUnavailable() from None

    async def history(
        self, *, user_id: UUID, cursor: GenerationCursor | None, limit: int
    ) -> tuple[GenerationRecord, ...]:
        if not 1 <= limit <= GENERATION_MAX_PAGE_SIZE or (
            cursor and cursor.created_at.utcoffset() is None
        ):
            raise InvalidGeneration()
        try:
            async with self._uow.open() as tx:
                return await tx.generations.history(user_id=user_id, cursor=cursor, limit=limit + 1)
        except SQLAlchemyError:
            raise GenerationUnavailable() from None
