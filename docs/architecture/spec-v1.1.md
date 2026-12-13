# AI Generation Platform — техническая спецификация

**Версия:** 1.1 · **Дата:** 2026-12-06 · **Статус:** проект архитектуры / руководство для реализации MVP и дальнейшего развития.

> Документ предназначен для разработчиков и coding-агентов. Требования MUST/ДОЛЖЕН обязательны; SHOULD/РЕКОМЕНДУЕТСЯ — предпочтительные решения. Приведённые SQL, JSON и псевдокод задают контракт, а не являются готовым протестированным приложением. Внешние модели, цены, лимиты и виды авторизации уточняются в документации конкретного провайдера перед интеграцией.

## 1. Цель и границы проекта

Создать единый асинхронный API для генерации изображений и видео через Pika, Higgsfield, PixVerse и любые будущие провайдеры. Платформа принимает задачи пользователей, резервирует их кредиты, автоматически выбирает подходящий провайдер и его аккаунт, контролирует исполнение, сохраняет медиа и предоставляет историю и аналитику.

Ключевое требование: подключение нового провайдера, нового экземпляра воркера или нового аккаунта не требует изменения кода, сборки или перезапуска основного API. Новый провайдер реализует общий контракт и самостоятельно регистрируется после запуска.

### 1.1. Функциональные требования

- Генерация `text-to-image`, `image-to-image`, `text-to-video`, `image-to-video`; новые операции расширяются через каталог и версионируемые схемы.
- Единый REST API; асинхронные задачи; статусы, результаты, отмена, история, фильтры, уведомления.
- Пользовательские аккаунты, аутентификация, API-ключи, кошельки, пополнения, резервирование и списание кредитов, возвраты.
- Независимые аккаунты внешних провайдеров: учётные данные, лимиты, кредитный баланс, доступные модели, health, cooldown, приоритеты, история использования.
- Балансировка между совместимыми провайдерами и аккаунтами; ограничение параллелизма и rate limits; повторные попытки, failover, восстановление после сбоев.
- Динамический каталог моделей и возможностей, административное управление, аналитика себестоимости и надёжности.
- Собственное хранилище результатов и исходных файлов, ограниченный доступ к ним.

### 1.2. Нефункциональные требования

- PostgreSQL — источник истины для денег, задач, постоянных credentials в зашифрованном виде и конфигурации; Redis Auth — единственное серверное хранилище access/refresh tokens и сессий; ClickHouse — исключительно аналитический контур. Запрещены прикладные файлы с credentials и токенами, включая Docker secrets из файлов, cookies.json, .env с аккаунтами и локальные token caches.
- Система сохраняет задачи и финансовые инварианты при сбоях брокера, Redis, воркеров и аналитической БД.
- Доставка сообщений at-least-once; бизнес-эффекты должны быть идемпотентны. Exactly-once между нашей БД и сторонним API не обещается.
- Поддержка нескольких реплик API и диспетчера; горизонтальное масштабирование воркеров независимо друг от друга.
- Не хранить секреты в открытом виде; аккаунты и ключи только принадлежащие оператору либо используемые с разрешения, согласно условиям провайдеров. Балансировка не предназначена для обхода глобальных квот, блокировок или антибот-защиты.
- MVP: один регион и Docker Compose. HA, Kubernetes и multi-region — отдельные этапы, не обязательны для первой версии.

## 2. Архитектура

```mermaid
flowchart TD
  U[Frontend / API clients] --> G[FastAPI Gateway]
  A[Admin] --> G
  G --> PG[(PostgreSQL)]
  G --> R[(Redis)]
  D[Dispatcher / Scheduler] --> PG
  D --> R
  O[Outbox relay] --> PG
  O --> MQ[RabbitMQ]
  MQ --> P[Provider worker: Pika]
  MQ --> H[Provider worker: Higgsfield]
  MQ --> X[Provider worker: PixVerse]
  MQ --> N[Future provider worker]
  P & H & X & N --> REG[Registry / Control API]
  REG --> R
  REG --> PG
  P & H & X & N --> C[Credential broker / internal API]
  C --> PG
  C --> RA[(Redis Auth: access / refresh tokens)]
  G --> RA
  C --> K[Encryption key / KMS]
  P & H & X & N --> E[External provider APIs]
  P & H & X & N --> MQ
  MQ --> S[Result consumer / state machine]
  S --> PG
  S --> ST[Media storage service]
  ST --> OBJ[(S3 / MinIO)]
  MQ --> AN[Analytics ingestion]
  AN --> CH[(ClickHouse)]
  G --> CH
  G --> OBJ
```

Сервисы могут начинаться как отдельные процессы одного монорепозитория. Internal API, state consumer и billing — логические модули ядра, а не обязательно отдельные контейнеры MVP. API и scheduler запускаются отдельными процессами; никакой фоновой очереди внутри процесса HTTP Gateway как единственного способа обработки.

| Компонент | Ответственность |
|---|---|
| `gateway` | Auth, REST, валидация, квоты пользователей, создание задач, чтение состояния |
| `control-api` | Регистрация воркеров, авторизация сервисов, каталог, выдача секретов для назначенной попытки |
| `dispatcher` | Поиск ожидающих задач, выбор маршрута, атомарное резервирование аккаунта, создание attempts |
| `outbox-relay` | Надёжная публикация команд и событий из PostgreSQL |
| `state-consumer` | Идемпотентные переходы состояния, обработка событий, биллинг и освобождение резервов |
| `scheduler` | Отложенные проверки статусов, retries, deadlines, восстановление зависших попыток |
| `provider-*` | Реализация внешнего API, submit, poll, cancel, account health/balance, heartbeat |
| `media` | Проверка, загрузка, выдача медиа через подписанные ссылки |
| `analytics-ingestor` | Пакетная доставка обезличенных событий в ClickHouse |
| `billing` | Кошельки и неизменяемый финансовый журнал в PostgreSQL |

## 3. Стек

| Задача | Технология |
|---|---|
| Runtime | Python 3.12+ (зафиксировать версию при реализации), asyncio |
| HTTP | FastAPI, Uvicorn, HTTPX, Pydantic v2 |
| OLTP | PostgreSQL, SQLAlchemy 2 async, asyncpg, Alembic |
| OLAP | ClickHouse, clickhouse-connect (адаптер без блокировки event loop) |
| Broker | RabbitMQ, aio-pika, durable queues, publisher confirms |
| Runtime state | Redis Runtime: registry, cache, rate limits, redis-py asyncio |
| Auth state | Separate Redis Auth instance: access/refresh, sessions; noeviction, persistence, TLS/ACL |
| Storage | S3-compatible storage, MinIO локально |
| Secrets | Permanent account credentials encrypted in PostgreSQL; issued tokens in Redis Auth; AES-256-GCM envelope encryption, KEK outside databases; no application secret files |
| Observability | OpenTelemetry, Prometheus, Grafana, structured logs |
| Tests | pytest, pytest-asyncio, testcontainers / Compose integration |
| Packaging | Docker, Compose, pyproject.toml + lockfile |

Не вводить Celery, Kafka, Kubernetes или отдельный брокер аналитики без измеримой необходимости. Зафиксировать версии образов и библиотек после интеграционных тестов, не использовать `latest` в production.

## 4. Разделение хранилищ

| Данные | PostgreSQL | ClickHouse | Redis / S3 |
|---|---|---|---|
| Пользователи, роли, ключи API | Авторитетные | Только псевдонимизированный ID при необходимости | Redis: короткий cache/rate limits |
| Балансы и финансовый ledger | Авторитетные | Асинхронные факты для отчётов | Нет денежных остатков в Redis |
| Провайдеры, модели, аккаунты | Авторитетные | Агрегаты использования | Redis: live registry |
| Постоянные credentials внешних аккаунтов (логины, пароли, API keys, OAuth client secrets) | Зашифрованные, `security.provider_credentials` | Запрещены | Не хранить постоянные credentials в Redis |
| Access/refresh tokens внешних аккаунтов, разрешённые session cookies | Не хранить значения токенов | Запрещены | Redis Auth: зашифрованные значения, TTL, version, account ID |
| Access/refresh tokens пользователей и сервисов платформы | Только постоянные identity/credential records; без значений и хешей токенов | Запрещены | Redis Auth: digest/хеши непрозрачных токенов, session state, TTL, revocation |
| Задачи, текущий статус, история пользователя | Авторитетные | Копии событий для аналитики | S3: файлы; Redis: необязательный cache |
| События генераций, latency, ошибки | Минимум для операционной истории и outbox | Долгосрочный OLAP | Метрики также в Prometheus |
| Себестоимость, маржа, cohorts | Первичные факты | Отчёты и агрегаты | — |

Отказ ClickHouse не препятствует созданию генерации, пополнению, списанию или чтению пользовательской истории. Redis не является источником истины для reservations. В S3 размещаются сами файлы, в PostgreSQL — метаданные и object keys, а не публичные URL с бессрочным доступом.

## 5. PostgreSQL: схема данных

Один PostgreSQL instance и одна database для MVP, логические схемы `identity`, `billing`, `catalog`, `providers`, `generation`, `integration`, `security`. Не разделять транзакции кошелька и создания задачи по физическим БД. Миграции ядра централизованы; новый провайдер не добавляет таблицы в ядро. Провайдеры не получают прямых write-доступов к таблицам ядра.

Все timestamps — `timestamptz` UTC; PK — UUID, если не оговорено иное; деньги/кредиты — целые минимальные единицы (`bigint`), внешний provider balance — `numeric(24,8)` с отдельной единицей. JSONB — для расширяемых параметров, не для денежных инвариантов. UUID создаёт приложение или БД. FK, CHECK, уникальные индексы обязательны. Не использовать float для биллинга.

