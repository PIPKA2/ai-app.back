# PixVerse: operator-supplied private API contract

The operator selected the supplied `/creative_platform/` URI set instead of the
public v2 API. `src/endpoints.json` contains exactly those 14 relative paths and the HTTP
methods from the old client. `PixverseEndpoint` contains symbolic lookup keys only.
No base URL, secrets, auth headers or response schemas have been verified; no
live traffic is enabled. Use only an API the operator is authorized to access.
Do not emulate browser security checks, bypass restrictions or infer quotas.
Provider remains disabled pending SDK/mock acceptance and authorized testing.

## Operation mapping

| Legacy member | Supplied relative URI | Public Platform v2 comparison (not runtime selection) |
|---|---|---|
| AUTH | `/creative_platform/login` | API key provisioned through API Platform; no equivalent login implemented |
| TEXT | `/creative_platform/video/t2v` | POST `/openapi/v2/video/text/generate` |
| IMAGE | `/creative_platform/video/i2v` | POST `/openapi/v2/video/img/generate` |
| UPLOAD_IMAGE | `/creative_platform/media/batch_upload_media` | POST `/openapi/v2/image/upload` |
| UPLOAD_VIDEO | `/creative_platform/media/upload` | POST `/openapi/v2/media/upload` |
| LAST_FRAME | `/creative_platform/video/frame/last` | No equivalent verified; validate documented extend/restyle input contracts |
| UPLOAD_TOKEN | `/creative_platform/getUploadToken` | No equivalent verified; documented multipart upload |
| STATUS | `/creative_platform/video/list/personal` | GET `/openapi/v2/video/result/{video_id}` |
| TOKEN | `/creative_platform/user/credits` | GET `/openapi/v2/account/balance` |
| RESTYLE | `/creative_platform/video/restyle` | POST `/openapi/v2/video/restyle/generate` |
| RESTYLE_TEMPLATE | `/creative_platform/restyle/list` | GET `/openapi/v2/video/restyle/list` |
| TEMPLATES | `/creative_platform/effect/channel/list` | GET `/openapi/v2/video/effects/templates/list` |
| EXTEND | `/creative_platform/video/extend` | POST `/openapi/v2/video/extend/generate` |
| TRANSITION | `/creative_platform/video/frames` | POST `/openapi/v2/video/transition/generate` (first/last frame), or `/openapi/v2/video/multi_transition/generate` where supported |

## Runtime boundaries

- The old client reports `video_status=1` with a first frame as success and
  `10` as generating. Other codes are not established terminal evidence.
- Account selection, refresh leases, encrypted credential storage, settlement
  and generation history are owned by core, not by the provider client.
- Permanent credentials belong to encrypted PostgreSQL; tokens belong to Redis Auth.
- No blind retries after possible acceptance, no passwords in errors, no raw
  response logs. Validate media, result ownership, and supported rate limits.
- The actual auth/upload DTOs, status semantics, idempotency and cancel behavior
  must be verified in an authorized environment before activating a route.
- Public v2 is recorded for comparison only, not used by this package.
