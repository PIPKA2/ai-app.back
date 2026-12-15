import base64
import os
from importlib.resources import files
from pathlib import Path
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

import uvicorn
from ai_provider_sdk.types.dtos import AccountResult, PollResult, SubmitResult
from fastapi import Depends, FastAPI, Header, HTTPException, Response

from .store import JobStore
from .types import MockSubmit


def create_app(*, store_path: Path | None = None, test_key: str | None = None) -> FastAPI:
    # Only exposed by the test profile. No production secrets or fault-injection routes.
    store = JobStore(
        path=store_path or Path(os.environ.get("MOCK_JOB_DB", "/tmp/mock-jobs.sqlite3"))
    )
    expected_key = test_key or os.environ.get("MOCK_API_KEY")
    if not expected_key:
        raise RuntimeError("MOCK_API_KEY is required for test upstream")
    app = FastAPI(title="Test-only mock upstream", version="0.1.0")

    def account(
        x_mock_account: Annotated[UUID, Header()], x_mock_key: Annotated[str, Header()]
    ) -> str:
        if not compare_digest(x_mock_key.encode(), expected_key.encode()):
            raise HTTPException(401, "Unauthorized")
        return str(x_mock_account)

    @app.get("/health/live")
    async def live() -> dict[str, str]:
        return {"status": "alive", "service": "mock-upstream"}

    @app.post("/v1/jobs", status_code=202)
    def submit(
        body: MockSubmit,
        owner: Annotated[str, Depends(account)],
        idempotency_key: Annotated[str, Header(min_length=1, max_length=128)],
    ) -> SubmitResult:
        if body.external_model_id != f"mock-{body.operation}":
            raise HTTPException(422, "Unsupported model")
        try:
            return store.submit(account=owner, key=idempotency_key, body=body)
        except ValueError:
            raise HTTPException(409, "Idempotency conflict") from None

    @app.get("/v1/jobs/{job_id}")
    def poll(job_id: UUID, owner: Annotated[str, Depends(account)]) -> PollResult:
        result = store.poll(account=owner, job_id=str(job_id))
        if result is None:
            raise HTTPException(404, "Job not found")
        return result

    @app.post("/v1/jobs/{job_id}/cancel")
    def cancel(job_id: UUID, owner: Annotated[str, Depends(account)]) -> PollResult:
        result = store.poll(account=owner, job_id=str(job_id), cancel=True)
        if result is None:
            raise HTTPException(404, "Job not found")
        return result

    @app.get("/v1/account")
    def balance(owner: Annotated[str, Depends(account)]) -> AccountResult:
        return AccountResult(available=True, balance=100_000, unit="MOCK_CREDIT")

    @app.get("/v1/jobs/{job_id}/result")
    def result(job_id: UUID, owner: Annotated[str, Depends(account)]) -> Response:
        mime = store.media_type(account=owner, job_id=str(job_id))
        if mime is None:
            raise HTTPException(404, "Result not found")
        fixture = "image.b64" if mime == "image/png" else "video.b64"
        return Response(
            base64.b64decode(files("mock_upstream").joinpath(fixture).read_text()), media_type=mime
        )

    return app


def main() -> None:
    uvicorn.run("mock_upstream.app:create_app", factory=True, host="0.0.0.0", port=8000)