### 5.1. Identity и user_accounts

`user_accounts` — учётные записи клиентов платформы. Не путать с `provider_accounts` — учётными записями платформы на сторонних сайтах. Балансы и история связаны с user_accounts через FK; не помещать растущую историю в JSON-поле пользователя.

```sql
CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS billing;
CREATE SCHEMA IF NOT EXISTS catalog;
CREATE SCHEMA IF NOT EXISTS providers;
CREATE SCHEMA IF NOT EXISTS security;
CREATE SCHEMA IF NOT EXISTS generation;
CREATE SCHEMA IF NOT EXISTS integration;

CREATE TABLE identity.user_accounts (
    id uuid PRIMARY KEY,
    email text NOT NULL,
    password_hash text, -- NULL for SSO-only accounts
    status text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','suspended','deleted')),
    role text NOT NULL DEFAULT 'user'
        CHECK (role IN ('user','support','admin')),
    display_name text,
    email_verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX user_email_unique ON identity.user_accounts (lower(email));

CREATE TABLE identity.user_api_keys (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    prefix text NOT NULL,
    key_hash bytea NOT NULL UNIQUE,
    scopes text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz,
    revoked_at timestamptz,
    last_used_at timestamptz
);

CREATE TABLE billing.user_wallets (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    unit text NOT NULL DEFAULT 'CREDIT',
    available_balance bigint NOT NULL DEFAULT 0 CHECK (available_balance >= 0),
    reserved_balance bigint NOT NULL DEFAULT 0 CHECK (reserved_balance >= 0),
    version bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, unit)
);
```

Одна внутренняя единица кредита задаётся продуктом. Деньги платежной системы (например EUR cents) и внутренние кредиты — разные единицы. Конвертация фиксируется при покупке в `payment_orders`; внешние кредиты Pika/PixVerse не равны пользовательским кредитам.

Дополнительные таблицы identity:

| Таблица | Поля / назначение |
|---|---|
| `user_auth_events` | id, user_id, event_type, session_id, created_at; аудит без токенов и их хешей |
| `user_limits` | user_id, max_active_generations, max_pending_generations, daily_credit_limit, updated_at |
| `user_notification_settings` | user_id, webhook_endpoint_id, email_enabled, locale |
| `webhook_endpoints` | id, user_id, URL, encrypted signing secret ref, enabled |

### 5.2. Каталог провайдеров и моделей

```sql
CREATE TABLE providers.providers (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9][a-z0-9_-]{0,62}$'),
    display_name text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    priority integer NOT NULL DEFAULT 100,
    config jsonb NOT NULL DEFAULT '{}', -- non-secret only
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE catalog.models (
    id uuid PRIMARY KEY,
    slug text NOT NULL UNIQUE, -- canonical model identifier
    display_name text NOT NULL,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE catalog.provider_models (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    external_model_id text NOT NULL,
    operation text NOT NULL,
    input_schema jsonb NOT NULL, -- JSON Schema, bounded and validated
    output_schema jsonb NOT NULL,
    capabilities jsonb NOT NULL DEFAULT '{}',
    enabled boolean NOT NULL DEFAULT true,
    manifest_version bigint NOT NULL,
    UNIQUE (provider_id, external_model_id, operation)
);
CREATE TABLE billing.price_rules (
    id uuid PRIMARY KEY,
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    operation text NOT NULL,
    version integer NOT NULL,
    pricing jsonb NOT NULL, -- validated declarative rules; no arbitrary executable code
    valid_from timestamptz NOT NULL,
    valid_until timestamptz,
    UNIQUE (model_id, operation, version)
);
```

Provider cost rules and user price rules are separate. Routing must not assume identically named models from different providers are compatible. Canonical model mappings and published prices require explicit admin approval; registration may discover a new model automatically as a draft. Catalog only exposes enabled, validated routes; expose operational availability separately.

### 5.3. Provider accounts and credentials (Pika, PixVerse, Higgsfield, ...)

**All long-lived external account credentials are persisted in PostgreSQL, grouped logically by provider_id. Issued access/refresh tokens and supported session cookies are stored exclusively in Redis Auth (§5.3.1).** New sites do not require new DB tables. An account may have several credential versions (rotation), but only one active credential of a given purpose; an attempt pins its account and credential version where necessary. Accounts may use API keys, OAuth client credentials, or other officially supported authorization types. Passwords/session credentials only where the provider explicitly authorizes that integration; do not automate bypass of MFA or access restrictions.

```sql
CREATE TABLE providers.provider_accounts (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    label text NOT NULL,
    external_account_id text,
    status text NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending','active','disabled','invalid','draining')),
    priority integer NOT NULL DEFAULT 100,
    max_concurrent_tasks integer NOT NULL DEFAULT 1 CHECK (max_concurrent_tasks > 0),
    active_tasks integer NOT NULL DEFAULT 0 CHECK (active_tasks >= 0),
    balance numeric(24,8) CHECK (balance >= 0), -- NULL means unknown, not zero
    reserved_balance numeric(24,8) NOT NULL DEFAULT 0 CHECK (reserved_balance >= 0),
    balance_unit text, -- provider-specific credits or currency
    balance_checked_at timestamptz,
    cooldown_until timestamptz,
    health_status text NOT NULL DEFAULT 'unknown',
    last_health_at timestamptz,
    rate_limits jsonb NOT NULL DEFAULT '{}',
    metadata jsonb NOT NULL DEFAULT '{}', -- NEVER secret values
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_id, label),
    UNIQUE (id, provider_id)
);
CREATE INDEX provider_account_routing_idx
    ON providers.provider_accounts (provider_id, status, cooldown_until, priority);
CREATE UNIQUE INDEX provider_external_account_unique
    ON providers.provider_accounts (provider_id, external_account_id)
    WHERE external_account_id IS NOT NULL;

CREATE TABLE security.provider_credentials (
    id uuid PRIMARY KEY,
    account_id uuid NOT NULL REFERENCES providers.provider_accounts(id),
    purpose text NOT NULL DEFAULT 'generation',
    auth_type text NOT NULL, -- api_key / password / oauth2_client / provider-supported custom
    version integer NOT NULL CHECK (version > 0),
    ciphertext bytea NOT NULL, -- encrypted login/password, API key, client secret, etc.; NO access/refresh tokens
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    wrapped_dek bytea NOT NULL,
    kek_id text NOT NULL,
    encryption_alg text NOT NULL DEFAULT 'AES-256-GCM',
    status text NOT NULL CHECK (status IN ('active','retiring','revoked')),
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_validated_at timestamptz,
    UNIQUE (account_id, purpose, version),
    UNIQUE (id, account_id)
);
CREATE UNIQUE INDEX one_active_credential_per_purpose
    ON security.provider_credentials (account_id, purpose) WHERE status = 'active';

CREATE TABLE providers.account_model_access (
    account_id uuid NOT NULL REFERENCES providers.provider_accounts(id),
    provider_model_id uuid NOT NULL REFERENCES catalog.provider_models(id),
    enabled boolean NOT NULL DEFAULT true,
    PRIMARY KEY (account_id, provider_model_id)
);
```

`account_model_access` must not link different providers: enforce in composite FKs or a DB trigger in the final migration. Default-deny eligibility until compatible models and verified credentials are configured. `active_tasks` and `reserved_balance` are materialized counters updated together with the reservation rows; reconciliation verifies them. `active_tasks` may temporarily exceed a newly lowered limit; do not start further tasks until it decreases.

Example logical contents (no real credentials):

| provider | label | auth_type | balance | slots | credential |
|---|---|---|---|---|---|
| pika | pika-001 | api_key | 1200 | 1/3 | encrypted version 1 |
| pika | pika-002 | api_key | 850 | 0/3 | encrypted version 2 |
| pixverse | pixverse-001 | api_key | 5000 | 2/5 | encrypted version 1 |
| higgsfield | higgsfield-001 | provider-specific | unknown | 0/2 | encrypted version 1 |

All values and authentication types above are illustrative, not claims about provider quotas or actual API authorization.

#### Credential storage and access protocol

1. Admin sends credentials to control API over TLS; authenticate RBAC and validate provider-specific input schema; do not log body.
2. Generate random 256-bit DEK per credential version and unique random 96-bit nonce. Encrypt JSON using AES-GCM; AAD binds account_id, credential_id, version and purpose. Wrap DEK with KEK in KMS (development: key injected at runtime by trusted launcher; no secret files, never store KEK alongside ciphertext).
3. Persist ciphertext, nonce, wrapped DEK, algorithm and KEK identifier. Store no plaintext duplicate, no permanent credentials in Redis, ClickHouse, messages or logs. Issued tokens follow §5.3.1. Database backups contain only ciphertext; keys backed up/recovered separately.
4. Provider worker authenticates as an authorized service and requests credentials for an assigned active attempt. Broker validates provider identity, attempt/account relation, assignment token/fence and permissions; decrypts only required credential. Return via internal TLS, no-store; worker holds secret in memory only for execution. For token-based providers request the current Redis Auth session via the credential broker; permanent credentials are used only for authorized login/reauthentication or API-key authentication.
5. Rotation: create new credential version, atomically switch active version, retire previous; do not revoke in-flight credentials until safe unless security incident requires immediate revocation. Auth failure can mark the specific version invalid and block new assignments if no valid active version exists.
6. Admin listing returns masked metadata only, never raw credential. Audit add, rotate, revoke and secret access without payload. Limit credential broker DB role to required tables; workers cannot read other providers' credentials.

