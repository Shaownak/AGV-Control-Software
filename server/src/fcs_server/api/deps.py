"""FastAPI dependencies: app state, authentication, role checks."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fleet_api.models import Role
from sqlalchemy import select

from ..db import User
from ..security import Principal, TokenError
from ..state import AppState

_bearer = HTTPBearer(auto_error=False)


def get_state(request: Request) -> AppState:
    state: AppState = request.app.state.fcs
    return state


def principal_from_token(state: AppState, token: str) -> Principal:
    """Validate the token and that the user still exists, is active, and has the same role."""
    try:
        p = state.tokens.verify(token)
    except TokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token") from exc
    with state.db.session() as s:
        user = s.scalars(select(User).where(User.username == p.username)).first()
        if user is None or not user.active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user disabled or removed")
        return Principal(username=user.username, role=Role(user.role))


def current_principal(
    state: Annotated[AppState, Depends(get_state)],
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "missing bearer token", headers={"WWW-Authenticate": "Bearer"}
        )
    return principal_from_token(state, creds.credentials)


def require(role: Role) -> Callable[[Principal], Principal]:
    def dep(p: Annotated[Principal, Depends(current_principal)]) -> Principal:
        if not p.allows(role):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"needs role {role.value}")
        return p

    return dep


StateDep = Annotated[AppState, Depends(get_state)]
UserDep = Annotated[Principal, Depends(current_principal)]
EngineerDep = Annotated[Principal, Depends(require(Role.ENGINEER))]
AdminDep = Annotated[Principal, Depends(require(Role.ADMIN))]
