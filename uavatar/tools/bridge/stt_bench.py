"""Speech-recognition benchmark: the same clips through the REAL listener (VAD, turn ends, noise filter) + Whisper,
for each setting compared. Runs on the CPU (never a second Whisper on the graphics card while Nancy runs).

  python stt_bench.py [--set synthetic|real] [--model medium] [--mode english_first] [--hints] [--tag name]
Reports per kind: word error rate (en, en_in, en_in_office), English-word recall (hinglish), invented turns on
clips with no speech (noise), clipped first / last words, Whisper time per clip. Results are appended to
work/stt_testset/results.jsonl."""
import argparse
import json
import os
import re
import sys
import time
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
if "--listen" in sys.argv:                                # an older listen.py (the baseline)
    import importlib.util
    _spec = importlib.util.spec_from_file_location("listen", sys.argv[sys.argv.index("--listen") + 1])
    listen = importlib.util.module_from_spec(_spec)
    sys.modules["listen"] = listen
    _spec.loader.exec_module(listen)
else:
    import listen  # noqa: E402

SR = listen.SR
ROOT = os.path.join(HERE, "..", "..", "work", "stt_testset")
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
       "seventeen eighteen nineteen".split()
SUGGESTED = ["Nancy", "SPM Medicare", "MetaHuman", "Unreal Engine", "Ollama"]     # the brief's terms (2026-11-20)
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()


def num(n):
    n = int(n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10 - 2] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    return str(n)


def words(t):
    t = (t or "").lower().replace("o.k.", "okay").replace("&", " and ")
    t = re.sub(r"\b\d{1,2}\b", lambda m: num(m.group()), t)
    w = re.findall(r"[a-z]+|[ऀ-ॿ]+", t)
    return ["okay" if x == "ok" else x for x in w]


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        p, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (r[i - 1] != h[j - 1]))
    return d[len(h)], len(r)


def load(path):
    with wave.open(path) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="synthetic")
    ap.add_argument("--model", default="medium")
    ap.add_argument("--mode", default=None, help="english | english_first | auto (None = the code's default)")
    ap.add_argument("--hints", action="store_true", help="the vocabulary hints from bridge_config")
    ap.add_argument("--tag", default="")
    ap.add_argument("--listen", default=None, help="path of an older listen.py to compare")
    ap.add_argument("--card-path", action="store_true",
                    help="the graphics-card LOGIC (read in a language while a small Whisper detects in parallel - the "
                         "app's path) with the work on the CPU (accuracy as on the card; no graphics memory used)")
    a = ap.parse_args()
    d = os.path.join(ROOT, a.set)
    index = json.load(open(os.path.join(d, "index.json"), encoding="utf-8"))
    # a fixed mixed order (a Hindi / Hinglish turn before English ones, as in a real conversation)
    order = list(np.random.default_rng(5).permutation(len(index)))
    T = listen.Transcriber(a.model, threads=12, languages=["en", "hi"], device="cpu")
    if a.card_path:
        T.card_m, T.device, T.ratios = T.m, "cuda", []
        listen.SLOW_PASS = 1e9                             # (the CPU is slower than the card: never "too slow" here)
    if a.mode:
        T.mode = a.mode
    if a.hints:
        cfg = json.load(open(os.path.join(HERE, "bridge_config.json"), encoding="utf-8"))
        T.set_hints((cfg.get("listening") or {}).get("stt_hints") or SUGGESTED)
    T(np.zeros(SR, np.float32))                           # load / warm
    took = []
    calls = {"n": 0, "t": 0.0}

    def timed(audio, quick=False):
        t0 = time.time()
        r = T(audio, quick=quick)
        calls["n"] += 1
        calls["t"] += time.time() - t0
        return r

    per = {}
    rows = []
    for k in order:
        it = index[k]
        x = load(os.path.join(d, it["name"] + ".wav"))
        L = listen.Listener(timed)
        calls["n"], calls["t"] = 0, 0.0
        ev = []
        x = np.concatenate([x, np.zeros(int(2.5 * SR), np.float32) + np.random.default_rng(k).normal(0, 4e-4, int(2.5 * SR)).astype(np.float32)])
        for i in range(0, len(x) - listen.FRAME, listen.FRAME):
            L.feed(x[i:i + listen.FRAME], np.zeros(listen.FRAME))
            while not L.events.empty():
                ev.append(L.events.get())
        hyp = " ".join(e["text"] for e in ev if e["kind"] == "utterance")
        kind = it["kind"]
        s = per.setdefault(kind, {"err": 0, "n": 0, "clips": 0, "invented": 0, "clipped": 0, "t": []})
        s["clips"] += 1
        if calls["n"]:
            s["t"].append(calls["t"])
            took.append(calls["t"])
        if kind == "noise":
            s["invented"] += bool(hyp.strip())
        elif kind == "hinglish":
            keys = words(it["ref"])
            got = set(words(hyp))
            s["err"] += sum(1 for w in keys if w not in got)
            s["n"] += len(keys)
        else:
            e, n = wer(it["ref"], hyp)
            s["err"] += e
            s["n"] += n
            rw, hw = words(it["ref"]), words(hyp)
            if rw and (not hw or rw[0] not in hw[:2] or rw[-1] not in hw[-2:]):
                s["clipped"] += 1
        rows.append((it["name"], hyp))
    print(f"== {a.set} | Whisper {a.model} | mode {a.mode or 'default'} | hints {'on' if a.hints else 'off'}"
          f"{' | card path' if a.card_path else ''} {a.tag}")
    out = {"set": a.set, "model": a.model, "mode": a.mode or "default", "hints": a.hints, "tag": a.tag,
           "card_path": a.card_path, "kinds": {}}
    for kind in sorted(per):
        s = per[kind]
        t = sorted(s["t"])
        med = t[len(t) // 2] if t else 0.0
        if kind == "noise":
            line = f"invented turns {s['invented']}/{s['clips']}"
        elif kind == "hinglish":
            line = f"English words missed {s['err']}/{s['n']} = {100 * s['err'] / max(1, s['n']):.0f}%"
        else:
            line = (f"word errors {s['err']}/{s['n']} = {100 * s['err'] / max(1, s['n']):.1f}%, clipped start/end "
                    f"{s['clipped']}/{s['clips']}")
        print(f"  {kind:13s} {line}; Whisper {med:.1f} s median per clip")
        out["kinds"][kind] = {k: v for k, v in s.items() if k != "t"} | {"whisper_median_s": round(med, 2)}
    out["whisper_median_s"] = round(float(np.median(took)), 2) if took else 0.0
    print(f"  all clips: Whisper {out['whisper_median_s']:.1f} s median")
    if "-v" in sys.argv or os.environ.get("BENCH_VERBOSE"):
        for name, hyp in sorted(rows):
            print(f"    {name:18s} {hyp}")
    with open(os.path.join(ROOT, "results.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(out | {"rows": rows}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