Important: provider slug is a logical grouping, not a security boundary on its own. Enforce service-to-provider binding with authenticated identities and authorization. Large numbers of accounts are managed through indexed provider_id queries, pagination, bulk import with strict validation and audit. Add physical partitioning only when measured volume justifies it.

### 5.3.1. Redis Auth — mandatory token/session storage

Run two Redis instances (`redis-runtime` and `redis-auth`), not merely two logical DB indexes: runtime eviction/traffic must not remove auth sessions. Use Redis Auth with ACL, TLS in production, `maxmemory-policy noeviction`, AOF persistence and a durable volume; restrict backup access and encrypt disks/backups. Redis Auth is authoritative for active sessions, not a disposable cache. Database persistence is permitted; application-level plaintext token/credential files are forbidden. Redis persistence alone does not guarantee zero data loss; define RPO and test recovery, including refresh token rotation.

| Redis key (v1) | Value | Expiration |
|---|---|---|
| `auth:v1:provider:{provider}:{account_id}:{credential_version}:access` | encrypted access token, token_type, expires_at, session_version | vendor expiry minus configured safety margin |
| `auth:v1:provider:{provider}:{account_id}:{credential_version}:refresh` | encrypted refresh token, expires_at if supplied, session_version | vendor expiry or explicit conservative retention policy if unknown |
| `auth:v1:provider:{provider}:{account_id}:{credential_version}:session` | encrypted authorized session cookies or provider-specific short-lived auth state, if needed | provider expiry or approved retention policy |
| `auth:v1:provider:{provider}:{account_id}:{credential_version}:refresh_lock` | unique owner/fence | bounded renewable lease |
| `auth:v1:user:access:{digest}` | user_id, session_id, scopes, auth_version | default 15 min |
| `auth:v1:user:refresh:{digest}` | user_id, session_id, family_id, rotation metadata | default 30 days, subject to absolute session lifetime |
| `auth:v1:user:session:{session_id}` | user_id, family_id, revoked/auth_version state | absolute session lifetime |
| `auth:v1:service:access:{digest}` | service_id, provider_id, scopes | default 5 min |
| `auth:v1:service:refresh:{digest}` | service_id, provider_id, session_id | bounded service session lifetime; only if refresh supported |

Provider, account and credential version are mandatory isolation dimensions. The braces above are placeholders; use a common Redis Cluster hash tag per account/version or session family for multi-key atomic operations if cluster mode is adopted. Use stable IDs and never email/password/token as a key. The values for external tokens are reversibly encrypted (AEAD, fresh nonce, key ID, AAD bound to provider/account/version/token type); the original tokens are needed for external API calls. User and internal service tokens are generated by the platform as high-entropy opaque random values; store only their cryptographic digests and associated session state in Redis. Never store their raw values on the server after issuance. No access/refresh token values or digests in PostgreSQL, ClickHouse, RabbitMQ, S3, logs or application files.

**Provider token lifecycle:**

1. Admin adds a permanent account record in PostgreSQL using authorized login/password, API key or OAuth client credentials. An already issued access/refresh pair, if supported for onboarding, goes directly to Redis Auth via an authenticated control endpoint, never into PG or a file. API-key-only adapters need no synthetic access/refresh tokens.
2. Before submit/poll/cancel, credential broker checks assignment, provider/account/version and current auth state. If access token valid, return only the required secret via TLS/no-store to worker memory. Only broker or designated authorized auth worker can read/write the token store; generic generation workers have no broad Redis Auth access.
3. If access token expired or missing, acquire a per-account refresh lease atomically; reread current token after lock acquisition. One owner uses current refresh token with the official refresh endpoint. Other workers wait briefly or reschedule; do not launch concurrent refreshes. If refresh token rotates, publish both new values atomically, guarded by session version and lock owner. Preserve existing refresh token when response omits replacement, only when allowed by provider. Release lock with owner-checked compare-and-delete; never delete another owner's lock. Do not extend vendor expiry locally.
4. If refresh fails definitively or is missing, use the encrypted long-lived PG credentials for provider-supported reauthentication. If interactive consent/MFA is required, mark `reauth_required`, stop assigning new jobs to the account, notify admin and allow authorized re-linking. Never bypass MFA. A timeout after possible refresh rotation is ambiguous: do not blindly retry a potentially consumed refresh token; reconcile or reauthenticate according to vendor behavior. A crash between upstream rotation and Redis commit cannot be made atomic; support explicit recovery and do not claim exactly-once refresh.
5. On credential rotation, disable/revoke, or account deletion, invalidate Redis keys for the affected account/version; preserve in-flight authorization only if policy explicitly allows. New attempts use active credential version. Existing attempts use compatible pinned version or explicit safe migration. Revoke upstream sessions if supported.
6. If Redis Auth is down, fail closed for operations requiring tokens; retry later without new external submit or duplicate generation. PG billing and history remain intact. If token store is lost, platform users must log in again and providers reauthenticate from PG where supported; refresh-only integrations require re-linking. Do not mirror refresh tokens into PG as a fallback.

**User auth lifecycle:** login checks `identity.user_accounts.password_hash` (Argon2id), issues random opaque access/refresh pair, stores digests/session state in Redis Auth. Access validation checks active session and account authorization. Refresh rotates tokens atomically, invalidates the previous refresh, tracks consumed digests for bounded replay detection and revokes the token family on replay. Logout revokes session; password change/suspension invalidates all sessions for user. Use session indexes for revocation and cleanup; retain revocation/replay state until relevant tokens expire. Redis failures return temporary auth unavailable (503), never grant access. Long-lived user API keys remain hashed in PG, not classified as session tokens.

### 5.3.2. Service identity and broker credentials

Persist service identities and long-lived machine credentials in PostgreSQL, separate from external-site accounts. Example target schema (complete roles/migrations during implementation):

```sql
CREATE TABLE security.service_identities (
    id uuid PRIMARY KEY,
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    name text NOT NULL,
    bootstrap_secret_hash text, -- Argon2id; NULL for workload identity only
    workload_subject text UNIQUE,
    enabled boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(provider_id, name)
);
CREATE TABLE security.service_broker_credentials (
    id uuid PRIMARY KEY,
    service_id uuid NOT NULL REFERENCES security.service_identities(id),
    version integer NOT NULL CHECK (version > 0),
    ciphertext bytea NOT NULL, -- encrypted RabbitMQ username/password if static auth used
    nonce bytea NOT NULL CHECK (octet_length(nonce) = 12),
    wrapped_dek bytea NOT NULL,
    kek_id text NOT NULL,
    status text NOT NULL CHECK (status IN ('active','retiring','revoked')),
    UNIQUE(service_id, version)
);
CREATE UNIQUE INDEX one_active_broker_credential
    ON security.service_broker_credentials(service_id) WHERE status = 'active';
```

Control API exchanges a verified workload identity (production) or a runtime-injected machine bootstrap credential (local Compose) for scoped service access/refresh tokens held in Redis Auth. It then returns only the authorized RabbitMQ connection credentials over TLS to worker memory. RabbitMQ keeps its own authentication backend/verifier and ACLs; the platform's static broker credential records live encrypted in PG. Prefer short-lived broker credentials where supported. Provision/rotate credentials and corresponding broker permissions in a coordinated workflow; revoke previous ones after transition. Do not treat provider_slug alone as proof of identity. Never place service token, broker password or external-site credentials in Compose YAML or credential files.

A bootstrap trust root is unavoidable: a service cannot authenticate to a database/control API and decrypt its stored credentials using only credentials that it has not yet been authorized to retrieve. Use managed workload identity/KMS in production and trusted runtime injection (not files) for local infrastructure bootstrap; do not store the KEK in the same databases. This exception is limited to startup infrastructure identity/root keys, not provider/user access or refresh tokens. Runtime injection for Compose is not equivalent to a production workload identity and may expose environment values to privileged Docker operators.

### 5.4. Generations and attempts

