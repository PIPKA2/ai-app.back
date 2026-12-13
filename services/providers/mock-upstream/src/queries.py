"""SQLite statements for the test-only persistent job store."""

CREATE_JOBS = """CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, account TEXT NOT NULL, idem TEXT NOT NULL,
                digest TEXT NOT NULL, operation TEXT NOT NULL, state TEXT NOT NULL,
                polls INTEGER NOT NULL DEFAULT 0, UNIQUE(account, idem))"""

BEGIN_WRITE = "BEGIN IMMEDIATE"

JOB_BY_IDEMPOTENCY_KEY = "SELECT * FROM jobs WHERE account=? AND idem=?"

INSERT_JOB = "INSERT INTO jobs(id,account,idem,digest,operation,state) VALUES(?,?,?,?,?,?)"

JOB_BY_ID = "SELECT * FROM jobs WHERE account=? AND id=?"

UPDATE_JOB_STATE = "UPDATE jobs SET state=?, polls=? WHERE id=?"

JOB_MEDIA_OPERATION = "SELECT operation FROM jobs WHERE account=? AND id=? AND state='succeeded'"
