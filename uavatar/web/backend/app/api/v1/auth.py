"""Email/password auth (API_Design_UI.md section 3). Rules:
- Responses never reveal whether an email has an account (register, forgot, resend are generic).
- Only SHA-256 hashes of session/email tokens are stored; tokens are single-use and expire.
- Password reset revokes every session of that user. Logout revokes the current one.
- No account linking: an email that already has an account is never attached to another identity."""
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import mail
from app.api.deps import CSRF_COOKIE, SESSION_COOKIE, client_ip, current_session, current_user, get_db, require_csrf
from app.core.config import get_settings
from app.core.errors import ApiError
from app.db.models import AuditLog, AuthIdentity, AuthSession, EmailToken, User, UserPreferences
from app.security import csrf_for, hash_password, limiter, new_token, token_hash, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
VERIFY_TTL = timedelta(hours=24)
RESET_TTL = timedelta(minutes=30)


def now() -> datetime:
    return datetime.now(timezone.utc)


def norm_email(e: str) -> str:
    return e.strip().lower()


def audit(db: Session, event: str, user_id=None) -> None:
    db.add(AuditLog(user_id=user_id, event_type=event))


def rate(key: str, limit: int, window: float) -> None:
    ok, retry = limiter.allow(key, limit, window)
    if not ok:
        raise ApiError(429, "RATE_LIMITED", "Too many attempts. Please wait and try again.", retry_after=retry)


class Password(BaseModel):
    @field_validator("password", "new_password", check_fields=False)
    @classmethod
    def strong(cls, v: str) -> str:
        if len(v) < 10 or len(v) > 128:
            raise ValueError("Password must be 10 to 128 characters")
        if v.isdigit() or v.isalpha():
            raise ValueError("Use a mix of letters and numbers or symbols")
        return v


class RegisterIn(Password):
    email: EmailStr
    password: str
    display_name: str = Field(min_length=1, max_length=80)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)
    remember: bool = False


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EmailIn(BaseModel):
    email: EmailStr


class ResetIn(Password):
    token: str = Field(min_length=10, max_length=200)
    new_password: str


def user_out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "display_name": u.display_name, "email_verified": u.email_verified_at is not None}


def issue_email_token(db: Session, user: User, purpose: str, ttl: timedelta) -> str:
    db.execute(update(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose,
                                        EmailToken.used_at.is_(None)).values(used_at=now()))   # older links stop working
    tok = new_token()
    db.add(EmailToken(user_id=user.id, purpose=purpose, token_hash=token_hash(tok), expires_at=now() + ttl))
    return tok


def send_verification(db: Session, user: User) -> None:
    tok = issue_email_token(db, user, "verify_email", VERIFY_TTL)
    link = f"{get_settings().public_base_url}/verify-email?token={tok}"
    mail.send(user.email, "Confirm your UAvatar email", f"Hello {user.display_name},\n\nConfirm your email to start talking to Nancy:\n{link}\n\nThis link expires in 24 hours.")


def start_session(response: Response, db: Session, user: User, remember: bool) -> None:
    s = get_settings()
    tok = new_token()
    life = timedelta(days=s.session_remember_days) if remember else timedelta(hours=s.session_hours)
    db.add(AuthSession(user_id=user.id, token_hash=token_hash(tok), expires_at=now() + life))
    max_age = int(life.total_seconds()) if remember else None     # not remembered: cookie ends with the browser
    response.set_cookie(SESSION_COOKIE, tok, max_age=max_age, httponly=True, secure=s.secure_cookies, samesite="lax", path="/")
    response.set_cookie(CSRF_COOKIE, csrf_for(tok), max_age=max_age, httponly=False, secure=s.secure_cookies, samesite="lax", path="/")


def clear_cookies(response: Response) -> None:
    for c in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(c, path="/")


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    rate(f"register:{client_ip(request)}", 5, 600)
    email = norm_email(body.email)
    existing = db.scalar(select(User).where(User.email == email))
    if existing:
        # Same response as a new account; the real owner is told by email instead.
        mail.send(email, "UAvatar sign-up attempt", "Someone tried to create a UAvatar account with this email. "
                  "If it was you, sign in or use 'Forgot password'. If not, you can ignore this message.")
        audit(db, "register_existing_email")
        db.commit()
        return {"user_id": str(uuid.uuid4()), "verification_required": True}
    user = User(email=email, display_name=body.display_name.strip())
    db.add(user)
    db.flush()
    db.add(AuthIdentity(user_id=user.id, provider="password", provider_subject=str(user.id), password_hash=hash_password(body.password)))
    db.add(UserPreferences(user_id=user.id))
    send_verification(db, user)
    audit(db, "register", user.id)
    db.commit()
    return {"user_id": str(user.id), "verification_required": True}