```sql
CREATE TABLE generation.generations (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    model_id uuid NOT NULL REFERENCES catalog.models(id),
    operation text NOT NULL,
    requested_provider_id uuid REFERENCES providers.providers(id), -- NULL = auto
    request_payload jsonb NOT NULL,
    request_hash bytea NOT NULL,
    idempotency_key text NOT NULL,
    status text NOT NULL CHECK (status IN (
        'queued','dispatched','submitting','processing','uploading',
        'retry_wait','cancel_requested','needs_reconciliation',
        'completed','failed','cancelled','expired')),
    price_rule_id uuid NOT NULL REFERENCES billing.price_rules(id),
    quoted_price bigint NOT NULL CHECK (quoted_price >= 0),
    price_snapshot jsonb NOT NULL,
    priority integer NOT NULL DEFAULT 100,
    next_action_at timestamptz NOT NULL DEFAULT now(),
    deadline_at timestamptz NOT NULL,
    state_version bigint NOT NULL DEFAULT 0,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    UNIQUE (user_id, idempotency_key)
);
CREATE INDEX generations_user_history_idx
    ON generation.generations (user_id, created_at DESC, id DESC);
CREATE INDEX generations_scheduling_idx
    ON generation.generations (next_action_at, priority, created_at)
    WHERE status IN ('queued','retry_wait');

CREATE TABLE generation.generation_attempts (
    id uuid PRIMARY KEY,
    generation_id uuid NOT NULL REFERENCES generation.generations(id),
    attempt_no integer NOT NULL CHECK (attempt_no > 0),
    provider_id uuid NOT NULL REFERENCES providers.providers(id),
    account_id uuid NOT NULL,
    provider_model_id uuid NOT NULL REFERENCES catalog.provider_models(id),
    credential_id uuid NOT NULL,
    external_task_id text,
    external_idempotency_key text NOT NULL,
    status text NOT NULL CHECK (status IN (
       'reserved','submitting','processing','uploading','unknown',
       'succeeded','failed','cancelled','aborted')),
    fence bigint NOT NULL DEFAULT 1,
    worker_instance_id text,
    lease_expires_at timestamptz,
    next_poll_at timestamptz,
    estimated_cost numeric(24,8),
    actual_cost numeric(24,8),
    cost_unit text,
    error_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    submitted_at timestamptz,
    finished_at timestamptz,
    UNIQUE (generation_id, attempt_no),
    UNIQUE (provider_id, external_idempotency_key),
    FOREIGN KEY (account_id, provider_id) REFERENCES providers.provider_accounts(id, provider_id),
    FOREIGN KEY (credential_id, account_id) REFERENCES security.provider_credentials(id, account_id)
);
CREATE UNIQUE INDEX attempt_one_live_idx ON generation.generation_attempts (generation_id)
    WHERE status IN ('reserved','submitting','processing','uploading','unknown');
CREATE UNIQUE INDEX attempt_external_id_idx ON generation.generation_attempts
    (provider_id, account_id, external_task_id) WHERE external_task_id IS NOT NULL;

CREATE TABLE generation.account_reservations (
    id uuid PRIMARY KEY,
    attempt_id uuid NOT NULL UNIQUE REFERENCES generation.generation_attempts(id),
    account_id uuid NOT NULL REFERENCES providers.provider_accounts(id),
    estimated_cost numeric(24,8) NOT NULL DEFAULT 0 CHECK (estimated_cost >= 0),
    cost_unit text,
    status text NOT NULL CHECK (status IN ('held','released')),
    created_at timestamptz NOT NULL DEFAULT now(),
    released_at timestamptz
);
CREATE INDEX account_reservations_held_idx ON generation.account_reservations (account_id)
    WHERE status = 'held';

CREATE TABLE generation.assets (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    generation_id uuid REFERENCES generation.generations(id),
    kind text NOT NULL CHECK (kind IN ('input','image','video','thumbnail')),
    object_key text NOT NULL UNIQUE,
    content_type text NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size >= 0),
    sha256 bytea,
    metadata jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz
);
CREATE TABLE generation.generation_events (
    id uuid PRIMARY KEY,
    generation_id uuid NOT NULL REFERENCES generation.generations(id),
    attempt_id uuid REFERENCES generation.generation_attempts(id),
    event_type text NOT NULL,
    state_version bigint NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}', -- sanitized
    created_at timestamptz NOT NULL DEFAULT now()
);
```

For final migrations additionally enforce: attempt's provider_model belongs to same provider and generation canonical model; reservations belong to attempt's account; asset owner matches generation owner. Use composite FKs or constraint triggers. Index active poll/deadline queries. Store external raw responses only if necessary, sanitized, access-controlled and short-lived. User history uses `generations` + `assets`, optionally events; do not query ClickHouse to tell a user whether their task completed.

### 5.5. User billing: holds, ledger, top-ups

```sql
CREATE TABLE billing.wallet_holds (
    id uuid PRIMARY KEY,
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    generation_id uuid NOT NULL UNIQUE REFERENCES generation.generations(id),
    amount bigint NOT NULL CHECK (amount >= 0),
    captured_amount bigint NOT NULL DEFAULT 0 CHECK (captured_amount >= 0),
    status text NOT NULL CHECK (status IN ('held','captured','released')),
    created_at timestamptz NOT NULL DEFAULT now(),
    settled_at timestamptz,
    CHECK (captured_amount <= amount)
);
CREATE TABLE billing.wallet_ledger (
    id uuid PRIMARY KEY,
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    generation_id uuid REFERENCES generation.generations(id),
    entry_type text NOT NULL CHECK (entry_type IN (
        'topup','hold','capture','release','refund','adjustment')),
    delta_available bigint NOT NULL,
    delta_reserved bigint NOT NULL,
    available_after bigint NOT NULL CHECK (available_after >= 0),
    reserved_after bigint NOT NULL CHECK (reserved_after >= 0),
    operation_key text NOT NULL UNIQUE,
    reference_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX wallet_ledger_history_idx ON billing.wallet_ledger (wallet_id, created_at DESC, id DESC);

CREATE TABLE billing.payment_orders (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES identity.user_accounts(id),
    wallet_id uuid NOT NULL REFERENCES billing.user_wallets(id),
    payment_provider text NOT NULL,
    external_payment_id text,
    currency char(3) NOT NULL,
    amount_minor bigint NOT NULL CHECK (amount_minor > 0),
    credits bigint NOT NULL CHECK (credits > 0),
    status text NOT NULL CHECK (status IN ('pending','paid','failed','refunded')),
    created_at timestamptz NOT NULL DEFAULT now(),
    paid_at timestamptz,
    UNIQUE (payment_provider, external_payment_id)
);
```

Additional tables: `billing.refunds` (original charge, amount, reason, operation key), `billing.provider_cost_events` (attempt, amount, unit, FX/valuation snapshot if applicable, source, occurred_at, unique external charge/reference), `billing.payment_webhook_inbox` (verified event IDs). A user wallet ledger is an operational subledger, not a substitute for regulated financial accounting or a full double-entry general ledger.

#### Billing rules

- `available_balance`: credits available to spend; `reserved_balance`: held credits not yet settled; total = available + reserved. Only transactional billing module changes them.
- Create generation: validate pricing, lock wallet row, reserve fixed quoted amount, insert generation and hold and ledger entry and outbox in one transaction. If insufficient, return `409 INSUFFICIENT_CREDITS`; no generation created.
- Success: after result is durably stored and checked, atomically capture amount and release any difference. For initial fixed-price MVP charge quoted amount exactly once. Failure/cancellation without deliverable: release full hold. A later refund is a new compensating entry, not an edit of history.
- Provider retries are costs of the platform; do not charge user for every attempt. Unknown provider result holds funds until reconciliation or a defined policy deadline; user-side compensation can be issued independently of provider-cost reconciliation, without permitting a duplicate external submission.
- Topup: create pending order; credit wallet only after verified, idempotent payment webhook/reconciliation with exact amount/currency. Do not trust frontend confirmation. Payment refund/chargeback policies require explicit handling; if credits have been spent, flag account for review instead of allowing an accidental negative balance.
- Price snapshot is immutable for a generation. Repricing requires new explicit user request, not silent increased charge.
- Ledger rows are append-only for application role; audit corrections. Reconcile balances as sum of ledger deltas and held amounts; alert on mismatch.

Example: user has 100 credits, generation costs 30. Hold: available 70 / reserved 30. Success: available 70 / reserved 0. Failure: available 100 / reserved 0. A partial capture of 20 (future variable pricing) ends at 80 / 0.

### 5.6. Integration and audit tables

```sql
CREATE TABLE integration.outbox (
    id uuid PRIMARY KEY,
    event_type text NOT NULL,
    aggregate_id uuid NOT NULL,
    exchange_name text NOT NULL,
    routing_key text NOT NULL,
    payload jsonb NOT NULL,
    available_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    published_at timestamptz,
    publish_attempts integer NOT NULL DEFAULT 0,
    lease_until timestamptz,
    lease_token uuid
);
CREATE INDEX outbox_pending_idx ON integration.outbox (available_at, created_at)
    WHERE published_at IS NULL;
CREATE TABLE integration.inbox (
    consumer_name text NOT NULL,
    message_id uuid NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (consumer_name, message_id)
);
CREATE TABLE security.audit_log (
    id uuid PRIMARY KEY,
    actor_type text NOT NULL,
    actor_id text NOT NULL,
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}', -- sanitized
    created_at timestamptz NOT NULL DEFAULT now()
);
```

Also persist scheduled commands (`integration.scheduled_jobs`: dedupe key, due_at, lease, status) or derive them from attempts with `next_poll_at`; choose one authoritative method (MVP: derive from attempts and generation deadlines). Store notification deliveries separately with idempotent delivery ID, attempt count, next_retry_at and sanitized errors. Audit is authoritative in PG; export sanitized events to OLAP if needed.

## 6. ClickHouse: аналитический контур

ClickHouse handles event volume and cross-user aggregations; never use it for user wallet balance, availability locks, auth, settlement, credential storage, or authoritative task state. Prefer immutable event facts. Event IDs are stable across re-deliveries. At-least-once delivery means duplicates are possible, so exact reports must explicitly deduplicate before aggregation.

```sql
CREATE DATABASE IF NOT EXISTS analytics;
CREATE TABLE analytics.generation_events (
    event_id UUID,
    event_time DateTime64(3, 'UTC'),
    ingested_at DateTime64(3, 'UTC') DEFAULT now64(3),
    user_id UUID,
    generation_id UUID,
    attempt_id Nullable(UUID),
    provider LowCardinality(String),
    provider_account_id Nullable(UUID),
    model LowCardinality(String),
    operation LowCardinality(String),
    event_type LowCardinality(String),
    status LowCardinality(String),
    error_code LowCardinality(String),
    queue_ms Nullable(UInt64),
    execution_ms Nullable(UInt64),
    total_ms Nullable(UInt64),
    schema_version UInt16
) ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(event_time)
ORDER BY (toDate(event_time), event_id)
TTL toDateTime(event_time) + INTERVAL 365 DAY DELETE;

CREATE TABLE analytics.billing_events (
    event_id UUID,
    event_time DateTime64(3, 'UTC'),
    ingested_at DateTime64(3, 'UTC') DEFAULT now64(3),
    user_id UUID,
    generation_id Nullable(UUID),
    entry_type LowCardinality(String),
    unit LowCardinality(String),
    delta_available Int64,
    delta_reserved Int64,
    schema_version UInt16
) ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(event_time)
ORDER BY (toDate(event_time), event_id);

CREATE TABLE analytics.provider_cost_events (
    event_id UUID,
    event_time DateTime64(3, 'UTC'),
    ingested_at DateTime64(3, 'UTC') DEFAULT now64(3),
    generation_id UUID,
    attempt_id UUID,
    provider LowCardinality(String),
    account_id UUID,
    model LowCardinality(String),
    amount Decimal(24,8),
    unit LowCardinality(String),
    valued_amount_minor Nullable(Int64),
    valuation_currency LowCardinality(String),
    cost_kind LowCardinality(String), -- estimate / charge / adjustment
    schema_version UInt16
) ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(event_time)
ORDER BY (toDate(event_time), event_id);
```

