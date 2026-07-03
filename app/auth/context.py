from dataclasses import dataclass
from enum import Enum

from fastapi import Header, HTTPException, status


class Action(str, Enum):
    read = "approval:read"
    create = "approval:create"
    decide = "approval:decide"
    cancel = "approval:cancel"


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    workspace_id: str
    actions: frozenset[Action]


def _parse_actions(raw: str) -> frozenset[Action]:
    tokens = {part.strip() for part in raw.split(",") if part.strip()}
    known = {action.value for action in Action}
    unknown = tokens - known
    if unknown:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Unknown actions: {', '.join(sorted(unknown))}",
        )
    return frozenset(Action(token) for token in tokens)


def get_auth_context(
    workspace_id: str,
    x_user_id: str = Header(..., alias="X-User-Id"),
    x_workspace_id: str = Header(..., alias="X-Workspace-Id"),
    x_user_actions: str = Header(..., alias="X-User-Actions"),
) -> AuthContext:
    if not x_user_id.strip():
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing user id")
    if x_workspace_id != workspace_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Workspace mismatch between path and auth header",
        )
    actions = _parse_actions(x_user_actions)
    if not actions:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No actions granted")
    return AuthContext(user_id=x_user_id.strip(), workspace_id=workspace_id, actions=actions)


def require_action(auth: AuthContext, action: Action) -> None:
    if action not in auth.actions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Action '{action.value}' is required",
        )
