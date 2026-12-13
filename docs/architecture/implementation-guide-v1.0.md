# AI Generation Platform — пошаговое руководство для Middle+ Backend Developer

**Версия:** 1.0 · **Дата:** 2026-12-06 · **Язык реализации:** Python 3.12 · **Статус:** план реализации и критерии приёмки, не готовый backend.

**Связанный документ:** `AI_GENERATION_PLATFORM_SPEC_v1.1.md` — целевая архитектура и базовые SQL/API-контракты. Настоящий документ определяет порядок разработки, конкретные инженерные решения, границы транзакций, проверки и релизные ворота. Если обнаружено противоречие, сначала зафиксировать ADR и согласовать изменение; не менять контракт молча. Все примеры моделей, лимитов, цен и credentials ниже вымышлены. Реальные интеграции реализуются только после проверки официального API и разрешённых способов авторизации.

## 0. Что должно получиться

Рабочая платформа, которая принимает запросы на генерацию изображений/видео, резервирует пользовательские кредиты, подбирает совместимого провайдера и аккаунт, доставляет команду, отслеживает внешний job, сохраняет результат и один раз списывает средства. Сервисы Pika, PixVerse, Higgsfield и будущие интеграции разворачиваются отдельно, подключаются к общей инфраструктуре и регистрируются автоматически. Добавление аккаунтов, моделей и воркеров не требует перезапуска gateway/dispatcher. Новая интеграция проходит одноразовое административное разрешение маршрута и цены; неизвестный worker не может автоматически тратить деньги.

### 0.1. Обязательные правила (не обсуждаются в рамках реализации)

- PostgreSQL — источник истины для `user_accounts`, кошельков, ledger, платежей, пользовательской истории, задач, попыток, каталога, провайдеров, их аккаунтов, постоянных credentials, служебных identity, outbox/inbox и резервов.
- **Credentials внешних сайтов (логины, email, пароли, API keys, OAuth client secrets) — только PostgreSQL, шифрование перед записью.** Группировка по provider_id; новый сайт не требует отдельной таблицы или миграции.
- **Access/refresh tokens и сессии — только Redis Auth.** Внешние токены — обратимо зашифрованные; непрозрачные токены пользователей/сервисов — криптографические digest и состояние сессии. Raw токены существуют только у законного клиента/в памяти авторизованного процесса на время использования. Постоянные API keys не путать с access token.
- Нет `cookies.json`, файлов аккаунтов, `.env` с credentials сайтов, Docker `secrets: ... file:`, `*_SECRET_FILE`, монтируемых приложенческих файлов с паролями, токенами или ключами. Нет токенов в PG/CH/RabbitMQ/S3/логах/trace. AOF/backup самого Redis — допустимая защищённая персистентность БД, не прикладной token file.
- Redis Runtime — отдельный экземпляр для registry, rate limits, cache. Не хранить авторитетный баланс/слоты там. ClickHouse — исключительно аналитика с eventual consistency. S3 — только медиа; PG — метаданные и права доступа.
- Первичный доступ ядра к БД, брокеру и KEK не может быть получен из ещё недоступной БД. Production: workload identity и внешний KMS; local: доверенный launcher вводит bootstrap в окружение процесса без файла, с ограничением доступа к Docker/процессам. Не утверждать, что Docker Compose сам обеспечивает workload identity. Runtime bootstrap — исключение только для инфраструктурного trust root; не для credentials сайтов и активных токенов. RabbitMQ также хранит собственные verifier/ACL, PG хранит зашифрованную запись выдаваемого постоянного broker credential.
- RabbitMQ — at-least-once; бизнес-эффекты идемпотентны. Не обещать exactly-once для внешнего API. Никогда не повторять неясный submit/refresh автоматически, если upstream мог принять запрос/ротировать токен.
- Не обходить MFA, антибот-защиту, глобальные квоты или условия использования провайдера. Аккаунты только принадлежащие оператору либо используемые с разрешения. Если нет разрешённого API/авторизации — интеграция блокируется, ядро не меняется.
- Запрещены `if provider == 'pika'` в core, импорт адаптеров в gateway, provider-specific поля в core migrations, зависимость core от ClickHouse для платежей и генерации. Provider-specific DTO/маппинг — внутри адаптера; core знает только протокол и manifest.

### 0.2. Как работать по этому документу

Идти по этапам последовательно. Один этап = набор небольших PR с миграциями, тестами и обновлением документации. Сначала доменный тест и контракт, затем реализация, затем интеграционная проверка на реальной инфраструктуре. Не начинать реальные API до прохождения Mock Provider. Не переходить дальше, пока обязательный acceptance текущего этапа красный. Все изменения API — отражать в OpenAPI, SDK schemas и fixtures. Не добавлять технологии без ADR с измеримой причиной. Каждый PR содержит: цель, изменения, тест-команды/результаты, миграцию и совместимость, угрозы/ограничения, rollback. Не оставлять TODO в коде финансового или security пути. Невыполненные пункты отмечать `BLOCKED` с причиной; не заменять внешнюю интеграцию выдуманной.

### 0.3. Карта этапов

| Этап | Результат | Зависит от |
|---|---|---|
| 00 | Репозиторий, dev tooling, CI | — |
| 01 | Compose и подключения к инфраструктуре | 00 |
| 02 | PG migrations и repositories | 01 |
| 03 | Пользователи, Redis Auth, permissions | 02 |
| 04 | Wallet, ledger, holds, admin credits | 03 |
| 05 | SDK и контракт сообщений, Mock | 02 |
| 06 | Registry, catalog, service identity | 03,05 |
| 07 | Provider accounts, credential broker, tokens | 06 |
| 08 | Quote/create/history, atomic user hold | 04,06 |
| 09 | Dispatcher, provider reservation, rate limits | 07,08 |
| 10 | Outbox/inbox, RabbitMQ, worker claim | 05,09 |
| 11 | Submit/poll/recovery/cancel, state machine | 10 |
| 12 | S3 media, settlement, end-to-end mock | 11 |
| 13 | ClickHouse ingestion/reports | 12 |
| 14 | Admin operations и платежи (отдельный scope) | 12,13 |
| 15 | Реальные адаптеры, hot plug | 12,14 |
| 16 | Security/observability/load/production | все |

## 1. Целевая топология и границы

```mermaid
flowchart LR
  Client --> Gateway
  Admin --> Gateway
  Gateway --> PG[(PostgreSQL)]
  Gateway --> RA[(Redis Auth)]
  Scheduler --> PG
  Dispatcher --> PG
  Dispatcher --> RR[(Redis Runtime)]
  Outbox --> PG
  Outbox --> MQ[(RabbitMQ)]
  MQ --> W1[Provider A]
  MQ --> W2[Provider B]
  MQ --> W3[Future provider]
  W1 & W2 & W3 --> Control[Control API / Credential Broker]
  Control --> PG
  Control --> RA
  Control --> RR
  Control --> KMS[KMS / trust root]
  W1 & W2 & W3 --> Vendor[Official vendor APIs]
  MQ --> State[State consumer]
  State --> PG
  Media --> PG
  Media --> S3[(S3)]
  MQ --> Analytics[Analytics ingestor]
  Analytics --> CH[(ClickHouse)]
```

Gateway, control-api, dispatcher, scheduler, outbox-relay, state-consumer, media-worker, analytics-ingestor — отдельные процессы/entrypoints одного core package и общего core image. Не нужно 8 независимых репозиториев и БД. Gateway/control API могут использовать один набор domain/application modules, но разные ingress и права. Worker провайдера — отдельный image с SDK и адаптером. Все бизнес-изменения проходят через core; workers не имеют прямой записи в PG. Для MVP один PostgreSQL instance с логическими схемами: не разделять billing и generation на физические БД, поскольку их изменения должны быть атомарными.

## 2. Этап 00 — репозиторий, инструменты и соглашения

**Цель:** воспроизводимый skeleton без прикладной функциональности.

### 2.1. Стек и назначение

| Инструмент | Как использовать |
|---|---|
| Python 3.12, uv | Управление Python, workspace и lockfile; pin версии после тестов |
| FastAPI, Uvicorn | Публичный и внутренний REST, OpenAPI; lifespan для shared clients |
| Pydantic v2, pydantic-settings | Внешние DTO, конфиг из окружения, strict validation и extra=forbid |
| SQLAlchemy 2 async, asyncpg, Alembic | Async sessions, транзакции, migrations PostgreSQL |
| redis-py asyncio | Два независимых connection pools; Lua для CAS/rotation/locks |
| aio-pika | Robust connection, confirms, manual ACK, durable queues |
| HTTPX | Shared AsyncClient, явные connect/read/write/pool timeouts |
| cryptography, Argon2id | AES-GCM envelope encryption; пользовательские password hashes |
| jsonschema | Проверка ограниченных provider manifest schemas |
| clickhouse-connect | Батчевые аналитические insert/query, async adapter или bounded thread executor |
| boto3 / совместимый S3 SDK | Presigned URLs, multipart uploads; блокирующий SDK вне event loop |
| pytest, pytest-asyncio, testcontainers | Unit + integration с настоящими PG, MQ, Redis, CH, S3 |
| Ruff, mypy | Lint, format, typing; не игнорировать критичные ошибки |
| OpenTelemetry, Prometheus, Grafana | Traces, metrics, dashboard, alerting |

Не использовать Celery поверх aio-pika, Kafka, Temporal, Kubernetes или отдельную billing DB в MVP без ADR. Не использовать непроверенные `latest` tags. Не писать собственный криптографический алгоритм. Версии библиотек и images фиксировать в lockfile и deploy config после CI проверки.

### 2.2. Структура репозитория

```text
ai-generation-platform/
  pyproject.toml               # uv workspace, shared dev tools
  uv.lock
  compose.yaml
  Makefile
  .env.example                 # исключительно NON-SECRET settings
  .gitignore
  docs/
    architecture.md
    implementation.md
    adr/
    runbooks/
    contracts/
  packages/
    provider-sdk/
      pyproject.toml
      src/provider_sdk/{schemas,adapter,transport,registry,errors,auth}/
      tests/
  core/
    pyproject.toml
    Dockerfile
    src/platform_core/
      config.py
      db/{session,models,uow}/
      domain/{identity,billing,catalog,providers,generation}/
      application/{auth,accounts,pricing,dispatch,commands,settlement}/
      infrastructure/{redis,amqp,s3,crypto,clickhouse}/
      api/{public,admin,internal}/
      processes/{gateway,control,dispatcher,scheduler,outbox,state,media,analytics}/
    migrations/                 # Alembic PG only
    tests/
  providers/
    mock/                       # first fully functional integration
    pika/                       # add only on integration stage
    pixverse/
    higgsfield/
  infrastructure/
    clickhouse/migrations/      # separate migration runner
    monitoring/
  tests/{contract,integration,e2e,load,failure}/
  scripts/                       # bootstrap/tools without hardcoded secrets
```

