import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from ai_provider_sdk.types.dtos import PollResult, SubmitResult

from . import queries
from .types import MockSubmit


class JobStore:
    """Persistent test store, independent of adapter/worker lifetime."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute(queries.CREATE_JOBS)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def submit(self, *, account: str, key: str, body: MockSubmit) -> SubmitResult:
        digest = hashlib.sha256(
            json.dumps(
                body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()
        with closing(self._connect()) as db, db:
            db.execute(queries.BEGIN_WRITE)
            row = db.execute(queries.JOB_BY_IDEMPOTENCY_KEY, (account, key)).fetchone()
            if row is not None:
                if row["digest"] != digest:
                    raise ValueError("Idempotency conflict")
                return SubmitResult(external_task_id=row["id"], state="processing")
            job_id = str(uuid4())
            db.execute(
                queries.INSERT_JOB, (job_id, account, key, digest, body.operation, "processing")
            )
            return SubmitResult(external_task_id=job_id, state="processing")

    def poll(self, *, account: str, job_id: str, cancel: bool = False) -> PollResult | None:
        with closing(self._connect()) as db, db:
            db.execute(queries.BEGIN_WRITE)
            row = db.execute(queries.JOB_BY_ID, (account, job_id)).fetchone()
            if row is None:
                return None
            state, polls = row["state"], row["polls"]
            if state == "processing":
                polls += 1
                state = "cancelled" if cancel else ("succeeded" if polls >= 3 else "processing")
                db.execute(queries.UPDATE_JOB_STATE, (state, polls, job_id))
            refs = (f"/v1/jobs/{job_id}/result",) if state == "succeeded" else ()
            return PollResult(state=state, result_refs=refs)

    def media_type(self, *, account: str, job_id: str) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute(queries.JOB_MEDIA_OPERATION, (account, job_id)).fetchone()
            if row is None:
                return None
            return "image/png" if row["operation"] == "text-to-image" else "video/mp4"
