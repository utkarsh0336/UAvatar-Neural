"""Nancy gateway: exposes Nancy's EXISTING intelligence, speech recognition and voice to OpenTalking through the
OpenAI-compatible interfaces OpenTalking already supports (no OpenTalking code changes).

  POST /v1/chat/completions    -> unmodified AI-Avatar bridge (--web-worker): safety, RAG, web lookup, Groq->Ollama,
                                  conversation context. Streamed as SSE. Client disconnect = barge-in -> bridge /cancel.
  POST /v1/audio/speech        -> AI-Avatar voice.synthesize (ElevenLabs Anika/Jade -> Kokoro -> Piper), CPU,
                                  returned as 16 kHz mono PCM16 (response_format=pcm) or WAV.
  POST /v1/audio/transcriptions-> AI-Avatar listen.Transcriber (faster-whisper CPU int8, en/hi/Hinglish).
  GET  /health

Standard library only (same rule as the bridge); runs on the system Python that already has faster-whisper/kokoro.
Binds 127.0.0.1 only. Every request needs "Authorization: Bearer $NANCY_GATEWAY_KEY". Secrets are read from env files
and passed only to the bridge child process; they are never logged or returned.
"""
import argparse
import email.parser
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE_DIR = os.environ.get("NANCY_BRIDGE_DIR", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "uavatar", "tools", "bridge"))
AI_ENV = os.environ.get("NANCY_AI_ENV", r"C:\NancyData\uavatar\ai.env")
OUT_SR = int(os.environ.get("NANCY_GATEWAY_TTS_SR", "16000"))   # must equal OPENTALKING_TTS_SAMPLE_RATE
POLL_S = 0.04
GATEWAY_KEY = os.environ.get("NANCY_GATEWAY_KEY", "")
LOG_SPEECH = os.environ.get("NANCY_GATEWAY_LOG_SPEECH") == "1"   # default: never log what people say

sys.path.insert(0, BRIDGE_DIR)


def log(msg):
    print(time.strftime("%H:%M:%S"), "[gateway]", msg, flush=True)