Разделить domain logic, use cases, infrastructure, transport. Не передавать SQLAlchemy ORM наружу из API; сериализовать DTO до закрытия session. Использовать `AsyncSession` на одну транзакцию/async task, не делить экземпляр между concurrent coroutines. Не держать DB transaction на HTTP/MQ/S3/Redis I/O. Не создавать «универсальный» generic repository для всех сущностей; явные методы для атомарных операций.

### 2.3. Команды и CI

Создать реальные цели `make` и закрепить в README. Ниже требуемый интерфейс будущих команд, не готовые исполняемые скрипты из этого документа.

```bash
uv sync --locked --all-packages
uv run ruff check .
uv run ruff format --check .
uv run mypy core/src packages/provider-sdk/src
uv run pytest -m unit
make infra-up
make migrate
make integration-test
make e2e-mock
```

CI: lockfile check → lint/typecheck → unit → Compose integration → contract tests → e2e mock → image build/scan. Test credentials generated at runtime; no real vendor keys in CI. Dependency and secret scan. Test fixtures never use production resources. Pin versions in `.python-version`, lockfile, Dockerfile and CI. Write ADR-001 about monorepo + process boundaries and ADR-002 about trust root.

**Acceptance 00:** clean checkout builds core and SDK, commands pass, no secrets tracked, no vendor dependency in core. Output: repo skeleton, CI pipeline, README.

## 3. Этап 01 — локальная инфраструктура

**Цель:** поднять весь stack без провайдеров; проверить доступы и персистентность.

### 3.1. Compose services

| Service | Internal port | Storage | Notes |
|---|---:|---|---|
| postgres | 5432 | pg_data | PG roles: migration/core/analytics-read if needed |
| redis-auth | 6379 | redis_auth_data | AOF, noeviction, TLS/ACL prod; not shared with runtime |
| redis-runtime | 6379 | optional | TTL registry/cache; choose eviction policy for cache separate from critical rate-limit keys |
| rabbitmq | 5672 | rabbit_data | management 15672 only private dev; per-provider ACL |
| clickhouse | 8123/9000 | ch_data | separate roles ingestion/read |
| minio (or approved S3-compatible local) | 9000 | object_data | private bucket; no anonymous access |
| gateway | 8000 | none | only public HTTP ingress |
| control-api | 8000 | none | private network; service auth mandatory |
| dispatcher / scheduler / outbox / state / media / analytics | — | none | separate core processes |

Создать external Docker network `generation-network`; отдельные provider compose projects подключаются к ней. Базы и broker не выставлять публично; локальные debug ports bind только к loopback при необходимости. При усложнении сети разделить core-data, provider-ingress и object storage access. Provider может достучаться до control/RabbitMQ, но не обязан иметь сеть до PG/Redis Auth.

```bash
docker network inspect generation-network >/dev/null 2>&1 || \
  docker network create generation-network
docker compose config --quiet
docker compose up -d postgres redis-auth redis-runtime rabbitmq clickhouse minio
```

В Compose указывать только non-secret host, port, db name, service id, auth mode. Начальные пароли infrastructure — runtime injection trusted launcher. Нельзя hardcode default rabbit guest/guest, minio root password, PostgreSQL password. В dev launcher создаёт initial bootstrap credentials в памяти, подаёт процессам при запуске; оператор может повторно предоставить их при рестарте persistent services. Прикладные credentials создаются уже после миграций через admin API. Для prod отдельный ADR по workload identity/KMS, TLS и lifecycle bootstrap; dev env не считается защищённой production границей.

Redis Auth: `appendonly yes`, `appendfsync everysec` (стартовый режим; RPO не ноль), `maxmemory-policy noeviction`, monitor memory/failed writes, encrypted volume/backup. При отсутствии данных после восстановления — инвалидировать сомнительные сессии и reauthenticate. Redis Runtime: registry TTL и rate limits; недоступность критичного rate limit → fail closed. Никогда не позволять cache eviction обнулять обязательную квоту; выбрать noeviction для MVP либо разнести cache отдельно.

### 3.2. Подключения

Через lifespan/entrypoint создать clients один раз, bounded connection pools, shutdown close. `GET /health/live` — процесс жив; `/health/ready` — обязательные зависимости данной роли; ClickHouse failure не делает gateway unready для core API. Миграции — отдельный job, не автозапуск каждой репликой. `depends_on` не заменяет retry/backoff при startup. Startup timeout и graceful drain задать конфигом. Провести smoke: PG SELECT, Redis PING/ACL, broker connect and test publish/consume, CH SELECT 1, S3 put/get/delete test object.

**Acceptance 01:** core start без provider; restart infra сохраняет test rows/objects; PG/CH/Redis ports не public; readiness отражает outage; нет файлов credentials. Output: compose, launcher, health checks, runbook запуска/остановки.

## 4. Этап 02 — PostgreSQL, миграции и data invariants

**Цель:** authoritative schema и корректные ограничения до написания scheduler.

### 4.1. Порядок миграций

Использовать DDL §5 спецификации как старт, дополнить отсутствующие FK, constraints и indexes. UUID, UTC timestamptz, bigint для user credits, numeric(24,8) + unit для внешнего баланса. Не хранить историю генераций массивом внутри user_accounts. Не использовать float для денег.

| Migration | Tables / schemas | Что проверить |
|---|---|---|
| 0001 | identity.user_accounts, user_api_keys, user_limits, auth_events | lower(email) unique, status/role, scopes |
| 0002 | billing.user_wallets | unique(user_id,unit), nonnegative available/reserved |
| 0003 | providers.providers, catalog.models, provider_models, price_rules | stable slug, discovered vs approved route, pricing version |
| 0004 | providers.provider_accounts, account_model_access; security.provider_credentials | unique(provider_id,label), same-provider model access, encrypted fields |
| 0005 | security.service_identities, service_broker_credentials, audit_log | per-provider scope, one active credential per purpose |
| 0006 | generation.generations, generation_attempts, provider_reservations, assets, generation_events | attempt/account/route FK, unique user/idempotency key, state version |
| 0007 | billing.wallet_holds, wallet_ledger, payment_orders | unique hold per generation, unique operation key, checks |
| 0008 | integration.outbox, inbox, scheduled actions / leases | dedup key, partial indexes for due work |
| 0009 | indexes, cross-table constraints, roles, data invariant checks | tenant isolation, claim/scheduler scans |

`scheduled actions` можно реализовать полями `next_action_at`, `next_poll_at` и `lease_until` уже существующих таблиц; не дублировать две очереди планирования без ADR. Не создавать сгенерированный enum провайдеров. Static generation states допускаются CHECK/enum с безопасной миграцией.

### 4.2. Ключевые связи и дополняющие ограничения

```mermaid
erDiagram
    USER_ACCOUNTS ||--|| USER_WALLETS : owns_credit_wallet
    USER_ACCOUNTS ||--o{ GENERATIONS : creates
    USER_WALLETS ||--o{ WALLET_LEDGER : records
    USER_WALLETS ||--o{ WALLET_HOLDS : reserves
    GENERATIONS ||--|| WALLET_HOLDS : quoted_hold
    GENERATIONS ||--o{ GENERATION_ATTEMPTS : contains
    PROVIDERS ||--o{ PROVIDER_ACCOUNTS : groups
    PROVIDERS ||--o{ PROVIDER_MODELS : advertises
    PROVIDER_ACCOUNTS ||--o{ PROVIDER_CREDENTIALS : authorizes
    PROVIDER_ACCOUNTS ||--o{ GENERATION_ATTEMPTS : executes
    GENERATION_ATTEMPTS ||--|| PROVIDER_RESERVATIONS : holds_capacity
    GENERATIONS ||--o{ ASSETS : produces
```

- Один CREDIT wallet на пользователя для MVP; возможны другие units позднее. Успешная генерация имеет один hold (может быть нулевого размера). Один attempt — максимум один provider reservation; claim может быть повторным, новый attempt — только после safe decision.
- Cross-provider FK: `account_model_access` должен ссылаться на account и provider_model одного provider_id. Реализовать composite UNIQUE и FK либо trigger. Аналогично попытка не может ссылаться на credential чужого account_id. Asset FK/ownership проверять в use case и при возможности composite FK.
- Один active nonterminal attempt на generation: partial unique index по generation_id для статусов, в которых повторная отправка недопустима, включая unknown/reconciliation. Список статусов согласовать с §11 и тестами; при cancel_requested не создавать второй attempt. Ротация не должна потерять pinned credential version.
- Unique `generation_id, state_version` для state transition events там, где один event на версию; при нескольких типах событий добавить event sequence/type, не использовать случайный UUID для дедупликации одного бизнес-эффекта.
- Ledger append-only: приложение не UPDATE/DELETE строки; audit correction только новой компенсирующей операцией. Revoke права. Счётчики wallet и provider reservation изменять атомарно вместе с journal/reservation. Проверять overflow и границы суммы.
- Индексы: generation `(user_id, created_at DESC, id DESC)`, due jobs partial `(next_action_at,id)` по nonterminal; attempts `(next_poll_at,id)`; outbox `(available_at,id) WHERE published_at IS NULL`; accounts `(provider_id,status,cooldown_until,priority)`; provider credentials `(account_id,purpose,version)`. Проверять EXPLAIN под representative test data.

### 4.3. Transaction/UoW

`async with session_factory() as session: async with session.begin(): ...` — одна business operation. Порядок lock для транзакций, которым нужны несколько ресурсов: user/wallet (если нужен) → generation → attempt → account → reservation/hold; предварительное чтение ID без lock допустимо, затем перепроверить под lock. Для dispatcher wallet не нужен, generation first. Reconciliation, cancellation и settlement соблюдают тот же порядок. Не вызывать credential broker/HTTP внутри транзакции. Deadlocks/serialization failures — bounded retry целой транзакции только при отсутствии внешних side effects. Сетевой вызов после commit.

Run `alembic upgrade head` с empty DB и предыдущей версии. Для prod — expand/backfill/contract с backward compatibility, проверить restore; downgrade не удаляет данные без explicit approval. Test actual PG, не SQLite (JSONB, locks и partial indexes отличаются).

**Acceptance 02:** миграции воспроизводимы; нарушенные FK, negative balances, duplicate idempotency/active credential отклоняются DB; test data очищается; SQL roles не дают worker доступа к core tables; schema diagram обновлена.

## 5. Этап 03 — пользователи и Redis Auth

**Цель:** пользователь регистрируется, логинится, обновляет токены, завершает сессию; чужие ресурсы недоступны.

### 5.1. Реализовать Identity

