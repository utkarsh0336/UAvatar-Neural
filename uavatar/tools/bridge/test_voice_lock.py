"""One voice per session (docs/Listening_Rules.md "One voice per session") through the real Listener and the real
speaker model; Kokoro voices stand in for people, the transcriber is a stub (the voice is what is tested).

  1 the first clear turn's voice is learned; another voice (male / female) is ignored; the learned voice's short "No."
    is heard; a call for help in another voice is kept (and not learned); Reset learns the next voice
  2 a short or unclear first turn teaches nothing
  3 over Nancy (speakers + webcam mic): another voice does not stop her and is not reported; the learned voice does
    (barge-in after 0.8 s) and its whole turn is reported
  4 an office: a quieter colleague starts no turn; a colleague talking right after the person is cut out of the
    person's turn; a colleague under the first turn does not become the voice
Usage: python test_voice_lock.py"""
import os
import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402
import speaker_id  # noqa: E402
from kokoro_onnx import Kokoro  # noqa: E402

SR = listen.SR
K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
rng = np.random.default_rng(3)
fails = 0


def say(text, voice, lang="en-us"):
    s, sr = K.create(text, voice=voice, lang=lang)
    return np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s).astype(np.float64) * 0.5


def sil(sec):
    return np.zeros(int(sec * SR))


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


class Stub:
    """Whisper stand-in: full readings return the scripted texts in order; the end-of-turn check returns ''."""
    def __init__(self):
        self.texts = []
        self.read = []                     # seconds of audio of each full reading

    def __call__(self, audio, quick=False):
        if quick:
            return ("", "en", 0.9)
        self.read.append(len(audio) / SR)
        return self.texts.pop(0) if self.texts else ("", None, 0.0)


VL, why = speaker_id.load()
assert VL is not None, why


def session(turns, nancy=None):
    """turns: [(audio, text, conf)]; nancy: (start_s, end_s) she speaks (her voice in the mic + the reference).
    -> events"""
    stub = Stub()
    gaps = [sil(1.6)]
    for audio, text, conf in turns:
        gaps += [audio, sil(1.8)]
        stub.texts.append((text, "en", conf))
    mic = np.concatenate(gaps)
    ref = np.zeros(len(mic))
    n = 0
    if nancy:
        her = say("Paracetamol is usually taken every six hours, and you should drink plenty of water while you "
                  "rest. If the fever stays high for more than three days, please see a doctor.", "af_heart")
        a = int(nancy[0] * SR)
        n = min(len(her), len(mic) - a)
        ref[a:a + n] = her[:n]
        mic = mic + np.concatenate([sil(0.12), ref])[:len(mic)] * 0.5      # her echo, 120 ms later
    mic = mic + rng.normal(0, 3e-4, len(mic))
    on = {"v": False}
    L = listen.Listener(stub, nancy_speaking=lambda: on["v"])
    L.voice = VL
    ev = []
    F = listen.FRAME
    for i in range(0, len(mic) - F, F):
        on["v"] = bool(nancy) and nancy[0] * SR <= i < nancy[0] * SR + n      # she speaks (the bridge's timeline)
        L.feed(mic[i:i + F], ref[i:i + F])
        while not L.events.empty():
            ev.append(L.events.get())
    notes = []
    while not L.headset_notes.empty():
        notes.append(L.headset_notes.get())
    return ev, notes


def said(ev):
    return [e["text"] for e in ev if e["kind"] == "utterance"]


A = "am_michael"           # the person
B = "bm_george"            # another man in the room
C = "af_sky"               # another woman / the TV
# 1
VL.reset()
ev, notes = session([
    (say("Hello Nancy, I have had a headache since this morning.", A), "Hello Nancy, I have had a headache since this "
     "morning.", 0.9),
    (say("Did you see the match yesterday? It was brilliant.", B), "Did you see the match yesterday?", 0.9),
    (say("No.", A), "No.", 0.8),
    (say("Turn the volume down on the television please.", C), "Turn the volume down please.", 0.9),
    (say("Help, call an ambulance!", B), "Help, call an ambulance!", 0.9),
    (say("What should I take for it?", A), "What should I take for it?", 0.9),
])
check("1 the person's turns are heard (the short 'No.' too)",
      said(ev) == ["Hello Nancy, I have had a headache since this morning.", "No.", "Help, call an ambulance!",
                   "What should I take for it?"], said(ev))
check("1 other voices (a man, a woman) are dropped as noise, marked other_voice",
      sum(1 for e in ev if e["kind"] == "noise" and e.get("other_voice")) == 2, [e for e in ev if e["kind"] == "noise"])
check("1 the log tells: learned, ignored x2, a call for help kept",
      sum("learned" in n for n in notes) == 1 and sum("ignored" in n for n in notes) == 2 and
      sum("kept: a call for help" in n for n in notes) == 1, notes)
# Reset: the next voice is learned
VL.reset()
ev, notes = session([(say("Good evening, I am her brother and I want to ask about her tablets.", B),
                      "Good evening, I want to ask about her tablets.", 0.9),
                     (say("Is it safe to take with food?", A), "Is it safe to take with food?", 0.9)])
check("1 after Reset the next voice is learned and the earlier one is now 'another voice'",
      said(ev) == ["Good evening, I want to ask about her tablets."], said(ev))
