"""Session API rules without starting real workers (the real worker path is covered by tests/e2e_voice.py)."""
import pytest
from fastapi.testclient import TestClient

from tests.test_auth import ORIGIN, csrf, env, login, signup  # noqa: F401 - fixture reuse


@pytest.fixture()
def fake_pool(monkeypatch):
    from app.api.v1 import sessions
    from app.services import workers
    state = {"left": 1}

    def reserve():
        if state["left"] <= 0:
            return False
        state["left"] -= 1
        return True

    async def start(self):
        self.status = "ready"

    async def release(sid):
        state["left"] += 1

    monkeypatch.setattr(workers.pool, "reserve", reserve)
    monkeypatch.setattr(workers.pool, "capacity_left", lambda: state["left"])
    monkeypatch.setattr(workers.video_pool, "reserve", lambda: False)      # video slot taken
    monkeypatch.setattr(workers.pool, "release", release)
    monkeypatch.setattr(sessions.LiveSession, "start", start)
    sessions.LIVE.clear()
    yield state
    sessions.LIVE.clear()


def user(env, email):
    import uuid
    from app.main import create_app
    name, domain = email.split("@")
    email = f"{name}+{uuid.uuid4().hex[:8]}@{domain}"     # unique per test: no clash with leftover rows
    c = TestClient(create_app(), base_url="http://127.0.0.1:5173")
    signup(c, env[1], email=email)
    login(c, email=email)
    return c


def test_isolation_capacity_and_video_fallback(env, fake_pool):
    a, b = user(env, "a@example.com"), user(env, "b@example.com")
    r = a.post("/api/v1/sessions", json={"mode": "video"}, headers=csrf(a))
    assert r.status_code == 503 and r.json()["code"] == "AVATAR_CAPACITY_UNAVAILABLE" and r.json()["fallback_available"] is True
    r = a.post("/api/v1/sessions", json={"mode": "voice"}, headers={**csrf(a), "Idempotency-Key": "k1"})
    assert r.status_code == 201
    sid = r.json()["id"]
    assert a.post("/api/v1/sessions", json={"mode": "voice"}, headers={**csrf(a), "Idempotency-Key": "k1"}).json()["id"] == sid
    # B cannot see, interrupt, end or stream A's session (same 404 as a missing one)
    assert b.get(f"/api/v1/sessions/{sid}").status_code == 404
    assert b.post(f"/api/v1/sessions/{sid}/end", headers=csrf(b)).status_code == 404
    assert b.post(f"/api/v1/sessions/{sid}/interrupt", headers=csrf(b)).status_code == 404
    with pytest.raises(Exception):
        with b.websocket_connect(f"/api/v1/sessions/{sid}/events", headers={**ORIGIN, "Cookie": "uavatar_session=" + b.cookies.get("uavatar_session")}):
            pass
    # capacity full -> capacity error without fallback
    r = b.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(b))
    assert r.status_code == 503 and r.json()["fallback_available"] is False
    assert a.post(f"/api/v1/sessions/{sid}/end", headers=csrf(a)).status_code == 204
    assert b.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(b)).status_code == 201


def test_ws_requires_origin_and_owner(env, fake_pool):
    a = user(env, "a@example.com")
    sid = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["id"]
    cookie = {"Cookie": "uavatar_session=" + a.cookies.get("uavatar_session")}
    with pytest.raises(Exception):
        with a.websocket_connect(f"/api/v1/sessions/{sid}/events", headers={**cookie, "Origin": "https://evil.example"}):
            pass
    with pytest.raises(Exception):
        with a.websocket_connect(f"/api/v1/sessions/{sid}/events", headers=ORIGIN) as ws:   # no cookie, no ticket
            ws.send_json({"type": "auth", "ticket": "ws_forged"})
            ws.receive_json()


def test_one_live_session_per_user_and_csrf(env, fake_pool):
    fake_pool["left"] = 2
    a = user(env, "a@example.com")
    assert a.post("/api/v1/sessions", json={"mode": "voice"}, headers=ORIGIN).json()["code"] == "CSRF_INVALID"
    assert a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).status_code == 201
    assert a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["code"] == "SESSION_STATE_CONFLICT"


def test_ending_while_starting_frees_the_video_slot_at_once(monkeypatch):
    """Owner bugs 2026-11-26: End during Nancy's ~25 s video start-up kept the only video slot - first forever, then
    until Unreal had finished booting - so an immediate new call said "Live video is busy". End must stop the start-up
    and kill the half-started processes BEFORE it returns, so the next Start works straight away."""
    import asyncio
    from app.api.v1 import sessions
    from app.services import workers
    killed = []
    monkeypatch.setattr(sessions, "record", lambda *a, **k: None)
    monkeypatch.setattr(workers.video_pool, "busy", {})
    monkeypatch.setattr(workers.video_pool, "_starting", 0)
    monkeypatch.setattr(workers.get_settings(), "max_video_sessions", 1)

    class W:
        port, token = 1, "t"

        def __init__(self):
            self.extra = []

        def stop(self):
            killed.append("unreal+bridge")

    async def spawn():
        return W()

    monkeypatch.setattr(workers.pool, "spawn", spawn)
    monkeypatch.setattr(workers, "_free_port", lambda: 1)
    monkeypatch.setattr(workers.subprocess, "Popen", lambda *a, **k: type("P", (), {"poll": lambda self: None})())
    monkeypatch.setattr(workers, "open", lambda *a, **k: __import__("io").StringIO(""), raising=False)

    async def run():
        assert workers.video_pool.reserve()
        s = sessions.LiveSession("sid-race", "user-1", "video")
        s.start_task = asyncio.create_task(s.start())
        await asyncio.sleep(1.5)                # Unreal still booting (no streamer yet)
        await s.end()                           # End pressed during start-up
        return s, workers.video_pool.reserve()  # the next Start, immediately

    s, next_start_ok = asyncio.run(run())
    assert killed == ["unreal+bridge"] and s.status == "ended" and next_start_ok