- `POST /v1/auth/register`: validate email, нормализовать для unique comparison, Argon2id hash password (CPU-bound вне event loop, параметры подобрать нагрузочным тестом); одна транзакция создаёт `identity.user_accounts` и `billing.user_wallets` с нулевым балансом, audit. Не возвращать password_hash.
- `POST /v1/auth/login`: rate limit per IP/account, одинаковая безопасная ошибка для неизвестного email и неверного password. Account active check. Генерировать два независимых непрозрачных токена `secrets.token_urlsafe(32)`; в Redis хранить SHA-256 digest высокоэнтропийного токена и state. Сгенерированный токен не логировать, выдавать только в защищённом ответе. Не путать Argon2id для пароля и digest случайного токена.
- `POST /v1/auth/refresh`: атомарная Lua-операция для consumption старого refresh, создания нового access/refresh, привязки к session/family и записи replay marker. Повтор старого токена согласно политике отзывает family. Документировать клиентский single-flight refresh и сценарий потери ответа (потребуется login). TTL access 15 минут, refresh 30 дней — предлагаемые defaults, session absolute lifetime отдельно. TTL не продлевает абсолютную сессию.
- `POST /v1/auth/logout`: revoke session/family; `GET /v1/me` returns public profile. Suspend/password change invalidates sessions; при PG/Redis outage fail closed. Для sensitive operation актуальный status и permissions проверить по PG; не доверять роли из request body. Для обычных endpoint проверять состояние session и auth_version либо явно ограниченный cache с механизмом инвалидации.
- User API keys: high-entropy secret, prefix, digest in `identity.user_api_keys`, scopes, expiry/revocation; show once. Это постоянный credential, не refresh token.

```text
auth:v1:user:access:{digest}       -> user_id, session_id, scopes, expiry
auth:v1:user:refresh:{digest}      -> session_id, family_id, rotation metadata
auth:v1:user:session:{session_id}  -> user_id, auth_version, revoked, absolute_expiry
```

Согласовать дополнительные индексы сессий и consumed refresh keys, сроки хранения до истечения relevant family. Redis standalone MVP: Lua multiple keys atomic; при переходе в Cluster спроектировать hash tags/lookup заранее, иначе cross-slot atomicity не работает. Не переносить токены/их digest в PG для «надёжности».

### 5.2. FastAPI dependencies

`get_current_user`, `require_scope`, `require_admin`, `get_current_service` — отдельные dependencies. RBAC user/support/admin; support видит маскированные данные, не может читать credentials. Каждый query user resources фильтрует `user_id` из authenticated context. Чужой ID → 404. Ошибка Redis Auth → 503 для token-dependent request, не 401 и не bypass. Отдельные rate limits login/refresh/admin.

**Acceptance 03:** login/refresh/logout; concurrent refresh/replay; suspended user; чужой user/generation/asset denied; Redis restart/recovery; нет токенов в PG/CH/MQ/logs. Output: auth routes, session service, integration tests, OpenAPI.

## 6. Этап 04 — биллинг и пользовательские балансы

**Цель:** финансовый модуль корректен ещё до реальных генераций.

### 6.1. Семантика кошелька

`available_balance` — можно потратить; `reserved_balance` — уже зарезервировано для незавершённых генераций. Total = available + reserved. User credits, vendor credits и EUR cents — разные units. Зафиксировать immutable price snapshot и price_rule_id при создании generation. Не пересчитывать после изменения каталога.

| Operation | available delta | reserved delta | Idempotency key example |
|---|---:|---:|---|
| admin credit/topup 1000 | +1000 | 0 | `admin-adjust:<request_id>` |
| hold 150 | -150 | +150 | `hold:<generation_id>` |
| capture 150 | 0 | -150 | `settle:<generation_id>` |
| release 150 | +150 | -150 | `settle:<generation_id>` |
| capture 100, return 50 (если разрешено) | +50 | -150 | `settle:<generation_id>` |

Capture/release используют один namespace settlement, взаимоисключающие terminal эффекты. Wallet ledger содержит `delta_available`, `delta_reserved`, after-values, operation key, references. Hold статус held/captured/released. Capture не делает дополнительный debit из available. Provider retry не создаёт второй user hold; внутреннюю себестоимость учитывать по attempts отдельно.

### 6.2. Реализация

Создать `WalletService`, `WalletRepository`, `LedgerRepository`, `HoldRepository`. Use case принимает `session` (UoW), не коммитит самостоятельно. `adjust`, `reserve`, `capture`, `release` возвращают immutable operation result. Каждая операция в одной PG транзакции: lock wallet, verify state and operation key, write balance + ledger + hold, commit. Повтор того же operation_key с отличающимися параметрами → conflict, не молча success. Пример reservation primitive внутри уже открытой транзакции:

```sql
UPDATE billing.user_wallets
SET available_balance = available_balance - :amount,
    reserved_balance = reserved_balance + :amount,
    version = version + 1,
    updated_at = now()
WHERE id = :wallet_id AND available_balance >= :amount
RETURNING available_balance, reserved_balance, version;
```

Если no rows — rollback use case и `409 INSUFFICIENT_CREDITS`. Ledger/hold/outbox пишутся **до commit в этой же транзакции**. Idempotency recheck под wallet lock. Для settlement: lock wallet → generation → hold в общем порядке; verify terminal transition and hold status; один settlement key; release or capture, insert ledger. Не закрывать hold при transient errors, unknown upstream, cancel pending. При окончательном failed/cancelled/expired (без выдачи результата) release user credits по MVP policy, но фактические расходы vendor отражаются отдельно. В случае unresolved external job пользовательскую компенсацию после SLA можно вводить только как отдельную audited политику, не освобождать внешний слот без evidence.

### 6.3. Admin adjustment и API

`POST /admin/v1/users/{id}/adjustments` with Idempotency-Key, amount signed integer, reason required, actor audit. Negative adjustment не может увести available ниже 0. `GET /v1/me/balance`, `/v1/me/transactions` с cursor `(created_at,id)`. Payments реального PSP позже (этап 14); для E2E использовать audited test credit. Не создавать «ручной UPDATE balance» в админке.

**Acceptance 04:** 100 параллельных hold при балансе на 10 задач → ровно 10 успешных; duplicate reserve/settle, cancel vs complete race → один terminal ledger effect; ledger replay совпадает с wallet; transaction rollback не оставляет hold без journal. Test actual PG concurrent sessions.

## 7. Этап 05 — единый Provider SDK и Mock Provider

**Цель:** обеспечить подключение сервиса без импорта его реализации ядром. Начать с контракта, а не с Pika.

### 7.1. Модели SDK

Pydantic v2 `extra='forbid'` для envelope/metadata, version field required. Provider-defined `parameters` разрешены только внутри согласованного schema. SDK не зависит от ORM и core. Shared enums operations/status/error codes, typed DTO и transport helpers. Пример минимального контракта (дополнить всеми полями из §8–9 спецификации):

```python
from typing import Protocol, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, SecretStr

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

class GenerationInput(StrictModel):
    operation: str
    external_model_id: str
    prompt: str | None = None
    parameters: dict = Field(default_factory=dict)
    input_asset_ids: list[UUID] = Field(default_factory=list)

class CredentialContext(StrictModel):
    account_id: UUID
    credential_version: int
    auth_type: str
    # use provider-specific validated SecretStr fields in actual adapter
    access_token: SecretStr | None = None
    api_key: SecretStr | None = None

class SubmitResult(StrictModel):
    external_task_id: str
    state: Literal["processing", "succeeded", "failed"]

class PollResult(StrictModel):
    state: Literal["processing", "succeeded", "failed", "cancelled", "unknown"]
    result_refs: list[str] = Field(default_factory=list)
    error_code: str | None = None

class ProviderAdapter(Protocol):
    async def submit(self, request: GenerationInput, credential: CredentialContext,
                     idempotency_key: str) -> SubmitResult: ...
    async def poll(self, external_task_id: str,
                   credential: CredentialContext) -> PollResult: ...
    async def cancel(self, external_task_id: str,
                     credential: CredentialContext) -> PollResult: ...
    async def check_account(self, credential: CredentialContext): ...
    def manifest(self) -> dict: ...
```

Не считать `SecretStr` шифрованием или гарантией redaction — transport/logging отдельно контролировать. Добавить `AuthAdapter` с officially supported `authenticate`, `refresh`, `revoke` и capability flags; API-key-only адаптер возвращает unsupported для token refresh. Вызовы auth через scoped broker/auth worker, не произвольный core import. Vendor error mapping в отдельном модуле, не выбрасывать raw HTTP body наружу.

Command envelope: `schema_version`, `message_id`, `type`, `occurred_at`, `correlation_id`, `generation_id`, `attempt_id`, `provider`, `account_id`, `fence`, `payload` (opaque refs). Type: `attempt.submit`, `attempt.poll`, `attempt.cancel`. Event: `attempt.submitted`, `attempt.processing`, `attempt.succeeded`, `attempt.failed`, `attempt.unknown`, `attempt.cancelled`; payload safe IDs/status/timing/cost, no tokens. Validate version before side effects. Stable event/message IDs across retry. Store versioned JSON fixtures in SDK; backward-compatible fields optional with safe defaults; new breaking schema = v2 queues/manifest negotiation.

### 7.2. Mock upstream и adapter

Реализовать отдельный fake upstream HTTP service с собственным persistent test job store (например отдельная test PG schema) — не хранить state только в памяти worker, иначе crash/recovery тест бессмысленен. Mock adapter вызывает его HTTP API как реальный vendor. Контракт тестового upstream: submit returns job id, poll returns progress/result, cancel if enabled, balance and token refresh; test-only control endpoints для сценариев. Поддержать deterministic scenarios по seed/test config: 2–5 polls success, 429 with Retry-After, definitive rejection, timeout before acceptance (известен только тесту), accepted but response lost, duplicate idempotency, external job still running after worker crash, refresh rotation/lost response, asset download transient. Никаких production routes для fault injection.

Mock output: маленький валидный PNG и короткий fixture MP4; не выдавать пустой blob под видом video. Mock manifest содержит две операции и fake models с JSON Schema, flags for cancel/idempotency/lookup/webhook; стоимость и длительность условные.

**Acceptance 05:** SDK contract suite на mock; тесты проверяют error classification, accepted-but-timeout, idempotency and token rotation; core package не imports provider packages. Output: versioned wheel/package, schema fixtures, mock upstream + worker image.

## 8. Этап 06 — Control API, service discovery и каталог

**Цель:** динамическая регистрация новых provider replicas без restart core.

### 8.1. Provision service identity

Администратор создаёт `providers.providers` draft и `security.service_identities` с scope provider_id. Для local bootstrap secret generate once, хранить Argon2id hash в PG; передавать authorized launcher в process environment, не в файл. Для production validate workload identity issuer/audience/subject и map to service_id. `/internal/v1/auth/exchange` выдаёт короткую service access/refresh session из Redis Auth; `/internal/v1/auth/refresh` rotates. RabbitMQ ACL provision per service: ограниченный configure/read для своей `generation.<slug>.v1` queue, write разрешённых exchanges/routing scope; shared exchange создаёт core infra. Не доверять полю provider из JSON. Provision broker account/verifier в RabbitMQ и encrypted credential version в PG с recovery on partial failure; generic worker не получает management admin. `/internal/v1/auth/broker-credentials` возвращает только scoped broker username/password или short-lived credential через TLS/no-store в память. Admin provisioning audit, rotation, revoke.

