"""Live sessions (API_Design_UI.md sections 5-6). Voice mode drives a private Nancy bridge worker the same way the
desktop Unreal app drives the desktop bridge: heard turns -> /chat, barge-in -> /cancel, reply audio <- /audio.
Known V1 gap vs the desktop app: its finer turn merging (continuations / held parts) is not replicated yet."""
import asyncio
import base64
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.deps import SESSION_COOKIE, current_user, get_db, require_csrf, user_for_token
from app.core.config import get_settings
from app.core.errors import ApiError
from app.db.models import AvatarSession, SessionEvent, User
from app.db.session import get_sessionmaker
import secrets

import httpx

import websockets

from app.services import neural as neural_svc
from app.services.workers import Worker, pool, video_pool

router = APIRouter(prefix="/sessions", tags=["sessions"])
BARGE_MIN_SPEECH = 0.6                   # seconds of continuous speech before Nancy is interrupted (voice mode)
TERMINAL = {"done", "error", "cancelled", "canceled", "failed"}
LIVE: dict[str, "LiveSession"] = {}
_IDEM: dict[tuple[str, str], tuple[str, float]] = {}


def utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def record(session_id: str, event_type: str, status: str | None = None) -> None:
    """Lifecycle metadata only - never transcript text."""
    with get_sessionmaker()() as db:
        db.add(SessionEvent(avatar_session_id=uuid.UUID(session_id), event_type=event_type))
        if status:
            row = db.get(AvatarSession, uuid.UUID(session_id))
            row.status = status
            if status in ("ended", "failed"):
                row.ended_at = datetime.now(timezone.utc)
        db.commit()


