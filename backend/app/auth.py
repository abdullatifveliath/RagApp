"""Passwords, login sessions, and the `get_current_user` dependency.

How a login works:
  1. The user signs up or logs in with email + password.
  2. We create a random session token, store its SHA-256 hash in the `sessions` table, and
     return the token itself to the browser once.
  3. The browser sends it on every request as `Authorization: Bearer <token>`.
  4. `get_current_user` hashes the token, finds the session, and returns its user, or answers
     401 so the frontend sends the user to the login page.

Passwords are hashed with scrypt from Python's standard library: slow on purpose, with a
random salt per password, so a leaked database doesn't reveal them.
"""

import base64
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import AuthSession, User

# scrypt cost parameters: ~16 MB of memory and tens of milliseconds per hash.
_N, _R, _P = 2**14, 8, 1


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p)
        )
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)  # constant time: no timing leak


# Compared against when the email doesn't exist, so a failed login takes the same time
# whether or not the account exists.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def ensure_admin(db: Session) -> None:
    """Create the admin account from ADMIN_EMAIL / ADMIN_PASSWORD, or bring its password in
    line with ADMIN_PASSWORD if it was changed. Called once at API startup."""
    s = get_settings()
    if not (s.admin_email and s.admin_password):
        return
    email = s.admin_email.strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        db.add(User(email=email, password_hash=hash_password(s.admin_password)))
    elif not verify_password(s.admin_password, user.password_hash):
        user.password_hash = hash_password(s.admin_password)
        db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))  # log out old logins
    db.commit()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + timedelta(days=get_settings().session_days)
    db.add(AuthSession(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
    db.commit()
    return token


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        verify_password(password, _DUMMY_HASH)
        return None
    return user if verify_password(password, user.password_hash) else None


def delete_session(db: Session, token: str) -> None:
    session = db.get(AuthSession, _token_hash(token))
    if session is not None:
        db.delete(session)
        db.commit()


_bearer = HTTPBearer(auto_error=False)


def get_current_token(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> str:
    if creds is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Not logged in",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return creds.credentials


def get_current_user(
    token: str = Depends(get_current_token),
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency: the logged-in user, or 401."""
    user = db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == _token_hash(token),
            AuthSession.expires_at > datetime.now(UTC),
        )
    )
    if user is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Your session has expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_admin_user(user: User = Depends(get_current_user)) -> User:
    """FastAPI dependency: the logged-in user, if they are the admin; otherwise 403."""
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admins only")
    return user
