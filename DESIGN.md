# DESIGN.md — Approval Service

## Границы сервиса

Сервис отвечает только за процесс согласования:

- хранит заявки на согласование внутри workspace;
- фиксирует финальное решение (approved / rejected / cancelled);
- ведёт аудит изменений;
- записывает доменные события для последующей публикации в шину.

Внешние сущности (`publication`, `scenario`, `edit`, `external`, пользователи, workspace) передаются как opaque string ID. Сервис не проверяет их существование и не ходит в соседние системы.

## Модель данных

### `approval_requests`

| Поле | Тип | Описание |
|------|-----|----------|
| id | UUID | Идентификатор заявки |
| workspace_id | string | Изоляция данных |
| source_type | enum | publication / scenario / edit / external |
| source_id | string | Внешний ID источника |
| title, description | string | Метаданные заявки |
| reviewer_user_ids | JSON | Список внешних ID ревьюеров |
| status | enum | pending → approved / rejected / cancelled |
| created_by_user_id | string | Автор заявки |
| decided_by_user_id | string? | Кто принял решение |
| decision_payload | JSON? | comment или reason |
| created_at, updated_at, decided_at | timestamp | Временные метки |

### `audit_logs`

Каждое успешное изменение (create / approve / reject / cancel) пишет запись с `actor_user_id`, `action` и `details` (без секретов).

### `idempotency_records`

Уникальный ключ: `(workspace_id, idempotency_key)` — для decide-эндпоинтов в БД сохраняется scoped-ключ `{request_id}:{operation}:{client_key}`.

Fingerprint (SHA-256 канонического JSON) включает `request_id`, `operation` и тело — повтор с тем же ключом и тем же запросом возвращает кэш; тот же ключ с другим телом на той же заявке даёт `409`.

### `domain_events`

Outbox-таблица: `event_type`, `aggregate_id`, `workspace_id`, `payload`, `published_at` (NULL до отправки в брокер).

Типы событий: `approval_request.created`, `.approved`, `.rejected`, `.cancelled`.

## Изоляция workspace

Все запросы фильтруются по `workspace_id` из URL. Заголовок `X-Workspace-Id` должен совпадать с path — иначе `403`. Заявка из `ws_a` недоступна в `ws_b` (возвращается `404`).

## Идемпотентность

Клиент передаёт `Idempotency-Key` на mutating POST. Сервис:

1. вычисляет SHA-256 от канонического JSON fingerprint (для create — тело; для approve/reject/cancel — `request_id`, `operation` и тело);
2. для decide хранит scoped-ключ `{request_id}:{operation}:{Idempotency-Key}` — один клиентский ключ можно безопасно использовать на разных заявках;
2. при совпадении ключа и fingerprint возвращает кэшированный ответ;
3. при совпадении ключа, но другом fingerprint — `409`;
4. запись и бизнес-изменение коммитятся в одной транзакции;
5. при гонке двух параллельных запросов с одним ключом — `IntegrityError` на уникальном индексе, откат транзакции проигравшего и повторное чтение кэша (без `500`).

Без ключа повторный запрос создаст новую заявку — клиенту рекомендуется всегда передавать ключ при создании.

## Переходы состояний

```
pending → approved
pending → rejected
pending → cancelled
```

Из финального состояния переход запрещён (`409 Conflict`). Approve и reject требуют `approval:decide`, cancel — `approval:cancel`.

Перед decide-операцией заявка читается с `SELECT ... FOR UPDATE`, чтобы параллельные approve/reject на одну заявку сериализовались на уровне БД.

## События и интеграции

События пишутся в `domain_events` в той же транзакции, что и изменение заявки. Отдельный publisher (не входит в scope) может читать строки с `published_at IS NULL`, публиковать в Kafka/RabbitMQ и проставлять `published_at`.

Payload события намеренно урезан: только `request_id`, `workspace_id`, `source_type`, `source_id`, `status`, `actor_user_id`, `title`. Email, токены, storage keys и provider payloads не попадают в API, логи и события.

## Auth

Локальная заглушка через заголовки `X-User-Id`, `X-Workspace-Id`, `X-User-Actions`. В production заменяется на JWT/API-gateway с теми же action-claims.

## Известные компромиссы

1. **Ревьюеры не валидируются** — список ID сохраняется как есть; проверка членства в workspace — задача внешнего auth/HR-сервиса.
2. **Нет назначения «кто именно должен approve»** — любой пользователь с `approval:decide` может принять решение; role-based reviewer enforcement можно добавить позже.
3. **Идемпотентность scope = workspace** — один ключ в разных workspace не конфликтует; для decide запись дополнительно scoped по `request_id` и `operation`.
4. **Outbox без delivery guarantee** — гарантия at-least-once появится после подключения publisher с retry/DLQ.
5. **SQLite для локального запуска** — enum хранятся как string; поведение идентично PostgreSQL на уровне API.
6. **Список заявок без пагинации** — для MVP возвращается полный список workspace; при росте объёма нужны cursor/limit.