class LiveSession:
    def __init__(self, sid: str, user_id: str, mode: str):
        self.id, self.user_id, self.mode = sid, user_id, mode
        self.status = "starting"
        self.worker: Worker | None = None
        self.turns: list[dict] = []              # finalized turns only (explicit Save uses these, UAV-010)
        self.ws: WebSocket | None = None
        self.seq = 0
        self.mic_from = 0
        self.job: int | None = None
        self.job_text = ""
        self.audio_from = 0
        self.played_text = ""                    # what the browser has been sent to say (for barge-in "said")
        self.last_seen = time.time()
        self.audio_buf = bytearray()
        self.tasks: list[asyncio.Task] = []
        self.start_task: asyncio.Task | None = None
        self.mic_on = True
        self.conversation_id: str | None = None  # saved conversation this session belongs to (Save / resume)
        self.deleted_from: str | None = None
        self.restore: list[dict] = []            # bounded prior turns for a resumed conversation
        self.tickets: dict[str, float] = {}      # video: single-use signalling tickets -> expiry
        self.seen_job = 0                        # video: Unreal drives the turns; we only relay them
        self.audio_warning = ""                  # video: Unreal could not leave the headset (UAV-023)
        self.barge_at = 0.0                      # voice: when possible barge-in speech started
        self.rx_bytes = 0                        # mic audio received from the browser (diagnostics, UAV-027)
        self.to_worker_bytes = 0                 # ... and forwarded to the Nancy worker
        self.last_frame = 0.0                    # camera frames: at most ~1 per second are forwarded
        # UAV-NEURAL-001: neural video = the voice pipeline (bridge worker) + OpenTalking renderer, no Unreal
        self.neural = mode == "video" and get_settings().video_engine == "neural"
        self.ot_id: str | None = None            # OpenTalking session drawing Nancy for this call
        self.greeted = False                     # neural: Nancy greets once per call (not again on reconnect)

    @property
    def bridge_mode(self) -> str:
        """How the bridge worker is driven: a neural video call talks to it exactly like a voice call."""
        return "voice" if self.neural else self.mode

    @property
    def wpool(self):
        return video_pool if self.bridge_mode == "video" else pool

    async def greet(self) -> None:
        """Neural video: once the browser shows her video, Nancy says the configured greeting in her own voice. It
        is a bridge "notice" (fixed words, no AI call), so it runs through the same TTS -> renderer path as replies."""
        text = (get_settings().neural_greeting or "").strip()
        if self.greeted or not text or not self.worker or self.job is not None:
            return
        self.greeted = True
        async with self.worker.client() as c:
            r = (await c.post("/chat", json={"notice": text[:500], "style": {"pace": 1, "expression": 1, "voice": 1}})).json()
        self.job, self.job_text, self.audio_from, self.played_text = r.get("job"), "", 0, ""
        await self.emit("assistant.thinking", {}, f"a{self.job}")

    async def speak_chunk(self, ch: dict) -> None:
        """One sentence of Nancy's speech. Voice / MetaHuman: the browser plays the PCM. Neural: the SAME PCM goes to
        the renderer (voice + lip-sync over WebRTC) and the browser only gets the caption, so nothing plays twice."""
        self.audio_from = max(self.audio_from, int(ch["seq"]) + 1)
        pcm = ch.get("pcm")
        if isinstance(pcm, (bytes, bytearray)):
            pcm = base64.b64encode(pcm).decode()
        said = ch.get("said") or ch.get("text") or ""
        self.played_text = (self.played_text + " " + said).strip()
        sr = ch.get("sr", 24000)
        if self.neural:
            if self.ot_id and pcm:
                try:
                    await neural_svc.renderer.speak(self.ot_id, base64.b64decode(pcm), sr)
                except Exception:  # noqa: BLE001 - renderer down: keep the conversation, tell the person once
                    await self.emit("session.notice", {"code": "VIDEO_RENDERER_UNAVAILABLE",
                                                       "message": "Nancy's video stopped. You can continue by voice."})
            await self.emit("assistant.speaking", {"seq": ch["seq"], "sr": sr, "pcm": None, "neural": True, "text": said},
                            f"a{self.job}")
            return
        await self.emit("assistant.speaking", {"seq": ch["seq"], "sr": sr, "pcm": pcm, "text": said}, f"a{self.job}")

    async def emit(self, type_: str, payload: dict | None = None, turn_id: str | None = None) -> None:
        if self.ws is None:
            return
        self.seq += 1
        ev = {"type": type_, "schema_version": 1, "session_id": self.id, "event_id": self.seq, "timestamp": utc(),
              "payload": payload or {}}
        if turn_id:
            ev["turn_id"] = turn_id
        try:
            await self.ws.send_json(ev)
        except Exception:  # noqa: BLE001 - the socket closed; the reader loop ends the connection
            pass

    async def start(self) -> None:
        try:
            self.worker = await self.wpool.acquire(self.id)
            async with self.worker.client() as c:
                if self.bridge_mode == "voice":
                    await c.post("/reset", json={})
                if self.restore:
                    await c.post("/restore", json={"turns": self.restore})
                if self.bridge_mode == "voice":
                    await c.post("/mic", json={"enabled": False})
            await self.apply_voice()
            if self.neural:
                try:
                    self.ot_id = await neural_svc.renderer.create()
                except Exception:  # noqa: BLE001 - no renderer: the call cannot show Nancy's video
                    self.status = "failed"
                    record(self.id, "renderer_failed", "failed")
                    await self.release_all()
                    await self.emit("session.error", {"code": "AVATAR_CAPACITY_UNAVAILABLE", "retryable": True,
                                                      "fallback_available": True,
                                                      "message": "Nancy's video could not start; voice-only mode is available."})
                    return
            if self.status in ("ending", "ended"):
                # Ended (End button / page left) while Nancy was still starting: end() found no worker to release, so
                # release it now - otherwise a video worker keeps the only video slot forever ("Live video is busy").
                await self.release_all()
                return
            self.status = "ready"
            record(self.id, "worker_ready", "ready")
            if self.bridge_mode == "video":
                asyncio.get_running_loop().create_task(self.check_video_audio())
            await self.emit("session.ready", {"mode": self.mode, "capabilities": {"audio_in": "ws-pcm16-16k", "audio_out": "webrtc" if self.neural else "ws-pcm-chunks"}})
        except Exception:  # noqa: BLE001
            self.status = "failed"
            record(self.id, "worker_failed", "failed")
            await self.release_all()   # no-op if it never started
            await self.emit("session.error", {"code": "AI_BACKEND_UNAVAILABLE", "retryable": True, "message": "Nancy could not start. Please try again."})

    async def release_all(self) -> None:
        """Free this session's worker and, for a neural call, its OpenTalking session and GPU slot (each once)."""
        await self.wpool.release(self.id)
        if self.neural:
            ot, self.ot_id = self.ot_id, None
            if ot:
                try:
                    await neural_svc.renderer.close(ot)
                except Exception:  # noqa: BLE001
                    pass
            if not getattr(self, "_slot_freed", False):
                self._slot_freed = True
                neural_svc.renderer.release()

    async def apply_voice(self, name: str | None = None) -> None:
        """UAV-036: the user's saved voice (Anika / Jade) for this session's worker only (never another user's)."""
        if name is None:
            from app.db.models import UserPreferences
            with get_sessionmaker()() as db:
                p = db.get(UserPreferences, uuid.UUID(self.user_id))
                name = (p.voice if p else None) or "jade"
        if name in ("anika", "jade") and self.worker:
            try:
                async with self.worker.client() as c:
                    await c.post("/voice", json={"voice": name})
            except Exception:  # noqa: BLE001
                pass

    async def check_video_audio(self) -> None:
        """UAV-023: if Unreal found no non-headset output it keeps the Bluetooth headset - the browser's headset mic
        then fails. Tell the person instead of failing silently."""
        pos, log = 0, ""
        for _ in range(30):
            try:                                          # read only what was added since the last check
                with open(self.worker.unreal_log, encoding="utf-8", errors="ignore") as f:
                    f.seek(pos)
                    new = f.read()
                    pos = f.tell()
                log = (log[-300:] + new) if new else log  # small tail: a marker split across two reads still matches
            except OSError:
                pass
            if "NancyWebWorker: AUDIO DEVICE MISSING" in log:
                self.audio_warning = "Video audio device missing: Nancy's video is using your headset, so its microphone may not start. Use voice mode or connect speakers / enable a sound output."
                await self.emit("session.notice", {"code": "VIDEO_AUDIO_DEVICE_MISSING", "message": self.audio_warning})
                return
            if "NancyWebWorker: audio output ->" in log and "(ok)" in log.split("NancyWebWorker: audio output ->")[-1][:200]:
                return
            await asyncio.sleep(1)

    async def set_mic(self, on: bool) -> None:
        self.mic_on = on
        if self.worker and self.bridge_mode == "voice":   # video: Unreal owns the session; muting stops forwarding
            async with self.worker.client() as c:
                await c.post("/mic", json={"enabled": on})

    def on_vad(self, e: dict, now: float | None = None) -> None:
        """UAV-030: speech that starts while Nancy talks only interrupts if it goes on (a cough/click ends first)."""
        if e.get("kind") == "speech_end":
            self.barge_at = 0.0
        elif e.get("kind") == "speech_start" and not e.get("continuation") and self.job is not None:
            self.barge_at = now if now is not None else time.time()

    def barge_due(self, now: float | None = None) -> bool:
        if self.barge_at and self.job is not None and (now if now is not None else time.time()) - self.barge_at >= BARGE_MIN_SPEECH:
            self.barge_at = 0.0
            return True
        return False

    async def interrupt(self, reason: str = "barge_in") -> None:
        if self.bridge_mode == "video" and self.worker:
            async with self.worker.client() as c:
                await c.post("/cancel", json={"stop": True})
            return
        if self.neural and self.ot_id:
            try:                                 # drop queued audio + frames at once; the WebRTC call stays open
                await neural_svc.renderer.interrupt(self.ot_id)
            except Exception:  # noqa: BLE001
                pass
        if self.job is None or not self.worker:
            return
        job, said = self.job, self.played_text
        async with self.worker.client() as c:
            await c.post("/cancel", json={"job": job, "said": said, **({"stop": True} if reason == "stop" else {})})
        await self.finish_job(interrupted=True)

    async def finish_job(self, interrupted: bool = False) -> None:
        tid = f"a{self.job}"
        text = (self.played_text if interrupted else self.job_text).strip()
        if text:
            self.turns.append({"id": tid, "role": "assistant", "content": text, "language": "en"})
        self.job, self.job_text, self.audio_from, self.played_text = None, "", 0, ""
        await self.emit("session.interrupted" if interrupted else "assistant.finished", {}, tid)

    async def heard(self, e: dict) -> None:
        text = (e.get("text") or "").strip()
        if not text:
            return
        tid = f"u{len(self.turns)}-{e.get('id', self.seq)}"
        self.turns.append({"id": tid, "role": "user", "content": text, "language": e.get("lang") or "en"})
        await self.emit("transcript.final", {"text": text, "language": e.get("lang") or "en"}, tid)
        if self.job is not None:
            await self.interrupt()
        async with self.worker.client() as c:
            r = (await c.post("/chat", json={"text": text, "spoken": {"confidence": float(e.get("confidence") or 1.0)},
                                              "style": {"pace": 1, "expression": 1, "voice": 1}})).json()
        self.job, self.job_text, self.audio_from, self.played_text = r.get("job"), "", 0, ""
        await self.emit("assistant.thinking", {}, f"a{self.job}")

    async def pump(self) -> None:
        """Poll the worker like the Unreal app does: heard events, the reply text and its audio."""
        while self.ws is not None and self.worker:
            try:
                async with self.worker.client() as c:
                    if self.audio_buf:
                        data, self.audio_buf = bytes(self.audio_buf), bytearray()
                        await c.post("/audio_in", content=data, headers={"Content-Type": "application/octet-stream"})
                        self.to_worker_bytes += len(data)
                    m = (await c.get("/mic", params={"from": self.mic_from})).json()
                    self.mic_from = m.get("next", self.mic_from)
                    if self.bridge_mode == "video":
                        await self.relay_video(c, m)
                        await asyncio.sleep(0.12)
                        continue
                    for e in m.get("events", []):
                        self.on_vad(e)
                        if e.get("kind") == "speech_end":
                            await self.emit("transcript.processing", {}, "listening")
                        if e.get("kind") == "speech_start" and not e.get("continuation"):
                            await self.emit("transcript.partial", {"text": "", "revision": 0}, "listening")
                        elif e.get("kind") == "utterance":
                            await self.heard(e)
                    # UAV-030: barge-in after 0.6 s of continuous speech - a cough, bump or click no longer cuts Nancy off;
                    # a real sentence still stops her within a breath (or at once when its words are recognised)
                    if self.barge_due():
                        await self.interrupt()
                    if self.job is not None:
                        j = (await c.get("/poll", params={"job": self.job})).json()
                        if (j.get("text") or "") != self.job_text:
                            self.job_text = j.get("text") or ""
                            await self.emit("assistant.response", {"text": self.job_text, "language": "en"}, f"a{self.job}")
                        a = (await c.get("/audio", params={"job": self.job, "from": self.audio_from})).json()
                        for ch in a.get("chunks", []):
                            await self.speak_chunk(ch)
                        if a.get("done") and j.get("state") in TERMINAL:
                            await self.finish_job()
            except Exception:  # noqa: BLE001 - a slow/unavailable worker: tell the browser once, keep trying
                if self.worker and not self.worker.alive():
                    await self.emit("session.error", {"code": "AI_BACKEND_UNAVAILABLE", "retryable": False, "message": "Nancy stopped. Start a new session."})
                    return
            await asyncio.sleep(0.12)

    async def relay_video(self, c, m: dict) -> None:
        """Video: the Unreal worker sends turns to the bridge itself (exactly like the desktop app); the website only
        shows them. Read-only: /mic events (never consumed) and /poll for the newest reply - never /audio."""
        for e in m.get("events", []):
            if e.get("kind") == "speech_end":
                await self.emit("transcript.processing", {}, "listening")
            elif e.get("kind") == "speech_start" and not e.get("continuation"):
                await self.emit("transcript.partial", {"text": "", "revision": 0}, "listening")
            elif e.get("kind") == "utterance" and (e.get("text") or "").strip():
                tid = f"u{len(self.turns)}-{e.get('id', self.seq)}"
                self.turns.append({"id": tid, "role": "user", "content": e["text"].strip(), "language": e.get("lang") or "en"})
                await self.emit("transcript.final", {"text": e["text"].strip(), "language": e.get("lang") or "en"}, tid)
        j = (await c.get("/poll")).json()
        job = int(j.get("job") or 0)
        if job and job > self.seen_job:
            if job != self.job:
                self.job, self.job_text = job, ""
                await self.emit("assistant.thinking", {}, f"a{job}")
            if (j.get("text") or "") != self.job_text:
                self.job_text = j.get("text") or ""
                await self.emit("assistant.response", {"text": self.job_text, "language": "en"}, f"a{job}")
            if j.get("state") in TERMINAL:
                self.seen_job = job
                if self.job_text.strip():
                    self.turns.append({"id": f"a{job}", "role": "assistant", "content": self.job_text.strip(), "language": "en"})
                self.job, self.job_text = None, ""
                await self.emit("assistant.finished", {}, f"a{job}")

    async def end(self) -> None:
        if self.status in ("ended", "failed"):
            return
        self.status = "ending"
        for t in self.tasks:
            t.cancel()
        st = self.start_task
        if st is not None and not st.done() and st is not asyncio.current_task():
            st.cancel()                              # End while Nancy is starting: stop the start-up right now and
            try:                                     # wait until its half-started processes are gone, so the slot
                await st                             # is free before the next Start ("Live video is busy" bug)
            except BaseException:  # noqa: BLE001
                pass
        if self.ws is not None:
            try:
                await self.ws.close(1000)
            except Exception:  # noqa: BLE001
                pass
            self.ws = None
        await self.release_all()
        self.status = "ended"
        record(self.id, "ended", "ended")
        LIVE.pop(self.id, None)


