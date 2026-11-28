"""Test Nancy's ears without a microphone: simulated rooms, voices, echo and noise through the real Listener.

  "you"   : Kokoro voices am_michael / af_sky saying test sentences (stand-in for a person)
  echo    : Nancy's own voice (af_heart) as the loopback reference, and in the "mic" after a 120 ms system delay
            + a synthetic room (reverb tail), 0.6 gain
  noise   : steady fan noise ~30 dB below speech; a distant TV (another voice at -24 dB)
Scenarios: A quiet question / B Nancy talking, nobody else (no false trigger) / C barge-in over Nancy /
D noise + TV only (no trigger) / E pause mid-sentence after "and" (one turn, not two) / F long turn -> nod /
G question with background fan + TV (still understood). Usage: python test_listen.py"""
import os
import sys
import time

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

SR = listen.SR
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
rng = np.random.default_rng(1)


def say(text, voice, lang="en-us", speed=1.0):
    s, sr = K.create(text, voice=voice, lang=lang, speed=speed)
    return np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s).astype(np.float64)


def sil(sec):
    return np.zeros(int(sec * SR))


ROOM_IR = np.zeros(int(0.3 * SR))                     # ONE room: the same echo path for every answer
ROOM_IR[0] = 1.0
_t = np.arange(1, len(ROOM_IR))
ROOM_IR[1:] = np.random.default_rng(7).normal(0, 1, len(ROOM_IR) - 1) * np.exp(-_t / (0.06 * SR)) * 0.25


def room(x):
    return np.convolve(x, ROOM_IR)[: len(x)]


def fan(n, level):
    w = np.cumsum(rng.normal(0, 1, n))
    w -= np.convolve(w, np.ones(400) / 400, mode="same")             # brownish rumble
    return w / (np.std(w) + 1e-9) * level


def mix(*parts):
    n = max(len(p) for p in parts)
    out = np.zeros(n)
    for p in parts:
        out[: len(p)] += p
    return out


TRANS = listen.Transcriber("small")


def run(name, mic, ref, expect):
    events = []
    nancy_on = {"v": False}
    L = listen.Listener(TRANS, nancy_speaking=lambda: nancy_on["v"])
    t0 = time.time()
    for i in range(0, len(mic) - listen.FRAME, listen.FRAME):
        r = ref[i:i + listen.FRAME] if i + listen.FRAME <= len(ref) else np.zeros(listen.FRAME)
        nancy_on["v"] = np.sqrt(np.mean(r ** 2)) > 1e-3
        L.feed(mic[i:i + listen.FRAME], r)
        while not L.events.empty():
            events.append(L.events.get())
    for k in range(int(2.5 * SR / listen.FRAME)):                      # trailing silence
        L.feed(np.zeros(listen.FRAME) + rng.normal(0, 1e-4, listen.FRAME), np.zeros(listen.FRAME))
        while not L.events.empty():
            events.append(L.events.get())
    ok, note = expect(events)
    erle = L.aec.erle_db() if np.any(ref) else float("nan")
    print(f"{'PASS' if ok else 'FAIL'} {name}  ({len(mic) / SR:.1f} s audio in {time.time() - t0:.1f} s"
          f"{', echo reduced %.1f dB' % erle if erle == erle else ''})\n     {note}")
    for e in events:
        print("     ", e)
    return ok


def kinds(ev, k):
    return [e for e in ev if e["kind"] == k]


Q1 = "What are some easy ways to sleep better at night?"
N1 = ("Sure. A regular bedtime helps a lot, and so does keeping your bedroom cool and dark. "
      "Try to avoid screens for an hour before you go to sleep.")
you = say(Q1, "am_michael")
nancy = say(N1, "af_heart")
echo = np.concatenate([sil(0.12), room(nancy)]) * 0.6
results = []

# A: a question in a quiet room
mic = mix(sil(1.0), np.concatenate([sil(1.0), you]), rng.normal(0, 2e-4, int(1.0 * SR) + len(you)))
results.append(run("A quiet question", mic, np.zeros(len(mic)), lambda ev: (
    len(kinds(ev, "utterance")) == 1 and "sleep" in kinds(ev, "utterance")[0]["text"].lower(),
    f"heard: {[e['text'] for e in kinds(ev, 'utterance')]}")))

# B: only Nancy talking (her voice comes back through the mic) -> must not trigger
ref = np.concatenate([nancy, sil(0.5)])
mic = mix(echo, rng.normal(0, 2e-4, len(echo) + int(0.5 * SR)))
results.append(run("B Nancy's own voice only (echo)", mic, ref, lambda ev: (
    not kinds(ev, "speech_start") and not kinds(ev, "utterance"), "no false trigger expected")))

# C: barge-in - Nancy's first answer (the canceller learns the room), a pause, then the person talks over her
#    second answer 3 s in (in use the canceller runs all session, so it has learned the room by then)
barge = say("Sorry, stop, I have another question.", "af_sky")
nancy2 = say("Another thing that helps is daylight in the morning, because it sets your body clock for the day.",
             "af_heart")
