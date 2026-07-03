import json
from typing import Any, Callable

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions import IdempotencyConflictError
from app.models.idempotency_record import IdempotencyRecord
from app.services.approval_service import fingerprint_payload


def _storage_key(idempotency_key: str, scope: str | None) -> str:
    if scope:
        return f"{scope}:{idempotency_key}"
    return idempotency_key


def get_cached_response(
    db: Session,
    *,
    workspace_id: str,
    idempotency_key: str,
    request_fingerprint: str,
    scope: str | None = None,
) -> tuple[int, dict[str, Any]] | None:
    storage_key = _storage_key(idempotency_key, scope)
    record = (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.workspace_id == workspace_id,
            IdempotencyRecord.idempotency_key == storage_key,
        )
        .one_or_none()
    )
    if record is None:
        return None
    if record.request_fingerprint != request_fingerprint:
        raise IdempotencyConflictError()
    return record.response_status, json.loads(record.response_body)


def store_response(
    db: Session,
    *,
    workspace_id: str,
    idempotency_key: str,
    request_fingerprint: str,
    response_status: int,
    response_body: dict[str, Any],
    scope: str | None = None,
) -> None:
    storage_key = _storage_key(idempotency_key, scope)
    db.add(
        IdempotencyRecord(
            workspace_id=workspace_id,
            idempotency_key=storage_key,
            request_fingerprint=request_fingerprint,
            response_status=response_status,
            response_body=json.dumps(response_body, ensure_ascii=False),
        )
    )


def execute_idempotent(
    db: Session,
    *,
    workspace_id: str,
    idempotency_key: str | None,
    payload: dict[str, Any],
    handler: Callable[[], tuple[int, dict[str, Any]]],
    scope: str | None = None,
) -> tuple[int, dict[str, Any]]:
    if not idempotency_key:
        return handler()

    fingerprint = fingerprint_payload(payload)
    cached = get_cached_response(
        db,
        workspace_id=workspace_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fingerprint,
        scope=scope,
    )
    if cached is not None:
        return cached

    status_code, body = handler()
    store_response(
        db,
        workspace_id=workspace_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fingerprint,
        response_status=status_code,
        response_body=body,
        scope=scope,
    )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        cached = get_cached_response(
            db,
            workspace_id=workspace_id,
            idempotency_key=idempotency_key,
            request_fingerprint=fingerprint,
            scope=scope,
        )
        if cached is None:
            raise IdempotencyConflictError(
                "Concurrent idempotency request; retry with the same key"
            ) from None
        return cached
    return status_code, body