def owned(session_id: str, user: User) -> LiveSession:
    s = LIVE.get(session_id)
    if s is None or s.user_id != str(user.id):
        raise ApiError(404, "RESOURCE_NOT_FOUND", "Session not found")   # never reveal other users' sessions
    return s


class StartIn(BaseModel):
    mode: str = "voice"
    avatar_id: str = "nancy"


def out(s: LiveSession) -> dict:
    return {"id": s.id, "mode": s.mode, "status": s.status, "events_url": f"/api/v1/sessions/{s.id}/events",
            "conversation_id": s.conversation_id, "turns": [{k: t[k] for k in ("id", "role", "content")} for t in s.turns],
            "capabilities": {"interrupt": True, "video": s.mode == "video",
                             "engine": ("neural" if s.neural else "metahuman") if s.mode == "video" else None},
            "warning": s.audio_warning,
            "audio": {"rx_bytes": s.rx_bytes, "to_worker_bytes": s.to_worker_bytes, "mic_on": s.mic_on}}


@router.post("", status_code=201)
async def create(body: StartIn, user: User = Depends(require_csrf), db: Session = Depends(get_db),
                 idempotency_key: str | None = Header(default=None)):
    if body.avatar_id != "nancy" or body.mode not in ("voice", "video"):
        raise ApiError(422, "INVALID_INPUT", "Only Nancy voice or video sessions are available")
    now = time.time()
    for k in [k for k, v in _IDEM.items() if v[1] < now]:
        _IDEM.pop(k)
    if idempotency_key and (str(user.id), idempotency_key) in _IDEM:
        s = LIVE.get(_IDEM[(str(user.id), idempotency_key)][0])
        if s:
            return out(s)
    s = open_session(user, db, body.mode)
    if idempotency_key:
        _IDEM[(str(user.id), idempotency_key)] = (s.id, now + 600)
    s.start_task = asyncio.get_running_loop().create_task(s.start())
    return out(s)


