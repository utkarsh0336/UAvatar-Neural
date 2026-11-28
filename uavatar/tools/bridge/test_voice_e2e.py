"""End-to-end voice check through the running bridge (no Unreal, no speakers needed): send questions, time the
acknowledgement and the first spoken words, then let Whisper transcribe Nancy's actual audio (language + words).
Saves each reply as work/voice_ab/e2e_<n>.wav. Usage: python test_voice_e2e.py"""
import base64
import json
import os
import sys
import time
import urllib.request
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
B = "http://127.0.0.1:8765"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "work", "voice_ab")
os.makedirs(OUT, exist_ok=True)


def post(path, d):
    req = urllib.request.Request(B + path, json.dumps(d).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def get(u):
    return json.loads(urllib.request.urlopen(B + u, timeout=10).read())


from faster_whisper import WhisperModel  # noqa: E402
wm = WhisperModel("small", device="cpu", compute_type="int8", download_root=os.path.join(HERE, "stt_models"))
print("voice:", get("/health").get("voice"))
QS = ["Can you explain how a rainbow forms?", "What are two good habits for a healthy heart?",
      "बारिश के बाद इंद्रधनुष कैसे बनता है?", "Mujhe raat ko neend nahi aati, kya karun?"]
for n, q in enumerate(QS, 1):
    post("/reset", {})
    if n >= 3:                     # LANG-001: Nancy speaks Hindi only when asked - ask first (the Hindi voice check)
        jj = post("/chat", {"text": "Please speak in Hindi with me."})["job"]
        while get(f"/poll?job={jj}")["state"] not in ("done", "error", "cancelled"):
            time.sleep(0.2)
    t0 = time.perf_counter()
    j = post("/chat", {"text": q})["job"]
    chunks, ack_t, first_t = [], None, None
    while True:
        a = get(f"/audio?job={j}&from={len(chunks)}")
        for c in a["chunks"]:
            t = time.perf_counter() - t0
            if c.get("ack") and ack_t is None:
                ack_t = t
            if not c.get("ack") and first_t is None:
                first_t = t
            chunks.append(c)
        if a["done"]:
            break
        time.sleep(0.05)
    speech = [c for c in chunks if not c.get("ack")]
    sr = speech[0]["sr"]
    pcm = b"".join(base64.b64decode(c["pcm"]) for c in speech)
    with wave.open(os.path.join(OUT, f"e2e_{n}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm)
    x = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    x16 = np.interp(np.arange(0, len(x) / sr, 1 / 16000), np.arange(len(x)) / sr, x).astype(np.float32)
    segs, info = wm.transcribe(x16, beam_size=1)
    print(f"\nQ{n}: {q}\n   ack {('%.2fs' % ack_t) if ack_t is not None else '-'} | first spoken words {first_t:.2f}s | "
          f"{len(x) / sr:.1f} s of speech at {sr} Hz | whisper: {info.language} {info.language_probability:.2f}")
    print("   heard:", " ".join(s.text.strip() for s in segs)[:240])
