"""Nancy's voice (F2, F21, F24, F32): text-to-speech for the bridge.

Provider "piper" (default): free, offline, CPU-only (rhasspy Piper, MIT/GPL) - ~10x faster than real time with the
high-quality English voice on this PC, so speech can start after the first sentence of a streamed reply.
Provider "none": no voice (captions only). Providers are chosen in bridge_config.json ("tts"), like the AI.

Speech is produced sentence by sentence (SentenceSplitter) so Nancy starts talking while the AI is still writing.
The pace setting (F24) maps to Piper's length_scale. Text in Devanagari uses the Hindi voice (F21).
Links, the "Sources:" line and markdown symbols are never read out.
"""
import os
import re
import threading

import hinglish

HERE = os.path.dirname(os.path.abspath(__file__))
_VOICES = {}
_LOCK = threading.Lock()

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
URL = re.compile(r"https?://\S+|www\.\S+")
SENTENCE_END = re.compile(r"([.!?।…]+[\"')\]]*)(\s+|$)|\n+")


PRON_PATH = os.path.join(HERE, "pronunciations.json")
_PRON = {"mtime": None, "words": [], "abbr": []}


def _pronunciations():
    """F23: names / technical terms / abbreviations, from pronunciations.json (re-read when it changes)."""
    try:
        m = os.path.getmtime(PRON_PATH)
    except OSError:
        return _PRON
    if m != _PRON["mtime"]:
        import json
        with open(PRON_PATH, encoding="utf-8-sig") as f:
            d = json.load(f)
        words = sorted((d.get("words") or {}).items(), key=lambda kv: -len(kv[0]))
        _PRON["words"] = [(re.compile(r"(?<![\w-])" + re.escape(k) + r"(?![\w-])", re.I), v) for k, v in words]
        abbr = sorted((d.get("abbreviations") or {}).items(), key=lambda kv: -len(kv[0]))
        _PRON["abbr"] = [(re.compile((r"(?<!\w)" if k[0].isalnum() else "") + re.escape(k) +
                                     (r"(?!\w)" if k[-1].isalnum() else ""), re.I), v) for k, v in abbr]
        _PRON["mtime"] = m
    return _PRON


def apply_pronunciations(text):
    p = _pronunciations()
    for rx, say in p["abbr"]:
        text = rx.sub(say, text)
    for rx, say in p["words"]:
        text = rx.sub(say, text)
    return text