For all duplicates, preserve original event_time and event_id. Do not put mutable values into sorting key. `ReplacingMergeTree` deduplicates eventually; queries that require exact values use `FINAL` on appropriately filtered ranges or an explicitly deduplicating subquery. Incremental materialized views that sum raw duplicate deliveries can overcount; MVP uses scheduled recomputation of recent partitions from deduplicated facts before introducing aggregates. Never sum provider credits of different units or mix estimates with charges; calculate margins only after explicit valuation in a shared currency.

Example exact operational report (one terminal event per successful/failed generation, event contract enforces this):

```sql
SELECT provider, model,
       countIf(event_type = 'generation.completed') AS completed,
       countIf(event_type = 'generation.failed') AS failed,
       quantileIf(0.95)(total_ms, event_type = 'generation.completed') AS p95_ms
FROM analytics.generation_events FINAL
WHERE event_time >= now() - INTERVAL 7 DAY
  AND event_type IN ('generation.completed','generation.failed')
GROUP BY provider, model;
```

### 6.1. Data flow PostgreSQL → RabbitMQ → ClickHouse

1. Business transaction in PG updates state and inserts sanitized immutable outbox event with stable event_id.
2. Relay publishes event to durable topic exchange and marks published after confirm and successful routing. Crash between publish and mark means safe re-delivery.
3. Analytics queue receives a copy independently from operational state consumers. Ingestor batches inserts (e.g. 1–5k rows or 1–5 seconds, tune by metrics).
4. ACK only after ClickHouse confirms successful insert. Retry temporary failure with backoff; poison event quarantined in DLQ; validate event version and privacy allowlist.
5. Monitor lag, duplicates and gaps; replay retained PG events/outbox or archived events into ClickHouse using original IDs. Keep a documented replay/backfill procedure and reconcile counts by time window. Recompute derived aggregates when needed.

Analytics fields exclude credentials, raw prompts, email, authorization headers, full URLs, access tokens and unredacted vendor errors. User_id is pseudonymous personal data, not anonymous; implement retention and deletion workflows. Example TTLs (365 days generation analytics; financial data policy separately) require product/legal approval. Financial facts are preserved according to applicable requirements; anonymize or restrict linkage where allowed. ClickHouse outages must not propagate into the generation critical path; reserve broker disk and monitor backlog.

### 6.2. Analytics dashboards

- Throughput, queue depth, p50/p95/p99 queue/processing times, success rate, retry rate, failures by provider/model/account/error.
- Provider utilization, rate-limit incidents, credits consumed, cost per successful generation including failed attempts.
- User activity, topups, credit consumption, revenue recognition inputs, margins by provider/model and time (valuation required).
- Analytics API uses admin authorization, time range limits, query timeout and separate read-only ClickHouse user. User-facing account history is PG-backed.

## 7. Dynamic service discovery and model manifests

Registry is based on self-registration + heartbeat + TTL. Worker declares/binds queue and starts consumer before registering ready. Redis keys: `registry:v1:instances:{provider}:{instance_id}` with TTL 30 seconds; heartbeat every 10 seconds (defaults, configurable). Registry reads use SCAN or an indexed registry, not KEYS in production. API caches only briefly. Each process has unique UUID instance ID. Provider persisted in PG; Redis Runtime holds live registry. If Redis Runtime unavailable, scheduler fails closed for new assignments but current external attempts may continue when authorized and state is persisted. Redis Auth is separate; token-dependent operations pause if it is unavailable (§5.3.1).

Registration uses authenticated internal HTTP, not arbitrary workers writing trusted metadata directly to Redis. Credentials for service identity are provisioned by admin per provider; a new slug can be provisioned without redeployment. Registration upserts a provider draft and discovered catalog capabilities, checks protocol compatibility, queue naming convention and service authorization. Admin approval/enablement protects against untrusted services or unexpected costs. After one-time approval, subsequent instances and account changes are dynamic. Heartbeat must not silently overwrite admin configuration.

Example registration (illustrative models):

```json
{
  "instance_id": "4c25c35e-0e61-4775-a2d5-7170692ebd5f",
  "provider": "pika",
  "adapter_version": "1.0.0",
  "protocol_version": 1,
  "queue": "generation.pika.v1",
  "ready": true,
  "max_inflight_commands": 8,
  "manifest_version": 1,
  "models": [
    {
      "external_model_id": "example-video-model",
      "operation": "text-to-video",
      "input_schema": {"type":"object","properties":{"duration":{"type":"integer","enum":[5,10]}},"required":["duration"],"additionalProperties":false},
      "output_schema": {"type":"object","properties":{"type":{"const":"video"}},"required":["type"]},
      "supports_cancel": false,
      "supports_idempotency": false,
      "supports_webhook": false
    }
  ]
}
```

No keys, passwords, user balances, account tokens or arbitrary callback URLs in manifest. Validate schema size/complexity, allowed fields and versions. Routing keys derived from authenticated slug, not accepted from arbitrary input. Registry reports readiness only if queue consumer and dependencies are ready. Account availability is read from PG, not a potentially stale count reported by workers.

Internal routes:

| Method | Route | Contract |
|---|---|---|
| POST | `/internal/v1/auth/exchange` | Exchange verified machine/workload identity for scoped Redis-backed service session |
| POST | `/internal/v1/auth/refresh` | Rotate service session token if applicable |
| POST | `/internal/v1/auth/broker-credentials` | Obtain authorized broker credentials in memory, no-store |
| POST | `/internal/v1/registry/register` | Register/refresh manifest, response accepted version and TTL |
| PUT | `/internal/v1/registry/instances/{id}/heartbeat` | Refresh TTL; missing registration returns 404 and worker re-registers |
| DELETE | `/internal/v1/registry/instances/{id}` | Drain/deregister owned instance |
| POST | `/internal/v1/attempts/{id}/claim` | Atomic command claim; returns fence/assignment token |
| POST | `/internal/v1/attempts/{id}/credential` | Authorized access to assigned permanent credential or current Redis token; refresh through broker only |
| POST | `/internal/v1/attempts/{id}/submit-result` | Persist external task ID immediately (or publish durable event with recovery semantics) |
| POST | `/internal/v1/provider-accounts/{id}/health` | Report verified health/balance from authorized provider |

On shutdown: mark draining, cease accepting new commands, complete or safely persist existing short commands, deregister. Existing external jobs belong to account/attempt, not process; any authorized replica can poll them.

## 8. Provider SDK and adapter contract

The shared SDK is a versioned Python package. Gateway never imports Pika/PixVerse implementations. Workers share schemas and transport adapters; only provider-specific code handles URLs, auth, input mapping, rate-limit headers, external status and costs.

```python
from typing import Protocol
from pydantic import BaseModel

class SubmitResult(BaseModel):
    external_task_id: str
    state: str

class PollResult(BaseModel):
    state: str  # processing / succeeded / failed / cancelled / unknown
    result_refs: list[str] = []
    error_code: str | None = None

class ProviderAdapter(Protocol):
    async def submit(self, request, credential, idempotency_key: str) -> SubmitResult: ...
    async def poll(self, external_task_id: str, credential) -> PollResult: ...
    async def cancel(self, external_task_id: str, credential) -> PollResult: ...
    async def check_account(self, credential): ...
    def manifest(self) -> dict: ...
```

Illustrative interfaces; use strict typed Pydantic request, credential, error and result models in SDK; avoid mutable defaults (Field(default_factory=list)) in implementation. `cancel` can return unsupported; `check_account` can return unknown balance if API doesn't expose it. Implement adapter conformance tests for success, failure, timeout before/after submit, auth, rate-limit, poll and cancel. Standardize errors: `RATE_LIMITED`, `AUTH_INVALID`, `INSUFFICIENT_PROVIDER_FUNDS`, `INVALID_INPUT`, `POLICY_REJECTED`, `TEMPORARY_UPSTREAM`, `SUBMISSION_UNKNOWN`, `UNSUPPORTED_OPERATION`, `PERMANENT_UPSTREAM`.

## 9. RabbitMQ topology and messaging

| Exchange | Type | Routing keys | Purpose |
|---|---|---|---|
| `generation.commands.v1` | direct | provider slug | submit/poll/cancel commands to provider queue |
| `generation.events.v1` | topic | `generation.*`, `attempt.*`, `billing.*`, `provider.*` | Operational and domain events |
| `generation.dlx.v1` | topic | per original queue | Quarantine terminally invalid messages |

