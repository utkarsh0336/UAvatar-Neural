"""UAV-NEURAL-001: OpenTalking renderer for neural video calls (UAvatar-Neural; QuickTalk on the local GPU).

The renderer only draws Nancy: every sentence of audio comes from the session's own bridge worker (Nancy's voice
pipeline) and is sent unchanged to OpenTalking's `speak_flashtalk_audio`, which plays exactly that audio over WebRTC
together with the lip-synced frames (one audio source for voice and mouth). OpenTalking listens on 127.0.0.1 only;
the browser reaches it solely through the session-owner-checked offer endpoint in sessions.py.
"""
import io
import threading
import wave

import httpx

from app.core.config import get_settings


class OpenTalkingRenderer:
    def __init__(self):
        self._lock = threading.Lock()
        self._busy = 0

    # --- GPU admission: one neural video call at a time on the RTX 3050 (others are offered voice-only)
    def reserve(self) -> bool:
        with self._lock:
            if self._busy >= max(0, get_settings().max_neural_sessions):
                return False
            self._busy += 1
            return True

    def release(self) -> None:
        with self._lock:
            self._busy = max(0, self._busy - 1)

    def _client(self, timeout: float = 30) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=get_settings().opentalking_url, timeout=timeout)

    async def create(self) -> str:
        s = get_settings()
        async with self._client(60) as c:
            r = await c.post("/sessions", json={"avatar_id": s.neural_avatar_id, "model": s.neural_model})
            r.raise_for_status()
            return r.json()["session_id"]

    async def offer(self, ot_id: str, sdp: str, type_: str) -> dict:
        async with self._client(30) as c:
            r = await c.post(f"/sessions/{ot_id}/webrtc/offer", json={"sdp": sdp, "type": type_})
            r.raise_for_status()
            ans = r.json()
            await c.post(f"/sessions/{ot_id}/start")
            return {"sdp": ans["sdp"], "type": ans["type"]}

    async def speak(self, ot_id: str, pcm: bytes, sr: int) -> None:
        """One sentence of Nancy's TTS (mono PCM16 at `sr`) -> lip-synced video + the same audio over WebRTC."""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(int(sr))
            w.writeframes(pcm)
        async with self._client(30) as c:
            r = await c.post(f"/sessions/{ot_id}/speak_flashtalk_audio",
                             files={"file": ("speech.wav", buf.getvalue(), "audio/wav")})
            r.raise_for_status()

    async def interrupt(self, ot_id: str) -> None:
        async with self._client(5) as c:
            await c.post(f"/sessions/{ot_id}/interrupt")

    async def close(self, ot_id: str) -> None:
        async with self._client(10) as c:
            await c.delete(f"/sessions/{ot_id}")


renderer = OpenTalkingRenderer()
