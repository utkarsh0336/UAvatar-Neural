"""English-first speech recognition (owner brief 2026-11-20) - fast checks with a Whisper stand-in (no model loaded):
language modes, vocabulary hints and their guards, the looping guard, per-reading diagnostics without the words,
speech padding, input levels, transcripts not logged unless switched on.
The accuracy itself is measured by stt_bench.py on recorded clips. Usage: python test_stt.py"""
import os
import sys
import types

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402

SR = listen.SR
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


class W:
    """Whisper stand-in: every reading is clear; detection says Hindi (det_p); a reading in Hindi of English speech
    is what Whisper does - readable; records each call's language and hotwords."""
    def __init__(self, det_p=0.7, comp=1.2, conf_lp=-0.2):
        self.calls, self.det_p, self.comp, self.lp = [], det_p, comp, conf_lp

    def detect_language(self, audio):
        return "hi", self.det_p, [("hi", self.det_p), ("en", 1 - self.det_p)]

    def transcribe(self, audio, language=None, initial_prompt=None, hotwords=None, **k):
        self.calls.append((language, hotwords, initial_prompt))
        self.budget = getattr(self, "budget", []) + [(language, k.get("max_new_tokens"))]
        seg = types.SimpleNamespace(text=" Can I take paracetamol now?" if language == "en" else " क्या मैं दवा लूँ",
                                    avg_logprob=self.lp, no_speech_prob=0.01, compression_ratio=self.comp)
        return [seg], types.SimpleNamespace(language=language)


def make(mode, model=None, detector=None, last="hi"):
    t = listen.Transcriber.__new__(listen.Transcriber)
    t.languages, t.m = ["en", "hi"], model or W()
    t.mode, t.last_lang = mode, last
    t.use_split = False
    if detector is not None:                               # the graphics-card path: a CPU detector in parallel
        t.device, t._detector = "cuda", (lambda: detector)
        t.ratios = []
    return t


audio = (0.3 * np.sin(np.arange(int(1.5 * SR)) / 3)).astype(np.float32)

# 1 modes
t = make("english")
r = t(audio)
check("english: read in English only - no language detection, no Hindi reading",
      [c[0] for c in t.m.calls] == ["en"] and r[1] == "en", t.m.calls)
det = W(det_p=0.5)
t = make("english_first", detector=det, last="hi")
r = t(audio)
check("english_first: after a Hindi turn the next one is still read in ENGLISH first (auto read it in Hindi)",
      t.m.calls[0][0] == "en" and r[1] == "en", t.m.calls)
det = W(det_p=0.9)
t = make("english_first", detector=det, last="en")
r = t(audio)
check("english_first: a CONFIDENT Hindi detection (0.9) reads it again in Hindi (English-first is not English-only)",
      [c[0] for c in t.m.calls] == ["en", "hi"] and r[1] == "hi", t.m.calls)
det = W(det_p=0.5)
t = make("auto", detector=det, last="hi")
t(audio)
check("auto: as before - the last clear turn's language first", t.m.calls[0][0] == "hi", t.m.calls)

det = W(det_p=0.9)
t = make("english_first", detector=det, last="en")
t(np.zeros(4 * SR, np.float32) + audio[0])
bud = dict(t.m.budget)
check("Whisper's word budget fits Hindi: a 4 s Hindi reading may write 3x the tokens of English (Devanagari needs "
      "more per word - 15/s cut Hindi mid-word: 'अपॉइटमे')", bud.get("hi", 0) >= 3 * (bud.get("en", 0) - 20), bud)

# 2 hints
t = make("english")
kept, refused = t.set_hints(["Nancy", "SPM Medicare", "doctor", "MetaHuman", "help"])
t(audio)
t(audio, quick=True)
check("hints: a call-for-help word is refused as a hint (it is never dropped as noise)",
      kept == ["Nancy", "SPM Medicare", "MetaHuman"] and refused == ["doctor", "help"], (kept, refused))
check("hints: given to full English readings only (not the quick end check)",
      t.m.calls[0][1] == "Nancy, SPM Medicare, MetaHuman" and t.m.calls[1][1] is None, t.m.calls)
check("hints: written back on unclear sound = noise; a real sentence with a hint word is kept",
      listen.phantom("Nancy, SPM Medicare.", 0.4) and not listen.phantom("Nancy, what is SPM Medicare?", 0.8) and
      not listen.phantom("Hello Nancy, I have a headache.", 0.45), "")
