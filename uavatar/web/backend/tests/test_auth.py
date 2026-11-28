"""Auth + isolation tests against the real PostgreSQL test database (UAVATAR_TEST_DATABASE_URL)."""
import email
import email.policy
import glob
import os
import re
import shutil
import tempfile
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

TEST_URL = os.environ.get("UAVATAR_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_URL, reason="needs UAVATAR_TEST_DATABASE_URL (real PostgreSQL)")
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
PW = "correct-horse-42"


@pytest.fixture()
def env(monkeypatch):
    outbox = tempfile.mkdtemp()
    monkeypatch.setenv("UAVATAR_DATABASE_URL", TEST_URL)
    monkeypatch.setenv("UAVATAR_SECRET_KEY", "test-secret-key-0123456789-abcdefghij")
    monkeypatch.setenv("UAVATAR_MAIL_OUTBOX_DIR", outbox)
    from app.core.config import get_settings
    from app.db import session
    from app.security import limiter
    get_settings.cache_clear(); session.get_engine.cache_clear(); session.get_sessionmaker.cache_clear(); limiter.reset()
    with create_engine(TEST_URL).begin() as c:   # app role may DELETE; children cascade
        c.execute(text("delete from audit_logs; delete from users;"))
    from app.main import create_app
    yield TestClient(create_app(), base_url="http://127.0.0.1:5173"), outbox
    shutil.rmtree(outbox, ignore_errors=True)


def last_link(outbox, path):
    for f in sorted(glob.glob(outbox + "/*.eml"), reverse=True):
        body = email.message_from_binary_file(open(f, "rb"), policy=email.policy.default).get_content()
        m = re.search(rf"{path}\?token=([\w-]+)", body)
        if m:
            return m.group(1)
    raise AssertionError("no mail")


def signup(c, outbox, email="a@example.com", verify=True):
    r = c.post("/api/v1/auth/register", json={"email": email, "password": PW, "display_name": "Ann"}, headers=ORIGIN)
    assert r.status_code == 201 and r.json()["verification_required"]
    if verify:
        assert c.post("/api/v1/auth/verify-email", json={"token": last_link(outbox, "/verify-email")}, headers=ORIGIN).status_code == 204


def login(c, email="a@example.com", pw=PW, remember=False):
    return c.post("/api/v1/auth/login", json={"email": email, "password": pw, "remember": remember}, headers=ORIGIN)


def csrf(c):
    return {**ORIGIN, "X-CSRF-Token": c.cookies.get("uavatar_csrf")}


def test_register_verify_login_me_logout(env):
    c, outbox = env
    signup(c, outbox, email="  A@Example.com ")
    r = login(c, email="a@example.com")
    assert r.status_code == 200 and r.json()["user"]["email_verified"] is True
    assert "httponly" in r.headers["set-cookie"].lower()
    assert c.get("/api/v1/auth/me").json()["email"] == "a@example.com"
    assert c.post("/api/v1/auth/logout", headers=csrf(c)).status_code == 204
    assert c.get("/api/v1/auth/me").status_code == 401


def test_mail_failure_keeps_account_recovery_response_generic(env, monkeypatch):
    c, outbox = env
    signup(c, outbox, email="verified@example.com")
    signup(c, outbox, email="pending@example.com", verify=False)
    from app import mail
    from app.core.errors import ApiError

    def failed_delivery(*args):
        raise ApiError(503, "MAIL_UNAVAILABLE", "Email delivery is temporarily unavailable.")

    monkeypatch.setattr(mail, "send", failed_delivery)
    for route, existing in (("forgot-password", "verified@example.com"), ("resend-verification", "pending@example.com")):
        responses = [c.post(f"/api/v1/auth/{route}", json={"email": address}, headers=ORIGIN)
                     for address in (existing, "unknown@example.com")]
        assert all(r.status_code == 202 and r.json() == {"status": "accepted"} for r in responses)


def test_unverified_login_blocked_and_verify_token_single_use(env):
    c, outbox = env
    signup(c, outbox, verify=False)
    assert login(c).json()["code"] == "ACCOUNT_UNVERIFIED"
    tok = last_link(outbox, "/verify-email")
    assert c.post("/api/v1/auth/verify-email", json={"token": tok}, headers=ORIGIN).status_code == 204
    assert c.post("/api/v1/auth/verify-email", json={"token": tok}, headers=ORIGIN).status_code == 400


def test_no_account_enumeration(env):
    c, outbox = env
    signup(c, outbox)
    again = c.post("/api/v1/auth/register", json={"email": "a@example.com", "password": PW, "display_name": "X"}, headers=ORIGIN)
    assert again.status_code == 201 and set(again.json()) == {"user_id", "verification_required"}
    bad_pw, no_user = login(c, pw="wrong-pass-99"), login(c, email="nobody@example.com")
    assert bad_pw.status_code == no_user.status_code == 401 and bad_pw.json()["detail"] == no_user.json()["detail"]
    assert c.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"}, headers=ORIGIN).status_code == 202


def test_reset_password_revokes_sessions(env):
    c, outbox = env
    signup(c, outbox)
    assert login(c).status_code == 200
    c.post("/api/v1/auth/forgot-password", json={"email": "a@example.com"}, headers=ORIGIN)
    tok = last_link(outbox, "/reset-password")
    assert c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "brand-new-pass-7"}, headers=ORIGIN).status_code == 204
    assert c.get("/api/v1/auth/me").status_code == 401                       # old session revoked
    assert login(c).status_code == 401 and login(c, pw="brand-new-pass-7").status_code == 200
    assert c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "another-pass-8"}, headers=ORIGIN).status_code == 400