echo2 = np.concatenate([sil(0.12), room(nancy2)]) * 0.6
first = len(echo) + int(1.0 * SR)
t_barge = first / SR + 3.0
ref = np.concatenate([nancy, sil(1.0), nancy2, sil(1.0)])
echo_all = np.concatenate([sil(0.12), room(ref)])[:len(ref)] * 0.6        # one room, one delay for both answers
t_barge = (len(nancy) + SR) / SR + 3.0
mic = mix(echo_all, np.concatenate([sil(t_barge), barge]), rng.normal(0, 2e-4, len(ref)))
results.append(run("C barge-in over Nancy (2nd answer)", mic, ref, lambda ev: (
    any(e["barge_in"] and t_barge <= e["t"] < t_barge + 0.8 for e in kinds(ev, "speech_start"))
    and any("question" in e["text"].lower() for e in kinds(ev, "utterance"))
    and not any(e["t"] < t_barge for e in kinds(ev, "speech_start")),
    f"speech starts at {[(e['t'], e['barge_in']) for e in kinds(ev, 'speech_start')]} s (person started at "
    f"{t_barge:.2f} s); heard: {[e['text'] for e in kinds(ev, 'utterance')]}")))

# D: fan + distant TV, nobody talking to Nancy
tv = say("And now the weather. Tomorrow will be sunny with a light breeze in the afternoon.", "bm_george") * 0.06
mic = mix(fan(int(7 * SR), 0.004), np.concatenate([sil(1.0), tv]))
results.append(run("D fan + distant TV only", mic, np.zeros(len(mic)), lambda ev: (
    not kinds(ev, "utterance"), "no utterance expected")))

# E: a pause after "and" must not cut the turn in two
p1 = say("I want to ask about my sleep and", "am_michael")
p2 = say("how much water I should drink.", "am_michael")
mic = mix(np.concatenate([sil(0.8), p1, sil(1.05), p2]), rng.normal(0, 2e-4, int(0.8 * SR) + len(p1) + len(p2) + int(1.05 * SR)))
results.append(run("E pause after 'and' (one turn)", mic, np.zeros(len(mic)), lambda ev: (
    len(kinds(ev, "utterance")) == 1 and "water" in kinds(ev, "utterance")[0]["text"].lower(),
    f"turns: {[e['text'] for e in kinds(ev, 'utterance')]}")))

# F: a long turn with short pauses -> a nod (back-channel)
long_parts = ["So yesterday I went for a long walk in the park near my house.",
              "It was really nice, the weather was perfect.",
              "But in the evening my knees started to hurt a little."]
seq = [sil(0.6)]
for s in long_parts:
    seq += [say(s, "af_sky"), sil(0.4)]
mic = np.concatenate(seq) + rng.normal(0, 2e-4, sum(len(s) for s in seq))
results.append(run("F long turn -> nod", mic, np.zeros(len(mic)), lambda ev: (
    len(kinds(ev, "backchannel")) >= 1 and len(kinds(ev, "utterance")) == 1,
    f"nods at {[e['t'] for e in kinds(ev, 'backchannel')]}")))

# G: a question with a fan and a distant TV in the room
mic = mix(fan(int(8 * SR), 0.004), np.concatenate([sil(1.0), tv]), np.concatenate([sil(1.5), you * 0.8]))
results.append(run("G question with fan + TV", mic, np.zeros(len(mic)), lambda ev: (
    any("sleep" in e["text"].lower() for e in kinds(ev, "utterance")),
    f"heard: {[e['text'] for e in kinds(ev, 'utterance')]}")))

# H: Hindi question
hq = say("मुझे अच्छी नींद के लिए क्या करना चाहिए?", "hf_beta", lang="hi")
mic = mix(np.concatenate([sil(0.8), hq]), rng.normal(0, 2e-4, int(0.8 * SR) + len(hq)))
results.append(run("H Hindi question", mic, np.zeros(len(mic)), lambda ev: (
    len(kinds(ev, "utterance")) == 1 and kinds(ev, "utterance")[0]["lang"] == "hi",
    f"heard: {[(e['lang'], e['text']) for e in kinds(ev, 'utterance')]}")))

# I (UAV-034): a short turn (<= the hold window) is read ONCE - the pause check's full reading is reused as the final
# text when nothing but silence followed it (it used to be read twice: check + final)
_calls = []


class _Count:
    def __init__(self, t):
        self.t = t

    def __call__(self, audio, quick=False):
        _calls.append(quick)
        return self.t(audio, quick=quick)

    def __getattr__(self, k):
        return getattr(self.t, k)


_real = TRANS
TRANS = _Count(_real)
sq = say("Please book a doctor appointment.", "am_michael")
mic = mix(np.concatenate([sil(0.8), sq]), rng.normal(0, 2e-4, int(0.8 * SR) + len(sq)))
results.append(run("I short question read once", mic, np.zeros(len(mic)), lambda ev: (
    len(kinds(ev, "utterance")) == 1 and "appointment" in kinds(ev, "utterance")[0]["text"].lower() and len(_calls) == 1,
    f"heard: {[e['text'] for e in kinds(ev, 'utterance')]}, transcription passes: {len(_calls)}")))
TRANS = _real

print(f"\n{sum(results)}/{len(results)} passed")
