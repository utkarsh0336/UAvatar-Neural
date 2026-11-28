"""UAV-011 public live access: cross-site WS ticket, daily limit, public video switch, Vercel forwarding boundary."""
import pytest
from fastapi.testclient import TestClient

from tests.test_auth import ORIGIN, csrf, env  # noqa: F401
from tests.test_sessions import fake_pool, user  # noqa: F401


def test_ws_ticket_first_message_auth(env, fake_pool):
    a, b = user(env, "a@example.com"), user(env, "b@example.com")
    sid = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["id"]
    assert b.get(f"/api/v1/sessions/{sid}/ws-ticket").status_code == 404          # not B's session
    tk = a.get(f"/api/v1/sessions/{sid}/ws-ticket").json()["ticket"]
    from app.main import create_app
    anon = TestClient(create_app(), base_url="http://127.0.0.1:5173")             # no cookie, like a cross-site browser
    with anon.websocket_connect(f"/api/v1/sessions/{sid}/events", headers=ORIGIN) as ws:
        ws.send_json({"type": "auth", "ticket": tk})
        ws.send_json({"type": "session.heartbeat"})
        assert ws.receive_json()["type"] in ("session.ready", "session.heartbeat")
    with pytest.raises(Exception):                                               # single use
        with anon.websocket_connect(f"/api/v1/sessions/{sid}/events", headers=ORIGIN) as ws:
            ws.send_json({"type": "auth", "ticket": tk})
            ws.receive_json()


def test_daily_limit_and_video_switch(env, fake_pool, monkeypatch):
    fake_pool["left"] = 5
    monkeypatch.setenv("UAVATAR_VIDEO_ENABLED", "false")
    monkeypatch.setenv("UAVATAR_DAILY_LIVE_MINUTES", "15")
    from app.core.config import get_settings
    get_settings.cache_clear()
    a = user(env, "a@example.com")
    r = a.post("/api/v1/sessions", json={"mode": "video"}, headers=csrf(a))
    assert r.status_code == 503 and r.json()["fallback_available"] is True
    sid = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["id"]
    a.post(f"/api/v1/sessions/{sid}/end", headers=csrf(a))
    import os
    from sqlalchemy import create_engine, text
    with create_engine(os.environ["UAVATAR_TEST_DATABASE_URL"]).begin() as c:    # pretend 20 minutes used today
        c.execute(text("update avatar_sessions set started_at = now() - interval '20 minutes', ended_at = now()"))
    r = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a))
    assert r.status_code == 429 and r.json()["code"] == "DAILY_LIMIT_REACHED"
    get_settings.cache_clear()


def test_accounts_mode_forwards_or_reports_offline(env, monkeypatch):
    monkeypatch.setenv("UAVATAR_RUNTIME_MODE", "accounts")
    monkeypatch.setenv("UAVATAR_LIVE_WS_BASE", "wss://nancy.example")
    from app.core.config import get_settings
    get_settings.cache_clear()
    a = user(env, "a@example.com")
    assert a.get("/api/v1/live/config").json()["ws_base"] == "wss://nancy.example"
    r = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a))        # no runtime URL -> offline
    assert r.status_code == 503 and r.json()["code"] == "LIVE_RUNTIME_UNAVAILABLE"
    monkeypatch.setenv("UAVATAR_LIVE_RUNTIME_URL", "http://127.0.0.1:9")             # nothing listens there
    get_settings.cache_clear()
    from app.main import create_app
    c = TestClient(create_app(), base_url="http://127.0.0.1:5173")
    assert c.get("/api/v1/conversations").json()["code"] == "LIVE_RUNTIME_UNAVAILABLE"
    get_settings.cache_clear()


def test_camera_frames_owner_only(env, fake_pool):
    a, b = user(env, "a@example.com"), user(env, "b@example.com")
    sid = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["id"]
    jpg = {**csrf(a), "Content-Type": "image/jpeg"}
    assert a.post(f"/api/v1/sessions/{sid}/frame", content=b"\xff\xd8x", headers=jpg).status_code == 202
    assert b.post(f"/api/v1/sessions/{sid}/frame", content=b"\xff\xd8x", headers={**csrf(b), "Content-Type": "image/jpeg"}).status_code == 404
    assert a.post(f"/api/v1/sessions/{sid}/frame", content=b"x", headers={**ORIGIN, "Content-Type": "image/jpeg"}).json()["code"] == "CSRF_INVALID"
    assert a.post(f"/api/v1/sessions/{sid}/frame", content=b"x" * 400_001, headers=jpg).status_code == 413
    assert a.post(f"/api/v1/sessions/{sid}/camera-off", headers=csrf(a)).status_code == 204


def test_dead_worker_is_503_not_500(env, fake_pool):
    from app.api.v1 import sessions
    from app.services.workers import Worker
    a = user(env, "a@example.com")
    sid = a.post("/api/v1/sessions", json={"mode": "voice"}, headers=csrf(a)).json()["id"]
    sessions.LIVE[sid].worker = Worker(port=9, token="t", proc=None)          # nothing listens on port 9
    r = a.post(f"/api/v1/sessions/{sid}/frame", content=b"\xff\xd8x", headers={**csrf(a), "Content-Type": "image/jpeg"})
    assert r.status_code == 503 and r.json()["code"] == "WORKER_UNAVAILABLE"
    assert a.post(f"/api/v1/sessions/{sid}/camera-off", headers=csrf(a)).json()["code"] == "WORKER_UNAVAILABLE"
    sessions.LIVE[sid].worker = None


def test_video_audio_device_missing_is_reported(tmp_path):
    import asyncio
    from app.api.v1.sessions import LiveSession
    from app.services.workers import Worker
    log = tmp_path / "unreal.log"
    log.write_text("x" * 5000 + "\nLogTemp: Error: NancyWebWorker: AUDIO DEVICE MISSING (no non-headset output)\n")
    s = LiveSession("00000000-0000-0000-0000-000000000001", "u", "video")
    s.worker = Worker(port=9, token="t", proc=None, unreal_log=str(log))
    sent = []

    class WS:
        async def send_json(self, e):
            sent.append(e)
    s.ws = WS()
    asyncio.run(s.check_video_audio())
    assert sent and sent[0]["type"] == "session.notice" and sent[0]["payload"]["code"] == "VIDEO_AUDIO_DEVICE_MISSING"
    assert "missing" in s.audio_warning


def test_barge_in_needs_continuous_speech():
    from app.api.v1.sessions import BARGE_MIN_SPEECH, LiveSession
    s = LiveSession("00000000-0000-0000-0000-000000000002", "u", "voice")
    s.job = 7                                                    # Nancy is answering
    s.on_vad({"kind": "speech_start"}, now=100.0)
    s.on_vad({"kind": "speech_end"}, now=100.3)                  # a 0.3 s cough
    assert not s.barge_due(now=100.3 + BARGE_MIN_SPEECH)
    s.on_vad({"kind": "speech_start"}, now=200.0)                # real speech, still going at 0.7 s
    assert not s.barge_due(now=200.3)
    assert s.barge_due(now=200.7)
    assert not s.barge_due(now=200.9)                            # interrupted once only
    s.job = None
    s.on_vad({"kind": "speech_start"}, now=300.0)                # nothing to interrupt
    assert not s.barge_due(now=301.0)
