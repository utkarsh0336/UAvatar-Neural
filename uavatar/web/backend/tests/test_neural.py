"""UAV-NEURAL-001: video engine selection. `neural` = the existing voice pipeline (bridge worker: mic, STT, brain, TTS,
barge-in, saving) + an OpenTalking/QuickTalk renderer driven by the SAME TTS audio. `metahuman` (default) unchanged."""
import asyncio
import base64

import pytest

from tests.test_auth import csrf, env  # noqa: F401 - fixture reuse
from tests.test_sessions import fake_pool, user  # noqa: F401 - fixture reuse


class FakeRenderer:
    def __init__(self):
        self.calls, self.slots = [], 1

    def reserve(self):
        if self.slots <= 0:
            return False
        self.slots -= 1
        return True

    def release(self):
        self.slots += 1

    async def create(self):
        self.calls.append(("create",))
        return "ot_1"

    async def offer(self, ot_id, sdp, type_):
        self.calls.append(("offer", ot_id, sdp, type_))
        return {"sdp": "answer-sdp", "type": "answer"}

    async def speak(self, ot_id, pcm, sr):
        self.calls.append(("speak", ot_id, pcm, sr))

    async def interrupt(self, ot_id):
        self.calls.append(("interrupt", ot_id))

    async def close(self, ot_id):
        self.calls.append(("close", ot_id))


@pytest.fixture()
def neural(monkeypatch, fake_pool):  # noqa: F811
    from app.core.config import get_settings
    from app.services import neural as neural_svc
    r = FakeRenderer()
    monkeypatch.setattr(get_settings(), "video_engine", "neural")
    monkeypatch.setattr(neural_svc, "renderer", r)
    fake_pool["left"] = 2
    return r


def test_default_engine_is_metahuman():
    from app.core.config import Settings
    assert Settings().video_engine == "metahuman"


def test_neural_video_uses_voice_worker_and_one_gpu_slot(env, neural, fake_pool):  # noqa: F811
    a, b = user(env, "na@example.com"), user(env, "nb@example.com")
    r = a.post("/api/v1/sessions", json={"mode": "video"}, headers=csrf(a))
    assert r.status_code == 201, r.text                     # video_pool (Unreal) is full in fake_pool: not used
    s = r.json()
    assert s["mode"] == "video" and s["capabilities"]["engine"] == "neural" and s["capabilities"]["video"] is True
    assert fake_pool["left"] == 1                           # a voice (bridge) worker slot was reserved
    from app.api.v1 import sessions
    sessions.LIVE[s["id"]].ot_id = "ot_1"                   # what start() sets (start is faked by fake_pool)
    st =a.get(f"/api/v1/sessions/{s['id']}/stream").json()
    assert st["engine"] == "neural" and st["offer_url"] == f"/api/v1/sessions/{s['id']}/neural/offer"
    # only one neural video at a time (RTX 3050): the next user is offered voice-only
    r = b.post("/api/v1/sessions", json={"mode": "video"}, headers=csrf(b))
    assert r.status_code == 503 and r.json()["fallback_available"] is True
    assert a.post(f"/api/v1/sessions/{s['id']}/end", headers=csrf(a)).status_code == 204
    assert neural.slots == 1 and fake_pool["left"] == 2     # GPU slot and worker released


class FakeClient:
    def __init__(self, log):
        self.log = log

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, path, json=None, **k):
        self.log.append((path, json))
        return type("R", (), {"json": lambda self: {}})()


def make_session(renderer):
    from app.api.v1.sessions import LiveSession
    s = LiveSession("sid", "uid", "video")
    s.neural, s.ot_id = True, "ot_1"
    log = []
    s.worker = type("W", (), {"client": lambda self: FakeClient(log)})()
    events = []

    async def emit(t, p=None, tid=None):
        events.append((t, p))
    s.emit = emit
    return s, log, events


def test_tts_chunk_drives_renderer_and_is_not_played_twice(neural):
    s, _, events = make_session(neural)
    s.job = 7
    pcm = b"\x01\x02" * 800
    asyncio.run(s.speak_chunk({"seq": 0, "sr": 24000, "pcm": base64.b64encode(pcm).decode(), "text": "Hello."}))
    assert ("speak", "ot_1", pcm, 24000) in neural.calls     # the exact TTS samples drive voice + lips
    t, p = events[-1]
    assert t == "assistant.speaking" and p["text"] == "Hello." and p["pcm"] is None and p["neural"] is True
    assert s.played_text == "Hello."


def test_neural_call_greets_once_through_the_voice_pipeline(neural):
    s, log, events = make_session(neural)
    log_json = {"job": 3}

    async def post(path, json=None, **k):
        log.append((path, json))
        return type("R", (), {"json": lambda self: log_json})()
    s.worker = type("W", (), {"client": lambda self: type("C", (), {
        "__aenter__": lambda self: _ret(self), "__aexit__": lambda self, *a: _ret(False), "post": lambda self, p, json=None, **k: post(p, json)})()})()
    asyncio.run(s.greet())
    asyncio.run(s.greet())                                   # a second request (reconnect) does not greet again
    notices = [j for p, j in log if p == "/chat"]
    assert len(notices) == 1 and "Nancy" in notices[0]["notice"]
    assert s.job == 3 and events[-1][0] == "assistant.thinking"


async def _ret(v):
    return v


def test_interrupt_cancels_bridge_and_renderer(neural):
    s, log, events = make_session(neural)
    s.job, s.played_text = 7, "Hello."
    asyncio.run(s.interrupt("barge_in"))
    assert ("/cancel", {"job": 7, "said": "Hello."}) in log   # Nancy's context keeps only what was heard
    assert ("interrupt", "ot_1") in neural.calls
    assert events[-1][0] == "session.interrupted" and s.job is None
