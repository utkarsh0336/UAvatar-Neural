"""Google / Microsoft OpenID Connect: authorization code + PKCE (S256), state and nonce, ID token signature,
audience, issuer and expiry checks. Identities are keyed by (provider, subject). An email that already
belongs to another account is NEVER linked automatically (owner decision D-LINK)."""
import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import client_ip, get_db
from app.api.v1.auth import audit, now, rate, start_session
from app.core.config import get_settings
from app.core.errors import ApiError
from app.db.models import AuthIdentity, User, UserPreferences

router = APIRouter(prefix="/auth", tags=["auth"])
STATE_COOKIE = "uavatar_oidc"
STATE_TTL = 600
_pending: dict[str, dict] = {}
_lock = threading.Lock()
_discovery: dict[str, dict] = {}
_jwks: dict[str, jwt.PyJWKClient] = {}


def provider_cfg(p: str) -> dict:
    s = get_settings()
    if p == "google":
        return {"id": s.google_client_id, "secret": s.google_client_secret,
                "discovery": "https://accounts.google.com/.well-known/openid-configuration"}
    if p == "microsoft":
        return {"id": s.microsoft_client_id, "secret": s.microsoft_client_secret,
                "discovery": f"https://login.microsoftonline.com/{s.microsoft_tenant}/v2.0/.well-known/openid-configuration"}
    raise ApiError(404, "RESOURCE_NOT_FOUND", "Not found")


def discovery(p: str, url: str) -> dict:
    if p not in _discovery:
        _discovery[p] = httpx.get(url, timeout=5).raise_for_status().json()
    return _discovery[p]


def redirect_uri(p: str) -> str:
    return f"{get_settings().public_base_url}/api/v1/auth/{p}/callback"


def to_frontend(path: str) -> RedirectResponse:
    r = RedirectResponse(get_settings().public_base_url + path, status_code=303)
    r.delete_cookie(STATE_COOKIE, path="/api/v1/auth")
    return r


def _start(p: str, request: Request) -> RedirectResponse:
    rate(f"oidc:{client_ip(request)}", 20, 300)
    cfg = provider_cfg(p)
    if not cfg["id"] or not cfg["secret"]:
        return to_frontend(f"/login?error={p}_not_configured")
    d = discovery(p, cfg["discovery"])
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with _lock:
        t = time.time()
        for k in [k for k, v in _pending.items() if v["exp"] < t]:
            _pending.pop(k)
        _pending[state] = {"p": p, "nonce": nonce, "verifier": verifier, "exp": t + STATE_TTL}
    q = {"client_id": cfg["id"], "response_type": "code", "scope": "openid email profile", "redirect_uri": redirect_uri(p),
         "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"}
    r = RedirectResponse(d["authorization_endpoint"] + "?" + urlencode(q), status_code=303)
    s = get_settings()   # binds the flow to this browser: a callback started elsewhere is rejected
    r.set_cookie(STATE_COOKIE, state, max_age=STATE_TTL, httponly=True, secure=s.secure_cookies, samesite="lax", path="/api/v1/auth")
    return r


def verify_id_token(p: str, cfg: dict, d: dict, id_token: str, nonce: str) -> dict:
    if p not in _jwks:
        _jwks[p] = jwt.PyJWKClient(d["jwks_uri"])
    key = _jwks[p].get_signing_key_from_jwt(id_token)
    claims = jwt.decode(id_token, key.key, algorithms=["RS256"], audience=cfg["id"], options={"require": ["exp", "iat", "sub", "iss"]})
    iss = claims["iss"]
    if p == "google" and iss not in ("https://accounts.google.com", "accounts.google.com"):
        raise ValueError("issuer")
    if p == "microsoft" and iss != d["issuer"].replace("{tenantid}", str(claims.get("tid", ""))):
        raise ValueError("issuer")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise ValueError("nonce")
    return claims


def trusted_email(p: str, claims: dict) -> str | None:
    """An email the provider vouches for, else None. Google: email_verified. Microsoft (common tenant lets users type
    any address): only `email` with the xms_edov (email domain owner verified) claim; preferred_username never."""
    email = str(claims.get("email") or "").strip().lower()
    ok = claims.get("email_verified") is True if p == "google" else claims.get("xms_edov") in (True, "true", "1", 1)
    return email if ok and "@" in email else None


def _callback(p: str, request: Request, db: Session) -> RedirectResponse:
    state, code = request.query_params.get("state", ""), request.query_params.get("code", "")
    with _lock:
        flow = _pending.pop(state, None)
    if (not flow or flow["p"] != p or flow["exp"] < time.time() or not code
            or not secrets.compare_digest(request.cookies.get(STATE_COOKIE, ""), state)):
        audit(db, "oidc_rejected")
        db.commit()
        return to_frontend("/login?error=sign_in_failed")
    cfg = provider_cfg(p)
    d = discovery(p, cfg["discovery"])
    try:
        tok = httpx.post(d["token_endpoint"], timeout=10, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(p), "client_id": cfg["id"],
            "client_secret": cfg["secret"], "code_verifier": flow["verifier"]}).raise_for_status().json()
        claims = verify_id_token(p, cfg, d, tok["id_token"], flow["nonce"])
    except Exception:  # noqa: BLE001 - never echo provider responses
        audit(db, "oidc_failed")
        db.commit()
        return to_frontend("/login?error=sign_in_failed")

    ident = db.scalar(select(AuthIdentity).where(AuthIdentity.provider == p, AuthIdentity.provider_subject == claims["sub"]))
    if ident:
        user = db.get(User, ident.user_id)
        if user.status != "active":
            return to_frontend("/login?error=sign_in_failed")
    else:
        email = trusted_email(p, claims)
        if not email:
            return to_frontend("/login?error=email_unavailable")
        if db.scalar(select(User.id).where(User.email == email)):
            audit(db, "oidc_email_in_use")       # no automatic linking by email
            db.commit()
            return to_frontend("/login?error=account_exists")
        user = User(email=email, display_name=str(claims.get("name") or email.split("@")[0])[:80], email_verified_at=now())
        db.add(user)
        db.flush()
        db.add(AuthIdentity(user_id=user.id, provider=p, provider_subject=claims["sub"]))
        db.add(UserPreferences(user_id=user.id))
        audit(db, f"register_{p}", user.id)
    r = to_frontend("/dashboard")
    start_session(r, db, user, remember=False)
    audit(db, f"login_{p}", user.id)
    db.commit()
    return r


@router.get("/google/start")
def google_start(request: Request):
    return _start("google", request)


@router.get("/google/callback")
def google_callback(request: Request, db: Session = Depends(get_db)):
    return _callback("google", request, db)


@router.get("/microsoft/start")
def microsoft_start(request: Request):
    return _start("microsoft", request)


@router.get("/microsoft/callback")
def microsoft_callback(request: Request, db: Session = Depends(get_db)):
    return _callback("microsoft", request, db)
