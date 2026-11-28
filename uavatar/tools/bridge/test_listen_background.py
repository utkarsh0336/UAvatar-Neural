"""Background-transcription mode of the Listener (live microphone setting), with a stand-in transcriber, so it also
runs where Whisper cannot load. Checks: Whisper never runs on the capture thread; the hold-word check transcribes
only the end of the turn (<= 3 s); a pause after "and" still gives ONE turn; a monologue is handed over at ~30 s.
Usage: python test_listen_background.py   (exit code 1 on failure)"""
import os
import sys
import threading
import time

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

SR, FRAME = listen.SR, listen.FRAME
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))


def say(text):
    s, sr = K.create(text, voice="am_michael", lang="en-us", speed=1.0)
    return np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s).astype(np.float64)


calls = []


def fake_transcribe(audio, quick=False):
    calls.append({"quick": quick, "sec": len(audio) / SR, "thread": threading.current_thread().name})
    time.sleep(0.05)                                     # a little work, like Whisper
    # like Whisper: what it reads is what was said - the first part (up to "and", ~2.4 s) or the whole question
    part = quick or len(audio) / SR < 3.5
    return ("Can you tell me about vaccines and" if part else "Can you tell me about vaccines and how they work?",
            "en", 0.9)


def run(audio, speed=4.0):
    L = listen.Listener(fake_transcribe, background=True)
    events = []
    rng = np.random.default_rng(3)
    t0 = time.time()
    for k, i in enumerate(range(0, len(audio) - FRAME, FRAME)):
        L.feed(audio[i:i + FRAME] + rng.normal(0, 1e-4, FRAME), np.zeros(FRAME))
        while not L.events.empty():
            events.append(L.events.get())
        target = t0 + (k + 1) * FRAME / SR / speed
        if time.time() < target:
            time.sleep(max(0.0, target - time.time()))     # (review 46: the clock may pass target in between)
    L.wait_idle()
    time.sleep(0.3)
    while not L.events.empty():
        events.append(L.events.get())
    return events


fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if detail else ""))


