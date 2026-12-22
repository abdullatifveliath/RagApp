"""Account creation, login and logout."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    authenticate,
    create_session,
    delete_session,
    get_current_token,
    get_current_user,
    hash_password,
)
from app.db import get_db
from app.models import User
from app.ratelimit import failed_logins_per_email, failed_logins_per_ip, signups_per_ip
from app.schemas import AuthOut, LoginRequest, RegisterRequest, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    # Behind a hosting proxy (Render), uvicorn's --proxy-headers puts the visitor's address here.
    return request.client.host if request.client else "unknown"


def _too_many(message: str) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, message)


@router.post("/register", response_model=AuthOut, status_code=status.HTTP_201_CREATED)
def register(req: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    ip = _client_ip(request)
    if signups_per_ip.is_blocked(ip):
        raise _too_many("Too many new accounts from your network. Try again in an hour.")
    signups_per_ip.record(ip)
    if db.scalar(select(User).where(User.email == req.email)) is not None:
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=req.email, password_hash=hash_password(req.password))
    db.add(user)
    db.commit()
    return AuthOut(token=create_session(db, user), user=UserOut.model_validate(user))


@router.post("/login", response_model=AuthOut)
def login(req: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = _client_ip(request)
    # Checked before the password, so a blocked guesser learns nothing even if they get it right.
    if failed_logins_per_email.is_blocked(req.email) or failed_logins_per_ip.is_blocked(ip):
        raise _too_many("Too many failed login attempts. Try again in 15 minutes.")
    user = authenticate(db, req.email, req.password)
    if user is None:
        failed_logins_per_email.record(req.email)
        failed_logins_per_ip.record(ip)
        # Same message either way, so the form doesn't reveal which emails have accounts.
        raise HTTPException(401, "Incorrect email or password")
    failed_logins_per_email.reset(req.email)
    return AuthOut(token=create_session(db, user), user=UserOut.model_validate(user))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: str = Depends(get_current_token), db: Session = Depends(get_db)):
    delete_session(db, token)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
