# Validated media staging and receipts (internal core contract)

Stage 12 part 3 introduced the core service; part 7 adds the internal
[media upload transport](media-upload-v1.md). A trusted caller supplies the bytes
from the media acquisition boundary and a verified service identity. It cannot
supply an object key, owner, expected count or operation. The service determines
these from PostgreSQL and the active worker binding. This is not proof of
provider provenance if a worker itself is compromised.

`MediaStagingService.stage(identity, request, outputs)` uses `SubmitIntentRequest`
for the generation, attempt, instance and fence binding and a tuple of `MediaPayload`
for the downloaded bytes. It returns `True` for newly recorded receipts and `False`
for an identical replay while the same claim is still valid. Denials and conflicts
are fail closed. No credentials, media bytes, external URLs or errors are written
into receipt rows.

1. Validate the live Redis lease; lock the generation and attempt in a short PG
   transaction and derive the owner, operation and successful poll result count.
2. Validate the whole batch before any PUT: exact count and operation-specific
   MIME, 64 MiB total, up to 16 files, at most 16,777,216 pixels per image/video
   frame. PNG is verified and decoded by Pillow, animated PNG and incomplete
   PNG containers are rejected. MP4 requires ffprobe metadata, a positive video
   duration <=120 seconds, and successful decoding of the first video stream with
   at least one frame. Audio/other streams are not certified. Each local tool has
   a 20-second timeout. No external track references or network protocols enabled.
3. Conditional S3 PUT at deterministic per-attempt output keys, HEAD with server
   SHA-256, content length and MIME. Equal repeats may reuse an object. No overwrite.
4. Recheck registry lease and lock the generation and attempt again. Check the
   same owner, operation, count, current fence and active reservations. Insert all
   receipt rows in one PG transaction; exact repeats are no-ops, conflicts denied.

Migration 0022 adds `generation.media_receipts` keyed by `(attempt_id, fence,
output_index)`, with composite ownership FKs, SHA-256, size, MIME and object key.
The app role has SELECT/INSERT only. Receipt rows do not make assets public,
transition the attempt, or capture/release either reserve. Settlement must later
verify the current complete receipt set, not a stale fence.

## Deployment constraints

Pillow is a new Python dependency; FFmpeg and ffprobe are external prerequisites.
The local tool invocation is not a security sandbox. Before enabling untrusted
media processing, use an isolated, patched media runtime with memory/CPU/disk
limits and denied network access. Duration metadata and video decoding are not
proof that every non-video stream is safe. The current bounded in-memory batch
and sequential decode may exceed a claim lease; the final checks then reject
receipt recording. The automatic runtime, lease renewal or smaller batch budget,
and orphan cleanup are still pending. A PUT can succeed after lease expiry or a
DB failure, leaving a private orphan; deterministic keys permit identical retry,
while different bytes at that key fail closed. Stale writers cannot register
receipts but may block later conflicting uploads. Do not enable the automatic
pipeline until this and the settlement policy are resolved.

## Checks

`python -m pytest -q tests/test_media_staging.py tests/test_media_storage.py tests/test_media_acquisition.py tests/test_persistence.py`

Tests use actual PNG/MP4 decoding, Botocore Stubber, and transaction/lease doubles.
The existing opt-in PostgreSQL dispatcher integration test now includes concurrent
receipt replay and stale-fence denial; requires a migrated disposable PostgreSQL.
No live S3 or PostgreSQL verification is implied by the local tests.
