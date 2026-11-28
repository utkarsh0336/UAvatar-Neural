"""Kokoro TTS check: speed on this CPU (real-time factor) and intelligibility (Whisper transcript) per voice.
Writes work/voice_ab/<voice>.wav so the voices can be compared by ear later. Usage: python test_kokoro.py"""
import os
import sys
import time
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "work", "voice_ab")
os.makedirs(OUT, exist_ok=True)
from kokoro_onnx import Kokoro  # noqa: E402

t0 = time.time()
k = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
print(f"load {time.time() - t0:.1f} s; voices: {len(k.get_voices())}")
EN = ("A rainbow forms when sunlight passes through tiny water droplets in the air. "
      "Each drop bends the light and splits it into its colours, so we see an arc of red, orange, yellow, green and blue.")
HI = "बारिश के बाद जब सूरज की रोशनी पानी की छोटी बूंदों से गुज़रती है, तो इंद्रधनुष बनता है।"
CASES = [("af_heart", "en-us", EN), ("af_bella", "en-us", EN), ("af_nicole", "en-us", EN), ("bf_emma", "en-gb", EN),
         ("hf_alpha", "hi", HI), ("hf_beta", "hi", HI)]
from faster_whisper import WhisperModel  # noqa: E402
wm = WhisperModel("small", device="cpu", compute_type="int8", download_root=os.path.join(HERE, "stt_models"))
for voice, lang, text in CASES:
    k.create("Hello.", voice=voice, lang=lang)                 # warm
    t = time.time()
    samples, sr = k.create(text, voice=voice, speed=1.0, lang=lang)
    dt = time.time() - t
    dur = len(samples) / sr
    path = os.path.join(OUT, f"kokoro_{voice}.wav")
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    x16 = np.interp(np.arange(0, dur, 1 / 16000), np.arange(len(samples)) / sr, samples).astype(np.float32)
    segs, info = wm.transcribe(x16, beam_size=1)
    heard = " ".join(s.text.strip() for s in segs)
    print(f"{voice:10s} {lang:5s} {dur:5.1f} s audio in {dt:4.2f} s ({dur / dt:4.1f}x real time) | whisper {info.language} "
          f"{info.language_probability:.2f}: {heard[:150]}")