t.set_hints([])
check("hints off: nothing passed, the hint guard is off", t.hotwords is None and not listen.HINT_WORDS, t.hotwords)
t = make("english")
t(audio)
check("hints are OFF by default (owner 2026-11-19: no hint words)",
      t.m.calls[0][1] is None and t.m.calls[0][2] is None and listen.Transcriber.hotwords is None, t.m.calls)

# 3 looping guard
t = make("english", model=W(comp=3.1))
r = t(audio)
check("Whisper repeating itself (compression ratio 3.1 > 2.4) scores 0 - noise", r[2] == 0.0, r)

# 4 diagnostics: one line per full reading, never the words
t = make("english_first", detector=W(det_p=0.5), last="en")
t.diag = True
t(audio)
t(audio, quick=True)
notes = t.take_notes()
notes = [n for n in notes if "of audio read in" in n]        # (not the once-a-minute timing summary)
check("diagnostics: one line per full reading - language, how it was read, timing, quality numbers",
      len(notes) == 1 and all(k in notes[0] for k in ("en", "read in en", "1.5 s of audio", "confidence",
                                                        "log-prob", "no-speech", "compression")), notes)
check("diagnostics never contain the words heard", not any("paracetamol" in n for n in notes), notes)

# 5 padding
L = listen.Listener(lambda a, quick=False: ("", "en", 1.0), pad_before=0.25, pad_after=0.4)
check("padding: lead-in kept before the first speech (0.25 s = 8 frames) and sound kept after the last (0.4 s)",
      L._lead == 8 and L._cut(1.0) == int(0.6 * SR) and L._cut(0.3) == 0, (L._lead, L._cut(1.0)))
L0 = listen.Listener(lambda a, quick=False: ("", "en", 1.0))
check("padding defaults: 0.5 s before, 0.3 s after (was ~0.15 s after the 0.75 s end pause)",
      L0._lead == 16 and L0._cut(0.75) == int(0.45 * SR), (L0._lead, L0._cut(0.75)))
from kokoro_onnx import Kokoro  # noqa: E402
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
s_, sr_ = K.create("Yes, please.", voice="am_michael", lang="en-us")
sp = (np.interp(np.arange(0, len(s_) / sr_, 1 / SR), np.arange(len(s_)) / sr_, s_) * 0.5).astype(np.float32)
x = np.concatenate([np.zeros(SR, np.float32), sp, np.zeros(2 * SR, np.float32)]) +     np.random.default_rng(1).normal(0, 1e-4, 3 * SR + len(sp)).astype(np.float32)
got = []
L1 = listen.Listener(lambda a, quick=False: (got.append(len(a) / SR), ("Yes, please.", "en", 0.9))[1])
for i in range(0, len(x) - listen.FRAME, listen.FRAME):
    L1.feed(x[i:i + listen.FRAME], np.zeros(listen.FRAME))
check("padding in practice: the reading has the whole word plus sound before and after it (%.2f s for %.2f s)"
      % (max(got, default=0), len(sp) / SR), got and max(got) >= len(sp) / SR + 0.25, got)

# 6 levels
lv = None
L2 = listen.Listener(lambda a, quick=False: ("", "en", 1.0))
for i in range(0, len(x) - listen.FRAME, listen.FRAME):
    L2.feed(x[i:i + listen.FRAME], np.zeros(listen.FRAME))
lv = L2.take_levels()
check("input levels: speech and room in dBFS, peak, clipped share (logged once a minute)",
      lv is not None and "speech" in lv and "room" in lv and "dB apart" in lv and "clipped" in lv, lv)
quiet = x * 0.003
L3 = listen.Listener(lambda a, quick=False: ("", "en", 1.0))
for i in range(0, len(quiet) - listen.FRAME, listen.FRAME):
    L3.feed(quiet[i:i + listen.FRAME], np.zeros(listen.FRAME))
lq = L3.take_levels()
check("input levels: too-quiet speech gets a hint (or is not even speech)", lq is None or "quiet" in lq, lq)

# 7 transcripts not logged by default
import nancy_bridge  # noqa: E402
nancy_bridge.STATE["config"] = {}
check("the words people say are NOT logged unless log_speech is switched on",
      nancy_bridge.log_speech() is False and "Hello" not in nancy_bridge.said("Hello Nancy"),
      nancy_bridge.said("Hello Nancy"))
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
