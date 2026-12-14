# Media upload v1 (Control only)

`POST /internal/v1/attempts/media-stage?generation_id=...&attempt_id=...&instance_id=...&fence=...`
requires an authenticated service bearer token and a current ready media claim.
The worker has no S3 credentials, owner or object-key selection. The body is the
ordered concatenation of the result files (not JSON, Base64, ZIP or multipart).
This small versioned binary contract avoids Base64 amplification and multipart
parser dependencies; it is internal only, not a user upload endpoint.

Required headers:

- `Content-Type`: `image/png` or `video/mp4`, common to all files.
- `Content-Length`: exact total bytes, 1–67,108,864.
- `X-Media-Lengths`: comma-separated positive decimal byte lengths, in output
  order, 1–16 entries; their sum must equal Content-Length. Single file: its size.
- `Authorization: Bearer <service_access_token>`.

Content-Encoding must be absent or `identity`; transfer encoding and duplicate
framing headers are rejected. The service verifies the current claim and expected
count/MIME before consuming the body, reads with a 20-second limit and rejects
short/long bodies. It admits one in-flight upload per Control process (other
requests get 503; no unbounded upload waiting queue). Bytes remain bounded in
memory, not disk-streamed into S3. Staging rechecks binding before S3, decodes the
complete batch, conditionally writes objects and verifies them, rechecks binding,
and records receipts in PostgreSQL. No wallet or generation-state mutation here.

Response 200 `{"recorded":true}` for a new receipt set, `{"recorded":false}` for
an identical replay while claim remains valid. Cache-Control: no-store.

401 invalid service session, 409 incompatible/expired claim or storage conflict,
413 declared body exceeds configured cap, 422 invalid framing/count/MIME/body or
invalid media, 503 dependency unavailable or upload capacity exhausted. Error
responses do not include media or credentials. The SDK sends one binary request
without redirects or automatic retry. An ambiguous response does not justify
another upstream submit; existing receipts prevent re-claim, otherwise normal
media claim recovery applies. `MediaExecutor.run_and_stage_once()` combines
acquisition and handoff; `run_once()` remains acquisition-only. Claim lease is
180 s (was 60 s), acquisition budget 50 s, upload request timeout 120 s, combined
budget 175 s. Registry TTL/heartbeat remain unchanged. Long sequential video
decodes or slow object storage can still exceed the lease and fail closed.

## Deployment

Configure `MEDIA_STAGING__ENDPOINT_URL`, `MEDIA_STAGING__BUCKET`,
`MEDIA_STAGING__REGION`, `MEDIA_STAGING__ACCESS_KEY`, `MEDIA_STAGING__SECRET_KEY`
only in Control using injected infrastructure secrets; never provider credentials.
The resource is optional and absent by default (503). Gateway creates only its
separate read-only download signer. Use the same private bucket for both roles,
with conditional PUT, HEAD/checksum access and no delete/overwrite privileges
for staging; enforce policy at storage. HTTPS is required for production; local
trusted Docker S3 may use HTTP. Configure ingress request size/timeout limits,
internal TLS, decoder isolation/network denial, CPU/disk/memory quotas and
storage orphan reconciliation before enabling unattended production processing.
Threaded decoder/S3 cancellation and total multi-output execution still require
production hardening. The transport is not a provenance proof against compromised
workers. The automatic runtime, account health/KMS and live infrastructure
acceptance remain open.

## Verification

`python -m pytest -q tests/test_media_upload.py tests/test_media_acquisition.py tests/test_media_staging.py`

ASGI tests cover raw SDK streaming, error classification, authorization before
read, exact splitting/count, bounded read and admission, replay and no redirects.
Mock Provider tests traverse HTTP download → SDK → Control upload → actual media
decode → Botocore Stubber → substituted receipt repository for PNG and MP4. No
live S3, Redis or PostgreSQL verification is implied. Postman collection supports a
single-file binary upload (set the local file and exact byte length manually).