def used_minutes_today(db: Session, user: User) -> float:
    from sqlalchemy import func, select
    day = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    secs = db.scalar(select(func.coalesce(func.sum(func.extract("epoch", func.coalesce(AvatarSession.ended_at, func.now())
                     - func.greatest(AvatarSession.started_at, day))), 0)).where(AvatarSession.user_id == user.id,
                     func.coalesce(AvatarSession.ended_at, func.now()) > day))
    return float(secs or 0) / 60


def open_session(user: User, db: Session, mode: str = "voice") -> LiveSession:
    """Capacity + one-live-session-per-user checks, then the DB row and the in-memory session (worker starts later).
    Video full -> 503 with a voice-only offer (when voice capacity remains); all full -> 503 without fallback."""
    if mode == "video" and not get_settings().video_enabled:
        raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "Live video is not available here yet; voice-only mode is available.", fallback_available=True)
    limit = get_settings().daily_live_minutes
    if limit and used_minutes_today(db, user) >= limit:
        raise ApiError(429, "DAILY_LIMIT_REACHED", f"You have used today's {limit} minutes with Nancy. Please come back tomorrow.")
    if get_settings().runtime_mode == "accounts":
        raise ApiError(503, "LIVE_RUNTIME_UNAVAILABLE", "Live Nancy sessions are unavailable on this deployment.", fallback_available=False)
    if any(s.user_id == str(user.id) for s in LIVE.values()):
        raise ApiError(409, "SESSION_STATE_CONFLICT", "You already have a live session. End it first.")
    if mode == "video" and get_settings().video_engine == "neural":
        # UAV-NEURAL-001: a voice (bridge) worker + one GPU renderer slot; Unreal is never started
        if not neural_svc.renderer.reserve():
            raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "Live video is busy right now; voice-only mode is available.", fallback_available=True)
        if not pool.reserve():
            neural_svc.renderer.release()
            raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "All Nancy sessions are in use. Please try again shortly.", fallback_available=False)
    elif mode == "video":
        if pool.capacity_left() <= 0:
            raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "All Nancy sessions are in use. Please try again shortly.", fallback_available=False)
        if not video_pool.reserve():
            raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "Live video is busy right now; voice-only mode is available.", fallback_available=True)
    elif not pool.reserve():
        raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "All Nancy sessions are in use. Please try again shortly.", fallback_available=False)
    row = AvatarSession(user_id=user.id, mode=mode, status="starting")
    db.add(row)
    db.commit()
    s = LiveSession(str(row.id), str(user.id), mode)
    LIVE[s.id] = s
    return s