def read_env_file(path):
    out = {}
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- bridge worker (Nancy's brain, unmodified)
class Bridge:
    def __init__(self, port):
        self.port, self.token, self.proc = port, secrets.token_urlsafe(24), None
        self.lock = threading.Lock()

    def start(self):
        env = {**os.environ, **read_env_file(AI_ENV), "NANCY_WORKER_TOKEN": self.token, "PYTHONIOENCODING": "utf-8"}
        for k in [k for k in env if k.startswith("UAVATAR_") or k == "NANCY_GATEWAY_KEY"]:
            env.pop(k)                                    # same rule as web/backend workers.py: no website secrets
        logf = open(os.path.join(HERE, "..", "logs", "bridge_worker.log"), "ab")
        self.proc = subprocess.Popen([sys.executable, os.path.join(BRIDGE_DIR, "nancy_bridge.py"), "--web-worker",
                                      "--port", str(self.port)], cwd=BRIDGE_DIR, env=env,
                                     stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT)
        for _ in range(240):
            try:
                if self.call("GET", "/health", timeout=2).get("ok"):
                    log(f"bridge worker ready on 127.0.0.1:{self.port}")
                    return
            except Exception:  # noqa: BLE001
                pass
            if self.proc.poll() is not None:
                raise SystemExit(f"bridge worker exited ({self.proc.returncode}); see logs/bridge_worker.log")
            time.sleep(0.5)
        raise SystemExit("bridge worker did not become healthy in 120 s")

    def call(self, method, path, body=None, timeout=30):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
                                     headers={"X-Worker-Token": self.token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


BRIDGE = None
CURRENT = {"job": None}                                   # Nancy's latest reply job (for interrupts)


# ---------------------------------------------------------------- voice (Nancy's TTS chain, unmodified)
_VOICE = {}


def tts_cfg(voice_name):
    """Same provider config the website worker builds (nancy_bridge.worker_config), paths made absolute."""
    import voice as nvoice  # noqa: F401  (AI-Avatar tools/bridge/voice.py)
    if "base" not in _VOICE:
        with open(os.path.join(BRIDGE_DIR, "bridge_config.json"), encoding="utf-8") as fh:
            t = json.load(fh).get("tts") or {}

        def absol(c):
            c = dict(c or {})
            for k in ("model", "model_hi", "voices"):
                if isinstance(c.get(k), str) and not os.path.isabs(c[k]):
                    c[k] = os.path.join(BRIDGE_DIR, c[k])
            if isinstance(c.get("fallback"), dict):
                c["fallback"] = absol(c["fallback"])
            return c

        local = absol((t.get("providers") or {}).get(t.get("active", "kokoro")))
        env = read_env_file(AI_ENV)
        for k, v in env.items():
            if k.startswith("ELEVENLABS_"):
                os.environ.setdefault(k, v)               # voice.py reads keys from the environment (never logged)
        has_el = any(os.environ.get(k) for k in ("ELEVENLABS_API_KEY", "ELEVENLABS_AMERICAN_API_KEY",
                                                  "ELEVENLABS_INDIAN_API_KEY"))
        _VOICE["base"] = {
            "type": "elevenlabs", "model": os.environ.get("ELEVENLABS_MODEL", "eleven_flash_v2_5"), "selected": "jade",
            "voices": {"anika": {"key_env": "ELEVENLABS_INDIAN_API_KEY", "voice_id_env": "ELEVENLABS_INDIAN_VOICE_ID",
                                 "kokoro_voice": "hf_alpha"},
                       "jade": {"key_env": "ELEVENLABS_AMERICAN_API_KEY", "voice_id_env": "ELEVENLABS_AMERICAN_VOICE_ID",
                                "kokoro_voice": "af_heart"}},
            "fallback": local} if has_el else local
        if os.environ.get("NANCY_GATEWAY_TTS") == "local":
            _VOICE["base"] = local
    c = dict(_VOICE["base"])
    if c.get("type") == "elevenlabs":
        c["selected"] = voice_name if voice_name in ("anika", "jade") else "jade"
    elif voice_name == "anika":
        c["voice"] = "hf_alpha"
    return c


FIRST_CLAUSE_MIN, FIRST_CLAUSE_MAX = 25, 70
_MD_HOLD = "*#`_"


def plain_text(full, final=False):
    """Caption/speech-safe text: no Markdown emphasis, code ticks or heading marks. While streaming, trailing marker
    characters are held back (a '*' may become '**'), so each result is a prefix of the next one."""
    import re
    t = full.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"(^|\n)[ \t]*#{1,6}[ \t]+", r"\1", t)
    t = re.sub(r"(^|\n)[ \t]*[*-][ \t]+", r"\1", t)          # bullet marks
    if not final:
        t = t.rstrip(_MD_HOLD + "\n -\t")
    return t


def split_first_clause(text):
    """Long sentence -> [first clause, rest] at a comma/semicolon/colon/dash; short ones are not split."""
    import re
    t = text.strip()
    if len(t) <= FIRST_CLAUSE_MAX:
        return [t] if t else []
    for m in re.finditer(r"[,;:—–]\s+|\s+-\s+", t):
        if FIRST_CLAUSE_MIN <= m.end() <= FIRST_CLAUSE_MAX * 2 and len(t) - m.end() >= 15:
            return [t[:m.end()].strip(), t[m.end():].strip()]
    return [t]


def resample16(sr, pcm):
    import numpy as np
    x = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if sr != OUT_SR and x.size:
        n = int(round(x.size * OUT_SR / sr))
        x = np.interp(np.linspace(0, x.size - 1, n), np.arange(x.size), x)
    return np.clip(x, -32768, 32767).astype("<i2").tobytes()


# ---------------------------------------------------------------- speech recognition (Nancy's Transcriber)
_STT = {}
_STT_LOCK = threading.Lock()


def transcriber():
    if "t" not in _STT:
        import listen                                         # AI-Avatar tools/bridge/listen.py
        model = os.environ.get("NANCY_WORKER_STT_MODEL", "small")
        threads = int(os.environ.get("NANCY_GATEWAY_STT_THREADS", "8"))
        _STT["t"] = listen.Transcriber(model=model, threads=threads, languages=("en", "hi"), device="cpu")
        log(f"faster-whisper ready: {model} cpu int8, {threads} threads")
    return _STT["t"]


def wav_to_float16k(raw):
    import numpy as np
    with wave.open(io.BytesIO(raw)) as w:
        sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
        frames = w.readframes(w.getnframes())
    if sw != 2:
        raise ValueError("expected 16-bit PCM WAV")
    x = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    if sr != 16000 and x.size:
        x = np.interp(np.linspace(0, x.size - 1, int(round(x.size * 16000 / sr))), np.arange(x.size), x)
    return x.astype(np.float32)


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = "NancyGateway/1"

    def log_message(self, fmt, *args):
        pass

    def _auth(self):
        if (self.headers.get("Host") or "").split(":")[0] not in ("127.0.0.1", "localhost"):
            return False
        got = (self.headers.get("Authorization") or "")[7:]
        return bool(GATEWAY_KEY) and secrets.compare_digest(got, GATEWAY_KEY)

    def _json(self, obj, code=200):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _raw(self, n_max):
        n = int(self.headers.get("Content-Length") or 0)
        if n > n_max:
            raise ValueError("body too large")
        return self.rfile.read(n)

    def do_GET(self):
        if self.path == "/health":
            ok = bool(BRIDGE and BRIDGE.proc and BRIDGE.proc.poll() is None)
            return self._json({"ok": ok, "stt_loaded": "t" in _STT, "tts": (_VOICE.get("base") or {}).get("type")})
        if not self._auth():
            return self._json({"error": "unauthorized"}, 401)
        if self.path == "/v1/models":
            return self._json({"object": "list", "data": [{"id": "nancy", "object": "model"}]})
        if self.path == "/v1/providers":
            return self._json(BRIDGE.call("GET", "/providers"))
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._auth():
            return self._json({"error": "unauthorized"}, 401)
        try:
            if self.path == "/v1/chat/completions":
                return self._chat(json.loads(self._raw(2_000_000) or b"{}"))
            if self.path == "/v1/audio/speech":
                return self._speech(json.loads(self._raw(100_000) or b"{}"))
            if self.path == "/v1/audio/transcriptions":
                return self._transcribe()
            if self.path == "/v1/nancy/reset":
                self._raw(10_000)
                return self._json(BRIDGE.call("POST", "/reset", {}))
            if self.path == "/v1/nancy/voice":
                b = json.loads(self._raw(10_000) or b"{}")
                return self._json(BRIDGE.call("POST", "/voice", {"voice": b.get("voice")}))
            if self.path == "/v1/nancy/interrupted":
                # Barge-in after the reply text was complete: tell Nancy what was really heard (subtitles shown until
                # the interrupt) so her context does not contain words she never said. OpenTalking stores the full
                # LLM text, so the caller that issued the interrupt supplies this.
                b = json.loads(self._raw(100_000) or b"{}")
                if CURRENT["job"] is None:
                    return self._json({"ok": True, "ignored": True})
                return self._json(BRIDGE.call("POST", "/cancel", {"job": CURRENT["job"], "said": str(b.get("said") or "")}))
            if self.path == "/v1/nancy/restore":
                return self._json(BRIDGE.call("POST", "/restore", json.loads(self._raw(500_000) or b"{}")))
        except (ValueError, json.JSONDecodeError) as e:
            return self._json({"error": str(e)}, 400)
        except urllib.error.HTTPError as e:
            return self._json({"error": f"bridge {e.code}"}, 502)
        self._json({"error": "not found"}, 404)

    # --- LLM: Nancy's brain
    def _chat(self, body):
        msgs = [m for m in (body.get("messages") or []) if isinstance(m, dict)]
        users = [m for m in msgs if m.get("role") == "user"]
        if not users:
            return self._json({"error": "no user message"}, 400)
        text = users[-1].get("content")
        if isinstance(text, list):
            text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
        text = str(text or "").strip()[:2000]
        # OpenTalking resends the whole history; Nancy's bridge keeps the authoritative context. A request with no
        # earlier assistant turn is a new conversation -> start Nancy's context clean (session isolation per call).
        if not any(m.get("role") == "assistant" for m in msgs):
            BRIDGE.call("POST", "/reset", {})
        job = BRIDGE.call("POST", "/chat", {"text": text, "style": {"voice": 0}})["job"]
        CURRENT["job"] = job
        t0 = time.perf_counter()
        log(f"turn job={job} chars={len(text)}" + (f" text={text!r}" if LOG_SPEECH else ""))
        cid = f"chatcmpl-nancy-{job}"
        stream = bool(body.get("stream"))
        sent, first, state = "", None, "streaming"
        if stream:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
        try:
            while True:
                p = BRIDGE.call("GET", f"/poll?job={job}", timeout=10)
                state = p.get("state", "unknown")
                full = plain_text(p.get("text") or "", final=state in ("done", "error", "cancelled", "unknown"))
                if full.startswith(sent) and len(full) > len(sent):
                    delta, sent = full[len(sent):], full
                    if first is None:
                        first = time.perf_counter() - t0
                    if stream:
                        chunk = {"id": cid, "object": "chat.completion.chunk", "model": "nancy",
                                 "choices": [{"index": 0, "delta": {"content": delta}, "finish_reason": None}]}
                        self.wfile.write(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n".encode())
                        self.wfile.flush()
                if state in ("done", "error", "cancelled", "unknown"):
                    break
                time.sleep(POLL_S)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.timeout):
            # OpenTalking closed the stream: user barge-in / interrupt -> stop Nancy's reply (LLM + bridge)
            try:
                BRIDGE.call("POST", "/cancel", {"job": job, "said": sent})
            except Exception:  # noqa: BLE001
                pass
            log(f"turn job={job} cancelled by client after {time.perf_counter()-t0:.2f}s")
            return
        log(f"turn job={job} {state} first_text={first if first is None else round(first, 2)}s "
            f"total={time.perf_counter()-t0:.2f}s out_chars={len(sent)}")
        if stream:
            end = {"id": cid, "object": "chat.completion.chunk", "model": "nancy",
                   "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
            self.wfile.write(f"data: {json.dumps(end)}\n\ndata: [DONE]\n\n".encode())
            self.wfile.flush()
        else:
            self._json({"id": cid, "object": "chat.completion", "model": "nancy",
                        "choices": [{"index": 0, "message": {"role": "assistant", "content": sent},
                                     "finish_reason": "stop"}]})

    # --- TTS: Nancy's voice
    def _speech(self, body):
        import voice as nvoice
        text = str(body.get("input") or "")[:1500]
        fmt = body.get("response_format") or "pcm"
        t0 = time.perf_counter()
        cfg = tts_cfg(str(body.get("voice") or "jade"))
        if fmt == "pcm":
            # Streamed: the first clause is synthesised and sent on its own, so playback (and lip-sync) starts
            # before the rest of a long sentence is ready. Same audio, same voice - only produced in two parts.
            self.send_response(200)
            self.send_header("Content-Type", "audio/pcm")
            self.send_header("Connection", "close")
            self.end_headers()
            total, first = 0, None
            try:
                for piece in split_first_clause(text):
                    res = nvoice.synthesize(cfg, piece)
                    pcm = resample16(*res) if res else b""
                    if pcm:
                        self.wfile.write(pcm)
                        self.wfile.flush()
                        total += len(pcm)
                        first = first or time.perf_counter() - t0
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                log("tts cancelled by client")         # interrupted: the rest is never synthesised
                return
            log(f"tts chars={len(text)} audio={total/2/OUT_SR:.2f}s first_audio={first if first is None else round(first, 2)}s "
                f"took={time.perf_counter()-t0:.2f}s")
            return
        res = nvoice.synthesize(cfg, text) if text.strip() else None
        pcm = resample16(*res) if res else b""
        log(f"tts(wav) chars={len(text)} audio={len(pcm)/2/OUT_SR:.2f}s took={time.perf_counter()-t0:.2f}s")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(OUT_SR)
            w.writeframes(pcm)
        data = buf.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # --- STT: Nancy's faster-whisper
    def _transcribe(self):
        ctype = self.headers.get("Content-Type") or ""
        raw = self._raw(25_000_000)
        msg = email.parser.BytesParser().parsebytes(b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + raw)
        audio = None
        for part in msg.walk():
            if part.get_param("name", header="content-disposition") == "file":
                audio = part.get_payload(decode=True)
        if not audio:
            return self._json({"error": "missing file"}, 400)
        x = wav_to_float16k(audio)
        t0 = time.perf_counter()
        with _STT_LOCK:
            best = transcriber()(x)
        text = (best[0] if isinstance(best, (tuple, list)) else str(best or "")).strip()
        log(f"stt audio={x.size/16000:.2f}s took={time.perf_counter()-t0:.2f}s chars={len(text)}"
            + (f" text={text!r}" if LOG_SPEECH else ""))
        self._json({"text": text})


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    global BRIDGE
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=int(os.environ.get("NANCY_GATEWAY_PORT", "8790")))
    ap.add_argument("--no-preload", action="store_true")
    a = ap.parse_args()
    if not GATEWAY_KEY:
        raise SystemExit("NANCY_GATEWAY_KEY is not set (scripts/start_gateway.ps1 creates one)")
    os.makedirs(os.path.join(HERE, "..", "logs"), exist_ok=True)
    BRIDGE = Bridge(free_port())
    BRIDGE.start()
    if not a.no_preload:                                  # model preloading: first turn is not slowed by loading
        threading.Thread(target=transcriber, daemon=True).start()
        def warm_voice():                                 # loads Kokoro and settles the ElevenLabs check once
            import voice as nvoice
            try:
                nvoice.synthesize(tts_cfg("jade"), "Hello.")
                log("voice warmed up")
            except Exception as e:  # noqa: BLE001
                log(f"voice warm-up failed: {type(e).__name__}")
        threading.Thread(target=warm_voice, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    srv.daemon_threads = True
    log(f"listening on http://127.0.0.1:{a.port}/v1")
    try:
        srv.serve_forever()
    finally:
        BRIDGE.stop()


if __name__ == "__main__":
    main()