### 8.2. Registration

Worker startup sequence:

1. Load NON-SECRET config: slug, control URL, protocol version. Obtain verified service session.
2. Obtain scoped broker credentials, connect aio-pika, declare authorized durable queue/binding, start consumer. Set local ready only after all succeed.
3. Generate unique instance_id UUID per process. POST `/internal/v1/registry/register` with manifest (version, models, capabilities, readiness). Control derives provider from service identity and queue from slug; validates manifest schema and limits; PG upsert discovered draft metadata **не overwrite admin price/enabled state**.
4. Store Redis Runtime `registry:v1:instances:{provider}:{instance_id}` TTL 30s; heartbeat 10s (configurable). Validate instance owner on refresh/delete. If key expired, re-register. If connection/consumer lost, set not ready or stop heartbeat. Heartbeat must not resurrect disabled account/provider config.
5. Gateway/dispatcher read live registry with bounded cache (e.g. 1–3s), indexed set + TTL cleanup or SCAN on MVP; never KEYS. Recheck PG enabled route/account during reserve. If runtime Redis down, new dispatch pauses. Existing jobs can continue if safely authorized and durable state accessible.
6. SIGTERM: mark draining, stop consuming new commands, finish short commands within grace period or persist safe state, unregister. External jobs not tied to instance; next replica can poll same attempt.

Manifest example (fake IDs):

```json
{
  "provider": "mock-a",
  "instance_id": "5d099415-853a-4682-9120-73ce7203c34d",
  "adapter_version": "1.0.0",
  "protocol_version": 1,
  "manifest_version": 1,
  "ready": true,
  "models": [{"external_model_id":"mock-video","operation":"text-to-video",
    "input_schema":{"type":"object","properties":{"duration":{"type":"integer","enum":[5,10]}},"required":["duration"],"additionalProperties":false},
    "supports_idempotency":true,"supports_cancel":true}]
}
```

Actual registration fields match §7 spec; validate input/output schema using bounded JSON Schema subset, deny remote `$ref`, arbitrary code, unbounded payload. Route mapping from external model to canonical `catalog.models` is explicit approval, not name coincidence. User `/v1/models` lists approved catalog + current availability; draft/discovered routes visible only admin. Price rules versioned and immutable. Manifest upgrade that changes semantics requires reapproval/versioning, running attempts retain snapshots. If two replicas declare incompatible manifest versions, do not overwrite approved contract; reject or route distinct protocol queue as designed.

**Acceptance 06:** start core with zero workers; start mock-a later, draft discovered, approve and see model; start second replica, no gateway/dispatcher restart; stop replicas, registry expires; stale/incompatible/unauthorized manifests rejected; provider identity cannot register another slug.

## 9. Этап 07 — аккаунты внешних сайтов, credentials и refresh

**Цель:** администратор добавляет сотни аккаунтов Pika/PixVerse/Higgsfield/новых сайтов через API; все permanent secrets в PG, token/session state в Redis Auth; воркеры не видят чужие аккаунты.

### 9.1. Admin API

`POST /admin/v1/providers/{slug}/accounts`: label, optional external_account_id, model access, concurrency/priority/limits, credential object. Provider-specific credential schema validated against approved adapter auth contract. Creation creates pending account, encrypted credential version, audit and health-check outbox in one transaction. Explicit account activation after approved health/model binding. `GET` returns masked metadata, balance/health, credential_version, no secret. `PATCH` changes limits/status (lowered limit can be below active count, blocks new jobs only). Bulk import JSON request (bounded batch, e.g. 100 rows), dry-run validation, per-row result/idempotency, rate limit, no persistent import files and no echo of bad secret values.

```json
{
  "label":"pixverse-001",
  "max_concurrent_tasks":2,
  "credential":{"auth_type":"api_key","api_key":"DEMO_PLACEHOLDER"}
}
```

Login/password, OAuth client_id/client_secret and other officially supported credential shapes belong to same encrypted `security.provider_credentials` table. Never place access/refresh in that payload: authorized initial issued token pair goes to `/admin/v1/accounts/{id}/session` directly into Redis Auth, response no token echo. `DELETE .../session` revokes local and upstream when supported. Account disable/rotate/revoke invalidates scope; in-flight attempts can use pinned retiring credential only according to explicit policy. Reauthentication required if consent/MFA needed.

### 9.2. Envelope encryption

Implement `KeyProvider` (production KMS, local runtime-injected KEK for tests), `CredentialCipher`, `CredentialRepository`. Generate random 32-byte DEK per record; AES-256-GCM encrypt canonical credential JSON with fresh 12-byte nonce, AAD binds account_id, credential_id, purpose, version and schema. Wrap DEK with external KEK/KMS; persist ciphertext (including auth tag), nonce, wrapped_dek, kek_id, encryption_alg in PG; never persist plaintext DEK/KEK. On read unwrap and decrypt only after authorization; immutable AAD fields. Rotation: new row/version, validate, switch active + retiring old in one transaction (unique partial index), revoke/cache invalidate when allowed; rewrap DEKs when KEK rotation without decrypting site secret if KMS supports. Backup restoration must include access to proper key versions.

Do not invent own encryption; use `cryptography.hazmat.primitives.ciphers.aead.AESGCM` and managed KMS API. Catch invalid tag as security incident, not fallback to plaintext. Secret fields never in DTO response/repr, exception body, validation error `input`, APM traces, access logs, metrics, outbox. Filter request body capture centrally; use allowlisted structured fields rather than regex alone. Write audit entry secret access actor/attempt/time, not secret value.

### 9.3. Credential Broker authorization

`POST /internal/v1/attempts/{id}/credential`: require valid service session, provider ownership of attempt, matching assigned account/credential version, valid command claim fence, allowed phase and scope. No generic `GET /credentials/{id}` or «list all passwords» for workers. For health/auth commands not associated with a generation, use separately scoped account-check/auth claim with same provider identity checks. Account lookup from persisted attempt, not caller request. Return minimal usable credential via TLS/no-store; in process memory only. Workers must not directly read PG or Redis Auth. Before external call revalidate claim and account permissions; no new submit if revoked/draining; existing poll handled according to pinned policy. External credential can be compromised by a malicious authorized worker, so trust/deployment isolation remains required.

### 9.4. Redis Auth external token store

```text
auth:v1:provider:{provider}:{account_id}:{credential_version}:access
auth:v1:provider:{provider}:{account_id}:{credential_version}:refresh
auth:v1:provider:{provider}:{account_id}:{credential_version}:session
auth:v1:provider:{provider}:{account_id}:{credential_version}:refresh_lock
```

Token values encrypted AEAD, separate key/AAD per token type, session_version and expires_at metadata, TTL aligned with vendor (access safety margin e.g. 30–60s only when actual expiry allows; never extend vendor lifetime). Refresh without known expiry uses approved bounded retention, not forever. No email or raw token in Redis key names. API-key-only adapter reads PG secret through broker and does not fabricate tokens.

Refresh algorithm (broker orchestrates; provider-specific auth handler invoked via scoped authenticated internal protocol, core never imports it):

```text
get valid access for exact provider/account/credential version
if present: return decrypted access after authorization
acquire Redis lock SET lock random_owner NX PX ttl
if not acquired: bounded wait + reread or reschedule command
reread token pair under lock; if another owner refreshed, return current
record refresh operation intent/version in Redis (no PG token values)
invoke official refresh flow, bounded timeout, renew lease with owner check
if definitive success:
  Lua checks lock owner + session_version + not revoked
  atomically replaces access/refresh values + TTL + increment version
  preserve old refresh if omitted only if vendor specifies this
if definitive invalid refresh:
  authorized reauth with permanent PG credential, or mark reauth_required
if ambiguous result / lost lease:
  do NOT replay possibly consumed refresh token; pause/reconcile/reauth
finally compare-and-delete lock only if own value matches
```

A lock TTL alone does not guarantee one external refresh when process pauses/failover occurs. Lease renewal, fencing/CAS and a persisted Redis refresh-in-progress marker prevent stale writes and blind subsequent attempts; if lock lost with unknown remote outcome require reconciliation. Redis crash can lose marker or newest rotated token; recover conservatively (invalidate uncertain sessions, reauth). For critical refresh requiring stronger durability set appropriate fsync/HA after risk review, never claim exactly-once. Limit refresh concurrency per account, avoid thundering herd; avoid logs from HTTPX including Authorization/cookies.

**Acceptance 07:** bulk add 100 accounts per provider, group by provider, no files; ciphertext differs for same secret; wrong AAD fails; service A cannot get service B or unassigned credentials; 100 concurrent refresh requests normally one refresh owner; rotated pair atomic; lost response/lock loss does not blindly refresh; Redis down/empty requires safe recovery; rotation and admin revocation work without gateway restart; secret scan of PG dumps (test fixture), Redis metadata, CH, MQ, logs and images verifies placement rules.

## 10. Этап 08 — публичный API генераций

**Цель:** пользователь видит доступные модели, получает цену, создаёт durable job и читает историю. Очередь может быть временно недоступна.

### 10.1. API contracts

| Method | Path | Implementation |
|---|---|---|
| GET | `/v1/providers` | approved providers, availability; no account details |
| GET | `/v1/models` | canonical models, operations, approved schema, prices, availability |
| POST | `/v1/generations/quote` | validate input and price; no hold, price version/expiry |
| POST | `/v1/generations` | required Idempotency-Key, atomic creation+hold, 202 + Location |
| GET | `/v1/generations/{id}` | own status/result/billing, no external account details |
| GET | `/v1/generations` | cursor, status/model/date filters, max limit 100 |
| POST | `/v1/generations/{id}/cancel` | idempotent request; terminal return existing |
| POST | `/v1/assets/uploads` | signed upload intent, pending asset ownership |
| POST | `/v1/assets/{id}/complete` | confirm validated upload (stage 12) |

Request (illustrative):

```json
{
  "operation":"text-to-video",
  "provider":"auto",
  "model":"mock-video",
  "prompt":"A calm ocean sunset",
  "parameters":{"duration":5}
}
```

Validate prompt and parameter limits, approved route model compatibility, input asset ownership, user quotas, pricing version. Use bounded JSON Schema validator, reject external refs, deny unknown provider operations. If quote expiry/pricing mismatch → explicit re-quote; never silently charge higher than approved price. MVP: if caller sends quote_id/version, require matching normalized request and user, valid expiry; otherwise return current price and use documented create policy. Before production decide whether quote is mandatory for each request. Request hash computed from normalized validated canonical DTO including provider/failover preference, asset IDs, parameters and effective quote reference; deterministic JSON with sorted keys/defined number normalization. No raw bearer/idempotency header in logs.