@router.get("/{session_id}")
async def get(session_id: str, user: User = Depends(current_user)):
    return out(owned(session_id, user))


@router.post("/{session_id}/interrupt", status_code=202)
async def interrupt(session_id: str, user: User = Depends(require_csrf)):
    await owned(session_id, user).interrupt("stop")
    return {"status": "accepted"}


@router.post("/{session_id}/frame", status_code=202)
async def frame(session_id: str, request: Request, user: User = Depends(require_csrf)):
    """UAV-017: a small JPEG from the user's camera -> this session's worker only, kept in its memory (never stored)."""
    s = owned(session_id, user)
    too_big = ApiError(413, "PAYLOAD_TOO_LARGE", "Camera frame too large")
    try:
        if int(request.headers.get("content-length") or 0) > 400_000:
            raise too_big
    except ValueError:
        raise ApiError(400, "VALIDATION_ERROR", "Bad Content-Length")
    data = bytearray()
    async for part in request.stream():          # never holds more than 400 kB, whatever the client claims
        data.extend(part)
        if len(data) > 400_000:
            raise too_big
    if not s.worker or time.time() - s.last_frame < 0.8:
        return {"status": "skipped"}
    s.last_frame = time.time()
    try:
        async with s.worker.client() as c:
            r = await c.post("/frame", content=bytes(data), headers={"Content-Type": "image/jpeg"})
    except httpx.HTTPError:
        raise ApiError(503, "WORKER_UNAVAILABLE", "Nancy's session is not running. Start a new session.")
    if r.status_code == 400:
        raise ApiError(422, "INVALID_INPUT", "Not an image")
    return {"status": "accepted", "faces": r.json().get("faces", 0)}