@router.post("/verify-email", status_code=204)
def verify_email(body: TokenIn, request: Request, db: Session = Depends(get_db)):
    rate(f"verify:{client_ip(request)}", 20, 600)
    t = db.scalar(select(EmailToken).where(EmailToken.token_hash == token_hash(body.token), EmailToken.purpose == "verify_email"))
    if not t or t.used_at is not None or t.expires_at <= now():
        raise ApiError(400, "TOKEN_INVALID", "This link is invalid or has expired. Request a new one.")
    t.used_at = now()
    user = db.get(User, t.user_id)
    if user.email_verified_at is None:
        user.email_verified_at = now()
    audit(db, "email_verified", user.id)
    db.commit()
    return Response(status_code=204)


@router.post("/resend-verification", status_code=202)
def resend_verification(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    rate(f"resend:{client_ip(request)}", 5, 600)
    user = db.scalar(select(User).where(User.email == norm_email(body.email)))
    if user and user.email_verified_at is None and user.status == "active":
        try:
            send_verification(db, user)
        except ApiError as exc:
            if exc.code != "MAIL_UNAVAILABLE":
                raise
            db.rollback()
        else:
            db.commit()
    return {"status": "accepted"}


@router.post("/login")
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    email = norm_email(body.email)
    rate(f"login-ip:{client_ip(request)}", 20, 300)
    rate(f"login-email:{email}", 8, 300)
    user = db.scalar(select(User).where(User.email == email))
    ident = db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == user.id, AuthIdentity.provider == "password")) if user else None
    if not verify_password(ident.password_hash if ident else None, body.password) or user.status != "active":
        audit(db, "login_failed", user.id if user else None)
        db.commit()
        raise ApiError(401, "INVALID_CREDENTIALS", "Email or password is incorrect.")
    if get_settings().require_verified_email and user.email_verified_at is None:
        raise ApiError(403, "ACCOUNT_UNVERIFIED", "Please confirm your email first. We can send the link again.")
    start_session(response, db, user, body.remember)
    audit(db, "login", user.id)
    db.commit()
    return {"user": user_out(user)}


@router.post("/logout", status_code=204)
def logout(request: Request, user=Depends(require_csrf), ctx=Depends(current_session), db: Session = Depends(get_db)):
    row = db.get(AuthSession, ctx[1].id)
    row.revoked_at = now()
    audit(db, "logout", user.id)
    db.commit()
    r = Response(status_code=204)
    clear_cookies(r)
    return r


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


@router.post("/forgot-password", status_code=202)
def forgot_password(body: EmailIn, request: Request, db: Session = Depends(get_db)):
    rate(f"forgot:{client_ip(request)}", 5, 600)
    user = db.scalar(select(User).where(User.email == norm_email(body.email)))
    if user and user.status == "active":
        has_pw = db.scalar(select(AuthIdentity.id).where(AuthIdentity.user_id == user.id, AuthIdentity.provider == "password"))
        if has_pw:
            tok = issue_email_token(db, user, "reset_password", RESET_TTL)
            link = f"{get_settings().public_base_url}/reset-password?token={tok}"
            try:
                mail.send(user.email, "Reset your UAvatar password", f"Reset your password here (valid 30 minutes):\n{link}\n\nIf you did not ask for this, ignore this email.")
            except ApiError as exc:
                if exc.code != "MAIL_UNAVAILABLE":
                    raise
                db.rollback()
                return {"status": "accepted"}
        audit(db, "password_reset_requested", user.id)
        db.commit()
    return {"status": "accepted"}


@router.post("/reset-password", status_code=204)
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    rate(f"reset:{client_ip(request)}", 10, 600)
    t = db.scalar(select(EmailToken).where(EmailToken.token_hash == token_hash(body.token), EmailToken.purpose == "reset_password"))
    if not t or t.used_at is not None or t.expires_at <= now():
        raise ApiError(400, "TOKEN_INVALID", "This link is invalid or has expired. Request a new one.")
    ident = db.scalar(select(AuthIdentity).where(AuthIdentity.user_id == t.user_id, AuthIdentity.provider == "password"))
    if ident is None:                         # e.g. a Google/Microsoft-only account: nothing to reset
        raise ApiError(400, "TOKEN_INVALID", "This link is invalid or has expired. Request a new one.")
    t.used_at = now()
    ident.password_hash = hash_password(body.new_password)
    user = db.get(User, t.user_id)
    if user.email_verified_at is None:
        user.email_verified_at = now()       # the reset link proved ownership of the inbox
    db.execute(update(AuthSession).where(AuthSession.user_id == t.user_id, AuthSession.revoked_at.is_(None)).values(revoked_at=now()))
    audit(db, "password_reset", t.user_id)
    db.commit()
    return Response(status_code=204)
