"""Live smoke test of the Nancy gateway (real bridge, real TTS, real STT). Usage: python smoke_test.py"""
import io
import json
import os
import sys
import time
import urllib.request
import uuid
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = [l.split("=", 1)[1].strip() for l in open(os.path.join(ROOT, "secrets", "gateway.env")) if l.startswith("NANCY_GATEWAY_KEY=")][0]
BASE = "http://127.0.0.1:8790/v1"
OUT = os.path.join(ROOT, "evidence", "gateway")
os.makedirs(OUT, exist_ok=True)


def req(path, body=None, ctype="application/json", raw=False, timeout=120):
    data = body if isinstance(body, bytes) or body is None else json.dumps(body).encode()
    r = urllib.request.Request(BASE + path, data=data, headers={"Authorization": f"Bearer {KEY}", "Content-Type": ctype})
    return urllib.request.urlopen(r, timeout=timeout)


def chat(messages):
    t0 = time.perf_counter()
    first, text = None, ""
    with req("/chat/completions", {"model": "nancy", "messages": messages, "stream": True}) as r:
        for line in r:
            line = line.decode().strip()
            if not line.startswith("data:") or line == "data: [DONE]":
                continue
            d = json.loads(line[5:])["choices"][0]["delta"].get("content")
            if d:
                first = first or time.perf_counter() - t0
                text += d
    return text, first, time.perf_counter() - t0


results = {}
for name, msgs in {
    "intro": [{"role": "user", "content": "Hi, who are you?"}],
    "rag": [{"role": "user", "content": "What does SPM Medicare do?"}],
    "hinglish": [{"role": "user", "content": "Aap kaise ho? Mujhe neend nahi aati, kya karun?"}],
}.items():
    text, first, total = chat(msgs)
    results[name] = {"first_text_s": round(first or -1, 2), "total_s": round(total, 2), "reply": text}
    print(f"[chat:{name}] first={first and round(first,2)}s total={total:.2f}s :: {text[:160]!r}")

with req("/audio/speech", {"model": "nancy", "input": "Hello, I am Nancy. Peter bought a big blue bottle of milk.",
                           "voice": "jade", "response_format": "wav"}) as r:
    wav = r.read()
open(os.path.join(OUT, "tts_jade.wav"), "wb").write(wav)
with wave.open(io.BytesIO(wav)) as w:
    secs = w.getnframes() / w.getframerate()
    print(f"[tts] {w.getframerate()} Hz, {secs:.2f}s")
results["tts_s"] = round(secs, 2)

b = uuid.uuid4().hex
body = (f"--{b}\r\nContent-Disposition: form-data; name=\"model\"\r\n\r\nnancy\r\n--{b}\r\n"
        f"Content-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode() \
    + wav + f"\r\n--{b}--\r\n".encode()
t0 = time.perf_counter()
with req("/audio/transcriptions", body, ctype=f"multipart/form-data; boundary={b}", timeout=300) as r:
    stt = json.loads(r.read())
print(f"[stt] {time.perf_counter()-t0:.2f}s :: {stt['text']!r}")
results["stt_roundtrip"] = stt["text"]
json.dump(results, open(os.path.join(OUT, "smoke_results.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
sys.exit(0)