@router.post("/{session_id}/camera-off", status_code=204)
async def camera_off(session_id: str, user: User = Depends(require_csrf)):
    s = owned(session_id, user)
    if s.worker:
        try:
            async with s.worker.client() as c:
                await c.post("/camera_off", json={})
        except httpx.HTTPError:
            raise ApiError(503, "WORKER_UNAVAILABLE", "Nancy's session is not running. Start a new session.")
    return Response(status_code=204)


@router.post("/{session_id}/end", status_code=204)
async def end(session_id: str, user: User = Depends(require_csrf)):
    await owned(session_id, user).end()
    return Response(status_code=204)


@router.get("/{session_id}/ws-ticket")
async def ws_ticket(session_id: str, user: User = Depends(current_user)):
    """For a browser on another site (Vercel): single-use, 60 s ticket sent as the WebSocket's first message (never in
    the URL), because its session cookie is not sent cross-site."""
    s = owned(session_id, user)
    t = time.time()
    s.tickets = {k: v for k, v in s.tickets.items() if v > t}
    tk = "ws_" + secrets.token_urlsafe(24)
    s.tickets[tk] = t + 60
    return {"ticket": tk, "expires_in": 60}


@router.websocket("/{session_id}/events")
async def events(ws: WebSocket, session_id: str):
    """Cookie-authenticated, Origin-checked, owner-only. A new connection replaces the old one (no double capture or
    playback on reconnect). Binary frames = 16 kHz mono PCM16 microphone audio; text frames = control events."""
    if ws.headers.get("origin") not in get_settings().allowed_origins:
        await ws.close(1008)
        return
    with get_sessionmaker()() as db:
        user = user_for_token(db, ws.cookies.get(SESSION_COOKIE))
    s = LIVE.get(session_id)
    if s is None or (user is not None and s.user_id != str(user.id)):
        await ws.close(1008)
        return
    await ws.accept()
    if user is None:                                  # cross-site browser: first message must carry a ws ticket
        try:
            first = await asyncio.wait_for(ws.receive_json(), 5)
        except Exception:  # noqa: BLE001
            first = {}
        tk = str(first.get("ticket", "")) if isinstance(first, dict) and first.get("type") == "auth" else ""
        if not tk.startswith("ws_") or s.tickets.pop(tk, 0) < time.time():
            await ws.close(1008)
            return
    old, s.ws = s.ws, ws
    if old is not None:
        try:
            await old.close(4000)                        # replaced by this connection
        except Exception:  # noqa: BLE001
            pass
    for t in s.tasks:
        t.cancel()
    s.last_seen = time.time()
    if s.status == "ready":
        await s.emit("session.ready", {"mode": s.mode, "resumed": bool(s.turns)})
        await s.set_mic(True)
        s.status = "active"
        record(s.id, "active", "active")
    s.tasks = [asyncio.get_running_loop().create_task(s.pump())]
    try:
        while True:
            msg = await ws.receive()
            s.last_seen = time.time()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                s.rx_bytes += len(msg["bytes"])
                if s.mic_on and len(s.audio_buf) < 320_000:   # ~10 s backlog at most (backpressure)
                    s.audio_buf.extend(msg["bytes"])
                continue
            import json
            try:
                ev = json.loads(msg.get("text") or "{}")
            except ValueError:
                continue
            t = ev.get("type")
            if t == "session.interrupt":
                await s.interrupt("stop")
            elif t == "mic.set":
                await s.set_mic(bool((ev.get("payload") or {}).get("enabled")))
            elif t == "voice.set":                        # switch voice without restarting (next sentence)
                await s.apply_voice(str((ev.get("payload") or {}).get("voice") or ""))
            elif t == "mic.info" and s.worker:            # UAV-031: echo guard off only for a headset
                try:
                    async with s.worker.client() as c:
                        await c.post("/echo_guard", json={"on": not bool((ev.get("payload") or {}).get("headset"))})
                except Exception:  # noqa: BLE001
                    pass
            elif t == "session.greet" and s.neural:      # browser: Nancy's video is visible and audible
                try:
                    await s.greet()
                except Exception:  # noqa: BLE001
                    pass
            elif t == "session.heartbeat":
                await s.emit("session.heartbeat", {"last_event_id": s.seq})
            if s.status in ("starting",) and s.worker and s.worker.alive():
                pass
    except WebSocketDisconnect:
        pass
    finally:
        if s.ws is ws:                                   # not replaced: pause listening until reconnect/expiry
            s.ws = None
            for t in s.tasks:
                t.cancel()
            try:
                await s.set_mic(False)
            except Exception:  # noqa: BLE001
                pass


