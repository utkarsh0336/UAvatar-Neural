"""Speech-recognition test set (synthetic part) for stt_bench.py - the SAME clips for every setting compared.

Writes work/stt_testset/synthetic/<name>.wav (16 kHz mono) + <name>.txt (the reference) + index.json.
Kinds:
  en      English, US / British voices
  en_in   English in Kokoro's Indian voices (hf_alpha, hf_beta, hm_omega, hm_psi) - an approximation of Indian
          English; the REAL test is the owner's own voice (record_stt_testset.py -> work/stt_testset/real/)
  hinglish English-dominant sentences with Hindi words, Indian voices (scored on the English words)
  noise   no speech at all: silence, a fan, office talk far away, keyboard clicks - nothing may be heard
Each speech clip: 0.6 s of room before, 0.8 s after (clipped starts / ends show as missing first / last words);
"office" variants have a colleague talking 15 dB under the person.
Usage: python make_stt_testset.py"""
import json
import os
import sys
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "work", "stt_testset", "synthetic")
SR = 16000
from kokoro_onnx import Kokoro  # noqa: E402

K = Kokoro(os.path.join(HERE, "voices", "kokoro-v1.0.onnx"), os.path.join(HERE, "voices", "voices-v1.0.bin"))
rng = np.random.default_rng(11)

EN = ["Hello Nancy, how are you today?",
      "Can I take paracetamol and ibuprofen together?",
      "My iron levels are low, should I take iron tablets?",
      "I need to see a doctor, my chest hurts.",
      "Remind me in thirty minutes to take my tablets.",
      "What is a normal blood pressure for my age?",
      "I work at SPM Medicare in the quality team.",
      "Is Nancy built with MetaHuman in Unreal Engine?",
      "Does Ollama run the language model on this computer?",
      "Yes, please.",
      "No.",
      "Okay, thank you, that is fine."]
# the English words written as Indian speakers say them (Kokoro's Hindi voices cannot read Latin letters inside
# Hindi - the first set came out as "इन ... इन"); scored on the English words
HINGLISH = [("मुझे कल से हेडेक है, क्या मैं पैरासिटामोल ले सकता हूँ?", "headache paracetamol"),
            ("मेरी मदर को डायबिटीज़ है, उनके लिए कौन सा डाइट अच्छा है?", "mother diabetes diet"),
            ("प्लीज़ मुझे डॉक्टर का अपॉइंटमेंट याद दिलाना.", "please doctor appointment"),
            ("शुगर लेवल चेक करने का बेस्ट टाइम क्या है?", "sugar level check best time"),
            ("थैंक यू नैंसी, बहुत अच्छा एक्सप्लेनेशन था.", "thank you nancy explanation")]


def say(text, voice, lang):
    s, sr = K.create(text, voice=voice, lang=lang)
    x = np.interp(np.arange(0, len(s) / sr, 1 / SR), np.arange(len(s)) / sr, s)
    return x / (np.max(np.abs(x)) + 1e-9) * 0.4


ROOM = np.zeros(int(0.25 * SR))
ROOM[0] = 1.0
ROOM[1:] = rng.normal(0, 1, len(ROOM) - 1) * np.exp(-np.arange(1, len(ROOM)) / (0.04 * SR)) * 0.2


def room(x):
    return np.convolve(x, ROOM)[: len(x)]


def floor(n):
    return rng.normal(0, 4e-4, n)                         # a quiet office's hiss (~-68 dBFS)


CHAT = np.concatenate([say(t, v, "en-gb" if v[0] == "b" else "en-us") for t, v in [
    ("Did you see the match yesterday? It was brilliant, they won in the last over.", "bm_george"),
    ("I will send the report after lunch, the meeting got moved to four.", "af_nicole"),
    ("Can someone check the printer, it is jammed again.", "am_eric")]])


def clip(speech, office=False):
    x = room(speech)
    x = x / (np.max(np.abs(x)) + 1e-9) * 0.3                # the room adds level: back to a webcam-mic peak (~-10 dBFS)
    if office:
        c = room(CHAT[: len(x)]) if len(CHAT) >= len(x) else np.resize(room(CHAT), len(x))
        c = c / (np.sqrt(np.mean(c ** 2)) + 1e-9) * np.sqrt(np.mean(x ** 2))
        x = x + c * 10 ** (-15 / 20)                       # 15 dB under the person (by RMS)
    x = np.concatenate([np.zeros(int(0.6 * SR)), x, np.zeros(int(0.8 * SR))])
    return x + floor(len(x))


def write(name, x, ref, kind):
    os.makedirs(OUT, exist_ok=True)
    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
    with open(os.path.join(OUT, name + ".txt"), "w", encoding="utf-8") as f:
        f.write(ref)
    INDEX.append({"name": name, "kind": kind, "ref": ref})


INDEX = []
for i, t in enumerate(EN):
    v = ["am_michael", "af_bella", "bf_emma"][i % 3]
    write(f"en_{i:02d}", clip(say(t, v, "en-gb" if v[0] == "b" else "en-us")), t, "en")
for i, t in enumerate(EN):
    v = ["hf_alpha", "hm_omega", "hf_beta", "hm_psi"][i % 4]
    sp = say(t, v, "en-us")
    write(f"en_in_{i:02d}", clip(sp), t, "en_in")
    if i % 3 == 0:
        write(f"en_in_office_{i:02d}", clip(sp, office=True), t, "en_in_office")
for i, (t, keys) in enumerate(HINGLISH):
    v = ["hf_alpha", "hm_omega", "hf_beta", "hm_psi", "hf_alpha"][i]
    write(f"hinglish_{i:02d}", clip(say(t, v, "hi")), keys, "hinglish")
n = 4 * SR
fan = np.cumsum(rng.normal(0, 1, n))
fan -= np.convolve(fan, np.ones(400) / 400, mode="same")
clicks = np.zeros(n)
for k in rng.integers(0, n - 200, 25):
    clicks[k:k + 200] += rng.normal(0, 0.05, 200) * np.exp(-np.arange(200) / 30)
far = room(CHAT[:n])
far = far / (np.max(np.abs(far)) + 1e-9) * 0.3 * 10 ** (-24 / 20)       # talk 24 dB under a person's level
for name, x in [("silence", np.zeros(n)), ("fan", fan / np.std(fan) * 3e-3), ("keyboard", clicks),
                ("office_far", far)]:
    write(f"noise_{name}", x + floor(n), "", "noise")
# every clip below full scale (the first set clipped: the room's reverb raised the level ~3.7x)
with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
    json.dump(INDEX, f, ensure_ascii=False, indent=1)
print(len(INDEX), "clips ->", os.path.normpath(OUT))
