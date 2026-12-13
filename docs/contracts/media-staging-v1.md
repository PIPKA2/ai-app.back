# Media staging and pre-submit recovery (Stage 12 Part 1)

## Recovery

`uv run --package ai-api ai-recover-intents-once` now runs two bounded recovery
passes. Existing expired `submitting` attempts remain quarantined, with funds
held. Expired *claimed* `reserved` attempts that have not crossed submit intent
and are still within the generation deadline are eligible for safe redispatch.

Lock order is generation then attempt. The transaction checks both holds,
clears the expired worker binding, increments the existing attempt fence,
bumps generation state version, and adds an event and a fresh `attempt.submit`
outbox command. The new command retains attempt/account/route and request
payload. No new attempt, wallet hold, external-cost hold, or idempotency key is
created. Prior inbox entries remain; previous command deliveries return
DUPLICATE and stale owners cannot obtain submit intent. Concurrent recovery
processes use SKIP LOCKED and a compare-and-set fence. If any write fails the
whole transaction rolls back. Deadlines already passed, unclaimed attempts,
revoked accounts, and ambiguous submissions need separate expiry/reconciliation
policy; this does not release money or force an account back to active.

## S3 staging

`ai_storage.media.S3MediaStore` stages bytes already obtained by an authorized
caller. The bucket must be private and the service role must not allow arbitrary
public access, deletion, or overwrite. This class does not grant access,
perform a download, or produce public/signed URLs.

- Current scope: PNG and MP4, up to 64 MiB per object, 16 output indices.
- Check content type and shallow container signature before upload. **Not a full
  decoder or malware check**; invalid/truncated containers can pass this stage.
- Deterministic key from server-owned user/generation/attempt UUID, output index
  and format; no supplied filename or URL.
- PUT with `IfNoneMatch: *`, explicit length, MIME and base64 SHA-256 checksum.
- HEAD with `ChecksumMode: ENABLED` after PUT or HTTP 412, requiring matching
  length, MIME and server checksum; no reliance on ETag or user metadata.
- HTTP 412 with matching bytes is a replay. Different content or absent checksum
  fails closed; 409 or service failures require later retry, never overwrite.
- Blocking boto3 operations run in a thread. Cancellation may leave a staged
  object; the same deterministic key and conditional write allow safe replay.

`StoredMedia` is a staging result, **not** proof of generation completion.
Media acquisition (trusted origin and SSRF controls), full decoding, durable
media claims, ownership and format consistency for a logical output index,
server-side storage verification, asset records, settlement and orphan cleanup
remain separate future steps. No user credits or provider reservations change
in this module. Object storage must implement conditional PUT and server SHA-256
checksums; incompatible MinIO/S3 implementations must not silently fall back to
unsafe writes. Actual server behavior is not established by Stubber tests.
