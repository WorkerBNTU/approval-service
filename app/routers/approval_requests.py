from fastapi import APIRouter, Depends, Header, Query, Response, status
from sqlalchemy.orm import Session

from app.auth.context import Action, AuthContext, get_auth_context, require_action
from app.database import get_db
from app.exceptions import ConflictError, NotFoundError, ServiceError
from app.schemas.approval import (
    ApprovalRequestListResponse,
    ApprovalRequestResponse,
    ApproveRequest,
    CancelRequest,
    CreateApprovalRequest,
    RejectRequest,
)
from app.services import approval_service
from app.services.idempotency import execute_idempotent

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/approval-requests", tags=["approvals"])


def _handle_service_error(error: ServiceError) -> None:
    from fastapi import HTTPException

    raise HTTPException(status_code=error.status_code, detail=error.message) from error


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=ApprovalRequestResponse,
    response_model_by_alias=True,
)
def create_approval_request(
    workspace_id: str,
    body: CreateApprovalRequest,
    response: Response,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestResponse:
    require_action(auth, Action.create)
    payload = body.model_dump(mode="json")

    def handler() -> tuple[int, dict]:
        entity = approval_service.create_request(
            db,
            workspace_id=workspace_id,
            actor_user_id=auth.user_id,
            source_type=body.source_type,
            source_id=body.source_id,
            title=body.title,
            description=body.description,
            reviewer_user_ids=body.reviewer_user_ids,
        )
        db.flush()
        result = approval_service.to_response(entity)
        return status.HTTP_201_CREATED, result.model_dump(mode="json", by_alias=True)

    status_code, result = execute_idempotent(
        db,
        workspace_id=workspace_id,
        idempotency_key=idempotency_key,
        payload=payload,
        handler=handler,
    )
    db.commit()
    response.status_code = status_code
    return ApprovalRequestResponse.model_validate(result)


@router.get("", response_model=ApprovalRequestListResponse, response_model_by_alias=True)
def list_approval_requests(
    workspace_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    status_filter: str | None = Query(default=None, alias="status"),
) -> ApprovalRequestListResponse:
    require_action(auth, Action.read)
    items = approval_service.list_requests(db, workspace_id)
    if status_filter:
        items = [item for item in items if item.status.value == status_filter]
    responses = [approval_service.to_response(item) for item in items]
    return ApprovalRequestListResponse(items=responses, total=len(responses))


@router.get("/{request_id}", response_model=ApprovalRequestResponse, response_model_by_alias=True)
def get_approval_request(
    workspace_id: str,
    request_id: str,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
) -> ApprovalRequestResponse:
    require_action(auth, Action.read)
    entity = approval_service.get_request(db, workspace_id, request_id)
    if entity is None:
        _handle_service_error(NotFoundError("Approval request not found"))
    return approval_service.to_response(entity)


def _decision_endpoint(
    *,
    workspace_id: str,
    request_id: str,
    body_payload: dict,
    operation: str,
    db: Session,
    auth: AuthContext,
    idempotency_key: str | None,
    action: Action,
    decide,
) -> ApprovalRequestResponse:
    require_action(auth, action)
    idempotency_payload = {
        "request_id": request_id,
        "operation": operation,
        **body_payload,
    }

    def handler() -> tuple[int, dict]:
        entity = approval_service.get_request_for_update(db, workspace_id, request_id)
        if entity is None:
            _handle_service_error(NotFoundError("Approval request not found"))
        try:
            updated = decide(entity)
        except ConflictError as error:
            _handle_service_error(error)
        db.flush()
        result = approval_service.to_response(updated)
        return status.HTTP_200_OK, result.model_dump(mode="json", by_alias=True)

    _, result = execute_idempotent(
        db,
        workspace_id=workspace_id,
        idempotency_key=idempotency_key,
        payload=idempotency_payload,
        handler=handler,
        scope=f"{request_id}:{operation}",
    )
    db.commit()
    return ApprovalRequestResponse.model_validate(result)


@router.post("/{request_id}/approve", response_model=ApprovalRequestResponse, response_model_by_alias=True)
def approve_approval_request(
    workspace_id: str,
    request_id: str,
    body: ApproveRequest,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestResponse:
    payload = body.model_dump(mode="json")
    return _decision_endpoint(
        workspace_id=workspace_id,
        request_id=request_id,
        body_payload=payload,
        operation="approve",
        db=db,
        auth=auth,
        idempotency_key=idempotency_key,
        action=Action.decide,
        decide=lambda entity: approval_service.approve_request(
            db, entity=entity, actor_user_id=auth.user_id, comment=body.comment
        ),
    )


@router.post("/{request_id}/reject", response_model=ApprovalRequestResponse, response_model_by_alias=True)
def reject_approval_request(
    workspace_id: str,
    request_id: str,
    body: RejectRequest,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestResponse:
    payload = body.model_dump(mode="json")
    return _decision_endpoint(
        workspace_id=workspace_id,
        request_id=request_id,
        body_payload=payload,
        operation="reject",
        db=db,
        auth=auth,
        idempotency_key=idempotency_key,
        action=Action.decide,
        decide=lambda entity: approval_service.reject_request(
            db, entity=entity, actor_user_id=auth.user_id, reason=body.reason
        ),
    )


@router.post("/{request_id}/cancel", response_model=ApprovalRequestResponse, response_model_by_alias=True)
def cancel_approval_request(
    workspace_id: str,
    request_id: str,
    body: CancelRequest,
    db: Session = Depends(get_db),
    auth: AuthContext = Depends(get_auth_context),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> ApprovalRequestResponse:
    payload = body.model_dump(mode="json")
    return _decision_endpoint(
        workspace_id=workspace_id,
        request_id=request_id,
        body_payload=payload,
        operation="cancel",
        db=db,
        auth=auth,
        idempotency_key=idempotency_key,
        action=Action.cancel,
        decide=lambda entity: approval_service.cancel_request(
            db, entity=entity, actor_user_id=auth.user_id, reason=body.reason
        ),
    )