# 2
VL.reset()
ev, notes = session([(say("Okay.", B), "Okay.", 0.8),
                     (say("Mera naam Ramesh hai aur mujhe bukhar hai.", C), "मेरा नाम रमेश है", 0.39),
                     (say("I would like to ask about my blood pressure tablets.", A), "I would like to ask about my "
                      "blood pressure tablets.", 0.9),
                     (say("Did you see the match yesterday? It was brilliant.", B), "Did you see the match?", 0.9)])
check("2 a short / unclear first turn is heard but teaches nothing; the first clear one is learned",
      said(ev) == ["Okay.", "मेरा नाम रमेश है", "I would like to ask about my blood pressure tablets."], said(ev))
# 3
VL.reset()
learn = (say("Hello Nancy, I have had a fever since yesterday evening.", A), "Hello Nancy, I have a fever.", 0.9)
ev, notes = session([learn, (say("Did you see the cricket match yesterday? It was brilliant.", B),
                             "Did you see the cricket match yesterday?", 0.9)], nancy=(5.0, 14.0))
check("3 another voice over Nancy: no barge-in, nothing reported",
      not any(e["kind"] == "speech_start" and e.get("barge_in") for e in ev) and
      said(ev) == ["Hello Nancy, I have a fever."], [e for e in ev if e["kind"] != "speech_end"])
VL.reset()
ev, notes = session([learn, (say("Wait, can I take it with milk instead of water?", A),
                             "Wait, can I take it with milk?", 0.9)], nancy=(5.0, 14.0))
bi = [e for e in ev if e["kind"] == "speech_start" and e.get("barge_in")]
check("3 the learned voice over Nancy stops her (barge-in) and its whole turn is reported",
      len(bi) == 1 and said(ev) == ["Hello Nancy, I have a fever.", "Wait, can I take it with milk?"],
      [e for e in ev if e["kind"] != "speech_end"])
VL.reset()
ev, notes = session([learn, (say("Help, call an ambulance!", B), "Help, call an ambulance!", 0.9)], nancy=(5.0, 14.0))
check("3 a call for help in another voice over Nancy is still reported",
      said(ev) == ["Hello Nancy, I have a fever.", "Help, call an ambulance!"], said(ev))
# 4 an office (owner 2026-11-19): colleagues talking nearby
def feed(segments):
    """segments: [(audio, text)] fed one after the other into ONE listener; a reading during a segment (or the silence
    after it) returns that segment's text - what was said then."""
    stub = Stub()
    L = listen.Listener(stub)
    L.voice = VL
    ev = []
    for audio, text in segments:
        stub.texts = [(text, "en", 0.9)] * 20 if text else []
        mic = audio + rng.normal(0, 3e-4, len(audio))
        for i in range(0, len(mic) - listen.FRAME, listen.FRAME):
            L.feed(mic[i:i + listen.FRAME], np.zeros(listen.FRAME))
            while not L.events.empty():
                ev.append(L.events.get())
    return ev, stub.read, L


first = say("Hello Nancy, I have had a headache since this morning.", A)
q2 = say("What should I take for it?", A)
chat = say("Did you see the match yesterday? It was brilliant, they won in the last over.", B)
VL.reset()
H, W, M = "Hello Nancy, I have had a headache.", "What should I take for it?", "Did you see the match?"
ev, read, L = feed([(sil(1.0), ""), (np.concatenate([first, sil(1.5)]), H), (np.concatenate([chat * 0.1, sil(1.5)]), M),
                    (np.concatenate([q2, sil(2.0)]), W)])
check("4 a colleague 20 dB quieter (further away) does not even start a turn",
      said(ev) == ["Hello Nancy, I have had a headache.", "What should I take for it?"] and
      sum(e["kind"] == "speech_start" for e in ev) == 2, [e["kind"] for e in ev])
VL.reset()
ev, read, L = feed([(sil(1.0), ""), (np.concatenate([first, sil(1.5)]), H), (q2, W),
                    (np.concatenate([chat, sil(2.0)]), W)])         # the person's turn goes on into the chat
check("4 a colleague talking right after the person (no pause, as loud): the person's turn ends, the colleague's "
      "words are cut out of it (read: %s s) and dropped" % [round(r, 1) for r in read],
      said(ev) == [H, W] and len(read) >= 2 and
      read[1] <= len(q2) / SR + 1.6, [e for e in ev if e["kind"] in ("utterance", "noise")])
VL.reset()
mixed = first.copy()
mixed[: len(chat)] += chat[: len(first)] * 0.2                    # a colleague 14 dB quieter, at the same time
ev, read, L = feed([(sil(1.0), ""), (np.concatenate([mixed, sil(1.5)]), H), (np.concatenate([chat, sil(1.5)]), M),
                    (np.concatenate([q2, sil(2.0)]), W)])
check("4 a first turn with a colleague talking under it: the person's (loudest) voice is learned",
      said(ev) == ["Hello Nancy, I have had a headache.", "What should I take for it?"], said(ev))
check("4 utterances say when the person stopped (timing log)",
      all(isinstance(e.get("stopped"), float) for e in ev if e["kind"] == "utterance"), ev[-3:])

# without the lock (one_voice false): every voice, as before
L0 = listen.Listener(Stub())
check("one_voice off: the Listener has no voice lock (every voice is answered)", L0.voice is None)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