def test_csrf_and_origin_enforced(env):
    c, outbox = env
    signup(c, outbox)
    login(c)
    assert c.patch("/api/v1/users/me", json={"display_name": "Z"}, headers=ORIGIN).json()["code"] == "CSRF_INVALID"
    evil = {"Origin": "https://evil.example", "X-CSRF-Token": c.cookies.get("uavatar_csrf")}
    assert c.patch("/api/v1/users/me", json={"display_name": "Z"}, headers=evil).status_code == 403
    assert login(c).status_code == 200
    assert c.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PW}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.patch("/api/v1/users/me", json={"display_name": "Zed"}, headers=csrf(c)).json()["display_name"] == "Zed"


def test_preferences_validated_and_isolated(env):
    c, outbox = env
    signup(c, outbox)
    login(c)
    assert c.get("/api/v1/users/me/preferences").json() == {"language": "en", "captions_enabled": True, "reduced_motion": False, "voice": "jade"}
    assert c.patch("/api/v1/users/me/preferences", json={"language": "fr"}, headers=csrf(c)).status_code == 422
    assert c.patch("/api/v1/users/me/preferences", json={"voice": "bob"}, headers=csrf(c)).status_code == 422
    assert c.patch("/api/v1/users/me/preferences", json={"voice": "anika"}, headers=csrf(c)).json()["voice"] == "anika"
    assert c.patch("/api/v1/users/me/preferences", json={"language": "hi"}, headers=csrf(c)).json()["language"] == "hi"
    from app.main import create_app
    b = TestClient(create_app(), base_url="http://127.0.0.1:5173")
    signup(b, outbox, email="b@example.com")
    login(b, email="b@example.com")
    assert b.get("/api/v1/users/me/preferences").json()["language"] == "en"   # B never sees A's settings
    assert b.get("/api/v1/auth/me").json()["email"] == "b@example.com"


def test_login_rate_limited(env):
    c, outbox = env
    signup(c, outbox)
    codes = [login(c, pw="wrong-pass-99").status_code for _ in range(9)]
    assert codes[-1] == 429


def test_weak_password_rejected(env):
    c, _ = env
    r = c.post("/api/v1/auth/register", json={"email": "w@example.com", "password": "short", "display_name": "W"}, headers=ORIGIN)
    assert r.status_code == 422 and r.json()["field_errors"][0]["field"] == "password"


def test_oidc_unconfigured_redirects_with_message(env):
    c, _ = env
    r = c.get("/api/v1/auth/google/start", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("/login?error=google_not_configured")


def test_oidc_callback_rejects_unknown_state(env):
    c, _ = env
    r = c.get("/api/v1/auth/microsoft/callback?state=forged&code=x", follow_redirects=False)
    assert r.status_code == 303 and "error=sign_in_failed" in r.headers["location"]


def test_oidc_start_uses_pkce_state_nonce(env, monkeypatch):
    c, _ = env
    monkeypatch.setenv("UAVATAR_GOOGLE_CLIENT_ID", "cid"); monkeypatch.setenv("UAVATAR_GOOGLE_CLIENT_SECRET", "sec")
    from app.api.v1 import oidc
    from app.core.config import get_settings
    get_settings.cache_clear()
    monkeypatch.setitem(oidc._discovery, "google", {"authorization_endpoint": "https://idp.test/auth"})
    r = c.get("/api/v1/auth/google/start", follow_redirects=False)
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert q["code_challenge_method"] == ["S256"] and q["state"][0] and q["nonce"][0]
    assert q["redirect_uri"] == ["http://127.0.0.1:5173/api/v1/auth/google/callback"]
    assert c.cookies.get("uavatar_oidc") == q["state"][0]


def test_reset_token_for_user_without_password_is_invalid_not_500(env):
    """Review item 1: a reset token of an OIDC-only user (no password identity) must give TOKEN_INVALID."""
    c, outbox = env
    signup(c, outbox)
    c.post("/api/v1/auth/forgot-password", json={"email": "a@example.com"}, headers=ORIGIN)
    tok = last_link(outbox, "/reset-password")
    with create_engine(TEST_URL).begin() as cn:
        cn.execute(text("delete from auth_identities where provider='password'"))
    r = c.post("/api/v1/auth/reset-password", json={"token": tok, "new_password": "brand-new-pass-7"}, headers=ORIGIN)
    assert r.status_code == 400 and r.json()["code"] == "TOKEN_INVALID"


def test_microsoft_email_needs_xms_edov():
    """Review item 2: Microsoft email accepted only with xms_edov; never preferred_username."""
    from app.api.v1.oidc import trusted_email
    assert trusted_email("microsoft", {"email": "v@x.com", "xms_edov": True}) == "v@x.com"
    assert trusted_email("microsoft", {"email": "v@x.com"}) is None
    assert trusted_email("microsoft", {"preferred_username": "v@x.com", "xms_edov": True}) is None
    assert trusted_email("google", {"email": "G@x.com", "email_verified": True}) == "g@x.com"
    assert trusted_email("google", {"email": "g@x.com", "email_verified": False}) is None


def test_refuses_to_start_without_strong_secret(monkeypatch):
    """Review item 3."""
    from app.core.config import get_settings
    from app.main import create_app
    for bad in ("", "short-key"):
        monkeypatch.setenv("UAVATAR_SECRET_KEY", bad)
        get_settings.cache_clear()
        with pytest.raises(RuntimeError):
            create_app()
    get_settings.cache_clear()
