"""Echo canceller on Nancy's real voice (Kokoro) through delay + room: ERLE per second for a few step sizes."""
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
xr = np.concatenate([np.zeros(int(0.12 * SR)), x])[:len(x)]
for mu in [float(a) for a in sys.argv[1:]] or [0.35, 0.6, 0.9]:
    a = listen.AEC(mu=mu)
    L = a.L
    res = []
    for i in range(0, len(x) - L, L):
        o, _ = a.process(d[i:i + L], xr[i:i + L])
        res.append((np.mean(d[i:i + L] ** 2), np.mean(o ** 2)))
    r = np.array(res)
    per = [10 * np.log10(r[k:k + SR // L, 0].sum() / (r[k:k + SR // L, 1].sum() + 1e-12))
           for k in range(0, len(r), SR // L)]
    print(f"mu {mu}: ERLE per second (dB): {' '.join('%.0f' % v for v in per)}")
