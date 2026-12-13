# PixVerse: legacy client migration and vendor contract

Status: discovery only, no live requests made. Reviewed 2026-12-13.
The supplied legacy `PixverseEndpoint` and `PixVerseClient` are reference material,
not a verified or authorized runtime API contract. The `/creative_platform/`
paths below are recorded only to identify old code; no legacy login, token or
upload flow is implemented. Public Platform API v2 is a different interface.

## Operation mapping

| Legacy member | Supplied relative URI | Documented Platform v2 replacement |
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

Template generation is a distinct user workflow, not necessarily a distinct HTTP
endpoint. Do not assume every model supports every capability. Approve individual
routes and schemas through the existing catalog before enabling them.

## Client design

Use `PixverseEndpoint(StrEnum)` and `PixverseTaskStatus(IntEnum)` inside this
provider, not inside shared `libs/types`. Future `PixverseClient` uses the shared
`BaseHTTPClient` and per-request credentials received from Control API. Keep
provider DTOs and HTTP/business error mapping local. API key authorization is
server-side; no synthetic access/refresh tokens. The permanent API key is an
encrypted PostgreSQL credential; no direct database access from the worker.

Both HTTP status and business error code need validation. Preserve safe numeric
error codes, not raw responses or credentials. The v2 API uses `ErrCode`, `Resp`
and an independent per-request `Ai-trace-id`; the latter is not evidence of
vendor idempotency. Task status codes are 1 (completed), 5 (generating), 7
(moderation failure), 8 (failed). The old `video_status=10` mapping is incompatible.
Unknown codes require reconciliation, not an invented terminal result. Completed
status still requires verified output and durable media before user settlement.

## Old code migration rules

- `auth_user`, `__get_account_token`, `__reauthenticate`: move credential/session
  lifecycle to the core Credential Broker; only supported authorization flows.
- `__handle_success`: persist outcome through authenticated Control API, not
  `user_generations_database` or `user_data_database` from provider client.
- `generation_status`: poll exact external ID and pinned account. Scheduler
  owns due times; worker does not hold a delivery throughout generation.
- `text_to_video`, `image_to_video`, `restyle_video`, `template_video`,
  `extend_to_video`, `transition_to_video`: split vendor calls and orchestration.
  Uploaded media IDs are scoped to the same vendor account and region.
- Remove the broad exception + ten-attempt loops, reauthentication-and-resubmit,
  credentials in error metadata, mutable default dictionaries, and globals.
  A potentially accepted submit must be reconciled, not blindly repeated.
- Upload validated bounded media, not entire unbounded files in memory. Never
  repeat paid generation solely because upload/download failed.
- Real quota scopes, costs, error-code taxonomy, cancellation, idempotency,
  webhook signatures and account permissions must be checked before activation.
  These enums are not an approved manifest or evidence of successful API calls.

## Official sources

- Start Here: https://docs.platform.pixverse.ai/start-here-2394989m0
- Text-to-video: https://docs.platform.pixverse.ai/text-to-video-generation-13016634e0
- Image-to-video and templates: https://docs.platform.pixverse.ai/image-to-video-generation-13016633e0
- Upload image: https://docs.platform.pixverse.ai/upload-image-13016631e0
- Upload media: https://docs.platform.pixverse.ai/upload-media-video-and-audio-43051206e0
- Task status: https://docs.platform.pixverse.ai/query-task-status-43051212e0
- Balance: https://docs.platform.pixverse.ai/
- Templates: https://docs.platform.pixverse.ai/get-effect-template-list-43051208e0
- Restyle list: https://docs.platform.pixverse.ai/get-restyle-effect-list-43051210e0
- Capability paths: https://docs.platform.pixverse.ai/webhook-callbacks-2394994m0
- FAQ: https://docs.platform.pixverse.ai/faq-2394993m0