### 10.2. Create transaction

```text
authenticate and validate input shape
look up existing (user_id,idempotency_key) before current route/price checks
  if found and same request_hash -> existing generation response
  if found and different hash -> 409 IDEMPOTENCY_CONFLICT
resolve approved catalog/price, validate assets
check runtime availability (if no compatible online route at all -> 503/422, no hold)
BEGIN
  lock user/wallet (and user limits if used), recheck account active
  recheck same idempotency key (concurrent create)
  enforce pending/active limits under consistent lock
  revalidate price version and approved catalog snapshot
  INSERT generation queued, price snapshot, next_action_at=now()
  reserve wallet, INSERT hold and ledger
  INSERT generation event and sanitized analytics outbox fact
COMMIT
return 202 Accepted, Location: /v1/generations/{id}
```

If all accounts temporarily busy but compatible enabled route exists, accept into bounded queue (with hold/deadline) rather than promise immediate start. If no approved model/route at all → 422; if route exists but all providers offline at admission → 503 (existing accepted tasks wait/reconcile). Registry race after admission is normal; scheduler handles it. API must not perform remote submit. Idempotency lookup precedes live price/availability changes so retry returns existing job even if model disabled since first request. Unique constraint remains final protection; on unique violation rollback and reread committed row, verify hash. Never reserve outside generation transaction. Business errors use `{error:{code,message,request_id}}`; map 401/403/404/409/422/429/503. Don't expose upstream raw error bodies.

Sample response:

```json
{"id":"0f44d353-4919-4313-a0a7-6c8c0eb8e6ab","status":"queued","model":"mock-video","provider":null,"billing":{"unit":"CREDIT","quoted":30,"reserved":30},"result":null}
```

Public status can map internal retry/reconciliation to safe processing detail. History reads PG, not CH. Pagination stable order `(created_at DESC,id DESC)`; encode cursor with version and validated values; no unbounded OFFSET. User cannot query another tenant using arbitrary user_id. Do not return permanent vendor result URLs, account ids, credentials, internal exceptions.

**Acceptance 08:** no route does not create hold; 100 repeated POST same idempotency key → one generation/hold; conflicting payload → 409; accepted tasks visible after gateway restart; RabbitMQ down does not lose committed job; concurrent quota/insufficient balance safe; history cursor and tenant isolation tests.

## 11. Этап 09 — Dispatcher и балансировка

**Цель:** безопасно назначить работу нескольким совместимым провайдерам и аккаунтам; параллельность гарантируется БД, не UI или локальным семафором.

### 11.1. Планировщик

Dispatcher loop (separate process): fetch due queued/retry_wait jobs, small batches, bounded concurrency. Use PG `FOR UPDATE SKIP LOCKED` for job claiming. Redis registry snapshot outside DB transaction; rate limit reservations conservative (if PG transaction fails, wasted rate token acceptable, not overshoot). Re-read PG account/model/price eligibility in transaction. No long locks while scanning thousands of accounts. Apply FIFO with aging/tenant fairness; configure per-user pending limit, deadline, retry backoff. If no account available: set `next_action_at` with jitter, leave hold; avoid tight loop. Wake-up signals optional; durable due jobs PG remains authoritative.

Routing in layers:

1. Approved canonical model + operation + exact parameter schema; explicit provider restricts choices, auto can switch only compatible model/options. Don't substitute model quality/resolution silently.
2. Enabled provider, live compatible ready instance(s), health, quota, configured routing priority, provider cost rules. Unknown vendor costs/balances require explicit bounded policy; default deny. `provider-wide` quota scope respected across accounts.
3. Eligible account: status active, allowed model, active valid credential, cooldown elapsed, sufficient fresh spendable provider balance (if known), available slots, health, unit matches price. Score: provider priority, utilization ratio, account priority, least recently assigned, stable tie-break ID. No ClickHouse queries in hot path.
4. Atomically claim account row and reserve provider slot + estimated vendor cost; create attempt with pinned provider/account/credential/model snapshots; update generation dispatched; insert command outbox. If candidate locked, choose next; no false no-capacity failure (reschedule). Provider credentials themselves not loaded during routing.

### 11.2. Atomic reserve (SQL shape, adapt to final schema)

```sql
SELECT a.id
FROM providers.provider_accounts AS a
JOIN providers.account_model_access AS ma ON ma.account_id = a.id
WHERE a.provider_id = :provider_id
  AND ma.provider_model_id = :route_id AND ma.enabled
  AND a.status = 'active'
  AND a.active_tasks < a.max_concurrent_tasks
  AND (a.cooldown_until IS NULL OR a.cooldown_until <= now())
  AND a.balance_unit = :cost_unit
  AND a.balance_checked_at >= :fresh_after
  AND a.balance - a.reserved_balance >= :estimated_cost
  AND EXISTS (SELECT 1 FROM security.provider_credentials c
              WHERE c.account_id = a.id AND c.purpose = 'generation'
                AND c.status = 'active'
                AND (c.expires_at IS NULL OR c.expires_at > now()))
ORDER BY a.active_tasks::numeric / a.max_concurrent_tasks,
         a.priority, a.id
LIMIT 1 FOR UPDATE OF a SKIP LOCKED;
```

This example intentionally supports known-balance routes only. Add separately approved risk-limited policy for unknown-balance providers; NULL != unlimited. Include provider enabled, health, account/model access and version verification in real query/UoW. Add `last_assigned_at` field for fair tie-break if required. Composite FK on provider/model/credential ensures matching account. Credential rotation and account changes acquire same account lock so reservation pins coherent active version. A provider-wide concurrency cap if applicable must also reserve atomically (dedicated quota row with globally consistent lock order; document ADR). `UPDATE account SET active_tasks=active_tasks+1,reserved_balance=reserved_balance+:cost`, insert reservation (`held`) and attempt, state transition + outbox all same PG commit. Never release based only on worker heartbeat, lease expiry or user timeout: remote job may still occupy slot.

### 11.3. Rate limiting and reconciliation

Redis Runtime token bucket/sliding window via Lua, scope keys `provider`, `account`, `user`, `endpoint/operation`. For each outbound API call, including poll/refresh if counted, enforce relevant rate limits before call. On 429 use verified Retry-After (seconds/date), bounded cooldown + jitter; provider-wide 429 pauses whole provider if known. Do not switch accounts to bypass global quota or restriction. If Redis loses limiter state, initialize conservatively, pause calls until safe reset/window according to policy. For provider capacity, PG `provider_reservations` is source of truth. Reconciliation counts held reservations and compares materialized counters; alert on mismatch; correct transactionally with audit only after verified evidence. Balance sync must distinguish snapshot observed from upstream vs locally reserved cost to avoid subtracting same spend twice; if vendor balance updates while active jobs already debited, conservative reserve overestimation acceptable until adapter cost semantics documented. Keep spend limit and freshness separately.

**Acceptance 09:** 100 concurrent jobs across 5 dispatcher replicas and 3 account slots → never more than 3 held/remote-active jobs per account; explicit provider never silently failovers; cooldown/global limits; stale/unknown balance blocked by default; paused/draining account no new attempts; crash after reserve preserves slot and outbox; wallet hold remains single across retries.

## 12. Этап 10 — RabbitMQ, outbox/inbox и claim

**Цель:** не терять задачи при crash, duplicate delivery и broker restart.

### 12.1. Topology

| Exchange | Type | Bindings |
|---|---|---|
| `generation.commands.v1` | direct durable | routing key provider slug → `generation.<provider>.v1` |
| `generation.events.v1` | topic durable | `attempt.*` → `core.state.v1`; sanitized `generation.*`, `billing.*`, `provider.*` → analytics as configured |
| `generation.dlx.v1` | topic durable | invalid/poison messages → dedicated DLQ per queue |

Use persistent messages, manual acknowledgements, bounded prefetch (initial 4–8 short commands per replica, tune). Quorum queues for multi-node production HA, durable single-node dev is not HA. Provider queue shared by replicas; queue created and bound by authorized worker at startup, exchange core declares idempotently; keep durable queue during worker outage. ACL restrict consume/configure to own provider. **Security:** AMQP message body/provider field is not sender identity. If shared event exchange cannot prove source identity through ACL/routing policy, worker reports attempt outcomes via authenticated internal HTTP, core persists and publishes events via its own outbox. Prefer this HTTP path for MVP external submit results (immediate durable ack); only trusted core publishes authoritative state/billing/analytics events. If direct worker events retained later, broker enforces per-provider routing permissions or separate exchange and validates binding/provenance; do not rely on raw headers. This is a recommended implementation refinement to §9 spec; record ADR.

### 12.2. Transactional Outbox

Every business mutation that emits command/event writes `integration.outbox` in the same PG transaction. Relay process:

1. Claim due unpublished rows `FOR UPDATE SKIP LOCKED`, set lease_token/lease_until/attempt count, commit.
2. Publish outside transaction with stable `message_id = outbox.id`, delivery mode persistent, `mandatory=True`, publisher confirms enabled, returned/unroutable messages treated as failure. Set channel `on_return_raises=True` or equivalent verified by installed aio-pika version.
3. After successful confirm and no return, update `published_at` WHERE lease_token matches; otherwise retry with backoff and clear/expire lease; alert on max age. Crash after publish before update → duplicate delivery expected.
4. Retain published outbox rows for defined replay/audit period, then archive/delete based on policy; never delete unpublished. Backpressure alert by row count/oldest age; ClickHouse outage must not fill PG disk unbounded.

```python
# illustrative publisher; called after acquiring durable DB lease
channel = await connection.channel(publisher_confirms=True, on_return_raises=True)
exchange = await channel.get_exchange(row.exchange_name, ensure=True)
await exchange.publish(
    aio_pika.Message(body=row.payload_bytes,
                     message_id=str(row.id),
                     content_type="application/json",
                     delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
    routing_key=row.routing_key,
    mandatory=True,
    timeout=publish_timeout,
)
# Mark published only on confirmed, successfully routed publication.
```

Verify installed aio-pika confirm result and return semantics in integration tests; handle negative/unknown confirm as failure. Don't mark sent just because socket write succeeded.

### 12.3. Inbox and worker claim

Core consumer: parse/validate schema; begin transaction; `INSERT integration.inbox(consumer_name,message_id) ... ON CONFLICT DO NOTHING`; if inserted apply transition and outbox/ledger in same transaction; commit → ACK. If duplicate → ACK after reading committed result. Malformed/unrecognized version → reject no requeue/DLQ, alert. Transient DB outage → controlled backoff/reconnect, no hot-loop nacks. Inbox cleanup only after maximum supported replay horizon or retain business-effect keys longer.