@router.get("/{session_id}/stream")
async def stream(session_id: str, user: User = Depends(current_user)):
    """Short-lived, single-use, session-bound signalling ticket for the allocated private video worker only."""
    s = owned(session_id, user)
    if s.neural:
        if not s.ot_id:
            raise ApiError(409, "SESSION_STATE_CONFLICT", "Nancy's video is still starting")
        return {"status": "ready", "engine": "neural", "offer_url": f"/api/v1/sessions/{s.id}/neural/offer"}
    if s.mode != "video" or s.worker is None or not s.worker.player_port:
        raise ApiError(409, "SESSION_STATE_CONFLICT", "No video stream for this session")
    t = time.time()
    s.tickets = {k: v for k, v in s.tickets.items() if v > t}
    ticket = secrets.token_urlsafe(24)
    s.tickets[ticket] = t + 600                           # 10 min, this session only (cookie + Origin + owner still checked)
    return {"status": "ready", "signaling_url": f"/api/v1/sessions/{s.id}/signalling/{ticket}",
            "player_url": "/api/v1/player/player.html", "short_lived_token": ticket,
            "expires_at": datetime.fromtimestamp(t + 600, timezone.utc).isoformat()}


class OfferIn(BaseModel):
    sdp: str
    type: str = "offer"