main = threading.current_thread().name
a = np.concatenate([np.zeros(SR // 2), say("Can you tell me about vaccines and"), np.zeros(int(1.0 * SR)),
                    say("how they work?"), np.zeros(3 * SR)])
ev = run(a)
utt = [e for e in ev if e["kind"] == "utterance"]
check("pause after 'and' -> one turn", len(utt) == 1, [e["kind"] for e in ev])
check("Whisper never on the capture thread", calls and all(c["thread"] != main for c in calls),
      {c["thread"] for c in calls})
q = [c["sec"] for c in calls if c["quick"]]
check("hold-word check transcribes only the end of the turn (<= 3 s) - or the turn is read whole at the pause "
      "(owner 2026-11-19), and that reading is the check", max(q, default=0) <= 3.01 and len(utt) == 1 and
      utt[0]["text"] == "Can you tell me about vaccines and how they work?", (q, [c["sec"] for c in calls]))

calls.clear()
sentence = say("I have been feeling tired for a few weeks now, and I also sleep badly most nights")
long = np.concatenate([np.zeros(SR // 2)] + [sentence] * 12 + [np.zeros(2 * SR)])
ev = run(long, speed=6.0)
utt = [e for e in ev if e["kind"] == "utterance"]
first = utt[0]["seconds"] if utt else None
check("a monologue is handed over after 30 s, at a pause (not mid-word, <= 40 s)",
      utt and first is not None and 30.0 <= first <= 40.0,
      f"{len(long) / SR:.0f} s of speech -> turns of {[u['seconds'] for u in utt]} s")
starts = [e for e in ev if e["kind"] == "speech_start"]
check("speech after the split is a continuation, not an interruption",
      len(starts) >= 2 and starts[1].get("continuation") is True and not starts[1].get("barge_in")
      and len(utt) >= 2 and utt[1].get("continuation") is True,
      [(e.get("continuation"), e.get("barge_in")) for e in starts])
check("the first part of a split turn is marked split (the app holds it)",
      len(utt) >= 2 and utt[0].get("split") is True,
      [(u.get("split"), u.get("continuation"), u["seconds"]) for u in utt])

# ~40 s: one split at ~30 s, then a short last part that ends at the person's real pause (not split)
calls.clear()
ev = run(np.concatenate([np.zeros(SR // 2)] + [sentence] * 8 + [np.zeros(3 * SR)]), speed=6.0)
utt = [e for e in ev if e["kind"] == "utterance"]
check("~40 s turn: first part split (held by the app), last part not split (the person stopped)",
      len(utt) == 2 and utt[0].get("split") is True and utt[1].get("split") is False
      and utt[1].get("continuation") is True,
      [(u.get("split"), u.get("continuation"), u["seconds"]) for u in utt])
# every end (utterance / noise) names the turn its speech_start opened: the app pairs them by id
st_ids = [e.get("turn") for e in ev if e["kind"] == "speech_start"]
end_ids = [e.get("turn") for e in ev if e["kind"] in ("utterance", "noise")]
check("speech_start and its utterance carry the same turn id", st_ids and st_ids == end_ids and None not in st_ids,
      (st_ids, end_ids))
se_ids = [e.get("turn") for e in ev if e["kind"] == "speech_end"]
se_split = [e.get("split") for e in ev if e["kind"] == "speech_end"]
check("each turn also reports when the person STOPPED speaking (speech_end, same id, split flag)",
      se_ids == st_ids and se_split == [u.get("split") for u in ev if u["kind"] == "utterance"], (se_ids, se_split))


# a slow transcriber (busy with part 1 while the AI runs): the short LAST part must not come out marked "split"
def slow_transcribe(audio, quick=False):
    if not quick:
        time.sleep(7.0)                                  # ~42 s of audio at speed 6
    return ("words", "en", 0.9)


real_fake = fake_transcribe
fake_transcribe = slow_transcribe                        # run() builds its Listener with fake_transcribe
ev = run(np.concatenate([np.zeros(SR // 2)] + [sentence] * 8 + [np.zeros(45 * SR)]), speed=6.0)
fake_transcribe = real_fake
utt = [e for e in ev if e["kind"] == "utterance"]
check("slow transcriber: the person stopped -> last part not marked split (no extra wait in the app)",
      len(utt) == 2 and utt[0].get("split") is True and utt[1].get("split") is False,
      [(u.get("split"), u["seconds"]) for u in utt])

# (5) the end-of-turn check is not stuck behind a long transcription: a short question asked while Whisper is still
# writing out the previous turn ends after the normal pause (at most the hold pause), not seconds later
ends = []
real_finish = listen.Listener._finish


def _spy_finish(self, split=False):
    ends.append(round(self.silence, 2))
    return real_finish(self, split)


def busy_transcribe(audio, quick=False):
    if not quick:
        time.sleep(6.0)                                  # the previous turn's text takes long (busy CPU)
    return ("What is a fever", "en", 0.9)


listen.Listener._finish = _spy_finish
real_fake = fake_transcribe
fake_transcribe = busy_transcribe
q = say("What is a fever?")
ev = run(np.concatenate([np.zeros(SR // 2), q, np.zeros(int(1.5 * SR)), q, np.zeros(10 * SR)]), speed=1.0)
fake_transcribe = real_fake
listen.Listener._finish = real_finish
check("a turn ends after the normal pause even while the previous one is still being transcribed",
      len(ends) == 2 and ends[1] <= 1.6 + 0.25, f"silence at the end of each turn: {ends} s")

# (9) a failure while handing over a result does not stop the worker (later turns are still heard) and wait_idle
# does not hang on it
n_final = []


def flaky_transcribe(audio, quick=False):
    if quick:
        return ("What is a fever", "en", 0.9)
    n_final.append(1)
    return ("What is a fever?", "en", None if len(n_final) == 1 else 0.9)   # None: the hand-over fails


real_fake = fake_transcribe
fake_transcribe = flaky_transcribe
t0 = time.time()
ev = run(np.concatenate([np.zeros(SR // 2), q, np.zeros(2 * SR), q, np.zeros(3 * SR)]), speed=4.0)
fake_transcribe = real_fake
utt = [e for e in ev if e["kind"] == "utterance"]
check("after a failed hand-over the next turn is still heard, and waiting does not hang",
      len(utt) == 1 and time.time() - t0 < 20, (len(utt), round(time.time() - t0, 1)))


# (review 10 #5) events carry when the audio was CAPTURED, not when it was processed: a listener 10 s behind still
# reports the true moment the person stopped (Stop is judged by it)
L5 = listen.Listener(lambda a, quick=False: ("What is a fever", "en", 0.9), background=True)
q5 = np.concatenate([np.zeros(SR // 2), say("What is a fever?"), np.zeros(3 * SR)])
base = time.time() - 10.0                                 # the audio was captured 10 s ago (backlog)
speech_end_s = (SR // 2 + len(say("What is a fever?"))) / SR
for k, i in enumerate(range(0, len(q5) - FRAME, FRAME)):
    cap = base + (i + FRAME) / SR
    try:
        L5.feed(q5[i:i + FRAME] + 1e-4, np.zeros(FRAME), captured_at=cap)
    except TypeError:                                     # a listener without capture times
        L5.feed(q5[i:i + FRAME] + 1e-4, np.zeros(FRAME))
ends = []
while not L5.events.empty():
    e = L5.events.get()
    if e["kind"] == "speech_end":
        ends.append(e)
L5.stop()
stopped = (ends[0]["at"] - ends[0]["silence"]) if ends else None
check("speech_end 'at' is the capture time: when the person stopped is right even when processing is 10 s behind",
      stopped is not None and abs(stopped - (base + speech_end_s)) < 0.4,
      f"stopped (bridge clock) - true: {round(stopped - (base + speech_end_s), 2) if stopped else None} s")

# (review 11 #5 / QA) the live microphone's capture times follow real time: a sound card that drops a block now and
# then (or runs at a slightly different rate) must not shift every later time
import types  # noqa: E402
FR_S = FRAME / SR


class _Rec:
    def __init__(self, loopback=False):
        self.calls = 0
        self.loopback = loopback

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        self.calls += 1
        if not self.loopback:                     # the microphone paces the loop (real time); the loopback is ready
            time.sleep(FR_S * (2 if self.calls % 12 == 0 else 1))     # every 12th block: one block was dropped
        return np.zeros((numframes, 1), np.float32)


class _Dev:
    def __init__(self, loopback=False):
        self.name = "fake"
        self.loopback = loopback

    def recorder(self, **k):
        return _Rec(self.loopback)


fake_sc = types.ModuleType("soundcard")
fake_sc.default_microphone = lambda: _Dev()
fake_sc.default_speaker = lambda: _Dev()
fake_sc.get_microphone = lambda *a, **k: _Dev(loopback=True)
real_sc = sys.modules.get("soundcard")
sys.modules["soundcard"] = fake_sc
drift = []


class _Sink:
    def feed(self, m, r, captured_at=None):
        drift.append(time.time() - captured_at)


li5 = listen.LiveInput(_Sink())
li5.running = True
th5 = threading.Thread(target=li5._run, daemon=True)
th5.start()
time.sleep(8.0)
li5.running = False
th5.join(2)
if real_sc is not None:
    sys.modules["soundcard"] = real_sc
else:
    sys.modules.pop("soundcard", None)
late = drift[len(drift) // 2:]
check("live microphone: capture times stay close to real time (< 0.06 s) despite dropped blocks",
      late and max(abs(d) for d in late) < 0.06, f"{len(drift)} frames, error at the end {round(drift[-1], 3) if drift else None} s")

# a microphone soundcard cannot open (the Logitech C270 reports a plain PCM format; soundcard asserts on it, with an
# EMPTY message) and no speaker loopback: the microphone is read through sounddevice instead, the echo reference is
# silence - "Mic: listening", not "Mic: error" / "no microphone"


class _BadDev(_Dev):
    def recorder(self, **k):
        raise AssertionError()


class _FakeStream:
    def __init__(self, **k):
        self.k = k

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def read(self, n):
        time.sleep(FR_S)
        return np.full((n, 1), 0.01, np.float32), False


fake_sc2 = types.ModuleType("soundcard")
fake_sc2.default_microphone = lambda: _BadDev()
fake_sc2.default_speaker = lambda: _BadDev()
fake_sc2.get_microphone = lambda *a, **k: _BadDev(loopback=True)
fake_sd = types.ModuleType("sounddevice")
fake_sd.InputStream = _FakeStream
fake_sd.query_devices = lambda kind=None: {"name": "fake input"}
saved = {m: sys.modules.get(m) for m in ("soundcard", "sounddevice")}
sys.modules["soundcard"], sys.modules["sounddevice"] = fake_sc2, fake_sd
got = []


class _Sink2:
    def feed(self, m, r, captured_at=None):
        got.append((float(m.mean()), float(abs(r).max())))

    def _emit(self, kind, **k):
        got.append((kind, k))


li6 = listen.LiveInput(_Sink2())
ok_avail = li6.available()
li6.running = True
th6 = threading.Thread(target=li6._run, daemon=True)
th6.start()
time.sleep(1.0)
li6.running = False
th6.join(2)
fake_sc2.default_microphone = lambda: None          # soundcard lists no microphone, sounddevice does
li7 = listen.LiveInput(None)
ok_avail2 = li7.available()
for m, v in saved.items():
    if v is not None:
        sys.modules[m] = v
    else:
        sys.modules.pop(m, None)
frames = [g for g in got if isinstance(g[0], float)]
check("a microphone soundcard cannot open (C270) is read through sounddevice; no loopback -> silent echo reference",
      ok_avail and ok_avail2 and len(frames) > 10 and all(abs(m - 0.01) < 1e-6 and r == 0 for m, r in frames)
      and not any(g[0] == "error" for g in got) and li6.error is None and "AssertionError" in (li6.fallback or ""),
      (ok_avail, ok_avail2, len(frames), [g for g in got if not isinstance(g[0], float)], li6.error, li6.fallback))
check("a speaker exists but its loopback cannot be opened: the 'no echo cancellation - use headphones' warning is set "
      "(review 25: Nancy could hear herself)", li6.no_echo_ref == listen.NO_ECHO_NOTE and "headphones" in li6.no_echo_ref,
      li6.no_echo_ref)

# the C270 through sounddevice: opened at its own 48 kHz (WASAPI) and filtered down to 16 kHz here - speech (1 kHz)
# comes through whole and smooth across blocks, a 10 kHz tone does NOT fold into the speech band (6 kHz), which is what
# garbled the C270's speech when Windows converted it


class _ToneStream:
    def __init__(self, samplerate=None, channels=1, blocksize=None, device=None, **k):
        self.rate, self.ch, self.device, self.pos = samplerate, channels, device, 0
        opened.append((device, samplerate, channels))

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def read(self, n):
        t = (self.pos + np.arange(n)) / self.rate
        self.pos += n
        x = 0.5 * np.sin(2 * np.pi * 1000 * t) + 0.5 * np.sin(2 * np.pi * 10000 * t)
        return np.repeat(x[:, None], self.ch, axis=1).astype(np.float32), False


opened = []
fake_sd2 = types.ModuleType("sounddevice")
fake_sd2.InputStream = _ToneStream
_devs = [{"name": "Microphone (Logi C270 HD WebCam", "hostapi": 0, "default_samplerate": 44100.0,
          "max_input_channels": 1},
         {"name": "Microphone (Logi C270 HD WebCam)", "hostapi": 1, "default_samplerate": 48000.0,
          "max_input_channels": 2}]
fake_sd2.query_devices = lambda kind=None: _devs[0] if kind == "input" else _devs
fake_sd2.query_hostapis = lambda i=None: [{"name": "MME"}, {"name": "Windows WASAPI"}]
saved_sd = sys.modules.get("sounddevice")
sys.modules["sounddevice"] = fake_sd2
try:
    with listen._SdRecorder() as rec:
        y = np.concatenate([rec.record(FRAME)[:, 0] for _ in range(40)])
finally:
    if saved_sd is not None:
        sys.modules["sounddevice"] = saved_sd
    else:
        sys.modules.pop("sounddevice", None)
z = y[len(y) // 4:]                                     # past the filter's start-up
Z = np.abs(np.fft.rfft(z * np.hanning(len(z)))) / (np.hanning(len(z)).sum() / 2)
f = np.fft.rfftfreq(len(z), 1 / SR)
a1k, a6k = Z[np.argmin(abs(f - 1000))], Z[(f > 5500) & (f < 6500)].max()
check("C270 via sounddevice: opened at its own 48 kHz (WASAPI); speech band kept (1 kHz ~0.5), a 10 kHz tone not "
      "folded into it (6 kHz < 0.005), 512 samples per block",
      opened and opened[0] == (1, 48000, 2) and len(y) == 40 * FRAME and 0.45 < a1k < 0.55 and a6k < 0.005,
      (opened, len(y), round(float(a1k), 3), round(float(a6k), 4)))

# review 25: a microphone whose own rate is 44.1 kHz (not a multiple of 16 kHz) is converted here too - never by the
# Windows conversion that garbled the C270
opened.clear()
_devs[1] = dict(_devs[1], default_samplerate=44100.0, max_input_channels=1)
sys.modules["sounddevice"] = fake_sd2
try:
    with listen._SdRecorder() as rec:
        y2 = np.concatenate([rec.record(FRAME)[:, 0] for _ in range(60)])
finally:
    if saved_sd is not None:
        sys.modules["sounddevice"] = saved_sd
    else:
        sys.modules.pop("sounddevice", None)
z2 = y2[len(y2) // 4:]
w2 = np.hanning(len(z2))
Z2 = np.abs(np.fft.rfft(z2 * w2)) / (w2.sum() / 2)
f2 = np.fft.rfftfreq(len(z2), 1 / SR)
b1k = Z2[np.argmin(abs(f2 - 1000))]
alias = Z2[(f2 > 1500) & (f2 < 7500)].max()               # 10 kHz at 44.1 kHz would fold to 6 kHz; nothing else
check("a 44.1 kHz microphone: opened at its own rate and converted here - speech band kept, nothing folded in",
      opened and opened[0] == (1, 44100, 1) and len(y2) == 60 * FRAME and 0.45 < b1k < 0.55 and alias < 0.01,
      (opened, len(y2), round(float(b1k), 3), round(float(alias), 4)))

# bridge_config "listening" -> "microphone": the chosen microphone (part of its name) is opened, not the Windows
# default; a name that is not there -> the default, and the bridge is told (mic_missing)
opened.clear()
_devs[:] = [{"name": "Microphone (Logi C270 HD WebCam", "hostapi": 0, "default_samplerate": 44100.0,
             "max_input_channels": 1},
            {"name": "Microphone (Logi C270 HD WebCam)", "hostapi": 1, "default_samplerate": 48000.0,
             "max_input_channels": 2},
            {"name": "Microphone (USB PnP Sound Device)", "hostapi": 1, "default_samplerate": 48000.0,
             "max_input_channels": 1}]
sys.modules["sounddevice"] = fake_sd2
try:
    with listen._SdRecorder("usb pnp") as r1:
        f1 = r1.found
    with listen._SdRecorder("") as r2:
        f2 = r2.found
    with listen._SdRecorder("Blue Yeti") as r3:
        f3 = r3.found
finally:
    if saved_sd is not None:
        sys.modules["sounddevice"] = saved_sd
    else:
        sys.modules.pop("sounddevice", None)
check("the chosen microphone ('usb pnp') is opened, '' opens the default's WASAPI device, a missing one the default",
      [o[0] for o in opened] == [2, 1, 1] and f1 and f2 and not f3, (opened, f1, f2, f3))


class _NamedDev(_Dev):
    def __init__(self, name):
        super().__init__()
        self.name = name


fake_sc3 = types.ModuleType("soundcard")
fake_sc3.default_microphone = lambda: _NamedDev("default")
fake_sc3.default_speaker = lambda: _Dev()
fake_sc3.get_microphone = lambda name, include_loopback=False: (
    _Dev(loopback=True) if include_loopback else
    _NamedDev("USB") if "usb" in name.lower() else (_ for _ in ()).throw(IndexError("no microphone " + name)))
picked = []
real_sc = sys.modules.get("soundcard")
sys.modules["soundcard"] = fake_sc3
for want in ("USB", "Blue Yeti"):
    li8 = listen.LiveInput(_Sink(), mic=want)
    orig = _NamedDev.recorder
    _NamedDev.recorder = lambda self, **k: (picked.append(self.name), _Rec())[1]
    li8.running = True
    th8 = threading.Thread(target=li8._run, daemon=True)
    th8.start()
    time.sleep(0.3)
    li8.running = False
    th8.join(2)
    _NamedDev.recorder = orig
    picked.append(li8.mic_missing)
if real_sc is not None:
    sys.modules["soundcard"] = real_sc
else:
    sys.modules.pop("soundcard", None)
check("live microphone: the chosen one ('USB') is used; a missing one -> the default, and mic_missing says so",
      picked[0] == "USB" and picked[1] is None and picked[2] == "default" and "not found" in (picked[3] or ""),
      picked)

# bridge_config "listening" -> "languages": Whisper only chooses among these (the C270's English was taken for
# Malayalam); [] = any language


class _Seg:
    text, avg_logprob, no_speech_prob = " hi", -0.2, 0.01


class _Info:
    language = "?"


class _FakeWhisper:
    def __init__(self):
        self.asked = []

    def detect_language(self, audio):
        return "ml", 0.5, [("ml", 0.5), ("hi", 0.3), ("en", 0.2)]

    def transcribe(self, audio, language=None, **k):
        self.asked.append(language)
        return [_Seg()], _Info()


langs = []
for allowed in (["en", "hi"], ["en"], []):
    tr = listen.Transcriber.__new__(listen.Transcriber)
    tr.languages, tr.m = allowed, _FakeWhisper()
    tr(np.zeros(SR, np.float32))
    langs.append(tr.m.asked[0])
check("languages en/hi: Malayalam is never chosen (the likeliest allowed one, hi); en only -> en; [] -> Whisper decides",
      langs == ["hi", "en", None], langs)

# review 27: a chosen microphone that exists only under MME (no WASAPI twin) is opened - at its own rate, converted
# here - not replaced by the default with a wrong "not found"
opened.clear()
_devs.append({"name": "Headset Microphone (Jabra)", "hostapi": 0, "default_samplerate": 44100.0,
              "max_input_channels": 1})
sys.modules["sounddevice"] = fake_sd2
try:
    with listen._SdRecorder("jabra") as r4:
        f4, rate4 = r4.found, r4.rate
finally:
    if saved_sd is not None:
        sys.modules["sounddevice"] = saved_sd
    else:
        sys.modules.pop("sounddevice", None)
check("a chosen microphone only under MME: that one is opened at its own 44.1 kHz and counts as found",
      opened == [(3, 44100, 1)] and f4 and rate4 == 44100, (opened, f4, rate4))

# QA 43: without an echo reference the listener tries the speaker again; once its sound can be captured (headphones
# plugged in mid-session) echo cancellation is back and the warning clears
plug = {"in": False}


class _LoopDev(_Dev):
    def recorder(self, **k):
        if not plug["in"]:
            raise AssertionError()
        return _Rec(loopback=True)


fake_sc4 = types.ModuleType("soundcard")
fake_sc4.default_microphone = lambda: _Dev()
fake_sc4.default_speaker = lambda: _Dev()
fake_sc4.get_microphone = lambda *a, **k: _LoopDev(loopback=True)
saved4 = sys.modules.get("soundcard")
sys.modules["soundcard"] = fake_sc4
_retry = listen.RETRY_LOOPBACK_FRAMES
listen.RETRY_LOOPBACK_FRAMES = 5
li9 = listen.LiveInput(_Sink())
li9.running = True
th9 = threading.Thread(target=li9._run, daemon=True)
th9.start()
time.sleep(0.5)
warned = li9.no_echo_ref
plug["in"] = True                                     # headphones plugged in
time.sleep(0.6)
cleared = li9.no_echo_ref
li9.running = False
th9.join(2)
listen.RETRY_LOOPBACK_FRAMES = _retry
if saved4 is not None:
    sys.modules["soundcard"] = saved4
else:
    sys.modules.pop("soundcard", None)
check("no echo reference -> the warning; the speaker's sound can be captured again -> it clears (retried while it "
      "applies)", warned == listen.NO_ECHO_NOTE and cleared is None, (warned, cleared))

# review 44: no speaker at all at Start, one plugged in later - capturable -> echo cancellation (measured afresh);
# not capturable -> the warning
world = {"speaker": False, "capturable": False}


class _Spk(_Dev):
    pass


class _LoopDev2(_Dev):
    def recorder(self, **k):
        if not (world["speaker"] and world["capturable"]):
            raise AssertionError()
        return _Rec(loopback=True)


class _RealignSink(_Sink):
    realigned = 0

    def realign(self):
        _RealignSink.realigned += 1


def _run_world(capturable_later):
    world.update(speaker=False, capturable=False)
    _RealignSink.realigned = 0
    fake = types.ModuleType("soundcard")
    fake.default_microphone = lambda: _Dev()
    fake.default_speaker = lambda: _Spk() if world["speaker"] else None
    fake.get_microphone = lambda *a, **k: _LoopDev2(loopback=True)
    saved = sys.modules.get("soundcard")
    sys.modules["soundcard"] = fake
    retry = listen.RETRY_LOOPBACK_FRAMES
    listen.RETRY_LOOPBACK_FRAMES = 5
    li = listen.LiveInput(_RealignSink())
    li.running = True
    th = threading.Thread(target=li._run, daemon=True)
    th.start()
    time.sleep(0.5)
    at_start = li.no_echo_ref
    world.update(speaker=True, capturable=capturable_later)     # a speaker is plugged in
    time.sleep(0.6)
    later = li.no_echo_ref
    li.running = False
    th.join(2)
    listen.RETRY_LOOPBACK_FRAMES = retry
    if saved is not None:
        sys.modules["soundcard"] = saved
    else:
        sys.modules.pop("soundcard", None)
    return at_start, later, _RealignSink.realigned


ok_start, ok_later, ok_realigned = _run_world(True)
bad_start, bad_later, _ = _run_world(False)
lst = listen.Listener(lambda a, quick=False: ("", "en", 0.0))
lst._locked, lst._applied = True, 999
lst.realign()
check("no speaker at Start: a speaker plugged in later gets echo cancellation (delay measured afresh) - or the "
      "warning when its sound cannot be captured",
      ok_start is None and ok_later is None and ok_realigned >= 1 and bad_start is None and
      bad_later == listen.NO_ECHO_NOTE and not lst._locked and lst._applied == 0 and not lst.delay.confident,
      (ok_start, ok_later, ok_realigned, bad_start, bad_later))

# Bluetooth headset (2026-11-17): mic and sound are one headset -> its music side is never captured (that switched it
# out of call mode: lost audio, a silent mic, her voice muted); a webcam mic + headset speaker still captures the speaker
loop_opened = []


class _NamedMic(_Dev):
    def __init__(self, name):
        super().__init__()
        self.name = name


def _bt_world(mic_name):
    loop_opened.clear()
    fake = types.ModuleType("soundcard")
    fake.default_microphone = lambda: _NamedMic(mic_name)
    fake.get_microphone = lambda name, include_loopback=False: (
        loop_opened.append(name) or _Dev(loopback=True)) if include_loopback else _NamedMic(name)
    spk = _Dev()
    spk.name = "Headphones (Rockerz 558)"
    fake.default_speaker = lambda: spk
    saved = sys.modules.get("soundcard")
    sys.modules["soundcard"] = fake
    li = listen.LiveInput(_Sink())
    li.running = True
    th = threading.Thread(target=li._run, daemon=True)
    th.start()
    time.sleep(0.4)
    li.running = False
    th.join(2)
    if saved is not None:
        sys.modules["soundcard"] = saved
    else:
        sys.modules.pop("soundcard", None)
    return li.headset, list(loop_opened), li.no_echo_ref


hs = _bt_world("Headset (Rockerz 558)")
cam = _bt_world("Microphone (Logi C270 HD WebCam)")
check("one Bluetooth headset for mic and sound: its music side is never captured, no warning; a webcam mic with a "
      "headset speaker still captures the speaker",
      hs == (True, [], None) and cam[0] is False and cam[1] == ["Headphones (Rockerz 558)"] and cam[2] is None
      and listen.same_device("Headset (Rockerz 558 Hands-Free)", "Headphones (Rockerz 558)")
      and not listen.same_device("Microphone (Logi C270 HD WebCam)", "Headphones (Rockerz 558)"), (hs, cam))

import io  # noqa: E402
import warnings  # noqa: E402
listen.gaps_taken()
buf = io.StringIO()
_err = sys.stderr
sys.stderr = buf
try:
    for _ in range(5):
        warnings.warn("data discontinuity in recording", RuntimeWarning)
    warnings.warn("something else", UserWarning)
finally:
    sys.stderr = _err
gaps = listen.gaps_taken()
check("lost-audio warnings are counted, not printed one by one; other warnings still show",
      gaps == 5 and "discontinuity" not in buf.getvalue() and "something else" in buf.getvalue(), (gaps, buf.getvalue()))

# owner 2026-11-17: the microphone is chosen automatically - a connected headset first; a silent / unplugged one is
# replaced by another by itself; a headset connected later is switched to
devs = {"list": ["Microphone (Logi C270 HD WebCam)", "Headset (Rockerz 558)"], "silent": set()}


class _AutoRec:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        time.sleep(FR_S)
        v = 0.0 if self.name in devs["silent"] else 0.01
        return np.full((numframes, 1), v, np.float32)


class _AutoMic:
    def __init__(self, name):
        self.name = name

    def recorder(self, **k):
        return _AutoRec(self.name)


auto = types.ModuleType("soundcard")
auto.all_microphones = lambda: [_AutoMic(n) for n in devs["list"]]
auto.default_microphone = lambda: _AutoMic("Microphone (Logi C270 HD WebCam)")
auto.get_microphone = lambda name, include_loopback=False: (
    (_ for _ in ()).throw(RuntimeError("no loopback in this test")) if include_loopback else
    _AutoMic(next(n for n in devs["list"] if name.lower() in n.lower())))
_spk = _Dev()
_spk.name = "Headphones (Rockerz 558)"
auto.default_speaker = lambda: _spk
saved5 = sys.modules.get("soundcard")
sys.modules["soundcard"] = auto
_k = (listen.SILENT_SECONDS, listen.DEVICE_CHECK_FRAMES)
listen.SILENT_SECONDS, listen.DEVICE_CHECK_FRAMES = 0.5, 5
used = []


class _UseSink(_Sink):
    def feed(self, m, r, captured_at=None):
        used.append(li10.device)


li10 = listen.LiveInput(_UseSink())
li10.running = True
th10 = threading.Thread(target=li10._run, daemon=True)
th10.start()
time.sleep(0.4)
first = li10.device                                    # headset + webcam: the headset (closest to the mouth)
devs["silent"].add("Headset (Rockerz 558)")            # the headset gets stuck: only silence
time.sleep(1.2)
after_silent = li10.device
devs["silent"].clear()
devs["list"] = ["Microphone (Logi C270 HD WebCam)"]   # headset switched off
time.sleep(0.6)
unplugged = li10.device
devs["list"] = ["Microphone (Logi C270 HD WebCam)", "Headset (Rockerz 558)"]   # switched on again
time.sleep(0.8)
replugged = li10.device
li10.running = False
th10.join(2)
notes = li10.take_notes()
pref = listen.LiveInput(None, mic="C270")
pref._sc = auto
chosen = pref._prefer(devs["list"])[0]
listen.SILENT_SECONDS, listen.DEVICE_CHECK_FRAMES = _k
if saved5 is not None:
    sys.modules["soundcard"] = saved5
else:
    sys.modules.pop("soundcard", None)
check("automatic microphone: the headset first; a silent headset -> the webcam by itself; unplugged -> the webcam; "
      "connected again -> the headset; a configured name wins",
      first == "Headset (Rockerz 558)" and after_silent == "Microphone (Logi C270 HD WebCam)" and
      unplugged == "Microphone (Logi C270 HD WebCam)" and replugged == "Headset (Rockerz 558)" and
      any("sends only silence" in n for n in notes) and chosen == "Microphone (Logi C270 HD WebCam)" and li10.error is None,
      (first, after_silent, unplugged, replugged, notes, chosen, li10.error))

# owner 2026-11-17 "my voice should get captured properly" (measured on the owner's recording: English word errors
# 44% -> 8%, invented turns 4 -> 1): phantom filter, gain, word list per language, other-language retry, split at pauses
ph = [("Thank you.", 0.35), ("Thank you so much.", 0.19), ("We will see you guys in the next video.", 0.4),
      ("I want to get down there.", 0.29), ("I'm going to get out of here.", 0.17),
      ("मैं बारे वेख्री साँँचनी कि माँ पूछना, नींद चाँचनी साँचनी क्यो वेख्राचनी गो।", 0.14)]
# (the word list echoed back - "Hello Nancy. Paracetamol, iron, tablets." - cannot happen since 2026-11-19: no list)
real = [("Thank you.", 0.9), ("Please remind me 30 minutes to take my tablets.", 0.48),
        ("How much paracetamol can I take in one day?", 0.96), ("Hi", 0.6)]
bad = [t for t, c in ph if not listen.phantom(t, c)] + [t for t, c in real if listen.phantom(t, c)]
check("Whisper's inventions from background sound are noise; real speech (also a clear 'Thank you') is kept", bad == [], bad)

quiet = (0.02 * np.sin(np.arange(SR) / 5)).astype(np.float32)
lv_up = listen.Transcriber.level(quiet)
silence = np.full(SR, 1e-4, np.float32)
check("automatic gain: quiet speech raised to ~0.5 peak (at most 20x); near-silence is left alone",
      0.38 < float(np.abs(lv_up).max()) < 0.6 and np.array_equal(listen.Transcriber.level(silence), silence))

tone = lambda sec: (0.3 * np.sin(np.arange(int(sec * SR)) / 3)).astype(np.float32)     # noqa: E731
gap = lambda sec: np.full(int(sec * SR), 1e-4, np.float32)                               # noqa: E731
parts = listen.Transcriber.split_at_pauses(np.concatenate([tone(2.0), gap(0.6), tone(2.5), gap(0.1), tone(0.5)]))
check("a turn splits at its own pause (0.6 s), not at a short breath (0.1 s)", len(parts) == 2, [len(x) / SR for x in parts])
tail = listen.Transcriber.split_at_pauses(np.concatenate([tone(2.0), gap(0.6), tone(2.0), gap(0.6), tone(0.4)]))
check("a too-short last piece joins the one before (no crash), nothing is lost",
      len(tail) == 2 and sum(len(x) for x in tail) == int(2.0 * SR) * 2 + int(0.6 * SR) * 2 + int(0.4 * SR),
      [len(x) / SR for x in tail])


class _W:
    """Whisper stand-in: Hindi detected first; Hindi decoding is unsure, English sure; parts are clear."""
    def __init__(self):
        self.calls = []

    def detect_language(self, audio):
        return "hi", 0.6, [("hi", 0.6), ("en", 0.4)]

    def transcribe(self, audio, language=None, initial_prompt=None, **k):
        self.calls.append((language, initial_prompt))
        conf_lp = {"hi": -0.85, "en": -0.3}[language]          # Hindi unsure (0.39), English sure
        seg = types.SimpleNamespace(text=" en text" if language == "en" else " हिंदी", avg_logprob=conf_lp,
                                    no_speech_prob=0.0)
        return [seg], types.SimpleNamespace(language=language)


trw = listen.Transcriber.__new__(listen.Transcriber)
trw.languages, trw.m = ["en", "hi"], _W()
trw.use_split = False
text, lang, conf = trw(np.concatenate([tone(1.5)]))
langs_tried = [c[0] for c in trw.m.calls]
prompt_ok = all(pr is None for lg, pr in trw.m.calls)        # owner 2026-11-19: no expected words at all
check("an unsure Hindi reading is retried in English and the surer one wins; Whisper is given no expected words",
      text == "en text" and lang == "en" and langs_tried == ["hi", "en"] and prompt_ok, (text, langs_tried, trw.m.calls))

# owner's live test 2026-11-17 (8-60 s from a sentence to its text; Nancy heard herself through the headset)


class _W2:
    """Whisper stand-in: counts language detections and decodings; confidences per language set by the test."""
    def __init__(self, conf=None, fail=False):
        self.det, self.dec, self.conf, self.fail = 0, [], conf or {"en": -0.2, "hi": -0.2}, fail

    def detect_language(self, audio):
        self.det += 1
        return "hi", 0.6, [("hi", 0.6), ("en", 0.4)]

    def transcribe(self, audio, language=None, **k):
        if self.fail:
            raise RuntimeError("CUDA out of memory")
        self.dec.append((language, k.get("temperature"), k.get("max_new_tokens")))
        return ([types.SimpleNamespace(text=" words", avg_logprob=self.conf[language], no_speech_prob=0.0)],
                types.SimpleNamespace(language=language))


def _tr(m, device="cpu"):
    t = listen.Transcriber.__new__(listen.Transcriber)
    t.languages, t.m, t.device, t.threads, t.cpu_model, t.notes, t.ratios = ["en", "hi"], m, device, 4, "small", [], []
    return t


class _Det:
    """the small CPU detector stand-in"""
    def __init__(self, lang):
        self.lang, self.n = lang, 0

    def detect_language(self, audio):
        self.n += 1
        return self.lang, 0.9, [(self.lang, 0.9), ("en" if self.lang == "hi" else "hi", 0.1)]


t1 = _tr(_W2(), device="cuda")
det1 = _Det("en")
t1._detector = lambda: det1
t1.last_lang = "en"
t1(tone(2.0))
t1(tone(2.0))
t1(tone(2.0), quick=True)
d1 = (t1.m.det, [x[0] for x in t1.m.dec], det1.n, t1.m.dec[0][1], t1.m.dec[0][2])
check("graphics card: the main model never detects the language - it reads in the last clear language while a small "
      "CPU model detects it alongside (not for the quick pause check); one bounded decoding",
      d1[0] == 0 and d1[1] == ["en", "en", "en"] and d1[2] == 2 and d1[3] == 0.0 and d1[4] == int(20 + 15 * 2.0), d1)
t2 = _tr(_W2(), device="cuda")
det2 = _Det("hi")                                    # the person switched to Hindi (the English reading would TRANSLATE)
t2._detector = lambda: det2
t2.last_lang = "en"
t2(tone(2.0))
check("a confident detection of another language wins even over a confident first reading (Whisper translates "
      "Hindi when told English); the conversation's language follows",
      [x[0] for x in t2.m.dec] == ["en", "hi"] and t2.last_lang == "hi", (t2.m.dec, t2.last_lang))

t3 = _tr(_W2({"en": -2.0, "hi": -2.0}))             # near-certain noise (conf 0): no retry, no split
t3.last_lang = "en"
t3(np.concatenate([tone(2.0), gap(0.6), tone(2.0)]))
# (a language switch can read near 0 in the old language - so one re-detection + decoding stays; no retry, no split)
check("near-certain noise gets no retry / split (at most the re-detection: 2 decodings); looping text is noise at any "
      "confidence",
      len(t3.m.dec) <= 2 and listen.phantom("बारे में बारे में बारे में बारे में", 0.9) and
      not listen.phantom("very very very good", 0.9), (t3.m.dec,))

moved = []
t4 = _tr(_W2(fail=True), device="cuda")
t4._to_cpu = lambda why: (moved.append(why), setattr(t4, "device", "cpu"), setattr(t4, "m", _W2()))
r4 = t4(tone(2.0))
t5 = _tr(_W2(), device="cuda")
t5._to_cpu = lambda why: (moved.append(why), setattr(t5, "device", "cpu"))
_real_decode = listen.Transcriber._decode
_slow_saved = getattr(listen, "SLOW_PASS", 3.0)
listen.SLOW_PASS = 0.1                                 # (the real limit is 3 s per reading - scaled down for the test)
t5._decode = lambda a, l, q: (time.sleep(0.02), _real_decode(t5, a, l, q))[1]                # fast readings
for _ in range(5):
    t5(tone(1.0))
fast_kept = t5.device
t5._decode = lambda a, l, q: (time.sleep(0.3), _real_decode(t5, a, l, q))[1]                 # too slow
for _ in range(5):
    t5(tone(1.0))
listen.SLOW_PASS = _slow_saved
check("the graphics card failing -> Whisper on the CPU (the turn is still read); staying too slow -> the CPU; a fast "
      "card is kept", r4[0] == "words" and t4.device == "cpu" and fast_kept == "cuda" and t5.device == "cpu" and
      any("failed" in w for w in moved) and any("too busy" in w for w in moved), (r4, moved, fast_kept, t5.device))

# a headset: the mic is not listened to while Nancy speaks (her voice leaks from the earcups)
heard_levels = []


class _SpeakSink:
    speaking = False
    headset_mode = False

    def nancy_speaking(self):
        return _SpeakSink.speaking

    def feed(self, m, r, captured_at=None):
        heard_levels.append((_SpeakSink.speaking, float(np.abs(m).max())))

    def _emit(self, *a, **k):
        pass


hsfake = types.ModuleType("soundcard")
hsfake.default_microphone = lambda: _AutoMic("Headset (Rockerz 558)")
hsfake.all_microphones = lambda: [_AutoMic("Headset (Rockerz 558)")]
hsfake.get_microphone = lambda name, include_loopback=False: _AutoMic("Headset (Rockerz 558)")
_spk2 = _Dev()
_spk2.name = "Headphones (Rockerz 558)"
hsfake.default_speaker = lambda: _spk2
saved6 = sys.modules.get("soundcard")
sys.modules["soundcard"] = hsfake
li11 = listen.LiveInput(_SpeakSink())
li11.running = True
th11 = threading.Thread(target=li11._run, daemon=True)
th11.start()
time.sleep(0.3)
_SpeakSink.speaking = True
time.sleep(0.3)
_SpeakSink.speaking = False
time.sleep(0.3)
li11.running = False
th11.join(2)
if saved6 is not None:
    sys.modules["soundcard"] = saved6
else:
    sys.modules.pop("soundcard", None)
during = [lv for sp, lv in heard_levels if sp]
outside = [lv for sp, lv in heard_levels if not sp]
check("a headset: the mic is NOT muted while Nancy speaks (QA 46: nothing said over her may be lost) - the listener "
      "is put in headset mode and checks what it hears against her words",
      li11.headset and li11.listener.headset_mode is True and during and min(during) > 5e-3 and outside,
      (len(during), len(outside), li11.listener.headset_mode))

# QA 46 / review 46: a headset while Nancy speaks - what is heard is checked against HER words; nothing the person
# says over her is lost (her leaked voice is ignored, anything else is a barge-in that keeps the question)
HER = "Hmm, let me think. Low iron is a common cause of tiredness, so a blood test is a good idea."



def headset_run(audio, heard, speaking=True, background=True, quick_text=None, her=None):
    def tr(a, quick=False):
        return (quick_text if (quick and quick_text is not None) else heard, "en", 0.9)
    L = listen.Listener(tr, background=background, nancy_speaking=lambda: speaking)
    L.headset_mode = True
    L.nancy_text = lambda: her or HER
    events, rng, t0 = [], np.random.default_rng(5), time.time()
    for k, i in enumerate(range(0, len(audio) - FRAME, FRAME)):
        L.feed(audio[i:i + FRAME] + rng.normal(0, 1e-4, FRAME), np.zeros(FRAME))
        while not L.events.empty():
            events.append(L.events.get())
        target = t0 + (k + 1) * FRAME / SR / 4.0
        if time.time() < target:
            time.sleep(max(0.0, target - time.time()))
    if background:
        L.wait_idle()
        time.sleep(0.3)
    while not L.events.empty():
        events.append(L.events.get())
    return [(e["kind"], e.get("text"), e.get("barge_in"), e["t"]) for e in events]


pad = lambda x: np.concatenate([np.zeros(SR // 2), x, np.zeros(2 * SR)])     # noqa: E731
leak = headset_run(pad(say("Hmm, let me think. Low iron is a common cause of tiredness")),
                   "Hmm, let me think. Low iron is a common cause of tiredness.")
over = headset_run(pad(say("Stop, my chest really hurts, I need help now")), "Stop, my chest really hurts, I need help now.")
short = headset_run(pad(say("Help me")), "Help me.")
idle = headset_run(pad(say("What is a fever?")), "What is a fever?", speaking=False)
kinds = lambda ev: [k for k, *_ in ev]     # noqa: E731
start_t = next((t for k, _x, _b, t in over if k == "speech_start"), None)
end_t = next((t for k, _x, _b, t in over if k == "speech_end"), None)
check("headset, her own leaked words while she speaks: nothing is reported (no start, no text) - she is not cut off",
      leak == [], leak)
check("headset, the person talks over her: barge-in reported DURING the turn (she stops) and the question kept",
      kinds(over)[:1] == ["speech_start"] and over[0][2] is True and "utterance" in kinds(over)
      and start_t is not None and end_t is not None and start_t < end_t
      and any(x == "Stop, my chest really hurts, I need help now." for _k, x, _b, _t in over), over)
check("headset, a short 'Help me' over her (decided when it ends): reported with its text; not speaking: as before",
      kinds(short) == ["speech_start", "speech_end", "utterance"] and short[2][1] == "Help me." and
      kinds(idle)[0] == "speech_start" and idle[0][2] is False and "utterance" in kinds(idle), (short, idle))
import safety  # noqa: E402
said_over = [x for k, x, _b, _t in over if k == "utterance"]
check("an emergency said over her reaches the bridge as a question - and gets the safety message",
      said_over and safety.emergency_kind(said_over[0]) == "cardiac", said_over)
inline = headset_run(pad(say("Stop, my chest really hurts, I need help now")), "Stop, my chest really hurts, I need help "
                     "now.", background=False)
check("the same in the step-by-step (inline) listener", kinds(inline)[0] == "speech_start" and "utterance" in
      kinds(inline), inline)

# review 46: the noise filter never drops a cry for help
keep = [("Help! Help! Help! Help!", 0.9), ("बचाओ बचाओ बचाओ बचाओ", 0.9), ("No, no, no, no, stop it", 0.9),
        ("It hurts very very very very much", 0.9), ("I can't breathe", 0.28), ("My chest hurts, call an ambulance", 0.18),
        ("Help me", 0.25)]
gone = [t for t, c in keep if listen.phantom(t, c)]
check("cries for help, emergencies and one word repeated are never noise; Whisper's loops still are",
      gone == [] and listen.phantom("बारे में बारे में बारे में बारे में", 0.9) and listen.phantom("Thank you.", 0.3),
      gone)

# QA 47 / review 47: word PAIRS in order against THIS reply; never dropped on the first second; empty is never hers
PARA = ("Hmm, let me think. For an adult the usual dose of paracetamol is 500 mg to 1 g every 4 to 6 hours, and no "
        "more than 4 g in 24 hours. If you take other medicines or drink alcohol, it is safe to check with a "
        "pharmacist first. You can take it with food or milk every day if you need it.")
SLEEP = ("अच्छी नींद के लिए रोज़ एक ही समय पर सोइए, सोने से पहले फ़ोन मत देखिए और रात को चाय या कॉफ़ी कम कीजिए। अगर "
         "नींद की गोली लेनी हो तो पहले डॉक्टर से पूछिए।")
not_hers = [("What if I am taking it with other medicines?", PARA), ("Is it safe for me if I drink alcohol?", PARA),
            ("Is it safe to take it every day?", PARA), ("Can you say that again?", PARA),
            ("मुझे रात को नींद नहीं आती, क्या करूँ?", SLEEP), ("क्या मैं नींद की गोली ले सकती हूँ?", SLEEP),
            ("Can you", PARA), ("What about ibuprofen?", PARA), ("I have liver problems", PARA),
            ("No, I mean for a child", PARA), ("Is that per day", PARA), ("", PARA)]
hers = [("Hmm, let me think", PARA), ("For an adult the usual dose of paracetamol is", PARA),
        ("the usual dose of paracetamol is 500 mg", PARA), ("Hmm.", PARA)]
wrong = [t for t, h in not_hers if listen.is_echo(t, h)] + [t for t, h in hers if not listen.is_echo(t, h)]
check("her own leaked words are matched by word pairs in order; follow-up questions on her topic, short phrases and "
      "empty text are never taken for her voice", wrong == [], wrong)

THIS = PARA + " Is that a problem? Is there anything I can't help with? I can say that again right now."
q1 = headset_run(pad(say("Is that a good idea for my child?")), "Is that a good idea for my child?",
                 quick_text="Is that a", her=THIS, background=False)
q2 = headset_run(pad(say("I can't breathe properly right now")), "I can't breathe properly right now", quick_text="", background=False,
                 her=THIS)
q3 = headset_run(pad(say("Is there anything else I should eat for iron?")),
                 "Is there anything else I should eat for iron?", quick_text="Is there anything", her=THIS,
                 background=False)
got = [[x for k, x, _b, _t in q if k == "utterance"] for q in (q1, q2, q3)]
check("a question whose first second looks like her words (or is empty) is decided on its WHOLE text and reported - "
      "never dropped on the first second", got == [["Is that a good idea for my child?"],
                                                    ["I can't breathe properly right now"],
                                                    ["Is there anything else I should eat for iron?"]], (q1, q2, q3))

weak = ["It hurts so much", "It hurts very very very much", "My stomach hurts badly", "I feel very dizzy", "दर्द हो रहा है"]
dropped = [t for t in weak if listen.phantom(t, 0.15)]
check("weakly heard statements of pain or dizziness are never noise", dropped == [], dropped)

# review 48: a short follow-up that repeats part of her answer is kept - her words are taken from THE MOMENT the turn
# was heard (her leak is in time with her voice; a person repeating her says it later)
REPLY48 = ("For an adult the usual dose is 500 mg to 1 g every 4 to 6 hours, and no more than 4 g in a day. If you have "
           "liver problems, please ask your doctor first. Tiredness can have many causes, so a blood test is a good idea.")
NOW48 = "the usual dose is 500 mg to 1 g every 4 to 6 hours"          # what she is saying while the person speaks


def at_moment(start=None, end=None):
    return NOW48 if start is not None else REPLY48


def headset_run_t(audio, heard):
    def tr(a, quick=False):
        return (heard, "en", 0.9)
    L = listen.Listener(tr, background=False, nancy_speaking=lambda: True)
    L.headset_mode = True
    L.nancy_text = at_moment
    rng = np.random.default_rng(7)
    for i in range(0, len(audio) - FRAME, FRAME):
        L.feed(audio[i:i + FRAME] + rng.normal(0, 1e-4, FRAME), np.zeros(FRAME))
    out = []
    while not L.events.empty():
        e = L.events.get()
        out.append((e["kind"], e.get("text")))
    return out


repeats = {"I have liver problems.": "I have liver problems", "A blood test?": "A blood test",
           "No more than 4 g in a day?": "No more than 4 g in a day", "so a blood test is a good idea":
           "so a blood test is a good idea"}
kept = {t: [x for k, x in headset_run_t(pad(say(spoken)), t) if k == "utterance"] for t, spoken in repeats.items()}
leak48 = headset_run_t(pad(say("the usual dose is 500 mg to 1 g every 4 to 6 hours")),
                       "the usual dose is 500 mg to 1 g every 4 to 6 hours")
check("headset: the person repeating part of her answer is kept (her words are what she says AT THAT MOMENT); her "
      "leak at that moment is still dropped",
      all(kept[t] == [t] for t in repeats) and leak48 == [], (kept, leak48))
check("a question is her voice only when it matches what she said almost word for word (78% of the pairs: a "
      "statement would count as hers, the question is the person)",
      listen.echo_verdict("Is that no more than 4 g in a day?", REPLY48) == "person" and
      listen.echo_verdict("is that no more than 4 g in a day", REPLY48) == "hers")

# review 49: loudness - her leak from the earcups is faint, the wearer's voice is loud; an immediate repeat of her very
# words is the person when it is clearly louder than her learned leak level
SAME = "So a blood test is a good idea"


def loud_run(parts):
    """parts: [(audio, heard text)] fed one after another to ONE listener in headset mode while she speaks"""
    texts = iter([t for _a, t in parts])
    current = {"t": ""}

    def tr(a, quick=False):
        return (current["t"], "en", 0.9)
    L = listen.Listener(tr, background=False, nancy_speaking=lambda: True)
    L.headset_mode = True
    L.nancy_text = lambda *a: SAME
    rng = np.random.default_rng(9)
    out = []
    for audio, _t in parts:
        current["t"] = next(texts)
        for i in range(0, len(audio) - FRAME, FRAME):
            L.feed(audio[i:i + FRAME] + rng.normal(0, 1e-4, FRAME), np.zeros(FRAME))
        while not L.events.empty():
            e = L.events.get()
            out.append((current["t"], e["kind"]))
    return out, len(getattr(L, "_leak", ()))


voice_ = say("So a blood test is a good idea")
quiet = 0.14 * voice_ / np.abs(voice_).max()                # her leak from the earcups (loud enough to be a turn)
loud = 0.6 * voice_ / np.abs(voice_).max()                  # the wearer repeating her words straight away
ev, learned = loud_run([(pad(quiet), SAME), (pad(loud), SAME + "?"), (pad(quiet), SAME)])
reported = [t for t, k in ev if k == "utterance"]
check("loudness: her quiet leak is dropped (and its level learned); the wearer repeating her VERY words, clearly "
      "louder, is reported; her next quiet leak is dropped again",
      reported == [SAME + "?"] and learned >= listen.LEAK_MIN, (ev, learned))

# review 50: her leak level cannot drift up - the start of the person's turn and a turn wrongly judged hers are not
# learned; a new device forgets it; every headset decision is logged with its loudness margin


def leak_listener(parts):
    """parts: [(audio, heard text)] fed to ONE headset listener while she speaks (her words: SAME); returns it"""
    current = {"t": ""}

    def tr(a, quick=False):
        return (current["t"], "en", 0.9)
    L = listen.Listener(tr, background=False, nancy_speaking=lambda: True)
    L.headset_mode = True
    L.nancy_text = lambda *a: SAME
    rng = np.random.default_rng(11)
    for audio, text in parts:
        current["t"] = text
        for i in range(0, len(audio) - FRAME, FRAME):
            L.feed(audio[i:i + FRAME] + rng.normal(0, 1e-4, FRAME), np.zeros(FRAME))
    return L


def frame_pow(a):
    return float(np.mean(a ** 2))


q_pow = frame_pow(quiet[np.abs(quiet) > 0.2 * np.abs(quiet).max()])
L1 = leak_listener([(pad(loud), "I have liver problems.")])           # the person's own turn over her, no leak yet
check("the first 0.3 s of the person's own turn over her is NOT learned as her leak level",
      len(getattr(L1, "_leak", ())) == 0, len(getattr(L1, "_leak", ())))

# QA 50 / QA 51 / review 52: faint sound that never became a turn never sets her level - her FIRST leak turn, 10.8 dB
# above such faint sound, is decided by its words (dropped as hers) and learned; the wearer 10 dB above that still wins
faint = 0.012 * voice_ / np.abs(voice_).max()                # heard while she speaks, too faint to become a turn
first = 0.04 * 10 ** (10.8 / 20) * voice_ / np.abs(voice_).max()
L2 = leak_listener([(pad(faint), ""), (pad(first), SAME)])
n2 = L2.take_headset_notes() if hasattr(L2, "take_headset_notes") else []
check("her first leak turn, 10.8 dB above faint non-turn sound, is dropped as hers by its words (not the wearer) and "
      "teaches her level", any(n.startswith("headset: her own voice, dropped (level not known yet") for n in n2)
      and not any("wearer" in n for n in n2) and len(L2._leak) >= listen.LEAK_MIN, (n2, len(L2._leak)))
L2b = leak_listener([(pad(faint), ""), (pad(first), SAME), (pad(first), SAME), (pad(first), SAME)])
n2b = L2b.take_headset_notes() if hasattr(L2b, "take_headset_notes") else []
check("... and her next leak turns are dropped too (near 0 dB over her learned leak)",
      len(n2b) == 3 and all(n.startswith("headset: her own voice, dropped") for n in n2b), n2b)
loud2 = 0.04 * 10 ** (22 / 20) * voice_ / np.abs(voice_).max()
L2c = leak_listener([(pad(faint), ""), (pad(first), SAME), (pad(loud2), SAME + "?")])
n2c = L2c.take_headset_notes()
check("... while the wearer, 10 dB+ above her learned leak, is still the wearer", any("wearer" in n for n in n2c), n2c)

L3 = leak_listener([(pad(quiet), SAME)])
before = len(getattr(L3, "_leak", ()))
L3.realign()                                                           # another microphone / sound device
check("a new device forgets her leak level (learned afresh)", before >= listen.LEAK_MIN and len(L3._leak) == 0,
      (before, len(L3._leak)))

L4 = leak_listener([(pad(quiet), SAME), (pad(loud), SAME + "?"), (pad(quiet), SAME)])
notes = L4.take_headset_notes() if hasattr(L4, "take_headset_notes") else []
check("every headset decision is logged with the turn's loudness over her leak (dB) - for the real headset check",
      any("the wearer by loudness (+" in n and "dB over her leak" in n for n in notes)
      and any(n.startswith("headset: her own voice, dropped (") and "dB over her leak" in n for n in notes), notes)

# owner 2026-11-18 "do it for 1 and 2" (docs/Listening_Rules.md "Hearing reliability")
# 1. the graphics card is judged on how LONG a reading takes (Whisper reads a 30 s window: a 1 s turn costs about as
#    much as a 10 s one) and a stop-gap on the CPU is temporary - the card (its model kept) is tried again
moved_h = []
th1 = _tr(_W2(), device="cuda")
th1.card_m, th1.cpu_m, th1.card_at, th1.card_tries, th1.passes, th1.stat_t = th1.m, None, None, 0, [], time.time()
th1._decode = lambda a, l, q: (time.sleep(1.1), _real_decode(th1, a, l, q))[1]     # a healthy busy card: 1.1 s each
for _ in range(6):
    th1(tone(1.0))                                     # short turns: 1.1 s per 1 s of speech - the old rule moved
short_kept = th1.device
th1._decode = lambda a, l, q: (time.sleep(0.0), _real_decode(th1, a, l, q))[1]
_cpu_w = _W2()


def _fake_to_cpu(why, t=th1):
    moved_h.append(why)
    t.m, t.device, t.card_at, t.card_tries = _cpu_w, "cpu", time.time() + 600.0, t.card_tries + 1


slow_pass = getattr(listen, "SLOW_PASS", 3.0)
listen.SLOW_PASS = 0.05                               # make "too slow" quick to reach in a test
th1._decode = lambda a, l, q: (time.sleep(0.3), _real_decode(th1, a, l, q))[1]      # 0.3 - 0.1 s > 0.05 s: too slow
th1._to_cpu = _fake_to_cpu
th1.ratios = []                                        # only the slow readings count
for _ in range(5):
    th1(tone(1.0))
on_cpu = th1.device
th1.card_at = time.time() - 0.01                       # the stop-gap is over (no waiting in a test)
th1._decode = lambda a, l, q: _real_decode(th1, a, l, q)
th1(tone(1.0))
back = th1.device
listen.SLOW_PASS = slow_pass
th1.stat_t = time.time() - getattr(listen, "STAT_EVERY", 60.0)
stat = [n for n in th1.take_notes() if n.startswith("speech recognition:")]
check("the graphics card is kept for short turns on a busy card (1.1 s readings); really too slow -> the CPU as a "
      "stop-gap, the card is tried again afterwards; the log gets the readings' times once a minute",
      short_kept == "cuda" and on_cpu == "cpu" and back == "cuda" and moved_h and th1.m is th1.card_m and stat,
      (short_kept, on_cpu, back, moved_h, stat))

# the real _to_cpu keeps the card's model and plans the next try; each slow stop-gap waits longer (2, 4, 8, 10 min)
th2 = _tr(_W2(), device="cuda")
th2.card_m, th2.card_tries = th2.m, 0
th2.cpu_m = _W2()
waits = []
for _ in range(5):
    t0 = time.time()
    listen.Transcriber._to_cpu(th2, "test")
    waits.append(round(th2.card_at - t0))
check("a stop-gap keeps the card's model loaded and tries it again after 2, 4, 8, then at most 10 minutes",
      waits == [120, 240, 480, 600, 600] and th2.card_m is not None and th2.device == "cpu", waits)

# 2a. every microphone failing at once (the owner's headset 2026-11-18: Bluetooth switching, then the webcam failed
#     too) does not stop listening for good: the note says it reconnects, and it does by itself
fail_now = {"on": True}


class _FailRec:
    def __enter__(self):
        if fail_now["on"]:
            raise RuntimeError("Error 0x100000001")
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        time.sleep(FR_S)
        return np.full((numframes, 1), 0.01, np.float32)


class _FailMic:
    def __init__(self, name):
        self.name = name

    def recorder(self, **k):
        return _FailRec()


class _NoSd:
    def __init__(self, *a):
        pass

    def __enter__(self):
        raise RuntimeError("no fallback in this test")

    def __exit__(self, *a):
        return False


fl = types.ModuleType("soundcard")
fl.all_microphones = lambda: [_FailMic("Headset (Rockerz 558)")]
fl.default_microphone = lambda: _FailMic("Headset (Rockerz 558)")
fl.get_microphone = lambda name, include_loopback=False: (
    (_ for _ in ()).throw(RuntimeError("no loopback")) if include_loopback else _FailMic("Headset (Rockerz 558)"))
_spk2 = _Dev()
_spk2.name = "Headphones (Rockerz 558)"
fl.default_speaker = lambda: _spk2
saved6, sd_saved = sys.modules.get("soundcard"), listen._SdRecorder
sys.modules["soundcard"] = fl
listen._SdRecorder = _NoSd
retry_saved = getattr(listen, "ALL_FAILED_RETRY", None)
listen.ALL_FAILED_RETRY = 0.2
fed = []


class _FedSink(_Sink):
    def feed(self, m, r, captured_at=None):
        fed.append(1)


li11 = listen.LiveInput(_FedSink())
li11.running = True
th11 = threading.Thread(target=li11._run, daemon=True)
th11.start()
time.sleep(0.5)
during = (li11.error, getattr(li11, "trouble", None), li11.running)
fail_now["on"] = False                                 # the headset works again
time.sleep(0.8)
after = (li11.error, getattr(li11, "trouble", None), li11.device, len(fed) > 0)
li11.running = False
th11.join(2)
sys.modules.pop("soundcard", None)
if saved6 is not None:
    sys.modules["soundcard"] = saved6
listen._SdRecorder = sd_saved
if retry_saved is not None:
    listen.ALL_FAILED_RETRY = retry_saved
check("every microphone failing at once: no permanent error - the note says it reconnects, it is tried again and "
      "listening resumes by itself",
      during[0] is None and during[1] and "reconnecting" in during[1] and during[2] and after[0] is None and
      after[1] is None and after[2] == "Headset (Rockerz 558)" and after[3], (during, after))

# 2b. sound really lost is measured: audio received against the time passed (not only the engine's glitch flags)
class _LossRec:
    def __init__(self):
        self.n = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        self.n += 1
        time.sleep(FR_S * (3 if self.n % 10 == 0 else 1))   # every 10th frame: 2 frames of sound never arrive
        return np.full((numframes, 1), 0.01, np.float32)


class _LossMic(_FailMic):
    def recorder(self, **k):
        return _LossRec()


ls_ = types.ModuleType("soundcard")
ls_.all_microphones = lambda: [_LossMic("Headset (Rockerz 558)")]
ls_.default_microphone = lambda: _LossMic("Headset (Rockerz 558)")
ls_.get_microphone = lambda name, include_loopback=False: (
    (_ for _ in ()).throw(RuntimeError("no loopback")) if include_loopback else _LossMic("Headset (Rockerz 558)"))
ls_.default_speaker = lambda: _spk2
sys.modules["soundcard"] = ls_
win_saved = getattr(listen, "LOST_WINDOW", None)
listen.LOST_WINDOW = 1.0
li12 = listen.LiveInput(_Sink())
li12.running = True
th12 = threading.Thread(target=li12._run, daemon=True)
th12.start()
time.sleep(2.6)
li12.running = False
th12.join(2)
sys.modules.pop("soundcard", None)
if saved6 is not None:
    sys.modules["soundcard"] = saved6
if win_saved is not None:
    listen.LOST_WINDOW = win_saved
lost = li12.take_lost() if hasattr(li12, "take_lost") else None
check("the sound really lost is measured (about 1/6 of the time here: 2 of every 12 frames never arrive)",
      lost is not None and 100 <= lost <= 260, lost)

# review 56: every microphone failing MID-SENTENCE - the cut-off turn is forgotten at once (never "hearing" while no
# microphone works), and nothing of the half sentence comes through after the microphone is back
half = say("I wanted to ask you about my blood pressure tablets because")
half = half[: len(half) * 2 // 3]                      # cut off mid-sentence
heard56 = []


def tr56(a, quick=False):
    heard56.append(len(a) / SR)
    return ("I wanted to ask you about my blood", "en", 0.9)


L56 = listen.Listener(tr56, background=False, nancy_speaking=lambda: False)
fail_now["on"] = False
seq56 = {"n": 0}


class _HalfRec(_FailRec):
    def record(self, numframes):
        time.sleep(FR_S)
        i = seq56["n"] * numframes
        seq56["n"] += 1
        if i + numframes <= len(half):
            return half[i:i + numframes, None].astype(np.float32)
        fail_now["on"] = True                          # the sentence is cut off: every microphone fails now
        raise RuntimeError("Error 0x100000001")


class _HalfMic(_FailMic):
    def recorder(self, **k):
        return _HalfRec()


hm = types.ModuleType("soundcard")
hm.all_microphones = lambda: [_HalfMic("Headset (Rockerz 558)")]
hm.default_microphone = lambda: _HalfMic("Headset (Rockerz 558)")
hm.get_microphone = lambda name, include_loopback=False: (
    (_ for _ in ()).throw(RuntimeError("no loopback")) if include_loopback else _HalfMic("Headset (Rockerz 558)"))
hm.default_speaker = lambda: _spk2
sys.modules["soundcard"] = hm
listen._SdRecorder = _NoSd
listen.ALL_FAILED_RETRY = 0.2
li13 = listen.LiveInput(L56)
li13.running = True
th13 = threading.Thread(target=li13._run, daemon=True)
th13.start()
for _ in range(100):
    time.sleep(0.05)
    if getattr(li13, "trouble", None):
        break
time.sleep(0.1)
state56 = L56.state                                     # the listener after the failure
li13.running = False
th13.join(2)
sys.modules.pop("soundcard", None)
if saved6 is not None:
    sys.modules["soundcard"] = saved6
listen._SdRecorder = sd_saved
if retry_saved is not None:
    listen.ALL_FAILED_RETRY = retry_saved
for i in range(0, int(1.5 * SR) - FRAME, FRAME):        # the microphone is back: quiet room
    L56.feed(np.random.default_rng(i).normal(0, 1e-4, FRAME), np.zeros(FRAME))
ev56 = []
while not L56.events.empty():
    ev56.append(L56.events.get()["kind"])
check("review 56: every microphone failing mid-sentence - the cut-off turn is forgotten at once (not 'hearing' while "
      "no microphone works); nothing of the half sentence comes through after the microphone is back",
      getattr(li13, "trouble", None) and state56 == "idle" and "utterance" not in ev56, (state56, ev56, heard56))

# QA 56 (Low): sound waiting to be read when a minute ends is NOT lost - a minute is closed only when the reading
# loop has caught up. A real-time source: frame k is there at t0 + k * FR_S; the loop is 1.6 s behind once.
class _RtRec:
    def __init__(self):
        self.t0, self.k = None, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def record(self, numframes):
        if self.t0 is None:
            self.t0 = time.time()
        self.k += 1
        wait = self.t0 + self.k * FR_S - time.time()
        if wait > 0:
            time.sleep(wait)                           # not there yet: wait for it (as a real device)
        return np.full((numframes, 1), 0.01, np.float32)   # else: buffered, handed out at once - nothing lost


class _RtMic(_FailMic):
    def recorder(self, **k):
        return _RtRec()


fed14 = {"n": 0}


class _StallSink(_Sink):
    def feed(self, m, r, captured_at=None):
        fed14["n"] += 1
        if fed14["n"] == int(0.8 / FR_S):              # just before the 1 s "minute" ends: the loop stalls 1.6 s
            time.sleep(1.6)


rt = types.ModuleType("soundcard")
rt.all_microphones = lambda: [_RtMic("Headset (Rockerz 558)")]
rt.default_microphone = lambda: _RtMic("Headset (Rockerz 558)")
rt.get_microphone = lambda name, include_loopback=False: (
    (_ for _ in ()).throw(RuntimeError("no loopback")) if include_loopback else _RtMic("Headset (Rockerz 558)"))
rt.default_speaker = lambda: _spk2
sys.modules["soundcard"] = rt
listen.LOST_WINDOW = 1.0
li14 = listen.LiveInput(_StallSink())
li14.running = True
th14 = threading.Thread(target=li14._run, daemon=True)
th14.start()
time.sleep(4.0)
li14.running = False
th14.join(2)
sys.modules.pop("soundcard", None)
if saved6 is not None:
    sys.modules["soundcard"] = saved6
if win_saved is not None:
    listen.LOST_WINDOW = win_saved
lost14 = li14.take_lost()
check("QA 56: sound still waiting to be read when a minute ends is not counted as lost (no sound was lost here)",
      lost14 is not None and lost14 < 100, lost14)

# owner 2026-11-18: one-word answers start a turn like any sentence - measured: "No." scored 0.40-0.61 in the voice
# detector (a turn needed 0.16 s above 0.6) and the low-scored start of "Okay." was learned as room noise, so neither
# reached Whisper (docs/Listening_Rules.md "Short answers are heard")


def bella(text):
    s_, sr_ = K.create(text, voice="af_bella", lang="en-us", speed=1.0)
    return np.interp(np.arange(0, len(s_) / sr_, 1 / SR), np.arange(len(s_)) / sr_, s_).astype(np.float64)


quiet8 = np.zeros(int(8 * SR))
seq_short = np.concatenate([quiet8[:SR], bella("I have had a headache since this morning and it gets worse when I look "
                                                "at my phone screen."), quiet8, bella("No."), quiet8,
                            bella("My knee hurts when I climb the stairs, but it is fine when I walk on flat ground."),
                            quiet8, bella("Okay."), quiet8])
seq_short = seq_short + np.random.default_rng(2).normal(0, 2e-4, len(seq_short))
turns_short = []


def tr_short(a, quick=False):
    if not quick:
        turns_short.append(round(len(a) / SR, 2))
    return ("words here", "en", 0.9)


Ls = listen.Listener(tr_short, background=False, nancy_speaking=lambda: False)
for i in range(0, len(seq_short) - FRAME, FRAME):
    Ls.feed(seq_short[i:i + FRAME], np.zeros(FRAME))
starts_short = 0
while not Ls.events.empty():
    starts_short += Ls.events.get()["kind"] == "speech_start"
check("one-word answers ('No.', 'Okay.') after a long sentence each start a turn and are read (4 turns, not 2)",
      starts_short == 4 and len(turns_short) == 4, (starts_short, turns_short))

# ... while a fan switched on in a QUIET room is still learned within about 5 s (QA 58: the test used to start at the
# fan's own level), and after 10 s of exact zeros (a muted / stuck microphone) just as fast (it took ~20 s)


def noise_after(parts):
    Lf = listen.Listener(lambda a, quick=False: ("", "en", 0.0), background=False, nancy_speaking=lambda: False)
    rng = np.random.default_rng(5)
    for kind, secs in parts:
        n = int(secs * SR)
        x = {"quiet": rng.normal(0, 3e-4, n), "zeros": np.zeros(n), "fan": rng.normal(0, 0.01, n)}[kind]
        for i in range(0, n - FRAME, FRAME):
            Lf.feed(x[i:i + FRAME], np.zeros(FRAME))
    return Lf.noise


fan_quiet = noise_after([("quiet", 3), ("fan", 5)])         # a fan's power: 1e-4
fan_zeros = noise_after([("zeros", 10), ("fan", 5)])
check("a fan switched on in a quiet room is learned as room noise within 5 s - also after 10 s of exact zeros",
      fan_quiet > 0.3e-4 and fan_zeros > 0.3e-4, (fan_quiet, fan_zeros))
# owner 2026-11-19: "I said Hello, it captured 'Yes, doctor'" (confidence 0.07) and the word list echoed back
# ("Paracetamol, ibuprofen, iron, tablets, minutes, doctor.") - "Remove all hint words"
check("Whisper is told to expect no words (no hint list it can write on unclear sound)",
      listen.Transcriber.PROMPTS == {} and listen.Transcriber.use_prompts is False,
      (listen.Transcriber.PROMPTS, listen.Transcriber.use_prompts))

print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
