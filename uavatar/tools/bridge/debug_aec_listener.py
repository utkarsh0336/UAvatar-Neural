"""Echo reduction per second inside the Listener (echo-only scenario) + the applied delay."""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

SR = listen.SR
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
s, sr = K.create("Sure. A regular bedtime helps a lot, and so does keeping your bedroom cool and dark. Try to avoid "
                 "screens for an hour before you go to sleep. Some people also find a warm shower helps them relax.",
                 voice="af_heart", lang="en-us")
x = np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s)
rng = np.random.default_rng(0)
ir = np.zeros(int(0.3 * SR))
ir[0] = 1
t = np.arange(1, len(ir))
ir[1:] = rng.normal(0, 1, len(ir) - 1) * np.exp(-t / (0.06 * SR)) * 0.25
d = np.concatenate([np.zeros(int(0.12 * SR)), np.convolve(x, ir)[:len(x)]])[:len(x)] * 0.6 + rng.normal(0, 2e-4, len(x))
L = listen.Listener(lambda a, quick=False: ("", "en", 0.0), nancy_speaking=lambda: True)
prev = (0.0, 0.0)
for k, i in enumerate(range(0, len(x) - listen.FRAME, listen.FRAME)):
    L.feed(d[i:i + listen.FRAME], x[i:i + listen.FRAME])
    if (k + 1) % int(SR / listen.FRAME) == 0:
        n, dd = L.aec.erle_num, L.aec.erle_den
        print(f"t {L.t:4.1f}s  delay applied {L._applied / SR * 1000:4.0f} ms (estimate {L.delay.delay / SR * 1000:4.0f}, "
              f"confident {L.delay.confident})  ERLE last second {10 * np.log10((n - prev[0]) / max(1e-12, dd - prev[1])):5.1f} dB")
        prev = (n, dd)