Queues: `generation.<provider>.v1` (one shared queue for replicas), `core.state.v1` (attempt events), `analytics.events.v1` (sanitized domain facts), `notifications.events.v1` (terminal events), per-consumer DLQs. Durable exchanges/queues and persistent messages; quorum queues for HA production cluster, durable single-node dev is not HA. Use bounded prefetch, publisher confirms, mandatory routing and return handling. Broker ACLs limit each provider to its own command queue and authorized event publishing; validate event provider identity/attempt relation server-side.

Example command envelope:

```json
{
  "schema_version": 1,
  "message_id": "aa41f612-0124-4a1b-830d-026c01ea928d",
  "type": "attempt.submit",
  "occurred_at": "2026-12-06T12:00:00Z",
  "correlation_id": "0f44d353-4919-4313-a0a7-6c8c0eb8e6ab",
  "generation_id": "0f44d353-4919-4313-a0a7-6c8c0eb8e6ab",
  "attempt_id": "c83dd16c-b897-4289-b9bf-35fe8e376548",
  "provider": "pika",
  "account_id": "6cc54c52-ec9c-438a-b936-650ffb03f0e2",
  "fence": 1,
  "payload": {"operation":"text-to-video","external_model_id":"example-video-model","input_ref":"generation-request-id"}
}
```

No plaintext credentials. Worker fetches authorized request input/asset references via internal API. Command message_id remains stable across publish retries. Core event application inserts inbox marker and applies state transaction together; ACK after commit. Worker external calls cannot be made atomic with inbox: before submit, obtain persistent claim; store state `submitting` before external call and save external ID immediately after successful response. Duplicate command must not submit again if state already submitted/unknown. A crashed worker between remote acceptance and persistence is handled as ambiguous submission (§11).

Outbox relay leases pending rows with `FOR UPDATE SKIP LOCKED`, commits lease, publishes outside transaction, marks sent by lease token after confirm. On failure release/retry with backoff. An unroutable returned message is not success even if broker confirms publish. Publish retries preserve message ID. For commands with no consumer, queued work is recovered by scheduler using state/deadline; stale commands rejected by attempt ID/fence.

Retries scheduled in PostgreSQL via `next_action_at`/`next_poll_at`; do not busy-loop `nack(requeue=True)` on transient provider errors. DLQ is quarantine, not a source of automatic blind redrive. Polling commands use bounded timeout and short-lived worker leases, not a long unacked message for entire video generation.

## 10. Dispatcher and account load balancing

Routing happens in two layers: choose a compatible provider/model route, then choose a permitted account. No static switch statement by provider. Candidate route must match operation, canonical model, schema constraints, provider enabled, live compatible workers, health and allowed policy. If user requested a provider explicitly, no automatic switch to another provider unless user opted in. For auto, failover may use only semantically compatible model/options at the quoted user price.

Account filters: active, valid active credential, approved access to provider model, sufficient known balance minus reservations, fresh balance according to policy, cooldown elapsed, available concurrent slot, provider/account/user/global rate limits. Unknown balance may be accepted only by explicitly configured policy and with risk/spend limits; not silently considered infinite. Rate limit scope may be provider-wide; obey global limits even when multiple accounts exist.

Selection policy MVP: provider priority, then normalized utilization `active_tasks / max_concurrent_tasks`, account priority, last assignment time / deterministic fairness. Advanced score can include latency, cost and rolling failure rate, with explicit normalized units/weights. Avoid using lagging ClickHouse reports directly as critical routing state; compute bounded rolling stats/cache and fall back safely.

### 10.1. Atomic reservation

Within a short PG transaction lock generation, then selected account (consistent lock order everywhere), revalidate route/credential and select candidate using row-level locking. Example query fragment assumes route already chosen and estimated cost is in account's native unit:

```sql
SELECT a.id
FROM providers.provider_accounts a
JOIN providers.account_model_access ma ON ma.account_id = a.id
WHERE a.provider_id = :provider_id
  AND ma.provider_model_id = :provider_model_id AND ma.enabled
  AND a.status = 'active' AND a.health_status = 'healthy'
  AND a.active_tasks < a.max_concurrent_tasks
  AND (a.cooldown_until IS NULL OR a.cooldown_until <= now())
  AND a.balance_unit = :cost_unit
  AND a.balance IS NOT NULL
  AND a.balance - a.reserved_balance >= :estimated_cost
  AND a.balance_checked_at >= :balance_fresh_after
  AND EXISTS (SELECT 1 FROM security.provider_credentials c
              WHERE c.account_id = a.id AND c.purpose = 'generation'
                AND c.status = 'active' AND (c.expires_at IS NULL OR c.expires_at > now()))
ORDER BY a.priority, a.active_tasks::numeric / a.max_concurrent_tasks, a.id
LIMIT 1 FOR UPDATE OF a SKIP LOCKED;
```

Then increment `active_tasks`, reserve estimated provider cost, create attempt with selected credential ID, insert reservation, transition generation to dispatched and insert command into outbox; commit together. Optional Redis token buckets for request rate; use atomic script per scope, fail closed for limits requiring strict enforcement, reconcile conservative token leakage. Account concurrency remains PG-owned. No network calls while holding SQL locks. If no account is available, set next_action_at with jitter; do not fail a valid task until its deadline or configured policy. Use fair scheduling per tenant, bounded priorities and per-user pending limits to avoid starvation.

### 10.2. Releasing provider reservations

Lock generation/attempt/account/reservation in agreed order, transition reservation held → released once, decrement counters once, settle provider cost and refresh balance when appropriate. Do not deduct same charge twice from balance snapshot; balance provider snapshot and reservations tracked separately, and stale snapshots require reconciliation. On expiry of worker lease, do not release external concurrency slot solely because worker disappeared: external task may still run. Reclaim local command lease with incremented fence, poll existing ID or reconcile unknown; release slot only when safe terminal outcome is verified (or authorized manual resolution with risk audit).

## 11. State machine, retries, ambiguous submissions

```mermaid
stateDiagram-v2
  [*] --> queued
  queued --> dispatched
  dispatched --> submitting
  submitting --> processing
  processing --> uploading
  uploading --> completed
  dispatched --> retry_wait
  submitting --> retry_wait: confirmed not accepted
  processing --> retry_wait: confirmed terminal failure
  retry_wait --> queued
  submitting --> needs_reconciliation: ambiguous submit
  needs_reconciliation --> processing: external ID recovered
  needs_reconciliation --> retry_wait: confirmed no remote job
  needs_reconciliation --> failed: manually resolved / terminal policy
  queued --> cancelled
  queued --> expired
  processing --> cancel_requested
  cancel_requested --> cancelled: verified cancellation
  cancel_requested --> processing: cannot cancel
  cancel_requested --> uploading: result won race
  processing --> failed: terminal failure
  uploading --> failed: storage retry exhausted
```

Transition table in code must reject invalid/out-of-order events. Use `state_version` and attempt fence with CAS or row locks. Terminal states `completed`, `failed`, `cancelled`, `expired` immutable for ordinary processing; separate audited corrections/refunds. Deadline covers queued and processing: on processing deadline, request cancellation if supported, then reconcile external state before releasing provider slot. User timeout and external task lifecycle can differ; retain operational attempt for cost reconciliation. Upload retries fetch existing output, never regenerate merely because upload failed.

| Failure | Action |
|---|---|
| No eligible accounts | Keep queued; retry scheduling with jitter; expire after deadline |
| 429 | Respect Retry-After, cooldown at correct scope; retry only when acceptance status is known |
| 401/403 | Verify reason; invalidate/disable relevant credential or route, alert, no repeated auth spam |
| 400 / policy rejection | Terminal or correctable validation; no automatic retry to bypass policy |
| 5xx / network error | Classify known pre-submit versus ambiguous; retry safe operations with exponential backoff |
| Timeout after possible submission | Mark unknown, preserve reservation; look up by vendor idempotency key or supported reconciliation; no blind failover |
| Worker dies after submission | Reclaim command ownership; continue same attempt and account |
| Provider outage | Circuit breaker; defer new assignments, poll existing jobs where possible |
| Duplicate message/webhook | Inbox/event ID and state transition dedupe |
| ClickHouse unavailable | Buffer analytics, continue generation/billing |
| Redis Runtime unavailable | Pause new routing, existing attempts use durable state when authorized; recover registry |
| Redis Auth unavailable | Pause token-dependent calls; no auth bypass or blind submit; recover sessions/re-auth as needed |
| PG unavailable | Reject new mutations as temporarily unavailable; no untracked external submit |

A provider may not implement idempotency keys or lookup by client request ID. In that case external exactly-once is impossible; ambiguous submit remains `needs_reconciliation` until external evidence or authorized operator resolution. Do not claim automatic safe re-generation in this scenario. Configure retry budgets, max attempts (example 3), exponential delays with jitter, max queue time (example 15 min), per-model processing deadlines, and reconciliation escalation. Values are starting defaults, not vendor facts.

## 12. Public REST API