def clean_for_speech(text):
    text = text.split("\nSources:")[0]
    text = URL.sub("", text)
    text = re.sub(r"[*_#`>|~]+", " ", text)                 # markdown
    text = re.sub(r"\s*\(\s*\)", "", text)
    text = re.sub(r"(\d)\s*-\s*(\d)", r"\1 to \2", text)    # "60-100" -> "60 to 100"
    text = apply_pronunciations(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


# ---------------------------------------------------------------- F25 brief spoken acknowledgements
# Spoken right after the person's message while the AI is still thinking (no dead silence), never added to the
# conversation. Short, varied, chosen by the kind of message; none for greetings or very short messages.
# owner 2026-11-21: NO humming sounds ("Mm, okay.", "Mm-hm.", "Hmm.", "हम्म") - only real words
ACKS = {
    "lookup": ["Let me check that for you.", "One moment, let me look that up.", "Let me see what I can find."],
    "question": ["Let me think.", "Good question.", "Let me think about that.", "Oh, interesting."],
    "share": ["I see.", "Oh, okay.", "I understand."],
}
ACKS_HI = {                                                  # F21: acknowledgements follow the person's language
    "lookup": ["एक मिनट, मैं देखती हूँ।", "रुकिए, मैं पता करती हूँ।"],
    "question": ["सोचने दीजिए।", "अच्छा सवाल है।"],
    "share": ["अच्छा।", "समझ गई।", "ठीक है।"],
}
HUM = re.compile(r"\b(m+-?h?m+|hm+|mm+|h+m+)\b|हम्म", re.I)    # never spoken as an acknowledgement
GREETING = re.compile(r"^\s*(hi|hello|hey|hiya|good (morning|afternoon|evening)|namaste|namaskar|shukriya|dhanyavaad|"
                      r"thanks|thank you|bye|ok|okay)\b"
                      r"|^\s*(नमस्ते|नमस्कार|धन्यवाद|शुक्रिया)[\s,!।]*(नैन्सी)?[\s,!।]*$", re.I)
QUESTION_START = re.compile(r"^\s*(what|why|how|when|where|who|which|can|could|should|would|is|are|do|does|tell|explain)\b", re.I)
_last_ack = {"text": None}


def pick_ack(user_text, lookup=False, rnd=None, hindi=None):
    import random
    rnd = rnd if rnd is not None else random.random()
    words = re.findall(r"\w+", user_text)
    if len(words) < 4 or GREETING.match(user_text):
        return None
    if lookup:
        kind = "lookup"
    elif user_text.strip().endswith("?") or QUESTION_START.match(user_text):
        kind = "question"
    else:
        kind = "share"
    if kind != "lookup" and rnd < 0.15:                     # not every time - people don't always say "hmm"
        return None
    text_hindi = DEVANAGARI.search(user_text) or hinglish.is_roman_hindi(user_text)
    hindi = text_hindi if hindi is None else hindi          # LANG-001: the bridge passes the session's language
    table = ACKS_HI if hindi else ACKS
    if hindi and re.search(r"\b(kya|kyun|kyon|kaise|kab|kahan|kaun|batao|bataiye)\b", user_text, re.I):
        kind = "lookup" if lookup else "question"
    if DEVANAGARI.search(user_text) and re.search(r"(क्या|क्यों(?!कि)|कैसे|कब|कहाँ|कौन|बताइए|बताओ|\?)", user_text):
        kind = "lookup" if lookup else "question"
    options = [a for a in table[kind] if a != _last_ack["text"]]
    _last_ack["text"] = random.choice(options)
    return _last_ack["text"]


def language_of(text):
    return "hi" if DEVANAGARI.search(text) else "en"


FIRST_BREAK = re.compile(r" (?=(and|but|so|because|when|which|while|or|if|और|कि|जब|तो|लेकिन|क्योंकि|ताकि) )")


# a comma / ";" / ":" is a break only with a space after it - at the end of the text received so far it may be inside
# a number still arriving ("1," of "1,000 mg", "10:" of "10:30") (QA 2026-11-21)
CLAUSE_BREAK = re.compile(r"[,;:]\s|\s[-\u2013\u2014]\s|\u0964")
URGENT_MIN = 25                # a piece cut at a clause has at least this many characters (no 2-word fragments)
URGENT_WORDS = 25              # a piece cut at any word: at least this many characters
URGENT_BREAK = re.compile(r" (?=(and|but|so|because|when|which|while|or|if|that|who|where|with|for|to|from|like|as|"
                          r"than|after|before|until|और|कि|जब|तो|लेकिन|क्योंकि|ताकि|जो|से|के) )", re.I)


# a full stop after these is part of the word, not the end of a sentence ("According to Dr." + "Sharma ...",
# "costs Rs." + "1,500 ..." were spoken as two sentences); initials like "U.S." too. "No." / "Vitamin A." still end one.
ABBREV = re.compile(r"(\b(Dr|Mr|Mrs|Ms|Prof|Sr|Jr|St|Rs|Mt|Lt|Col|Gen|Capt|Inc|Ltd|Co|vs|approx|e\.g|i\.e)|"
                    r"\b([A-Z]\.)+[A-Z])$")


SENTENCE_START = re.compile(r"\s+(I|He|She|It|They|We|You|This|That|These|Those|The|There|Then|But|And|So|Also|"
                            r"However|My|Your|His|Her|Our|Their|If|When|In|On|At|After|Before|Please|Yes|No)\b")


def abbreviation(text, dot):
    """Is the "." at index dot part of an abbreviation? Initials ("U.S.") followed by a word that starts a sentence
    ("... in the U.S. She says") end the sentence after all (review); a title ("Dr.", "Mr.") never does."""
    m = ABBREV.search(text[max(0, dot - 12):dot])
    if not m:
        return False
    if m.group(3) is not None and SENTENCE_START.match(text, dot + 1):
        return False
    return True


class SentenceSplitter:
    """Feed the growing reply text; get back complete sentences not handed out yet."""

    def __init__(self, min_chars=12):
        self.done = 0
        self.min_chars = min_chars
        self.given = ""                                      # the text handed out so far (realign: _realign)

    def _realign(self, text):
        """The reply text can get SHORTER before the part already handed out (a removed source phrase): then go on
        from where the old and new text still agree - never skip words (review 74). Case is ignored: a sentence
        start may be capitalised after a removal."""
        a, b = text.lower(), self.given.lower()
        if a.startswith(b):
            return
        tail = b.rstrip()[-24:]                              # the last words already spoken ...
        at = a.rfind(tail) if len(tail) >= 8 else -1
        if at >= 0:
            self.done = at + len(tail)                       # ... found again: go on right after them (no repeat)
            while self.done < len(text) and text[self.done] in " \t":
                self.done += 1
            return
        k = 0                                                # ... else from where both still agree (no word lost)
        while k < min(len(a), len(b)) and a[k] == b[k]:
            k += 1
        self.done = k

    def _end(self, text, pos, final):
        """The next sentence end from pos - while text still arrives, a full stop right after a digit at the very end
        of it is not one yet ("2." of "2.5 ml": a child's dose heard as "two ... five ml", QA 2026-11-21)."""
        m = SENTENCE_END.search(text, pos)
        while m and m.group(1) and m.group(1)[0] == "." and abbreviation(text, m.start()):
            m = SENTENCE_END.search(text, m.end())          # "Dr." / "Rs." / "U.S." end no sentence (QA 2026-11-21)
        if m and not final and m.end() == len(text) and not m.group(2) and m.group(1) and \
                m.group(1)[0] == "." and m.start() > 0 and (text[m.start() - 1].isdigit() or
                                                             re.search(r"\b[A-Z]$", text[:m.start()])):
            return None                                     # "2." of "2.5" / "U." of "U.S.": wait for what follows
        return m

    def take(self, text, final=False, urgent=0):
        """urgent (owner 2026-11-21: "her voice gets lost in between"): how soon the voice already made runs out -
        0 plenty: whole sentences (the best intonation); 1 soon: the next piece may end at a clause break (comma,
        ";", ":", " - ") or before a joining word ("and", "that", "with" ...); 2 almost: at any word boundary - a tiny
        pause between two words instead of seconds of silence."""
        self._realign(text)
        out = self._take(text, final, urgent)
        self.given = text[:self.done]
        return out

    def _take(self, text, final, urgent):
        out = []
        pos = self.done
        while True:
            m = self._end(text, pos, final)
            if not m:
                break
            end = m.end()
            piece = text[self.done:end]
            pos = end
            if len(piece.strip()) >= self.min_chars:
                out.append(piece.strip())
                self.done = end
        # F27: the FIRST sentence of a reply may be long - start speaking at its first comma (after ~45 chars)
        # instead of waiting for the whole sentence; the rest follows seamlessly.
        if not out and self.done == 0 and not final:
            c = text.find(", ", 20)
            if 0 < c < 160:
                out.append(text[:c + 1].strip())
                self.done = c + 2
                return out
            # no comma yet: break just before a joining word, where a speaker would pause anyway
            m = FIRST_BREAK.search(text, 35)
            if m and m.start() < 140:
                out.append(text[:m.start()].strip())
                self.done = m.start() + 1
                return out
        if urgent and not out and self.done > 0 and not final:
            rest = text[self.done:]
            cut = -1
            m = self._end(rest, 0, final)
            if m and rest[:m.end()].strip():
                cut = m.end()                                # a whole sentence is ready, even a short one ("Yes.")
            for m in ([] if cut > 0 else CLAUSE_BREAK.finditer(rest)):
                if m.end() >= URGENT_MIN:
                    cut = m.end()
                    break
            if cut < 0:
                joins = [m.start() + 1 for m in URGENT_BREAK.finditer(rest) if m.start() >= URGENT_MIN]
                if joins:
                    cut = joins[0]
            if cut < 0 and urgent >= 2:
                sp = rest.rfind(" ")                         # the last COMPLETE word (a space follows it)
                while sp > 0 and re.search(r"\d", " ".join(rest[:sp].split()[-2:])):
                    sp = rest.rfind(" ", 0, sp)              # never right after a number (+ its word): "2 / tablets",
                    #                                          "Rs 1,500 for / the full checkup"
                if sp >= URGENT_WORDS:                       # (a short rest is about to end its sentence anyway)
                    cut = sp + 1
            if cut > 0 and rest[:cut].strip():
                out.append(rest[:cut].strip())
                self.done += cut
                return out
        if final and text[self.done:].strip():
            out.append(text[self.done:].strip())
            self.done = len(text)
        return out


def _voice(cfg, lang):
    path = cfg.get("model_hi" if lang == "hi" else "model")
    path = os.path.join(HERE, path) if path and not os.path.isabs(path) else path
    with _LOCK:
        if path not in _VOICES:
            from piper import PiperVoice  # imported lazily: the bridge still runs without piper installed
            v = PiperVoice.load(path)
            list(v.synthesize("Hello."))             # warm up (first call is slow)
            _VOICES[path] = v
        return _VOICES[path]


PACE_LENGTH = {0: 1.18, 1: 1.0, 2: 0.86}               # F24: slow / normal / fast speaking rate


_CACHE = {}


# ---------------------------------------------------------------- Kokoro (82M, Apache-2.0): the most natural free voice
# that runs offline on this CPU (~4.6x real time). English af_heart, Hindi hf_alpha (Devanagari), Hinglish via the
# Devanagari spelling like Piper. Pace = speaking speed.
KOKORO_SPEED = {0: 0.88, 1: 1.0, 2: 1.14}
_KOKORO = {}


def _kokoro(cfg):
    with _LOCK:
        if "k" not in _KOKORO:
            from kokoro_onnx import Kokoro                 # lazy: the bridge runs without it
            import onnxruntime as ort
            # own thread budget: Kokoro speaks sentence 1 while the AI (CPU) still writes sentence 2 - with default
            # settings both grabbed all 16 cores and Kokoro slowed from 4.6x to 1.8x real time
            so = ort.SessionOptions()
            so.intra_op_num_threads = int(cfg.get("threads", 6))
            so.inter_op_num_threads = 1
            sess = ort.InferenceSession(os.path.join(HERE, cfg.get("model", "voices/kokoro-v1.0.onnx")), so,
                                        providers=["CPUExecutionProvider"])
            k = Kokoro.from_session(sess, os.path.join(HERE, cfg.get("voices", "voices/voices-v1.0.bin")))
            k.create("Hello.", voice=cfg.get("voice", "af_heart"), lang="en-us")     # warm up
            _KOKORO["k"] = k
        return _KOKORO["k"]


def _synthesize_kokoro(cfg, text, pace):
    import numpy as np
    text = clean_for_speech(text)
    if not re.search(r"\w", text):
        return None
    if hinglish.is_roman_hindi(text):
        text = hinglish.to_devanagari(text)
    hi = language_of(text) == "hi"
    k = _kokoro(cfg)
    with _LOCK:                                            # one ONNX session; keep calls serial
        samples, sr = k.create(text, voice=cfg.get("voice_hi", "hf_alpha") if hi else cfg.get("voice", "af_heart"),
                               speed=KOKORO_SPEED.get(pace, 1.0) * float(cfg.get("speed", 1.0)),
                               lang="hi" if hi else cfg.get("lang", "en-us"))
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype(np.int16)
    return int(sr), pcm.tobytes()


# UAV-036 website voices: ElevenLabs first, the local Kokoro/Piper voice when it cannot speak. One attempt per
# sentence (no retry loop), the SAME sentence then goes to the local voice - never spoken twice. A failure pauses the
# cloud voice (circuit breaker): credentials / plan / unknown voice 30 min, rate limit / network / timeout 60 s; then
# it is tried again by itself.
EL_STATE = {"down_until": {}, "last_error": {}, "used": {}}
_EL_HARD = (401, 402, 403, 404, 422)


def _el_voice(cfg):
    name = cfg.get("selected") or "jade"
    return name, (cfg.get("voices") or {}).get(name) or {}


def _synthesize_elevenlabs(cfg, text, pace):
    import json as _json
    import time as _time
    import urllib.error
    import urllib.request
    name, v = _el_voice(cfg)
    key = os.environ.get(v.get("key_env", "")) or os.environ.get("ELEVENLABS_API_KEY", "")  # per-voice key overrides the shared one
    vid = os.environ.get(v.get("voice_id_env", ""), "")
    if not key or not vid:
        raise RuntimeError("elevenlabs: key or voice id not configured")
    if _time.time() < EL_STATE["down_until"].get(name, 0):
        raise RuntimeError("elevenlabs: paused after an error - " + EL_STATE["last_error"].get(name, ""))
    text = clean_for_speech(text)
    if not re.search(r"\w", text):
        return None
    body = {"text": text, "model_id": cfg.get("model", "eleven_flash_v2_5"),
            # UAV-040: calm settings - style/speaker boost made the custom voices crackle (~340 glitch jumps/s vs 43/s)
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "use_speaker_boost": False,
                               "speed": {0: 0.9, 1: 1.0, 2: 1.1}.get(pace, 1.0)}}
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{vid}?output_format=pcm_24000",
                                 _json.dumps(body).encode(), {"xi-api-key": key, "Content-Type": "application/json", "User-Agent": "NancyBridge/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=float(cfg.get("timeout", 8))) as r:
            pcm = r.read()
    except urllib.error.HTTPError as e:
        EL_STATE["last_error"][name] = f"HTTP {e.code}"
        EL_STATE["down_until"][name] = _time.time() + (1800 if e.code in _EL_HARD else 60)
        raise RuntimeError(f"elevenlabs HTTP {e.code}")
    except Exception as e:  # noqa: BLE001 - network / timeout
        EL_STATE["last_error"][name] = type(e).__name__
        EL_STATE["down_until"][name] = _time.time() + 60
        raise
    if len(pcm) < 200:
        raise RuntimeError("elevenlabs: empty audio")
    if not EL_STATE["used"].get(name):
        print(f"elevenlabs voice {name}: speaking", flush=True)
    EL_STATE["used"][name] = EL_STATE["used"].get(name, 0) + 1
    return 24000, _even_level(pcm[: len(pcm) // 2 * 2], 24000)


def _even_level(pcm, sr, target_rms=0.09, max_peak=0.8):
    """UAV-040: ElevenLabs voices arrive ~12 dB hotter than Kokoro (RMS 0.25 vs 0.08, peaks at full scale): the browser's
    compressor and Unreal's mixer then distorted them. Bring each sentence to Kokoro's level with headroom, and fade
    10 ms in/out so sentence joins never click."""
    import numpy as np
    x = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    if not len(x):
        return pcm
    rms, peak = float(np.sqrt(np.mean(x * x))), float(np.abs(x).max())
    if rms > 1e-4:
        x *= min(1.0, target_rms / rms, max_peak / max(peak, 1e-4))
    n = min(len(x) // 2, int(sr * 0.01))
    if n:
        ramp = np.linspace(0, 1, n, dtype=np.float32)
        x[:n] *= ramp
        x[-n:] *= ramp[::-1]
    return (np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes()


def synthesize(cfg, text, pace=1):
    """-> (sample_rate, int16 mono bytes) or None. cfg = the active "tts" provider config.
    Short phrases (acknowledgements) are cached, so they play without any delay."""
    if cfg and cfg.get("type") == "elevenlabs":
        try:
            return _synthesize_elevenlabs(cfg, text, pace)
        except Exception as e:  # noqa: BLE001 - the local voice speaks this sentence instead
            name, v = _el_voice(cfg)
            fb = dict(cfg.get("fallback") or {})
            if v.get("kokoro_voice"):
                fb["voice"] = v["kokoro_voice"]               # the selected voice's local look-alike
            if "paused" not in str(e):
                print(f"elevenlabs ({name}) failed, local voice used: {e}", flush=True)
            return synthesize(fb, text, pace) if fb else None
    if not cfg or cfg.get("type") not in ("piper", "kokoro"):
        return None
    key = (text, pace, cfg.get("model"), cfg.get("voice"))
    if len(text) <= 40 and key in _CACHE:
        return _CACHE[key]
    try:
        res = _synthesize_kokoro(cfg, text, pace) if cfg.get("type") == "kokoro" else _synthesize(cfg, text, pace)
    except Exception as e:  # noqa: BLE001 - fall back to Piper if Kokoro fails (missing files, ...)
        fb = cfg.get("fallback")
        if not fb:
            raise
        print("kokoro failed, using fallback voice:", e, flush=True)
        res = _synthesize(fb, text, pace)
    if len(text) <= 40 and res:
        if len(_CACHE) >= 64:                       # short phrases only (acks etc.); never grows without bound
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = res
    return res


def _synthesize(cfg, text, pace):
    text = clean_for_speech(text)
    if not re.search(r"\w", text):
        return None
    if hinglish.is_roman_hindi(text):                       # F21: "aap kaise ho" -> Hindi voice
        text = hinglish.to_devanagari(text)
    from piper import SynthesisConfig
    v = _voice(cfg, language_of(text))
    syn = SynthesisConfig(length_scale=PACE_LENGTH.get(pace, 1.0) * float(cfg.get("length_scale", 1.0)))
    pcm, sr = bytearray(), 22050
    for chunk in v.synthesize(text, syn_config=syn):
        pcm += chunk.audio_int16_bytes
        sr = chunk.sample_rate
    return sr, bytes(pcm)


def warm(cfg):
    """Load the voices in the background at start-up so the first reply is not delayed."""
    if cfg and cfg.get("type") in ("piper", "kokoro"):
        def _w():
            try:
                if cfg.get("type") == "kokoro":
                    _kokoro(cfg)
                else:
                    _voice(cfg, "en")
                if cfg.get("type") == "piper" and cfg.get("model_hi"):
                    _voice(cfg, "hi")                       # F21: no 6 s load on the first Hindi reply
                for phrases in list(ACKS.values()) + (list(ACKS_HI.values()) if (cfg.get("model_hi") or cfg.get("type") == "kokoro") else []):
                    for a in phrases:                       # pre-synthesise the acknowledgements
                        synthesize(cfg, a, 1)
            except Exception as e:  # noqa: BLE001
                print("voice warm-up failed:", e, flush=True)
        threading.Thread(target=_w, daemon=True).start()


# ---------------------------------------------------------------- F6 gestures matched to what she says
# One hint per spoken sentence; Unreal plays the matching additive gesture when the sentence starts.
# Order of the checks = priority. "none" = keep the hands still (people don't gesture on every sentence).
GESTURE_RULES = [
    # honest uncertainty (F10): a small shrug with open palms
    ("shrug", re.compile(r"\b(i'?m not (sure|certain)|not sure|hard to say|it depends|depends on|maybe|perhaps|"
                         r"i don'?t know|no one knows|nobody knows|not certain|could be|might be)\b", re.I)),
    ("open_both", re.compile(r"\?\s*$|\b(what do you think|how about you|would you like|does that help)\b", re.I)),
    ("explain_l", re.compile(r"\b(but|however|on the other hand|instead|although|whereas)\b", re.I)),
    ("beat_r", re.compile(r"\b(first(ly)?|second(ly)?|third(ly)?|finally|also|another|next|then|really|very|"
                          r"important|key|always|never|must|especially)\b", re.I)),
    # talking about herself / her view: hand to the chest
    ("self_r", re.compile(r"\b(i think|i believe|i feel|for me|personally|in my (opinion|view|experience)|"
                          r"i'?d (say|suggest)|my (advice|suggestion))\b", re.I)),
    ("explain_r", re.compile(r"\b(you|your|yourself)\b", re.I)),
]
GESTURE_HI = [("shrug", re.compile(r"(पक्का नहीं|शायद|निर्भर करता|कहना मुश्किल|पता नहीं)")),
              ("open_both", re.compile(r"[?？]\s*$")),
              ("self_r", re.compile(r"(मुझे लगता|मेरे हिसाब से|मेरी राय|मैं सोचती|मेरा मानना|मेरी सलाह)")), ("explain_l", re.compile(r"(लेकिन|परंतु|मगर)")),
              ("beat_r", re.compile(r"(पहला|दूसरा|तीसरा|भी|बहुत|ज़रूरी|जरूरी|हमेशा)")), ("explain_r", re.compile(r"(आप|आपका|आपकी|आपके)"))]


def gesture_hint(sentence):
    if hinglish.is_roman_hindi(sentence):
        sentence = hinglish.to_devanagari(sentence)
    rules = GESTURE_HI if DEVANAGARI.search(sentence) else GESTURE_RULES
    for name, rx in rules:
        if rx.search(sentence):
            return name
    return "explain_r" if len(sentence.split()) > 14 else "none"     # long explanation: a light hand movement


# ---------------------------------------------------------------- F13 / F15: one plan per spoken sentence
# Speech, face mood, gaze, nod and gesture are planned together for each sentence and applied the moment she starts
# saying it (the gesture comes from gesture_hint). Mood = the face model's emotion (Speech2Face), matched to what
# the sentence does: empathy -> gentle concern, good news / greeting -> warm, surprise, uncertainty -> thoughtful,
# advice -> confident; otherwise the model judges the mood from her voice.
PLAN_MOOD = [
    ("sad", 0.55, re.compile(r"\b(sorry to hear|so sorry|that sounds (hard|tough|difficult|painful|stressful|scary)|"
                             r"must (be|have been) (hard|difficult|frustrating|scary)|i understand (how|that|it)|"
                             r"get well|take care of yourself)\b|(दुख हुआ|अफ़सोस|अफसोस|ख्याल रखिए|ख़्याल रखिए)", re.I)),
    ("surprise", 0.7, re.compile(r"\b(wow|amazing|incredible|surprising(ly)?|believe it or not)\b|(वाह)", re.I)),
    ("confused", 0.5, re.compile(r"\b(i'?m not (sure|certain)|not sure|it depends|hard to say|maybe|perhaps)\b|"
                                 r"(शायद|पक्का नहीं|निर्भर करता)", re.I)),
    ("happy", 0.8, re.compile(r"\b(great|glad|happy|wonderful|congratulations|awesome|nice to (meet|hear)|good news|"
                              r"enjoy|welcome|hello|hi there|lovely|fantastic)\b|(बधाई|खुशी|ख़ुशी|बहुत अच्छा|नमस्ते)", re.I)),
    ("confident", 0.7, re.compile(r"\b(make sure|important|always|definitely|the key|best way|i recommend|"
                                  r"you should|remember to)\b|(ज़रूर|जरूर|ज़रूरी|जरूरी|हमेशा)", re.I)),
]
PLAN_NOD = re.compile(r"^\W*(yes|yeah|exactly|of course|absolutely|sure|right|that'?s right|definitely|correct|"
                      r"good question)\b|^\W*(हाँ|जी हाँ|बिल्कुल|ज़रूर|जरूर)", re.I)
PLAN_GLANCE = re.compile(r"^\W*(well|so|hmm+|let me|actually|basically|to be honest|good question)\b|^\W*(अच्छा|देखिए|दरअसल)", re.I)


def sentence_plan(sentence, first):
    """-> {"mood": name|"auto", "mood_scale": 0..1, "glance": bool, "nod": bool}"""
    if hinglish.is_roman_hindi(sentence):
        sentence = hinglish.to_devanagari(sentence)
    mood, scale = "auto", 1.0
    for name, sc, rx in PLAN_MOOD:
        if rx.search(sentence):
            mood, scale = name, sc
            break
    words = len(sentence.split())
    # people look away briefly while forming a longer thought, then back at you
    glance = bool(PLAN_GLANCE.search(sentence)) or (first and words >= 14)
    return {"mood": mood, "mood_scale": scale, "glance": glance, "nod": bool(PLAN_NOD.search(sentence))}


# ---------------------------------------------------------------- listening reaction (what her face shows while she
# is thinking about your message, before she answers): concern / warm / interest / neutral
REACT_CONCERN = re.compile(
    r"\b(sad|upset|worried|anxious|scared|afraid|stressed|depressed|lonely|hurt|hurts|pain|painful|ache|sick|ill|unwell|"
    r"fever|headache|injur\w*|accident|lost my|passed away|died|death|funeral|broke up|divorce|fired|failed|"
    r"can'?t sleep|crying|cried|terrible|awful|bad news|emergency|bleeding|struggl\w*)\b|"
    r"(दुख|दर्द|बीमार|परेशान|चिंता|डर|उदास|बुखार|मौत|गुज़र|रो रह)", re.I)
REACT_WARM = re.compile(
    r"\b(thank(s| you)|great news|good news|got (the|a) job|promot\w*|passed|engaged|married|wedding|baby|birthday|"
    r"congrat\w*|happy|excited|love it|wonderful|amazing|awesome|celebrat\w*|won|graduated|recovered|feel better)\b|"
    r"(धन्यवाद|शुक्रिया|खुश|ख़ुश|बधाई|शादी|जन्मदिन|अच्छी खबर)", re.I)
REACT_QUESTION = re.compile(r"\?\s*$|^\W*(what|why|how|when|where|who|which|can you|could you|do you|is it|are there|"
                            r"tell me|explain)\b|(क्या|क्यों|कैसे|कब|कहाँ|कौन)", re.I)


def listen_reaction(text):
    """-> "concern" | "warm" | "interest" | "neutral" for the person's message (checked in that order)."""
    t = hinglish.to_devanagari(text) if hinglish.is_roman_hindi(text) else text
    if REACT_CONCERN.search(t) or REACT_CONCERN.search(text):
        return "concern"
    if REACT_WARM.search(t) or REACT_WARM.search(text):
        return "warm"
    if REACT_QUESTION.search(t) or REACT_QUESTION.search(text):
        return "interest"
    return "neutral"
