from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import ApiError
from app.db.models import AuthSession, User
from app.db.session import get_sessionmaker
from app.security import csrf_ok, token_hash

SESSION_COOKIE = "uavatar_session"
CSRF_COOKIE = "uavatar_csrf"
CSRF_HEADER = "X-CSRF-Token"


def get_db() -> Iterator[Session]:
    db = get_sessionmaker()()
    try:
        yield db
    finally:
        db.close()


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def user_for_token(db: Session, tok: str | None) -> User | None:
    """Same checks as current_session, for WebSocket handshakes."""
    if not tok:
        return None
    row = db.execute(select(AuthSession, User).join(User, User.id == AuthSession.user_id)
                     .where(AuthSession.token_hash == token_hash(tok))).first()
    if not row or row[0].revoked_at is not None or row[0].expires_at <= datetime.now(timezone.utc) or row[1].status != "active":
        return None
    return row[1]


def current_session(request: Request, db: Session = Depends(get_db)) -> tuple[User, AuthSession, str]:
    tok = request.cookies.get(SESSION_COOKIE)
    if not tok:
        raise ApiError(401, "AUTH_REQUIRED", "Sign in required")
    row = db.execute(select(AuthSession, User).join(User, User.id == AuthSession.user_id)
                     .where(AuthSession.token_hash == token_hash(tok))).first()
    now = datetime.now(timezone.utc)
    if not row or row[0].revoked_at is not None or row[0].expires_at <= now or row[1].status != "active":
        raise ApiError(401, "AUTH_REQUIRED", "Sign in required")
    return row[1], row[0], tok


def current_user(ctx=Depends(current_session)) -> User:
    return ctx[0]


def require_csrf(request: Request, ctx=Depends(current_session)) -> User:
    """Mutating requests by a signed-in browser must echo the session-bound CSRF token in a header."""
    if not csrf_ok(ctx[2], request.headers.get(CSRF_HEADER)):
        raise ApiError(403, "CSRF_INVALID", "Security check failed. Reload the page and try again.")
    return ctx[0]
