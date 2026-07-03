# Approval Service

Backend-сервис для согласования контента перед публикацией. Управляет жизненным циклом заявок: создание, просмотр, approve/reject/cancel.

## Стек

- Python 3.12+ (рекомендуется; Docker использует 3.12)
- PostgreSQL (production/docker) или SQLite (локально)
- SQLAlchemy 2 + Alembic
- pytest

## Быстрый старт (локально)

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux/macOS
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

По умолчанию используется SQLite (`sqlite:///./approval.db`). Для PostgreSQL задайте переменную окружения:

```bash
set DATABASE_URL=postgresql+psycopg://approval:approval@localhost:5432/approval
```

## Docker

```bash
docker compose up --build
```

API: http://localhost:8000  
Документация: http://localhost:8000/docs

PostgreSQL доступен только внутри docker-сети (порт наружу не пробрасывается). В `docker-compose.yml` задано имя проекта `approval-service` — это нужно, если каталог с кириллицей в пути.

Остановка и очистка:

```bash
docker compose down -v --rmi local
```

## Тесты

```bash
pytest -q
```

## Auth-заглушка (локальная разработка)

Каждый запрос к API (кроме `/health` и `/ready`) должен содержать заголовки:

| Заголовок | Описание |
|-----------|----------|
| `X-User-Id` | Идентификатор пользователя, например `usr_1` |
| `X-Workspace-Id` | Должен совпадать с `{workspace_id}` в URL |
| `X-User-Actions` | Список действий через запятую |

Действия:

| Действие | Назначение |
|----------|------------|
| `approval:read` | Чтение заявок |
| `approval:create` | Создание заявки |
| `approval:decide` | Approve / reject |
| `approval:cancel` | Cancel |

Пример:

```http
X-User-Id: usr_creator
X-Workspace-Id: ws_123
X-User-Actions: approval:read,approval:create,approval:decide,approval:cancel
```

## Идемпотентность

Для `POST`-запросов поддерживается заголовок `Idempotency-Key`. Повтор запроса с тем же ключом и телом вернёт сохранённый ответ без создания дубля. При том же ключе, но другом теле — `409 Conflict`.

## HTTP API

| Метод | Путь | Описание |
|-------|------|----------|
| GET | `/health` | Liveness |
| GET | `/ready` | Readiness (проверка БД) |
| POST | `/api/v1/workspaces/{workspace_id}/approval-requests` | Создать заявку |
| GET | `/api/v1/workspaces/{workspace_id}/approval-requests` | Список заявок |
| GET | `/api/v1/workspaces/{workspace_id}/approval-requests/{request_id}` | Одна заявка |
| POST | `.../{request_id}/approve` | Согласовать |
| POST | `.../{request_id}/reject` | Отклонить |
| POST | `.../{request_id}/cancel` | Отменить |

### Пример создания

```bash
curl -X POST "http://localhost:8000/api/v1/workspaces/ws_123/approval-requests" ^
  -H "Content-Type: application/json" ^
  -H "X-User-Id: usr_creator" ^
  -H "X-Workspace-Id: ws_123" ^
  -H "X-User-Actions: approval:create" ^
  -H "Idempotency-Key: req-001" ^
  -d "{\"sourceType\":\"publication\",\"sourceId\":\"pub_123\",\"title\":\"Instagram reel draft\",\"description\":\"Needs final approval\",\"reviewerUserIds\":[\"usr_1\",\"usr_2\"]}"
```

### Решения

- Approve: `{"comment": "Approved"}`
- Reject: `{"reason": "Brand tone is wrong"}`
- Cancel: `{"reason": "Draft was removed"}`

## Структура проекта

```
app/
  auth/          # auth-заглушка
  models/        # SQLAlchemy-модели
  routers/       # HTTP-эндпоинты
  schemas/       # Pydantic-схемы
  services/      # бизнес-логика, идемпотентность
alembic/         # миграции
tests/           # автотесты
```

Подробнее о модели данных и компромиссах — в [DESIGN.md](DESIGN.md).