Base `/v1`, HTTPS, JSON, bearer access token or scoped user API key. User identity derived from authentication, never trusted from arbitrary body. Admin uses separate permissions and MFA/SSO where possible. Errors use consistent envelope with stable code, safe message and request_id. Pagination uses opaque cursor based on `(created_at,id)` and bounded limit (default 20, max 100). Generate OpenAPI from FastAPI contract; version breaking changes.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/v1/auth/register` | Create user (if local sign-up enabled) |
| POST | `/v1/auth/login` | Authenticate |
| POST | `/v1/auth/refresh` | Rotate refresh token atomically in Redis Auth |
| POST | `/v1/auth/logout` | Revoke Redis Auth session |
| GET | `/v1/me` | Profile |
| GET | `/v1/me/balance` | Available, reserved, total credits |
| GET | `/v1/me/transactions` | Paginated ledger |
| POST | `/v1/me/api-keys` | Create scoped key, show secret once |
| DELETE | `/v1/me/api-keys/{id}` | Revoke owned key |
| POST | `/v1/payments` | Create topup order (payment integration when enabled) |
| GET | `/v1/payments/{id}` | Order status |
| GET | `/v1/providers` | Enabled providers and availability, no account details |
| GET | `/v1/models` | Approved catalog, capability schemas and pricing |
| POST | `/v1/generations/quote` | Validate request and quote price |
| POST | `/v1/generations` | Create generation, Idempotency-Key required, 202 |
| GET | `/v1/generations/{id}` | Own task status/result |
| GET | `/v1/generations` | Own generation history, filters |
| POST | `/v1/generations/{id}/cancel` | Request cancellation (may be unsupported upstream) |
| POST | `/v1/assets/uploads` | Create signed upload for owned asset |
| POST | `/v1/assets/{id}/complete` | Verify upload/ownership/content |
| GET | `/v1/assets/{id}` | Metadata and short-lived signed download URL |

Request `POST /v1/generations` with header `Idempotency-Key: <client-unique-key>`:

```json
{
  "operation": "image-to-video",
  "provider": "auto",
  "model": "example-video-model",
  "prompt": "A cinematic ocean sunset",
  "input_assets": ["17802b41-f9c5-4926-bbb7-4c4521a6e874"],
  "parameters": {"duration":5,"aspect_ratio":"16:9","resolution":"720p"}
}
```

Validate against approved route schemas, asset ownership, file limits, model operation and policy. Idempotency scope user+key; same canonical request hash returns existing generation, different hash returns `409 IDEMPOTENCY_CONFLICT`; no duplicate hold. API returns `202 Accepted` after DB commit even if broker is temporarily down (outbox handles delivery); include Location header. Example:

```json
{
  "id": "0f44d353-4919-4313-a0a7-6c8c0eb8e6ab",
  "status": "queued",
  "model": "example-video-model",
  "provider": null,
  "billing": {"unit":"CREDIT","quoted":30,"reserved":30},
  "result": null
}
```

Completed `GET /v1/generations/{id}` returns status, actual selected provider, model, timestamps, billing captured, asset IDs and fresh signed download URLs where appropriate. No external credential/account IDs or vendor raw responses to public clients. Status `needs_reconciliation` may be mapped to safe public `processing` with an explanatory state field. Cancel response reports accepted request, not guaranteed external cancellation. If task already terminal return current state; unsupported cancellation returns explicit error or documented policy.

Example error:

```json
{"error":{"code":"INSUFFICIENT_CREDITS","message":"Not enough available credits","request_id":"req_123"}}
```

HTTP status: 400 malformed; 401 missing/invalid auth; 403 forbidden; 404 unknown/not owned; 409 conflict/insufficient balance; 422 schema/unsupported route; 429 platform rate limit (Retry-After); 503 temporary infrastructure failure. Never leak credentials or provider internals through error messages.

### 12.1. Admin API

| Method | Endpoint | Purpose |
|---|---|---|
| GET/POST | `/admin/v1/providers` | List/provision provider identity and configuration |
| PATCH | `/admin/v1/providers/{id}` | Enable/disable, routing policy |
| GET | `/admin/v1/workers` | Redis live instances/readiness |
| GET/POST | `/admin/v1/providers/{slug}/accounts` | List/add provider-specific accounts |
| POST | `/admin/v1/providers/{slug}/accounts/import` | Validated bulk import, per-row result and audit |
| PATCH | `/admin/v1/accounts/{id}` | Status, priority, limits, allowed models |
| POST | `/admin/v1/accounts/{id}/credentials` | Create/rotate encrypted credential version |
| POST | `/admin/v1/accounts/{id}/session` | Authorized onboarding/re-link of issued provider tokens directly into Redis Auth, no token echo |
| DELETE | `/admin/v1/accounts/{id}/session` | Invalidate provider Redis session and revoke upstream if supported |
| POST | `/admin/v1/accounts/{id}/credentials/{credential_id}/revoke` | Revoke credential |
| POST | `/admin/v1/accounts/{id}/check` | Queue health/balance validation |
| GET | `/admin/v1/users` | User lookup (minimal fields) |
| GET | `/admin/v1/users/{id}/wallet` | Wallet + audit history |
| POST | `/admin/v1/users/{id}/adjustments` | Idempotent audited balance adjustment with reason |
| GET | `/admin/v1/generations` | Support view with filters |
| POST | `/admin/v1/attempts/{id}/reconcile` | Record verified resolution, audit reason/evidence |
| GET | `/admin/v1/queues` | Depth, lag, DLQ metrics |
| GET | `/admin/v1/analytics/*` | ClickHouse reports |

Admin account creation (placeholder only; request body must be redacted):

```json
{"label":"pika-003","max_concurrent_tasks":2,"credential":{"auth_type":"api_key","api_key":"REPLACE_WITH_AUTHORIZED_KEY"}}
```

Provider-specific credential schema validated by control API/adapter contract. Response contains ID, pending health status and masked credential metadata, never key. Account becomes routable only after approval/health and catalog assignment. Bulk import supports dry-run, duplicate checks and safe per-row results; do not store uploaded plaintext credential files in logs or permanent media storage.

## 13. Media storage and callbacks

- Use private S3 buckets and object keys containing server-generated IDs, not user filenames or credentials. Signed URLs short-lived (e.g. 5–15 min), ownership verified on issuance.
- Input upload: signed URL + size/type constraints; complete endpoint verifies actual object, size, content signature/checksum and ownership. Limit image dimensions/video duration/file size per model.
- Download vendor result from approved hosts via isolated media worker; prevent SSRF (validate scheme/host/DNS/IP at each redirect, block private/metadata IPs, enforce allowlist, timeouts, streaming byte limits). Re-encode/scan as needed. Do not expose raw upstream links to clients.
- Idempotent object key per attempt/result index. Store asset metadata transactionally; orphan objects cleaned by lifecycle/reconciler. Completion only after durable upload confirmed; result events never include signed URLs in analytics.
- Provider webhook endpoint validates vendor signature/replay protection if supported; otherwise rely on authenticated polling. Match external task ID + provider/account, dedupe event. User webhooks are separate, signed, retried and SSRF-protected; no secrets in payload.
- Retention: define per product plan (example generated media 30 days configurable); remove assets and expire URL; user history may show deleted media metadata. Billing retention and deletion policies separate.

## 14. Security and permissions

- Passwords hashed with Argon2id (never encrypted for later recovery); user API keys cryptographically random, shown once, stored as hash/digest, revoke/rotate. Platform access/refresh tokens are opaque and stored only as digests/session state in Redis Auth; rotate refresh tokens, short access lifetime. External provider access/refresh tokens are encrypted in Redis Auth because they must be sent to vendor.
- Provider credentials are reversible encrypted secrets because they must be used for external auth. Encryption key outside PG; separate schema and least privilege; no raw credentials on gateway responses.
- TLS external and production internal; service authentication (mTLS or short-lived signed scoped token), RabbitMQ and Redis ACL, isolated networks. Do not expose database/broker ports publicly.
- RBAC for admin/support/user; ownership checks on every user resource. Sensitive admin operations require stronger permissions and immutable audit. Disable default credentials, pin images, dependency scanning, secrets scanning, backups and rotation.
- Redact prompts/URLs/tokens/headers in operational logs as appropriate; no credentials in tracing attributes or exception telemetry. Apply quotas per user and per provider; obey provider terms and content policies.
- Limit JSON sizes, prompt lengths, output files, request concurrency. Use tenant-aware cache keys. API rate limiting and DDoS controls at edge.

## 15. Repository structure

```text
ai-generation-platform/
├── pyproject.toml
├── compose.yaml
├── .env.example
├── README.md
├── docs/ARCHITECTURE.md
├── packages/
│   └── provider-sdk/       # versioned Pydantic contracts, broker, manifest, client
├── services/
│   ├── gateway/            # REST auth, generation routes, user history
│   ├── control-api/        # registry, credentials, internal attempt routes
│   ├── dispatcher/         # routing, account allocator, scheduler
│   ├── state-consumer/     # lifecycle, billing settlement, inbox
│   ├── outbox-relay/
│   ├── media-worker/
│   ├── analytics-ingestor/
│   └── notifications/
├── providers/
│   ├── mock/               # deterministic simulator, failure injection
│   ├── pika/
│   │   ├── adapter.py
│   │   ├── worker.py
│   │   ├── manifest.json
│   │   ├── Dockerfile
│   │   └── compose.yaml
│   ├── higgsfield/
│   └── pixverse/
├── migrations/             # Alembic PostgreSQL
├── clickhouse/migrations/  # versioned SQL migrations
├── infra/                  # broker definitions, networks, observability
├── tests/{unit,integration,contract,e2e}/
└── scripts/                # dev bootstrap, replay, reconciliation
```

Core may share domain modules (billing, repository, state machine) internally, but provider containers only depend on SDK, never core DB implementation. Independent Docker builds and release versions; backwards-compatible protocol v1. New incompatible protocol creates versioned queue/exchange and controlled migration rather than breaking existing workers.

## 16. Docker deployment without gateway restart

Core compose project runs PostgreSQL, Redis Runtime, Redis Auth, RabbitMQ, ClickHouse, object storage, gateway and core processes. Create shared network once (`docker network create generation-network`); attach only control-api, RabbitMQ and required provider-facing endpoints to it. PostgreSQL and ClickHouse stay on internal core network. Compose network name `generation-network` marked external. Core services have stable network aliases (`control-api`, `rabbitmq`). Provider workers have their own project and outbound external API access.

Example provider compose (no file-backed secrets, no account credentials, no access/refresh tokens):

```yaml
services:
  worker:
    build: .
    restart: unless-stopped
    environment:
      PROVIDER_SLUG: pika
      SERVICE_ID: ${SERVICE_ID:?service identity required}
      CONTROL_API_URL: http://control-api:8000 # dev only; TLS in production
      RABBITMQ_HOST: rabbitmq
      AUTH_MODE: ${AUTH_MODE:-workload_identity}
      # Local dev only: trusted launcher injects a machine bootstrap credential.
      # Not a user/provider access or refresh token; never read it from a file.
      SERVICE_BOOTSTRAP_CREDENTIAL: ${SERVICE_BOOTSTRAP_CREDENTIAL:-}
    networks:
      - generation-network
networks:
  generation-network:
    external: true
    name: generation-network
```

Worker startup: verify workload identity or dev bootstrap credential via control API; receive scoped access/refresh session (Redis Auth); retrieve broker credentials (PG via broker/control API) into process memory; connect to RabbitMQ, declare/bind authorized queue, start consumer, then register/heartbeat. Renew service token from Redis-backed auth flow. No worker-local persistent auth state. Production workload identity is deployment-specific and must be configured; Compose alone does not magically issue it. For local dev choose `AUTH_MODE=bootstrap` and inject the bootstrap credential into the shell/process using a trusted launcher, not a `.env` file. Core database/broker bootstrap and KEK follow the same trust-root rule in §5.3.2. Only non-secret settings may appear in `.env.example` or Compose. Do not mount credentials via Docker `secrets: ... file:`, `*_SECRET_FILE`, `*_URL_FILE`, `*_TOKEN_FILE` or `/run/secrets`.

Provision new provider service identity and broker ACL dynamically through admin/control API. Add site accounts through admin API directly into PostgreSQL; issue or refresh their tokens in Redis Auth only. Implement adapter/manifest and run:

```bash
docker compose up -d
docker compose -p provider-pika -f providers/pika/compose.yaml up -d --build
docker compose -p provider-pika -f providers/pika/compose.yaml up -d --scale worker=5
```

Worker creates queue, registers and sends heartbeat. Approve discovered models/prices/provider, add accounts through admin API, check health. Gateway catalog dynamically exposes route; no restart. To disable provider, disable new dispatch in PG, drain workers, preserve active attempts until completed or transferred to another authorized replica. Compose single-host setup not HA; migrate to orchestrator when needed. Health/readiness checks, persistent volumes, backups, restore drills, and resource limits required.

## 17. Observability and operations

Metrics: API latency/error rate; queue depth/oldest age; outbox lag; live instances; reserved slots and mismatch count; task terminal rates; stale leases; ambiguous submits; auth and 429 counts; provider cost; analytics lag; ledger invariant violations. Avoid high-cardinality user/account/task IDs as Prometheus labels; use ClickHouse/logs for per-account analyses. Structured JSON logs include request_id, generation_id, attempt_id, provider slug, safe error code; trace asynchronous context via message headers. Alert on DLQ, billing mismatch, prolonged unknown attempt, stale balance, high queue delay, disk utilization and failed backups.

MVP SLO targets (proposed, validate under load): 95% of task creation requests < 300 ms excluding upstream; analytics lag < 60 s normally; no lost accepted tasks in tested restart scenarios; no double billing in concurrency tests. Generation wall-clock depends on vendor and is not guaranteed. Define RPO/RTO with product owner; PG PITR and object storage backup; Redis Runtime registry rebuilds from heartbeat; Redis Auth restores persisted sessions where safe or requires reauthentication; ClickHouse rebuilds from retained events when feasible.

## 18. Tests and acceptance criteria

| Test | Expected outcome |
|---|---|
| Start core without any provider | API healthy; no available route; no money reserved for unsupported request |
| Start mock/Pika-compatible adapter later | Registry detects it, approved model available, no gateway restart |
| Add 100 provider accounts via admin | Correct provider grouping; no core restart; no plaintext secret in any observable output |
| Start 5 replicas for same provider | Shared queue, global account limits enforced |
| 100 concurrent generation requests against 3 slots | Never more than 3 reserved/external active slots for account |
| Concurrent user requests exceeding wallet | No negative balance; only affordable tasks accepted |
| Duplicate POST same idempotency key | One generation, one hold |
| Duplicate broker delivery / event | No second charge or reservation release; no unsafe repeat submit |
| Crash after DB commit before publish | Outbox publishes after recovery |
| Crash after remote submit before storing ID | Unknown/reconciliation; no blind duplicate external job |
| Kill worker with active external job | Another replica polls same attempt/account; slot retained |
| Provider 429 / insufficient funds | Correct cooldown/selection; global quota honored |
| Storage upload failure | Retry same media; no regeneration or charge duplication |
| ClickHouse offline then online | Core works; analytics backlog drains, exact reports deduplicate |
| Redis Runtime restart | Registry rebuilds, no new unsafe assignment, balances intact |
| Redis Auth restart/loss | Valid sessions recover where safe; lost sessions reauthenticate; no token fallback to PG/files |
| 100 workers refresh same external account concurrently | One refresh owner; atomic rotated token pair, no stale overwrite |
| Refresh response lost / rotation interrupted | No blind repeat of consumed refresh; safe reauth/reconciliation |
| Token storage inspection | No access/refresh tokens in PG, CH, broker, media, app files or logs; permanent site creds encrypted in PG |
| Start provider with no credential files mounted | Authorized bootstrap, service session and broker connection work; site accounts loaded dynamically |
| Credential rotation | New attempts use active version; in-flight behavior documented and tested |
| Cross-tenant asset/credential attempt | Access denied; no secret leakage |
| Signed webhook duplicate | One payment credit / state transition |
| Reconciliation | Wallet and provider reservation counters match their authoritative records |

Use Mock Provider to simulate deterministic delay, 429, 5xx, invalid auth, asynchronous completion, lost responses and billing costs without spending real credits. Run unit, contract, integration and failure injection tests in CI. Actual provider end-to-end tests only with authorized test accounts, budget and approved environment.

## 19. Implementation roadmap

1. Foundation: monorepo, Compose, PG migrations, gateway auth, wallet and ledger, mock task state.
2. Core async: outbox/inbox, RabbitMQ, state consumer, dispatcher, registry heartbeat, Mock Provider.
3. Credentials and accounts: encryption broker, Redis Auth access/refresh rotation, admin CRUD/import, service bootstrap without files, account reservations, concurrency limits, routing tests.
4. User flow: quote, create/status/history, cancellation, assets, billing settlement, topup integration if required.
5. Reliability: unknown submit recovery, scheduler, retries, provider cost tracking, DLQ, observability.
6. Analytics: ClickHouse migrations, sanitized events, replay, dedup reports, admin dashboards.
7. Actual adapters: integrate first vendor, then others independently; verify current API/terms and conformance.
8. Production hardening: TLS/RBAC, load testing, backup restore, secret rotation, HA based on measured needs.

### MVP definition of done

A user can register, receive test credits through an audited admin adjustment, submit a mock generation, see its history and balance, receive an asset result, and be charged exactly once. Admin can add multiple encrypted external accounts, switch credentials, and start a new mock-compatible provider without restarting gateway. Parallel generation limits, retry, outbox recovery and analytics outage are covered by integration tests. No real payment provider or actual Pika/PixVerse integration assumed complete until tested.

## 20. Open decisions and constraints

- Product pricing, credit conversion, refunds/chargebacks, payments vendor, legal retention, SLO/RPO/RTO and jurisdiction are not specified; require explicit decisions before production.
- Vendor-specific auth mechanisms, account policies, available models, balance endpoints, idempotency/cancel/webhook capabilities and limits require verification per integration. Do not assume one common authorization method.
- SQL is representative core DDL, not exhaustive migrations. Complete auxiliary tables, indexes, composite constraints, transition functions, roles and tests before release. Python snippets are interface sketches. No external APIs were called or implementation executed for this specification.
- Automatic provider discovery requires an authorized deployment and compatible SDK. Unapproved provider appears as discovered/draft; it cannot execute paid generation until approved. This is deliberate security and cost control, not a restart requirement.
- Default TTLs, limits, retention and example data are proposed starting settings, not measured capacity or vendor guarantees.

## 21. Official technical references

- PostgreSQL SELECT / row locking: https://www.postgresql.org/docs/current/sql-select.html
- RabbitMQ reliability: https://www.rabbitmq.com/docs/reliability
- RabbitMQ confirms: https://www.rabbitmq.com/docs/confirms
- Redis SET / TTL: https://redis.io/docs/latest/commands/set/
- Docker Compose shared networks: https://docs.docker.com/compose/how-tos/networking/
- ClickHouse ReplacingMergeTree guide: https://github.com/ClickHouse/clickhouse-docs/blob/main/docs/guides/developer/replacing-merge-tree.md
- ClickHouse merge/deduplication behavior: https://clickhouse.com/resources/engineering/clickhouse-optimize-table-final
- FastAPI documentation: https://fastapi.tiangolo.com/

**Architectural invariant:** PostgreSQL owns business truth; RabbitMQ transports commands/events; Redis Runtime describes live availability and Redis Auth owns active auth sessions; ClickHouse answers analytics; object storage owns media bytes; permanent provider/account credentials remain encrypted in PostgreSQL, access/refresh tokens live exclusively in Redis Auth, and secrets are released only to authorized execution contexts. No application credential files. Adding a provider or account changes runtime configuration, not the gateway binary.