Worker command: cannot use a local inbox as protection for remote side effects. Call `/internal/v1/attempts/{id}/claim` with command ID/type, expected fence, service identity. Control atomically checks attempt state and lease, allocates command-specific claim token/version, durable state. Duplicate/stale command returns no-op/terminal or known existing external ID. Claim scope includes provider/account/action, expiry and fence. For submit, persist `submitting` intent **before** calling external endpoint; for poll, require known external id. Worker persists response through internal API idempotently, core commits state and next action/outbox; only then ACK broker. If worker crashes after submit, no second blind submit; recovery in next stage. Lease fence prevents stale internal state mutation; cannot fence external vendor side effect unless vendor supports idempotency.

**Acceptance 10:** duplicate command/event, publish before sent flag crash, commit before ACK crash, mandatory unroutable, expired lease, broker restart, malformed command to DLQ, unauthorized worker outcome denied; no duplicate billing or unsafe remote submit. Integration tests assert both PG state and fake upstream call count.

## 13. Этап 11 — state machine, polling, retries и recovery

**Цель:** выполнить полный жизненный цикл без долгого unacked consumer и без двойного внешнего вызова.

### 13.1. Состояния

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> dispatched
  queued --> cancelled
  queued --> expired
  dispatched --> submitting
  dispatched --> retry_wait: safe pre-submit failure
  submitting --> processing: external ID persisted
  submitting --> needs_reconciliation: ambiguous submit
  submitting --> retry_wait: definitive retryable rejection
  submitting --> failed: definitive permanent rejection
  processing --> uploading: vendor success
  processing --> retry_wait: definitive retryable terminal failure
  processing --> failed: definitive permanent terminal failure
  processing --> cancel_requested
  cancel_requested --> cancelled: upstream confirms
  cancel_requested --> processing: cancel unsupported/rejected
  cancel_requested --> uploading: completion wins
  needs_reconciliation --> processing: verified existing job
  needs_reconciliation --> retry_wait: verified no job / safe retry
  needs_reconciliation --> failed: verified terminal failure
  uploading --> completed: asset durable + settlement
  uploading --> failed: terminal media failure under policy
  retry_wait --> dispatched
  retry_wait --> expired
  completed --> [*]
  failed --> [*]
  cancelled --> [*]
  expired --> [*]
```

Diagram is generation-level summary; use exact status enums from spec for attempts and define full transition table in code. Add cancellation for queued/retry_wait/dispatched before external submit via transactional guard. Distinguish `generation.status` vs `attempt.status` and independent provider reservation. Terminal transitions not overwritten by late poll/webhook. Claim, generation state_version and attempt version/fence enforce order; state service single place for state transitions. Persist transition events and schedule next action in same transaction. Don't infer active external completion from UI status or process timeout.

### 13.2. Submit

Worker receives attempt.submit, claims, obtains credential, maps input to vendor schema, sets HTTPX timeouts. Pass stable external idempotency key `attempt_id` where vendor officially supports it. If vendor returns external job id, immediately persist it through `/internal/v1/attempts/{id}/submit-result` (internal idempotent API), with safe status/estimated cost. If result synchronous, persist external result reference and schedule media. If request not sent and proven safe, classify pre-submit retry; if definitive upstream rejection, map error. **Timeout/read error after request may have been accepted => `needs_reconciliation`, not generic retry.** Do not discard successful response if claim expired: report via authenticated reconciliation endpoint and verify account/job relation; do not overwrite newer state. No DB transaction spans external HTTP.

### 13.3. Poll and cancel

Scheduler selects due attempts with external ID and `next_poll_at`; creates short poll command in outbox under lock, advances schedule/claim to prevent duplicate queued poll. Worker claims, uses same provider/account/pinned credential version, calls official status endpoint. Running → next poll backoff (initial e.g. 3–10s, vendor policy); success → store result_ref + provider terminal evidence, schedule media; failed/cancelled definitive → release slot exactly once and decide retry/final settlement. External slot can be released at verified terminal even while media upload continues; user hold remains until media settlement. Avoid long sleeps in consumer. If webhook supported, verify signature/replay/timestamp using vendor documented scheme, map external id scoped by account, dedup event, route through same state machine; polling fallback for missing webhook. Never trust raw webhook URL result without media validation.

Cancel queued: lock wallet → generation → hold, mark cancelled, release hold and any unsent reservation. Cancel dispatched/submitting: race-safe claim check, if external submit possibly happened do not release provider slot; set cancel_requested/reconcile. Cancel processing: call vendor cancel only if supported, confirmation required; if completed concurrently follow documented policy (MVP completion wins when deliverable ready). If upstream cancel unsupported, return explicit status and preserve ongoing job, not fake cancellation. User-facing cancel result means request accepted, not external cancellation guarantee.

### 13.4. Error mapping and retry policy

| Error | Action |
|---|---|
| INVALID_INPUT / POLICY_REJECTED | terminal failed, release hold after definitive rejection; no retry |
| AUTH_INVALID | attempt refresh/re-auth once if safe and supported; disable/re-auth account if definitive; no blind submit |
| RATE_LIMITED | honor Retry-After, cooldown proper scope, retry only safe command |
| INSUFFICIENT_PROVIDER_FUNDS | mark unavailable, recheck balance, failover compatible route only after definitive no active job |
| TEMPORARY_UPSTREAM | poll retry; submit retry only if proven rejected/not accepted or verified vendor idempotency |
| SUBMISSION_UNKNOWN | hold slot, escalate reconciliation; query by official client key/external lookup if available |
| MEDIA_TEMPORARY | retry download/upload same result, no new generation |
| REDIS_AUTH_UNAVAILABLE | pause token-dependent command, retry later; no fallback to files/PG tokens |
| REDIS_RUNTIME_UNAVAILABLE | stop new routing/mandatory rate limited calls; recover heartbeat |
| PG_UNAVAILABLE | no new external untracked submit, reject core mutations 503 |

Retry budget initial max 3 new attempts per generation (configurable); independent poll/HTTP retry budgets and total deadlines. Exponential backoff + jitter, cap; scheduler PG due times. Unknown job never starts new attempt merely due to retry budget/timeout. Reconciliation process scans stale submitting/processing/unknown and repairs using authoritative vendor lookup; if no lookup/idempotency, operator decision with evidence required, alert and retain slot until verified safe. For vendor job terminal release provider reservation via conditional `UPDATE ... WHERE status='held' RETURNING ...`, decrement counters only if changed; reconcile provider cost separately. Never decrement on duplicate event.

**Acceptance 11:** worker killed before submit, after remote accept before DB persistence, after external ID persisted, during poll; each scenario tested. Unknown submission does not auto-resubmit; other replica polls existing job; cancellation race produces single terminal state; no slot released for still-running job; 429 honored; retry bounded; all terminal outcomes audited.

## 14. Этап 12 — медиа, settlement и первый полный E2E

**Цель:** пользователь получает реальный файл, а не только внешний URL; статус и баланс согласованы.

### 14.1. S3 media service

Private bucket, object key generated server-side (e.g. `users/{user_uuid}/generations/{generation_uuid}/{asset_uuid}.mp4`), never use arbitrary user-supplied path. Metadata in `generation.assets`: owner, generation, kind, MIME, byte size, checksum where supported, storage state. `POST /v1/assets/uploads` returns short-lived presigned upload for authorized pending record; `/complete` validates HEAD/size, MIME magic bytes and ownership. Limit file sizes/dimensions/duration per operation; quarantine invalid inputs; cleanup unfinished uploads. Do not rely solely on browser MIME or ETag as cryptographic checksum (multipart ETag not guaranteed content hash).

Media worker retrieves result reference from trusted attempt, verifies URL against provider-specific allowlist, HTTPS, redirects disabled or revalidated, DNS/IP checks on each hop, no localhost/private/link-local/metadata addresses, bounded download size, timeout, content validation. Use egress policy/proxy to mitigate SSRF/DNS rebinding. Signed vendor URLs may contain credentials; do not persist query string in events/logs; if sensitive reference is necessary for retries, store it encrypted with appropriate TTL in Redis Auth only when it is an auth/session secret, or persist safe vendor job ID and obtain fresh result link through official API. No arbitrary URL import in MVP.

Stream data to object storage with bounded buffer/multipart, do not load full video into memory. Deterministic asset id/object key per generation/output index, verify on retry. External side effect S3 write not atomic with PG: write object first, verify, then PG transaction publishes asset; orphan cleanup job checks no committed reference after safe grace period. A retry of upload must not call generate again. Presigned GET short TTL (e.g. 5 min), only after asset ownership and active user checks. Never return bucket credentials or long-lived public URL.

### 14.2. Complete and charge

```text
upload and verify output object outside transaction
BEGIN
  lock user wallet -> generation -> attempt -> hold
  confirm generation still uploading and output matches current attempt
  insert/update durable asset metadata (unique deterministic asset key)
  capture hold, update wallet + ledger (operation key settle:generation_id)
  update generation completed, captured price, finished_at, version
  insert terminal event and sanitized analytics/notification outbox rows
