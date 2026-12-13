import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from ai_provider_sdk.types.dtos import PollResult, SubmitResult

from .types import MockSubmit


class JobStore:
    """Persistent test store, independent of adapter/worker lifetime."""

    def __init__(self, *, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, account TEXT NOT NULL, idem TEXT NOT NULL,
                digest TEXT NOT NULL, operation TEXT NOT NULL, state TEXT NOT NULL,
                polls INTEGER NOT NULL DEFAULT 0, UNIQUE(account, idem))""")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def submit(self, *, account: str, key: str, body: MockSubmit) -> SubmitResult:
        digest = hashlib.sha256(body.model_dump_json().encode()).hexdigest()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE account=? AND idem=?", (account, key)).fetchone()
            if row is not None:
                if row["digest"] != digest:
                    raise ValueError("Idempotency conflict")
                return SubmitResult(external_task_id=row["id"], state="processing")
            job_id = str(uuid4())
            db.execute("INSERT INTO jobs(id,account,idem,digest,operation,state) VALUES(?,?,?,?,?,?)",
                       (job_id, account, key, digest, body.operation, "processing"))
            return SubmitResult(external_task_id=job_id, state="processing")

    def poll(self, *, account: str, job_id: str, cancel: bool = False) -> PollResult | None:
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM jobs WHERE account=? AND id=?", (account, job_id)).fetchone()
            if row is None:
                return None
            state, polls = row["state"], row["polls"]
            if state == "processing":
                polls += 1
                state = "cancelled" if cancel else ("succeeded" if polls >= 3 else "processing")
                db.execute("UPDATE jobs SET state=?, polls=? WHERE id=?", (state, polls, job_id))
            refs = (f"/v1/jobs/{job_id}/result",) if state == "succeeded" else ()
            return PollResult(state=state, result_refs=refs)

    def media_type(self, *, account: str, job_id: str) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT operation FROM jobs WHERE account=? AND id=? AND state='succeeded'",
                             (account, job_id)).fetchone()
            if row is None:
                return None
            return "image/png" if row["operation"] == "text-to-image" else "video/mp4"
