import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

from app.models.approval_request import ApprovalStatus, SourceType


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class CreateApprovalRequest(ApiModel):
    source_type: SourceType
    source_id: str = Field(..., min_length=1, max_length=256)
    title: str = Field(..., min_length=1, max_length=512)
    description: str | None = Field(default=None, max_length=5000)
    reviewer_user_ids: list[str] = Field(..., min_length=1)

    @field_validator("reviewer_user_ids")
    @classmethod
    def validate_reviewers(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item and item.strip()]
        if not cleaned:
            raise ValueError("reviewer_user_ids must contain at least one id")
        return cleaned


class ApproveRequest(ApiModel):
    comment: str | None = Field(default=None, max_length=2000)


class RejectRequest(ApiModel):
    reason: str = Field(..., min_length=1, max_length=2000)


class CancelRequest(ApiModel):
    reason: str = Field(..., min_length=1, max_length=2000)


class ApprovalRequestResponse(ApiModel):
    id: str
    workspace_id: str
    source_type: SourceType
    source_id: str
    title: str
    description: str | None
    reviewer_user_ids: list[str]
    status: ApprovalStatus
    created_by_user_id: str
    decided_by_user_id: str | None
    decision: dict[str, Any] | None
    created_at: str
    updated_at: str
    decided_at: str | None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True)


class ApprovalRequestListResponse(ApiModel):
    items: list[ApprovalRequestResponse]
    total: int


class ErrorResponse(BaseModel):
    detail: str


def encode_json_list(values: list[str]) -> str:
    return json.dumps(values, ensure_ascii=False)


def decode_json_list(raw: str) -> list[str]:
    return json.loads(raw)


def encode_decision(payload: dict[str, Any] | None) -> str | None:
    if payload is None:
        return None
    return json.dumps(payload, ensure_ascii=False)


def decode_decision(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    return json.loads(raw)
