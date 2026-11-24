"""Auth (login, me, own password) and user management (admin)."""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, status
from fleet_api.models import Role
from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import User
from ..security import Principal, hash_password, verify_password
from .deps import AdminDep, StateDep, UserDep

router = APIRouter()

USERNAME_PATTERN = r"^[A-Za-z0-9_.\-]{2,64}$"
PASSWORD_MIN_LEN = 8


class LoginBody(BaseModel):
    username: str
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    role: Role
    active: bool
    created_at: float


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class PasswordBody(BaseModel):
    old_password: str
    new_password: str = Field(min_length=PASSWORD_MIN_LEN)


class UserCreate(BaseModel):
    username: str = Field(pattern=USERNAME_PATTERN)
    password: str = Field(min_length=PASSWORD_MIN_LEN)
    role: Role


class UserPatch(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=PASSWORD_MIN_LEN)


def _out(u: User) -> UserOut:
    return UserOut(id=u.id, username=u.username, role=Role(u.role), active=u.active, created_at=u.created_at)


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginBody, st: StateDep) -> TokenOut:
    with st.db.session() as s:
        user = s.scalars(select(User).where(User.username == body.username)).first()
        ok = user is not None and user.active and verify_password(user.password_hash, body.password)
        st.store.audit(
            body.username,
            user.role if user else "",
            "login",
            ok=ok,
            message="" if ok else "bad credentials or disabled",
        )
        if not ok or user is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid username or password")
        token = st.tokens.issue(Principal(user.username, Role(user.role)))
        return TokenOut(access_token=token, expires_in=st.tokens.expiry_s, user=_out(user))


@router.get("/auth/me", response_model=UserOut)
def me(p: UserDep, st: StateDep) -> UserOut:
    with st.db.session() as s:
        user = s.scalars(select(User).where(User.username == p.username)).one()
        return _out(user)


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordBody, p: UserDep, st: StateDep) -> None:
    with st.db.session() as s:
        user = s.scalars(select(User).where(User.username == p.username)).one()
        if not verify_password(user.password_hash, body.old_password):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "old password is wrong")
        user.password_hash = hash_password(body.new_password)
    st.store.audit(p.username, p.role.value, "change_password")


@router.get("/users", response_model=list[UserOut])
def list_users(_: AdminDep, st: StateDep) -> list[UserOut]:
    with st.db.session() as s:
        return [_out(u) for u in s.scalars(select(User).order_by(User.username))]


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(body: UserCreate, p: AdminDep, st: StateDep) -> UserOut:
    with st.db.session() as s:
        if s.scalars(select(User).where(User.username == body.username)).first() is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, "username exists")
        user = User(
            username=body.username,
            password_hash=hash_password(body.password),
            role=body.role.value,
            active=True,
            created_at=time.time(),
        )
        s.add(user)
        s.flush()
        out = _out(user)
    st.store.audit(
        p.username, p.role.value, "create_user", params={"username": body.username, "role": body.role.value}
    )
    return out


@router.patch("/users/{user_id}", response_model=UserOut)
def patch_user(user_id: int, body: UserPatch, p: AdminDep, st: StateDep) -> UserOut:
    with st.db.session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such user")
        if user.username == p.username and (
            body.active is False or (body.role and body.role is not Role.ADMIN)
        ):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "you cannot demote or disable yourself")
        changes: dict[str, object] = {}
        if body.role is not None:
            user.role = changes["role"] = body.role.value
        if body.active is not None:
            user.active = body.active
            changes["active"] = body.active
        if body.password is not None:
            user.password_hash = hash_password(body.password)
            changes["password"] = "changed"
        out = _out(user)
    st.store.audit(p.username, p.role.value, "update_user", params={"username": out.username, **changes})
    return out


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: int, p: AdminDep, st: StateDep) -> None:
    with st.db.session() as s:
        user = s.get(User, user_id)
        if user is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no such user")
        if user.username == p.username:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "you cannot delete yourself")
        name = user.username
        s.delete(user)
    st.store.audit(p.username, p.role.value, "delete_user", params={"username": name})
