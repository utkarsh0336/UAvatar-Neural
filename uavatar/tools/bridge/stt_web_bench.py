"""UAV-033: speech-recognition latency + accuracy as the WEBSITE worker runs it (Whisper small on the CPU, english_first).
Usage: python stt_web_bench.py [label]. Prints per-kind mean seconds and word error rate on work/stt_testset/synthetic."""
import json
import os
import re
import sys
import time
import wave

import numpy as np

import listen

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, "..", "..", "work", "stt_testset", "synthetic")


def load(path):
    with wave.open(path) as w:
        sr, x = w.getframerate(), np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
    return x if sr == 16000 else np.interp(np.arange(0, len(x) / sr, 1 / 16000), np.arange(len(x)) / sr, x).astype(np.float32)


def words(t):
    return re.sub(r"[^\w\s']", " ", (t or "").lower()).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            prev, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
    return d[len(h)] / max(1, len(r))


def main():
    cfg = json.load(open(os.path.join(HERE, "bridge_config.json"), encoding="utf-8-sig"))["listening"]
    t = listen.Transcriber("small", threads=int(cfg.get("stt_threads", 12)), languages=cfg.get("languages", ["en", "hi"]),
                           device="cpu", cpu_model="small")
    t.mode = cfg.get("stt_language_mode", "english_first")
    for arg in sys.argv:                          # --fast=0.8: the website worker's English-first shortcut (UAV-033)
        if arg.startswith("--fast="):
            t.fast_en = float(arg.split("=")[1])
    idx = json.load(open(os.path.join(D, "index.json"), encoding="utf-8"))
    t(load(os.path.join(D, idx[0]["name"] + ".wav")))          # warm-up (model loaded once, as in the worker)
    by, hind = {}, []
    for it in idx:
        a = load(os.path.join(D, it["name"] + ".wav"))
        t0 = time.time()
        out = t(a)
        dt = time.time() - t0
        text = out[0] if isinstance(out, tuple) else out
        e = wer(it.get("ref", ""), text) if it["kind"] != "noise" else (0.0 if not words(text) else 1.0)
        by.setdefault(it["kind"], []).append((dt, e, len(a) / 16000))
        if it["kind"] == "hinglish":
            hind.append(bool(listen._DEVANAGARI_RE.search(text or "")))
    label = sys.argv[1] if len(sys.argv) > 1 else "run"
    allt = [x for v in by.values() for x in v]
    print(f"[{label}] ALL n={len(allt)} mean {np.mean([x[0] for x in allt]):.2f}s  WER {np.mean([x[1] for x in allt]):.3f}")
    print(f"[{label}] hinglish read as Hindi (Devanagari): {sum(hind)}/{len(hind)}")
    for k, v in sorted(by.items()):
        print(f"[{label}] {k:13s} n={len(v):2d} mean {np.mean([x[0] for x in v]):.2f}s (audio {np.mean([x[2] for x in v]):.1f}s)  WER {np.mean([x[1] for x in v]):.3f}")


if __name__ == "__main__":
    main()