COMMIT
```

Provider reservation already released only after verified remote terminal state. If still held, lock account then release exactly once in same transaction as applicable, respecting global lock order. If upload fails transiently, schedule same object attempt with backoff; if terminal media failure after budget, user hold released per MVP policy and provider spend recorded as incurred cost. No duplicate charges if object written twice. User sees result only after durable metadata + settlement commit. Notification consumer optional: signed user webhook, event id, retries, endpoint ownership/SSRF protection, no secrets. Do not block completion on notification success.

### 14.3. First E2E — required before analytics/real vendors

Boot core + mock upstream + one provider worker. Create approved mock route and price 30 CREDIT; add fake provider account with max_concurrent_tasks=2; register test user and credit 1000. Submit generation with Idempotency-Key; check available=970, reserved=30. Poll GET until completed; verify valid PNG/MP4 through presigned URL, available=970 reserved=0. Repeat same request → same id; failed generation → full hold released; 2 workers share limit; history contains both jobs. Start mock-b as a new independent provider while core remains online, approve compatible route, add account, verify auto routing uses it. Record gateway container ID/start timestamp before and after.

**Acceptance 12 / MVP gate A:** runnable end-to-end mock flow from auth to output and history; no paid external API needed. Verified balance, queue, reservations, failure scenarios and no restart. Record actual test logs/artifacts (sanitized), not just screenshot of UI.

## 15. Этап 13 — ClickHouse analytics

**Цель:** аналитика не нагружает PostgreSQL и не участвует в принятии финансовых решений. Данные могут отставать, но отчёт не удваивает факты.

### 15.1. Таблицы и события

Use separate ClickHouse migration runner with version/checksum ledger; no PG Alembic migration mixing. Start with one canonical immutable `analytics.domain_events` or the explicit fact tables in spec §6, then project typed facts. Minimum facts: generation terminal event (user pseudonymous id, model, provider, quoted/captured credits, latency/status); attempt terminal event (provider/account pseudonymous id, external cost/unit, error code, duration); billing ledger event (wallet/user pseudonymous id, available/reserved delta, unit, operation id); provider health event (status, observed balance/unit, latency). Do not send prompt, email, password, tokens/digests, cookies, raw vendor responses, signed URLs or unredacted IP. Event payload allowlist, schema version. User/account identifiers in analytics can still be personal/pseudonymous data; restrict access and retention.

Illustrative raw event schema; align table names and typed facts with §6 spec before migration:

```sql
CREATE TABLE IF NOT EXISTS analytics.domain_events
(
    event_id UUID,
    event_type LowCardinality(String),
    schema_version UInt16,
    occurred_at DateTime64(3, 'UTC'),
    ingested_at DateTime64(3, 'UTC') DEFAULT now64(3),
    user_ref Nullable(UUID),
    generation_id Nullable(UUID),
    attempt_id Nullable(UUID),
    provider LowCardinality(String),
    model LowCardinality(String),
    status LowCardinality(String),
    error_code LowCardinality(String),
    credits_delta Int64,
    provider_cost Decimal(24, 8),
    provider_cost_unit LowCardinality(String),
    duration_ms UInt64,
    event_version UInt64
)
ENGINE = ReplacingMergeTree(event_version)
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (occurred_at, event_id);
```

Identical logical event retries MUST keep exact same occurred_at and event_id (same partition/sort key) and immutable payload; correction uses distinct event or explicitly versioned same key. `ReplacingMergeTree` deduplicates eventually, not immediately. For exact reports use `FINAL` on bounded date windows or explicit grouping/argMax by stable event key. Don't build additive materialized view over duplicates then assume source merges fix totals — they don't automatically retract prior inserts. For scale build deduped batch rollups/recompute affected windows with versioned strategy after benchmarks. Avoid `OPTIMIZE FINAL` as routine dedup query.

### 15.2. Ingestion

PG transaction writes sanitized domain outbox events with stable event_id. Relay publishes to durable `analytics.events.v1`; ingestor consumes, validates whitelist and schema, accumulates bounded batches (initial 500–2000 rows or 1–2s flush; tune), inserts ClickHouse via clickhouse-connect. ACK each message only after successful batch insert; lost ACK can duplicate insert, exact query dedups. On unavailable CH: backoff, pause consumer and let broker buffer, monitor backlog/disk; no gateway readiness dependency. Failed schema event quarantined with safe reason, alert and controlled replay. Retain source events/outbox for agreed replay horizon; replayer reuses IDs and timestamps. If retention elapsed, full rebuild requires source archive; not claim infinite replay.

### 15.3. Reports

| Report | Definition / caveat |
|---|---|
| Generation volume | count distinct terminal generation IDs by time/model/provider/status |
| Success rate | completed / terminal count, separate user cancellations and pending |
| Queue latency | dispatched_at-created_at; p50/p95/p99 |
| End-to-end latency | finished_at-created_at, stratified by operation/model |
| Account utilization | held slot-seconds / configured capacity over interval (requires time-series capacity history) |
| Vendor errors | distinct attempts/commands by provider and normalized code |
| Vendor cost | sum cost by actual unit and provider, unknown costs tracked separately |
| Revenue/margin | captured credits not automatically cash revenue; convert using approved accounting policy, purchase/refund/FX facts; margin only same currency/time basis |
| User cohorts | pseudonymous user_ref, first-generation/cohort and retention window |

Example safe dedup query:

```sql
SELECT provider, count() AS completed_generations
FROM analytics.domain_events FINAL
WHERE event_type = 'generation.completed'
  AND occurred_at >= {start:DateTime64(3)}
  AND occurred_at < {end:DateTime64(3)}
