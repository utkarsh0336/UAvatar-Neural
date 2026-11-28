"""Echo canceller unit test: speech-like reference through a 120 ms delay + room reverb; how much echo is removed
(ERLE, dB) with the true delay and with the automatic delay estimate. Usage: python test_aec.py"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import listen  # noqa: E402

rng = np.random.default_rng(0)
SR = listen.SR
x = rng.normal(0, 0.1, SR * 10) * np.repeat(rng.uniform(0.1, 1, 10 * 8), SR // 8)
ir = np.zeros(int(0.3 * SR))
ir[0] = 1
t = np.arange(1, len(ir))
ir[1:] = rng.normal(0, 1, len(ir) - 1) * np.exp(-t / (0.06 * SR)) * 0.25
d = np.concatenate([np.zeros(int(0.12 * SR)), np.convolve(x, ir)[:len(x)]])[:len(x)] * 0.6

a = listen.AEC()
L = a.L
xr = np.concatenate([np.zeros(int(0.12 * SR)), x])[:len(x)]
res = []
for i in range(0, len(x) - L, L):
    o, _ = a.process(d[i:i + L], xr[i:i + L])
    res.append((np.mean(d[i:i + L] ** 2), np.mean(o ** 2)))
r = np.array(res)
for name, part in (("first second", r[:SR // L]), ("last 5 s", r[-5 * SR // L:])):
    print(f"ERLE, true delay, {name}: {10 * np.log10(part[:, 0].sum() / part[:, 1].sum()):.1f} dB")

de = listen.DelayEstimator()
for i in range(0, len(x) - listen.FRAME, listen.FRAME):
    de.feed(d[i:i + listen.FRAME], x[i:i + listen.FRAME])
print(f"delay estimate: {de.delay / SR * 1000:.0f} ms (true 120 ms), confident {de.confident}")
