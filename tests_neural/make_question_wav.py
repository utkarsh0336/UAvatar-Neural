"""Make a spoken test question (Nancy gateway TTS, 16 kHz mono PCM16) padded with silence, for the browser's fake mic.
Usage: python make_question_wav.py "<text>" <out.wav> [voice]"""
import io
import json
import os
import sys
import urllib.request
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = [l.split("=", 1)[1].strip() for l in open(os.path.join(ROOT, "secrets", "gateway.env")) if l.startswith("NANCY_GATEWAY_KEY=")][0]
text, out = sys.argv[1], sys.argv[2]
voice = sys.argv[3] if len(sys.argv) > 3 else "anika"
req = urllib.request.Request("http://127.0.0.1:8790/v1/audio/speech",
                             data=json.dumps({"model": "nancy", "input": text, "voice": voice, "response_format": "wav"}).encode(),
                             headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
raw = urllib.request.urlopen(req, timeout=120).read()
with wave.open(io.BytesIO(raw)) as w:
    sr, frames = w.getframerate(), w.readframes(w.getnframes())
pad = b"\x00\x00" * int(sr * 1.0)
tail = b"\x00\x00" * int(sr * 25.0)          # long silence: the fake mic loops the file; Nancy answers in the gap
with wave.open(out, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(sr)
    w.writeframes(pad + frames + tail)
print(out, f"{(len(frames)) / 2 / sr:.2f}s speech + 26s silence @ {sr} Hz")