GROUP BY provider;
```

Expose `/admin/v1/analytics/*` with date range max, query timeout, read-only CH role, report `as_of`/ingestion lag, no user auth tokens. Reconcile test interval with PG canonical events; report eventual consistency explicitly. No direct ClickHouse query for user's current wallet or history. Decide retention/erasure strategy, including events, snapshots, backups and rollups, before production.

**Acceptance 13:** duplicates before merges still produce exact report; CH down 10 min (test) → user core works, backlog drains; replay same events no double counts; safe schema excludes credentials; PG vs CH reconciles for completed test interval; dashboard reports lag.

## 16. Этап 14 — административное управление и payments

**Цель:** оператор управляет платформой без SQL ручных изменений и redeploy.

Implement routes from spec §12.1 grouped into routers with permissions: providers and catalog approval, workers live status, accounts CRUD/import/rotation/reauth, check balance/health, user wallets/adjustments, generations support, attempt reconcile, queue/DLQ, analytics. Every mutation audited: actor, resource id, safe before/after fields, request id, reason, timestamp. Use idempotency for financial and bulk operations; validation and explicit conflict responses. Admin UI optional; OpenAPI plus CLI/admin API sufficient for backend MVP. No API returning decrypted credentials list.

Operational actions: disable provider (stop assignments, drain existing jobs); account draining (same); reenable after health/authorization check; change limits/priority; approve model/price; pause model without changing existing price snapshots; manually resolve unknown attempt only with recorded upstream evidence. Queue redrive requires checking message type, current state, fence and safe retry; use new scheduled command where appropriate, not blind DLQ mass replay. Separate support/read vs admin financial/credential roles; MFA/SSO production.

Payment integration is product-dependent, not a precondition for mock MVP. Once PSP/currency/tax/refund policy chosen, implement `billing.payment_orders`: create order with immutable credit conversion, PSP idempotency, external payment ID unique; signed webhook verifies raw request under documented PSP algorithm, replay/dedup, validates amount/currency/order status, locks wallet+order, credits ledger once, emits event. Never credit based on frontend redirect; refunds/chargebacks append compensating ledger entries under explicit policy for already-spent credits. Test provider sandbox. No card data in PG. Until PSP chosen, expose only test/admin adjustments and mark payments feature disabled; do not fake paid status.

**Acceptance 14:** operator can add/disable 100 accounts and approve routes, adjust wallet with audit, handle reconciliation without SQL; support cannot see secrets or adjust funds; duplicate webhook credits once if payments enabled; disabled accounts/provider not newly routed; existing jobs drain safely.

## 17. Этап 15 — реальные Pika, PixVerse, Higgsfield и будущие сервисы

**Цель:** добавлять провайдеры по одному через SDK, не менять core при наличии совместимых операций.

### 17.1. Discovery checklist before coding each integration

Создать `providers/<slug>/docs/vendor-contract.md` и заполнить по официальной документации/разрешённому тестовому API: authorization types and scopes; official endpoints for submit/poll/cancel/account balance; model IDs and parameter/output schema; quotas per key/account/org, concurrent job limit, rate-limit headers; estimated/actual costs and units, charge on failure/cancel; idempotency/lookup support; webhook signatures/retry; URL expiry/media transfer; policy on multiple authorized accounts, automation and data retention. Record URL, date checked, version, tested behavior vs assumptions. Если endpoint/auth unsupported — capability false, not fabricated. If official API only accessible via partner/provider intermediary, obtain authorized access, document provider identity/cost; do not reverse engineer private web login or bypass access restrictions.

### 17.2. Adapter package template

```text
providers/<slug>/
  pyproject.toml
  Dockerfile
  compose.yaml
  manifest.json                 # no credentials; actual approved capabilities
  src/<slug>_worker/
    main.py                     # SDK runner/registry/consumer lifecycle
    adapter.py                  # submit/poll/cancel/account check
    auth.py                     # supported auth/refresh/reauth only
    client.py                   # HTTPX, timeouts, rate-limit handling
    mapping.py                  # parameters, result and error mapping
    models.py                   # provider-specific request/response DTOs
  tests/
    test_contract.py
    test_auth.py
    test_mapping.py
    test_failures.py
  docs/vendor-contract.md
```

`main` loads config, instantiates SDK runtime with adapter, bootstraps service identity and joins registry. SDK runner provides command parse/claim, credential broker, timeouts, result reporting, heartbeat and graceful shutdown. `client` uses shared AsyncClient, endpoint allowlist, TLS verification, bounded retries for safe reads only; don't configure generic auto-retry for POST submit. Handle provider-specific error/status normalization. `manifest` declares actual capabilities and supported operation schema. Only auth handler needs refresh token, generation handler normally needs access/API key. Use sandbox account and spending cap for smoke test.

### 17.3. Deploy without restart

External network already exists. New provider project uses only nonsecret config and image/SDK; service bootstrap via trusted launcher or workload identity. Example Compose skeleton (not complete runnable deployment):

```yaml
services:
  worker:
    build:
      context: ../..
      dockerfile: providers/pika/Dockerfile
    restart: unless-stopped
    environment:
      PROVIDER_SLUG: pika
      CONTROL_API_URL: http://control-api:8000
      RABBITMQ_HOST: rabbitmq
      AUTH_MODE: ${AUTH_MODE:-bootstrap}
      # Dev launcher injects only machine bootstrap credential at runtime.
      # No provider logins/passwords/access/refresh in env or files.
    networks: [generation-network]
networks:
  generation-network:
    external: true
    name: generation-network
```

Use trusted launcher to inject dev machine identity; do not assume above YAML alone performs authentication. Provision service identity and broker ACL through admin/control API; initialize account credentials through admin API directly into PG; worker starts queue consumer, registers, admin approves models/prices/access; verify health and token/session state. Commands below assume compose build context as shown and launcher already established auth:

```bash
docker compose ps gateway dispatcher
docker compose -p provider-pika -f providers/pika/compose.yaml up -d --build
docker compose -p provider-pika -f providers/pika/compose.yaml up -d --scale worker=5
```

No container_name for scaled service. Each replica unique instance_id; common provider queue/account pool. Check `/admin/v1/workers`, `/v1/models`, approve route, run authorized smoke. Record unchanged gateway/dispatcher IDs and start timestamps. Add account while replicas running, check new capacity visible. Disable provider and drain; start another compatible provider and verify auto failover only where semantics/pricing/permissions match. Upgrade adapter independently; SDK breaking version negotiated, rolling drain old versions before retirement. If new operation truly requires new core semantics (not just schema), version core contract via ADR; hot plug guarantee applies to supported protocol/operations, not arbitrary future behavior.

**Acceptance 15:** each authorized adapter passes SDK contract tests + sandbox E2E, provider-specific behavior documented, no core vendor imports/restart, no credentials files or tokens PG, no exceeding limits, unsupported features explicit. If real access unavailable, mark adapter BLOCKED, keep mock platform working; don't claim successful integration.

## 18. Этап 16 — reliability, security, observability and release

### 18.1. Metrics and logs

Use JSON logs and correlation IDs across gateway, outbox, broker, worker, state and media. OpenTelemetry trace context in safe headers, no secret request bodies; disable automatic HTTP header/body collection for sensitive routes. Prometheus low-cardinality labels: provider, operation, status, normalized error. Never task/user/account IDs as labels; detailed analytics in CH. Metrics: API p95/p99, accepted tasks, pending oldest age, outbox lag/unpublished, MQ ready/unacked/DLQ, registry ready instances, active/reserved mismatch, submit unknown count/age, poll lag, auth refresh errors, rate limits, Redis memory/rejected writes, PG locks/pool saturation, CH lag, S3 failures, wallet reconciliation violations. Alert with runbook link and owner. Define SLOs as proposed targets not vendor guarantees: p95 create <300ms under agreed load, normal analytics lag <60s, no double billing in tests, no lost accepted tasks in tested recovery cases. Measure before asserting capacity.

### 18.2. Test matrix (release gates)

| Scenario | Required assertion |
|---|---|
| Core starts with no provider | healthy; unsupported/no-route response; no hold |
| Hot plug mock-b, add accounts | no gateway/dispatcher restart; new route after approval |
| 100 requests, wallet covers 10 | exactly 10 holds; no negative balance |
| 5 dispatchers / 3 provider slots | max 3 held/remote-active; no overbooking |
| Duplicate POST and MQ events | one generation/hold/settlement; same response on retry |
| PG commit before publish crash | outbox recovers after restart |
| Publish confirm before sent flag crash | duplicate safe; consumer effect once |
| Crash after external submit before ID | unknown/reconciliation; no blind duplicate |
| Kill worker after ID | another replica polls same external job/account |
| Cancel vs complete concurrent | one terminal state and one settlement |
| 429/provider global quota | correct cooldown; no bypass via different account |
| Expired/rotated refresh, 100 callers | single owner normal case; CAS; ambiguous refresh safe |
| Redis Auth outage or restore | fail closed, reauth uncertain state, no token files/PG fallback |
| Redis Runtime outage/restart | no unsafe new assignment; registry rebuild and conservative rate limits |
| ClickHouse outage/replay | no core outage; exact dedup reports |
| S3 failure/retry | same result upload; no new generation/capture duplicate |
| Provider/service credential rotation | scope and pinned versions safe; audit |
| Cross-tenant/other-provider request | denied; no secret exposure |
| Invalid manifest/unknown schema | rejected/quarantined; no paid execution |
| Webhook signature/replay (if enabled) | invalid rejected; duplicate credit once |
| Backup/restore | documented recovery incl. key availability, sessions and object metadata |

Write unit tests for pure selection/price/state transition/crypto wrappers. Integration tests run actual PostgreSQL with separate connections for locks; actual RabbitMQ, Redis instances, CH, S3. Use pytest fixtures/Testcontainers or Compose isolation. Contract suite executed for every adapter. Failure injection using mock upstream controlled errors, kill/restart containers, network faults, delayed messages; count remote jobs and payment effects, not only HTTP status. Load tool k6/Locust; ramp up then sustained mixed workload (create/status/poll/refresh), observe p95 and DB/queue resources; do not use live paid provider for uncontrolled load.

### 18.3. Production checklist

- Reverse proxy/TLS, private ingress control API, network policies, scoped broker/DB/Redis ACL, no public infra ports. Secret/trust-root ADR implemented; rotate credentials and KEK; encrypted backups, verify access controls. Review supply chain, image scan, non-root containers, resource limits, graceful shutdown, health checks. No `.env` or mounted app credential files.
- DB migrations run once with pre-deploy checks; expand/contract compatibility; rollback image plan that does not destroy migrated data. Pin images/digests. Separate staging/production resources and keys. Protect admin with SSO/MFA or agreed equivalent. API quotas and abuse/content policies implemented according to product and provider terms.
- PostgreSQL backups + PITR, restore drill including KMS access; S3 versioning/backup/lifecycle; Redis Auth AOF/backup and conservative session invalidation on restore; Redis Runtime rebuild from heartbeats; CH replay/archive and retention. Define RPO/RTO explicitly; single-host Compose is not HA. MQ quorum cluster/PG replication/Redis HA only after deployment design; do not advertise HA for one machine.
- Document data retention/delete/export and privacy requirements, support workflows, financial reconciliation, vendor spend budgets and alerts. Decide PSP, currencies, user credit pricing, refund/chargeback policy, asset retention, SLO/RPO/RTO, vendor account authorizations before production. Run security review of credential broker, refresh/identity, SSRF, tenant access, payment and admin operations.

### 18.4. Required runbooks

| Incident | First action / recovery |
|---|---|
| RabbitMQ offline | check outbox backlog/disk; restore broker, replay confirmed-safe rows; don't resubmit externally |
| Worker disappeared | stop new routing after TTL; recover existing attempts via another authorized replica |
| Unknown submit | inspect attempt and upstream official lookup; keep slot; resolve with evidence; no blind retry |
| Redis Auth loss | pause auth-dependent calls, invalidate uncertain session families, reauth via supported PG credentials or admin re-link |
| Redis Runtime loss | pause dispatch and critical quotas; rebuild registry; conservative limiter reset |
| Wallet mismatch | block affected mutations, compare ledger/holds, audited compensation; never edit ledger |
| Provider balance mismatch | pause affected account, reconcile upstream and held reservations, adjust verified counters |
| ClickHouse lag | inspect queue, schema/DLQ, storage; replay same event IDs; leave core available |
| Leaked credential | revoke upstream, disable account/service, invalidate Redis keys, rotate PG version, audit impact |
| Object missing | retry fetch same vendor result if available, support/refund policy; no automatic paid regeneration |

**Acceptance 16 / production gate B:** all critical matrix tests pass in CI/staging, load targets measured and documented, restore drill completed, actual vendor smoke authorized, no secrets in forbidden storage, no known critical security/financial defects. If product/payment/vendor/identity decisions unresolved, release only explicitly scoped MVP/staging, not production.

## 19. Итоговый Definition of Done и порядок передачи результата

Разработчик предоставляет repository with runnable stack, migrations, tests, and docs. Не считать задачу завершённой только потому, что FastAPI отвечает или один vendor вернул видео.

- [ ] Fresh checkout: documented dev bootstrap (без credential files), `make infra-up`, `make migrate`, `make e2e-mock` реально выполняются.
- [ ] `user_accounts`, wallet, ledger, history, idempotency, holds/settlement работают; истории и баланс из PG.
- [ ] Provider account credentials encrypted in PG by provider/account; user/service tokens digest and external tokens encrypted in Redis Auth; no forbidden storage.
- [ ] Redis Runtime registry + capability routing, heartbeat, approval and hot plug proven by unchanged core container IDs.
- [ ] Atomic account/provider reservation, rate limits and balance concurrency proven under multiple dispatcher/worker replicas.
- [ ] Durable RabbitMQ + outbox/inbox, claim/fence, safe recovery, bounded retry and DLQ.
- [ ] S3 media accessible to owner only, no duplicate generation on upload retry.
- [ ] ClickHouse independent ingestion, exact dedup/replay and lag visibility; no credentials/financial source of truth there.
- [ ] Admin APIs support account import/rotate/disable, provider approve/drain, wallet adjustments, reconciliation and audit.
- [ ] SDK package and adapter template, Mock Provider; each authorized real integration verified separately, blocked ones documented.
- [ ] OpenAPI checked against actual routes, sample requests + contract tests; optional Postman collection generated from contract, no stored real secrets.
- [ ] CI, observability, load report, restore tests, security checklist and runbooks; limitations and ADRs recorded.

### Suggested milestone delivery

M0 (00–02): infrastructure + schema; M1 (03–07): identity, billing, SDK, accounts and registry; M2 (08–12): full reliable mock flow; M3 (13–14): analytics/admin; M4 (15): authorized real providers; M5 (16): production hardening. No time estimate without repository/team/access constraints. M2 is the first demonstrable functional release. Real payments and additional providers can ship independently after interfaces and gates pass.

### Final demo script for product owner

1. Start core without any provider; record container IDs. Verify `/health/ready` and empty availability.
2. Provision mock-a, create 3 accounts with different slots/balance, approve model and price; register user, credit wallet; verify credentials encryption/Redis storage with test values only.
3. Submit concurrent tasks, observe distribution/queued states, wait for outputs, compare ledger/history and CH after ingestion.
4. Start mock-b independently, add account dynamically; prove unchanged core IDs, route compatible job.
5. Simulate 429, duplicate messages and worker crash after external acceptance; show safe recovery and no duplicate billing.
6. Stop ClickHouse, create another job, restore and show reconciled analytics; stop Redis Auth and demonstrate fail-closed/re-auth.
7. Run authorized real provider smoke only after contract/permission verification; show known limitations.

## 20. Официальная техническая документация

Use the docs for pinned dependency versions; validate external API behavior with permitted sandbox. The following references support key design choices, not proof this implementation has been built/tested.

- FastAPI dependencies: https://fastapi.tiangolo.com/tutorial/dependencies/
- FastAPI async: https://fastapi.tiangolo.com/async/
- SQLAlchemy async: https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html
- Alembic: https://alembic.sqlalchemy.org/
- PostgreSQL locking / SELECT: https://www.postgresql.org/docs/current/sql-select.html
- RabbitMQ confirms / ACK: https://www.rabbitmq.com/docs/confirms
- RabbitMQ reliability: https://www.rabbitmq.com/docs/reliability
- RabbitMQ queues: https://www.rabbitmq.com/docs/queues
- aio-pika: https://docs.aio-pika.com/
- Redis SET: https://redis.io/docs/latest/commands/set/
- Redis distributed locks: https://redis.io/docs/latest/manual/patterns/distributed-locks/
- Redis persistence: https://redis.io/docs/latest/management/persistence/
- ClickHouse ReplacingMergeTree: https://github.com/ClickHouse/clickhouse-docs/blob/main/docs/guides/developer/replacing-merge-tree.md
- ClickHouse FINAL: https://clickhouse.com/resources/engineering/clickhouse-optimize-table-final
- Docker Compose networks: https://docs.docker.com/compose/how-tos/networking/
- Cryptography AES-GCM: https://cryptography.io/en/latest/hazmat/primitives/aead/
- HTTPX timeouts: https://www.python-httpx.org/advanced/timeouts/
- Pydantic: https://docs.pydantic.dev/
- OpenTelemetry Python: https://opentelemetry.io/docs/languages/python/

**Итоговый принцип:** сначала проверяемый mock и транзакционные инварианты, затем реальные интеграции. Ядро не зависит от названия сайта. PostgreSQL хранит деньги, бизнес-состояние и зашифрованные постоянные credentials; Redis Auth — токены и сессии; Redis Runtime — live state; RabbitMQ — доставка; ClickHouse — аналитика; S3 — медиа. Не заменять ни одну гарантию предположением о надёжности внешнего API.