@router.post("/{session_id}/neural/offer")
async def neural_offer(session_id: str, body: OfferIn, user: User = Depends(require_csrf)):
    """WebRTC signalling for a neural video call: the owner's SDP offer -> this session's own OpenTalking session
    (127.0.0.1) -> answer. Media then flows browser <-> OpenTalking directly (receive-only on the browser side)."""
    s = owned(session_id, user)
    if not s.neural or not s.ot_id:
        raise ApiError(409, "SESSION_STATE_CONFLICT", "No neural video for this session")
    if body.type != "offer" or not body.sdp.startswith("v=0") or len(body.sdp) > 20_000:
        raise ApiError(422, "INVALID_INPUT", "Invalid WebRTC offer")
    try:
        return await neural_svc.renderer.offer(s.ot_id, body.sdp, body.type)
    except Exception:  # noqa: BLE001
        raise ApiError(503, "AVATAR_CAPACITY_UNAVAILABLE", "Nancy's video could not connect; voice-only mode is available.", fallback_available=True)


@router.websocket("/{session_id}/signalling/{ticket}")
async def signalling(ws: WebSocket, session_id: str, ticket: str):
    """Authenticated proxy to this session's own signalling server (127.0.0.1 only): cookie + Origin + owner +
    single-use ticket. WebRTC media then flows browser <-> this session's Unreal instance only."""
    if ws.headers.get("origin") not in get_settings().allowed_origins:
        await ws.close(1008)
        return
    with get_sessionmaker()() as db:
        user = user_for_token(db, ws.cookies.get(SESSION_COOKIE))
    s = LIVE.get(session_id)
    exp = s.tickets.get(ticket, 0) if s else 0          # reusable until expiry: the player's "Click to restart" reconnects
    if user is None or s is None or s.user_id != str(user.id) or exp < time.time() or not s.worker or not s.worker.player_port:
        await ws.close(1008)
        return
    await ws.accept()
    try:
        async with websockets.connect(f"ws://127.0.0.1:{s.worker.player_port}", max_size=2**22) as up:
            async def down():
                async for m in up:
                    await (ws.send_text(m) if isinstance(m, str) else ws.send_bytes(m))
            t = asyncio.create_task(down())
            try:
                while True:
                    msg = await ws.receive()
                    if msg.get("type") == "websocket.disconnect":
                        break
                    await up.send(msg["text"] if msg.get("text") is not None else msg.get("bytes") or b"")
            finally:
                t.cancel()
    except (WebSocketDisconnect, OSError, websockets.ConnectionClosed):
        pass


async def reaper() -> None:
    """Release workers of sessions with no browser connection for session_idle_seconds."""
    while True:
        await asyncio.sleep(30)
        idle = get_settings().session_idle_seconds
        limit = get_settings().daily_live_minutes
        for s in list(LIVE.values()):
            if s.ws is None and time.time() - s.last_seen > idle:
                await s.end()
            elif limit and s.status == "active":
                with get_sessionmaker()() as db:
                    u = db.get(User, uuid.UUID(s.user_id))
                    over = used_minutes_today(db, u) >= limit
                if over:
                    await s.emit("session.error", {"code": "DAILY_LIMIT_REACHED", "retryable": False, "message": "Today's time with Nancy is used up."})
                    await s.end()
