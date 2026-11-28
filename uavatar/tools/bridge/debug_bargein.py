"""Frame trace of test C (two answers, one room, barge-in 3 s into the 2nd): level, residual-echo threshold, VAD
on the CLEANED signal, AEC state."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

SR = listen.SR
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
rng = np.random.default_rng(1)


def say(text, voice):
    s, sr = K.create(text, voice=voice, lang="en-us")
    return np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s)


IR = np.zeros(int(0.3 * SR))
IR[0] = 1
t = np.arange(1, len(IR))
IR[1:] = np.random.default_rng(7).normal(0, 1, len(IR) - 1) * np.exp(-t / (0.06 * SR)) * 0.25
room = lambda x: np.convolve(x, IR)[:len(x)]  # noqa: E731
n1 = say("Sure. A regular bedtime helps a lot, and so does keeping your bedroom cool and dark. "
         "Try to avoid screens for an hour before you go to sleep.", "af_heart")
n2 = say("Another thing that helps is daylight in the morning, because it sets your body clock for the day.", "af_heart")
barge = say("Sorry, stop, I have another question.", "af_sky")
ref = np.concatenate([n1, np.zeros(SR), n2, np.zeros(SR)])
echo = np.concatenate([np.zeros(int(0.12 * SR)), room(ref)])[:len(ref)] * 0.6
tb = (len(n1) + SR) / SR + 3.0
mic = echo.copy()
mic[int(tb * SR):int(tb * SR) + len(barge)] += barge
mic += rng.normal(0, 2e-4, len(mic))

L = listen.Listener(lambda a, quick=False: ("", "en", 0.0), nancy_speaking=lambda: True)
orig = L._frame
vad2 = listen.SileroVAD()


def trace(x):
    p = float(np.mean(x.astype(np.float64) ** 2))
    res = L._echo / max(1.0, L.aec.erle_s)
    pr = vad2(x)
    orig(x)
    if tb - 0.6 < L.t < tb + 2.0 and int(L.t * 100) % 9 == 0:
        print(f"t {L.t:5.2f}  level {10 * np.log10(p + 1e-12):6.1f}  4x residual {10 * np.log10(4 * res + 1e-12):6.1f}  "
              f"noise {10 * np.log10(6 * L.noise + 1e-12):6.1f}  erle_s {10 * np.log10(L.aec.erle_s):5.1f} dB  "
              f"vad(clean) {pr:.2f}  state {L.state}  delay {L._applied / SR * 1000:.0f} ms")


L._frame = trace
for i in range(0, len(mic) - listen.FRAME, listen.FRAME):
    L.feed(mic[i:i + listen.FRAME], ref[i:i + listen.FRAME])
print("barge starts at", round(tb, 2))
