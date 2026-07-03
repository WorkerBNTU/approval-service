import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models.approval_request import ApprovalRequest, ApprovalStatus, SourceType
from app.models.audit_log import AuditAction, AuditLog
from app.models.domain_event import DomainEvent
from app.schemas.approval import (
    ApprovalRequestResponse,
    decode_decision,
    decode_json_list,
    encode_decision,
    encode_json_list,
)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


def to_response(entity: ApprovalRequest) -> ApprovalRequestResponse:
    return ApprovalRequestResponse(
        id=entity.id,
        workspace_id=entity.workspace_id,
        source_type=entity.source_type,
        source_id=entity.source_id,
        title=entity.title,
        description=entity.description,
        reviewer_user_ids=decode_json_list(entity.reviewer_user_ids),
        status=entity.status,
        created_by_user_id=entity.created_by_user_id,
        decided_by_user_id=entity.decided_by_user_id,
        decision=decode_decision(entity.decision_payload),
        created_at=_iso(entity.created_at) or "",
        updated_at=_iso(entity.updated_at) or "",
        decided_at=_iso(entity.decided_at),
    )


def _safe_event_payload(payload: dict[str, Any]) -> dict[str, Any]:
    allowed_keys = {
        "request_id",
        "workspace_id",
        "source_type",
        "source_id",
        "status",
        "actor_user_id",
        "title",
    }
    return {key: value for key, value in payload.items() if key in allowed_keys}


def record_audit(
    db: Session,
    *,
    approval_request_id: str,
    workspace_id: str,
    actor_user_id: str,
    action: AuditAction,
    details: dict[str, Any],
) -> None:
    db.add(
        AuditLog(
            approval_request_id=approval_request_id,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            action=action,
            details=json.dumps(details, ensure_ascii=False),
        )
    )


def emit_event(
    db: Session,
    *,
    event_type: str,
    aggregate_id: str,
    workspace_id: str,
    payload: dict[str, Any],
) -> None:
    db.add(
        DomainEvent(
            event_type=event_type,
            aggregate_type="approval_request",
            aggregate_id=aggregate_id,
            workspace_id=workspace_id,
            payload=json.dumps(_safe_event_payload(payload), ensure_ascii=False),
        )
    )


def create_request(
    db: Session,
    *,
    workspace_id: str,
    actor_user_id: str,
    source_type: SourceType,
    source_id: str,
    title: str,
    description: str | None,
    reviewer_user_ids: list[str],
) -> ApprovalRequest:
    entity = ApprovalRequest(
        workspace_id=workspace_id,
        source_type=source_type,
        source_id=source_id,
        title=title,
        description=description,
        reviewer_user_ids=encode_json_list(reviewer_user_ids),
        status=ApprovalStatus.pending,
        created_by_user_id=actor_user_id,
    )
    db.add(entity)
    db.flush()

    record_audit(
        db,
        approval_request_id=entity.id,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        action=AuditAction.created,
        details={
            "source_type": source_type.value,
            "source_id": source_id,
            "title": title,
            "reviewer_user_ids": reviewer_user_ids,
        },
    )
    emit_event(
        db,
        event_type="approval_request.created",
        aggregate_id=entity.id,
        workspace_id=workspace_id,
        payload={
            "request_id": entity.id,
            "workspace_id": workspace_id,
            "source_type": source_type.value,
            "source_id": source_id,
            "status": entity.status.value,
            "actor_user_id": actor_user_id,
            "title": title,
        },
    )
    return entity


def list_requests(db: Session, workspace_id: str) -> list[ApprovalRequest]:
    return (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.workspace_id == workspace_id)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )


def get_request(db: Session, workspace_id: str, request_id: str) -> ApprovalRequest | None:
    return (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.id == request_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
        .one_or_none()
    )


def get_request_for_update(
    db: Session, workspace_id: str, request_id: str
) -> ApprovalRequest | None:
    return (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.id == request_id,
            ApprovalRequest.workspace_id == workspace_id,
        )
        .with_for_update()
        .one_or_none()
    )


def _finalize_request(
    db: Session,
    *,
    entity: ApprovalRequest,
    actor_user_id: str,
    new_status: ApprovalStatus,
    audit_action: AuditAction,
    decision: dict[str, Any],
    event_type: str,
) -> ApprovalRequest:
    if entity.status != ApprovalStatus.pending:
        from app.exceptions import ConflictError

        raise ConflictError(f"Request already in final state: {entity.status.value}")

    entity.status = new_status
    entity.decided_by_user_id = actor_user_id
    entity.decision_payload = encode_decision(decision)
    entity.decided_at = datetime.now(UTC)

    record_audit(
        db,
        approval_request_id=entity.id,
        workspace_id=entity.workspace_id,
        actor_user_id=actor_user_id,
        action=audit_action,
        details=decision,
    )
    emit_event(
        db,
        event_type=event_type,
        aggregate_id=entity.id,
        workspace_id=entity.workspace_id,
        payload={
            "request_id": entity.id,
            "workspace_id": entity.workspace_id,
            "source_type": entity.source_type.value,
            "source_id": entity.source_id,
            "status": entity.status.value,
            "actor_user_id": actor_user_id,
            "title": entity.title,
        },
    )
    return entity


def approve_request(
    db: Session,
    *,
    entity: ApprovalRequest,
    actor_user_id: str,
    comment: str | None,
) -> ApprovalRequest:
    decision = {"comment": comment} if comment else {}
    return _finalize_request(
        db,
        entity=entity,
        actor_user_id=actor_user_id,
        new_status=ApprovalStatus.approved,
        audit_action=AuditAction.approved,
        decision=decision,
        event_type="approval_request.approved",
    )


def reject_request(
    db: Session,
    *,
    entity: ApprovalRequest,
    actor_user_id: str,
    reason: str,
) -> ApprovalRequest:
    return _finalize_request(
        db,
        entity=entity,
        actor_user_id=actor_user_id,
        new_status=ApprovalStatus.rejected,
        audit_action=AuditAction.rejected,
        decision={"reason": reason},
        event_type="approval_request.rejected",
    )


def cancel_request(
    db: Session,
    *,
    entity: ApprovalRequest,
    actor_user_id: str,
    reason: str,
) -> ApprovalRequest:
    return _finalize_request(
        db,
        entity=entity,
        actor_user_id=actor_user_id,
        new_status=ApprovalStatus.cancelled,
        audit_action=AuditAction.cancelled,
        decision={"reason": reason},
        event_type="approval_request.cancelled",
    )


def fingerprint_payload(payload: dict[str, Any]) -> str:
    normalized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()
