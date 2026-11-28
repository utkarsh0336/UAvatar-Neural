"""Nancy AI bridge - a small local HTTP service between Unreal and a replaceable AI provider (F32).

Unreal never talks to a provider directly and never holds API keys. It talks to this bridge on
127.0.0.1 only:

  GET  /health              -> {"ok", "provider", "model", "provider_ok", "detail"}
  POST /chat   {"text", "style"?, "said_before"?}
                            -> {"job"}           starts a streamed reply (cancels a running one)
                               style = {"pace": 0..2, "expression": 0..2} (F24, 1 = normal);
                               said_before = the part of the interrupted reply the person actually saw
                               (captions are revealed at speaking pace), so the history stays truthful (F4)
  GET  /poll?job=N          -> {"job", "state", "text", "error", "first_token_ms", "total_ms"}
                               state: thinking | streaming | done | error | cancelled
  POST /cancel {"said"?}    -> stop the running reply (keeps what was said so far / what was shown)
  POST /reset               -> clear this session's conversation (nothing is stored on disk) (F8)
  POST /provider {"name"}   -> switch provider at runtime (config is re-read first)
  POST /chat   {"notice"}    -> Nancy says this text herself (e.g. a timer is up), no AI call       (F18)
  GET  /permissions         -> what she may do (actions allow / ask / off, apps, approved documents) (F18)
  GET  /audio?job=N&from=K  -> {"chunks": [{"seq", "sr", "text", "pcm"}], "done", "state"}   (F2 voice)
                               Nancy's speech, one chunk per sentence, as soon as it is synthesised:
                               pcm = base64 16-bit mono. style.voice = 0 turns speech off for a message.

Providers (bridge_config.json): "ollama" (local, free), "openai_compatible" (OpenAI, Gemini,
Groq, LM Studio, llama.cpp server, Ollama /v1 ...), "anthropic", "none". Keys come only from
environment variables named in the config. Standard library only.

Run:  python nancy_bridge.py [--provider NAME] [--port N]
"""
import datetime
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import base64
import queue
import random

import actions
import web_vision
import knowledge_search
import spm_site
import turn_judge
import hinglish
import manners
import medicine_facts
import safety
import voice
import web_lookup

import re as _re

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "bridge_config.json")
PERSONA_PATH = os.path.join(HERE, "persona.txt")

# UAV-005: --web-worker = one real Nancy bridge per website session (started by web/backend, private port). Same
# code, config, models, safety and RAG as the desktop; only the host's devices and actions are not used.
WEB_WORKER = "--web-worker" in sys.argv
WORKER_TOKEN = os.environ.get("NANCY_WORKER_TOKEN", "")
WORKER_READ_TIMEOUT = 20.0         # seconds: socket read timeout per request in worker mode
WEB_FAST_EN = 0.8                  # UAV-033: English-reading confidence that skips the language check (website)
ECHO_GUARD = {"on": True}          # UAV-031: website worker - off only when the browser reports a headset
RESTORE_TURNS = 20                 # UAV-007: prior turns a resumed website conversation brings back (CPU LLM budget)


def worker_config(cfg):
    """Website users never act on this PC: every host action (timers, notes, links, apps) is switched off."""
    integ = cfg.setdefault("integration", {})
    integ["actions"] = {k: "off" for k in list(actions.DEFAULTS) + list((integ.get("actions") or {}).keys())}
    # Owner option 1 (UAV-008): website workers recognise speech on the CPU so live video keeps the graphics card.
    # UAV-036: the website's language model is Groq when a key is configured (the desktop keeps its own choice);
    # the local Ollama model answers whenever Groq cannot (see stream_llm). Voice: ElevenLabs, local voice fallback.
    if os.environ.get("GROQ_API_KEY"):
        local = cfg.get("active_provider")
        cfg["providers"]["groq"] = {"type": "openai_compatible", "base_url": "https://api.groq.com/openai/v1",
                                    "api_key_env": "GROQ_API_KEY", "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b"),
                                    "max_tokens": 600, "fallback": local}
        cfg["active_provider"] = "groq"
    if os.environ.get("ELEVENLABS_API_KEY") or os.environ.get("ELEVENLABS_AMERICAN_API_KEY") or os.environ.get("ELEVENLABS_INDIAN_API_KEY"):
        t = cfg.setdefault("tts", {})
        local_tts = (t.get("providers") or {}).get(t.get("active", "kokoro"))
        t.setdefault("providers", {})["elevenlabs"] = {
            "type": "elevenlabs", "model": os.environ.get("ELEVENLABS_MODEL", "eleven_flash_v2_5"), "selected": "jade",
            "voices": {"anika": {"key_env": "ELEVENLABS_INDIAN_API_KEY", "voice_id_env": "ELEVENLABS_INDIAN_VOICE_ID", "kokoro_voice": "hf_alpha"},
                       "jade": {"key_env": "ELEVENLABS_AMERICAN_API_KEY", "voice_id_env": "ELEVENLABS_AMERICAN_VOICE_ID", "kokoro_voice": "af_heart"}},
            "fallback": local_tts}
        t["active"] = "elevenlabs"
    lc = cfg.setdefault("listening", {})
    lc["stt_device"] = os.environ.get("NANCY_WORKER_STT_DEVICE", "cpu")
    lc["stt_model"] = os.environ.get("NANCY_WORKER_STT_MODEL", "small")
    return cfg


LOCK = threading.Lock()
STATE = {
    "config": None,
    "provider": None,
    "history": [],          # [{"role", "content"}] - this session only, never written to disk (F8)
    "job": 0,               # id of the latest reply job
    "jobs": {},             # job id -> {"state", "text", "error", ...} (last few kept)
    "cancel": threading.Event(),
    "gen": 0,               # bumped by /reset: a reply started before it never writes into the new session
    "reply_lang": "en",     # LANG-001: Nancy's reply language - English unless the person asks (session only)
    "kb_product": None,     # RAG-003d: the product of this session's last company answer (in memory, cleared on reset)
    "answer_sources": [],   # RAG-003d: the sources of the last ANSWER ("where did you get that?"), [] = none
}
# F10 honesty: the small local model sometimes invents sources ("According to the American Medical Association,
# ..."). When no web lookup was made for this answer, such unverified attributions are removed before they are
# shown or spoken; with a lookup only "according to Wikipedia" (what was actually fetched) is allowed.
_NAME = r"(the\s+)?[A-Z][\w&.'-]*(\s+(of|for|and|on|the|&)?\s*[A-Z][\w&.'-]*){0,6}"
# QA 2026-11-21: common shapes after the name - "(WHO)", "WHO guidelines", "Mayo Clinic experts", "Stanford University
# researchers". NO place after the name (review 82, after reviews 78-81): "As per AIIMS, Delhi, ..." removes only
# "As per AIIMS," - every place rule tried lost a real word of some answer ("Delhi, as well as Mumbai", "Delhi, and
# Mumbai", "Delhi, Agra, and Kanpur"); a city spoken too many is far better than a word lost.
SOURCE_DESC = ("guidelines", "guideline", "experts", "researchers", "scientists", "doctors", "data", "report",
               "reports", "study", "studies", "research", "recommendations", "survey", "figures", "statistics")
_NAME_TAIL = (r"(\s*\([A-Z][\w&.'-]*\))?(\s+(" + "|".join(SOURCE_DESC) + r"))?")
_ATTRIB = [
    # "According to the American Medical Association, ..." (attribution clause ending in a comma)
    _re.compile(r"\b([Aa]ccording to|[Aa]s reported by|[Aa]s per)\s+" + _NAME + _NAME_TAIL + r"\s*,\s*"),
    # "A study by Harvard University found that ..." / "Research from X shows that ..."
    _re.compile(r"\b([Aa]\s+((recent|new|large)\s+)?study|[Rr]esearch)\s+(by|from)\s+" + _NAME + _NAME_TAIL +
                r"\s+(found|shows|showed|suggests|suggested)\s+that\s+"),
]


# Stage directions ("(smiles warmly)", "*nods*", "(Nancy appears on screen...)") would be read out by the voice and
# instantly give her away as a script; the persona forbids them but the small models still write some.
# Only a WHOLE direction is removed: the bracket / single-asterisk text must START with an action verb (or
# "Nancy/she" + verb, or a lone manner adverb). Qualifiers inside advice stay: "(warm, not hot)",
# "(lean meat, fish, lentils)", "(look for the label)", and **bold** text is never touched.
_ACTION_VERB = (r"(smiles?|smiling|smiled|nods?|nodding|nodded|laughs?|laughing|laughed|chuckles?|chuckling|"
                r"pauses?|pausing|paused|appears?|appearing|leans?\s+(in|forward|back|closer)|leaning|"
                r"gestures?|gesturing|looks?\s+(at|up|down|away|around|over|thoughtful\w*|concerned)|sighs?|sighing|"
                r"tilts?|tilting|winks?|winking|grins?|grinning|claps?|waves?|waving|shrugs?|shrugging|giggles?|"
                r"giggling|beams?|beaming)")
_ACTION_START = r"\s*((Nancy|she|I)\s+)?" + _ACTION_VERB + r"\b"   # UAV-024: "*I smile ...*" too
_ADVERB_ONLY = r"\s*(warmly|gently|softly|kindly|cheerfully|thoughtfully|reassuringly)\s*"
_DIR_NOUN = r"(smile|smiles|nod|nods|laugh|laughs|chuckle|chuckles|sigh|sighs|grin|grins|wink|winks|pause|pauses|" \
            r"shrug|shrugs|giggle|giggles|look|glance|tilt of the head|head tilt)"
_DIR_ADJ = r"(warm|warmly|gentle|gently|soft|softly|small|slight|slightly|big|kind|friendly|reassuring|knowing|" \
           r"brief|quick|little|thoughtful|light|bright|wide|shy|playful)"
# "(with a warm smile)", "(a gentle nod)", "(soft laugh)", "*a small smile*" - ONLY direction words, nothing else
_DIR_PHRASE = r"\s*((with|giving|gives)\s+)?(an?\s+)?(" + _DIR_ADJ + r"[\s,]+){0,2}" + _DIR_NOUN + r"\s*"
_DIR_PHRASE_STAR = (r"\s*(((with|giving|gives)\s+)(an?\s+)?|(an?\s+)|(" + _DIR_ADJ + r"[\s,]+))(" + _DIR_ADJ +
                    r"[\s,]+){0,2}" + _DIR_NOUN + r"\s*")
_STAGE = _re.compile(r"(?<!\*)\*(?!\*)(?:" + _ACTION_START + r"[^*\n]{0,160}|" + _ADVERB_ONLY + r"|" + _DIR_PHRASE_STAR +
                     r")\*(?!\*)|\((?:" + _ACTION_START + r"[^)]{0,160}|" + _ADVERB_ONLY + r"|" + _DIR_PHRASE + r")\)",
                     _re.I)


_META = _re.compile(r"\(\s*(web results?|sources?|search results?)\b[^)]{0,80}\)", _re.I)   # "(Web results, ...)"


# owner 2026-11-17: Nancy never swears at anyone. The persona forbids it; as a safety net any swear word in the AI's
# text is removed before it is spoken or shown (only the word - the one exception to "never change the AI's answer").
# Mild or medical words ("bloody stool", "kutta" = dog, "saala" = brother-in-law) are deliberately NOT on the list.
SWEAR = _re.compile(
    # review 33: whole words with their usual endings only - names that only look alike stay ("Fukushima", "Fukuoka",
    # "Randi Zuckerberg", "Lund University", "Loda", "Kamina", "गांडीव"); Hindi words only as whole words
    r"\b(?:f+u+c*k+(?:s|ed|er|ers|ing|in|face|head|wit|off|up)?|motherf\w*|sh[i1]t+(?:ty|head|s)?|bullshit|"
    r"b[i1]tch(?:es|y|ing)?|bastards?|assholes?|arseholes?|cunts?|dickheads?|crap(?:py)?|(?:god)?damn(?:ed)?(?:\s*it)?|"
    r"(?:god)?dammit|wtf|stfu|sluts?|whores?|dumbass\w*|jackass\w*|"
    r"chut[iy]+[ae]?|chutiy\w*|madarch\w*|maderch\w*|behen?ch\w*|bhen?ch\w*|benchod\w*|bhosd\w*|bhosad\w*|gaa?ndu|"
    r"hara+mi|haramzad\w*|kutiya)\b|"
    r"(?<![\u0900-\u097f])(?:चूतिय\S*|चुतिय\S*|मादरचो\S*|बहनचो\S*|भेनचो\S*|भोसड़\S*|भोसडी\S*|गांडू|गाँडू|गांड|गाँड|"
    r"लौड़ा|लौडा|लौड़े|रंडी|हरामी|हरामज़ाद\S*|हरामजाद\S*|कमीना|कमीने|कमीनी|कुतिया)(?![\u0900-\u097f])|"
    r"\bf[*#@]+(?:c?k)?\w*|\bs[h*][*#@]+t\w*|\bb[*#@]+tch\w*", _re.I)


def unswear(text):
    """The text without swear words (and without the stray punctuation a removed word leaves)."""
    new = SWEAR.sub("", text)
    if new != text:
        new = _re.sub(r"[ \t]+([,.!?।])", r"\1", new)
        new = _re.sub(r",(?:\s*,)+", ",", new)
        new = _re.sub(r"(^|[.!?।]\s*),\s*", r"\1", new)
    return new


# a background search that found nothing: neutral - no refusal, and nothing to cite (docs/Listening_Rules.md)
NO_WEB_NOTE = ("(No web results are used for this question: answer from your own knowledge as usual; do not mention a "
               "web search, web results or links.)")
# the AI never writes links - the bridge appends the real ones it used ("Sources:"); a link it writes anyway is removed:
# a Markdown link keeps its words, a bare address goes (live check 2026-11-19: an invented cancer.org.in link)
_MD_LINK = _re.compile(r"\[([^\]\n]{1,200})\]\(\s*(?:https?://|www\.)[^)\s]*\s*\)")
_BARE_URL = _re.compile(r"(?:https?://|www\.)[^\s)\]]+")


def strip_links(text):
    return _BARE_URL.sub("", _MD_LINK.sub(r"\1", text or ""))


# an unfinished source phrase: "According to the World Health" (its comma not here yet) / "A study by Harvard
# University" ("found that" not here yet) - held back while the reply arrives, like an unfinished "(": the guard can
# only remove it once complete, and a piece cut early would already have SPOKEN its start (review 74)
_ATTRIB_OPEN = _re.compile(r"\b([Aa]ccording to|[Aa]s reported by|[Aa]s per|[Aa]\s+(recent\s+)?study\s+(by|from)|"
                           r"[Rr]esearch\s+(by|from))\b")
_NAME_WORD = _re.compile(r"[A-Z][\w&.'-]*")             # one word of _NAME ("World", "U.S.", "Dr.")
_NAME_ACR = _re.compile(r"\([A-Z][\w&.'-]*\)")            # "(WHO)"
_NAME_JOIN = ("of", "for", "and", "on", "the", "&")       # ... and the small words between them
_STUDY_VERBS = ("found", "shows", "showed", "suggests", "suggested")


def _may_become_source(tail, study):
    """Hold the text after the opener? True while it can still become what the source guard (_ATTRIB) removes:
    "<Name>[ (ACR)][ guidelines / experts ...]," (according to / as per / as reported by) or "<Name>[ (ACR)]
    [ researchers ...] found that " (a study by / research from) - read word by word, the last word may still be
    arriving. Any other word ends the hold
    ("According to Indian guidelines adults ..." - QA: held a sentence the guard keeps, 2.2 s of silence).
    This runs BEFORE the guard, so a finished phrase is removed whole."""
    words = tail.split()
    open_end = bool(words) and not tail[-1:].isspace()     # the last word may still grow
    state, names = "name", 0
    joins_etc = _NAME_JOIN + SOURCE_DESC + (_STUDY_VERBS if study else ())
    for n, w in enumerate(words):
        last = open_end and n == len(words) - 1
        comma = w.endswith(",")
        core = w[:-1] if comma else w
        lw = core.lower()
        if state in ("name", "desc"):
            if state == "name" and n == 0 and lw == "the" and not comma:
                continue
            if state == "name" and (_NAME_WORD.fullmatch(core) or (names and _NAME_ACR.fullmatch(core))):
                names += 1
            elif state == "name" and names and lw in _NAME_JOIN and not comma:
                continue
            elif names and lw in SOURCE_DESC and state == "name":
                state = "desc"
            elif study and names and lw in _STUDY_VERBS and not comma:
                state = "verb"
                continue
            elif last and not comma and (
                    (not names and ("the".startswith(lw) or core[:1].isupper())) or
                    (names and (any(x.startswith(lw) for x in joins_etc) or core.startswith("(")))):
                return True                                   # "t" of "the", "guide" of "guidelines": wait for it
            else:
                return False
            if names > 8:
                return False
            if comma:
                return False                                  # "<Name>," complete: the guard removes it (a study:
                #                                               "a study by X," is not what it removes)
        elif state == "verb":
            if lw == "that" and not last:
                return False                                  # complete: the guard removes it
            return bool(last and "that".startswith(lw))
    return state in ("name", "desc", "verb")


def _hold_attribution(text):
    for m in _ATTRIB_OPEN.finditer(text):
        study = not m.group(0).lower().startswith(("according", "as "))     # "A study by" / "Research from"
        if _may_become_source(text[m.end():], study):
            return text[:m.start()]
    return text


def stream_text(raw, allowed=()):
    """The reply as it may be shown / spoken WHILE it arrives: an unfinished source phrase held back (before the guard,
    so a finished one is removed whole), unchecked sources removed, stage directions held / removed."""
    return strip_stage(guard_attributions(_hold_attribution(raw), allowed), streaming=True)


# UAV-033: a whole sentence that only narrates her own gesture, without brackets ("I look directly at the camera and
# smile.", "I smile warmly.", "I nod.") - she performs gestures, she does not describe them. Only complete sentences
# made of these words are removed; real speech ("I smile when I hear that.", "I wave goodbye to ...") is kept.
_G = r"(?:smile|nod|grin|wink|wave|chuckle|laugh|beam|lean in|lean forward|tilt my head)"
_ADV = r"(?:\s+(?:warmly|softly|gently|brightly|kindly|slightly|reassuringly|politely))"
_NARRATION = _re.compile(r"(?:^|(?<=[.!?]\s))\s*I\s+(?:" + _G + _ADV + r"?(?:\s+and\s+" + _G + _ADV + r"?)?"
                         r"|(?:look|gaze|glance)\s+(?:directly\s+|right\s+|straight\s+)?(?:at|into)\s+the\s+camera"
                         r"(?:\s+and\s+" + _G + _ADV + r"?)?)\s*[.!](?=\s|$)")


def strip_stage(text, streaming=False):
    text = unswear(_META.sub("", _NARRATION.sub("", _STAGE.sub("", strip_links(text)))))
    if streaming:                                   # hold back an unfinished "(..." or "*..." until it is complete
        for opener, closer in (("(", ")"), ("*", "*")):
            k = text.rfind(opener)
            if k >= 0 and closer not in text[k + 1:] and (opener == "(" or text.count("*") % 2):
                text = text[:k]
    return _re.sub(r"^\s+", "", _re.sub(r"[ \t]{2,}", " ", text))


# The AI never sets, changes or cancels a timer / reminder / note itself - the app's own code does, and confirms it
# in fixed words (actions.py). The small models still write "Your reminder has been cancelled", "I'll let you know
# when 10 minutes are up" or "Would you like me to set it?" - the person would believe something happened.
# Rule (docs/Listening_Rules.md): Nancy NEVER deletes or changes a sentence of the AI's answer (medical advice must
# never be lost). When the answer seems to claim, promise or offer an action that was not carried out, ONE fixed line
# is added at the END, after the answer is complete - spoken last, so speech and captions always match. Detection is
# deliberately broad: a false alarm costs only that extra line.
_ACT_THING = r"(timers?|reminders?|alarms?|countdowns?)"
_ACT_DONE = (r"(set|started|cancel+ed|stopped|removed|deleted|scheduled|created|added|turned off|switched off|saved|"
             r"noted|written down|put)")
_ACT_DO = r"(set|start|cancel|stop|remove|delete|schedule|create|turn off|switch off|put|save)"   # "remind": below
_TELL = r"(?!\s+(?:that|of|how|why|what|about)\b)"     # "remind you that / of ..." is telling, not a promise
_ACT_CLAIM = _re.compile(
    # "I've set that up for you", "I set a reminder for you", "I cancelled the timer", "I've gone ahead and ..."
    r"\bI(?:'ve| have| just| already|'ve just|'ve already| went ahead and| have gone ahead and)?\s+" + _ACT_DONE +
    r"\b(?!\s+(?:taking|using|eating|drinking|smoking|feeling))|\bI'?ve gone ahead\b|"
    # doing it right now: "I'm setting it now", "I am cancelling the reminder"
    r"\bI(?:'m| am)\s+(?:now\s+)?(?:setting|starting|cancel+ing|scheduling|adding|creating|putting|stopping|removing)\s+"
    r"(?:it|that|this|up|a|an|the|your|one)\b|"
    # promises: "I'll remind you", "I'll make sure to remind you", "I'll let you know when ...", "I'll set it"
    r"\bI(?:'ll| will|'m going to| am going to)\s+(?:also\s+|make sure to\s+|be sure to\s+)?(?:remind|notify|ping|alert|"
    r"buzz|wake)\s+you\b" + _TELL + r"|"
    r"\bI(?:'ll| will|'m going to| am going to)\s+(?:also\s+|make sure to\s+)?(?:let you know|tell you|call you)\s+"
    r"(?:when|once|in|at|after|as soon)\b|"
    r"\bI(?:'ll| will|'m going to| am going to)\s+(?:go ahead and\s+)?" + _ACT_DO + r"\b(?!\s+(?:taking|using))" +
    _TELL + r"|"
    # offers: "Would you like me to set it?", "Shall I set a reminder?", "Want me to cancel it?"
    r"\b(?:would you like me to|do you want me to|want me to|shall I|should I|I can|I could|let me)\s+"
    r"(?:go ahead and\s+)?(?:set|start|cancel|remind|schedule|create|put)\b(?=[^.!?\n]{0,40}\b(?:" +
    _ACT_THING[1:-1] + r"|it|that|one|for you|in \d|at \d)\b)" + _TELL + r"|"
    r"\b(?:would you like me to|do you want me to|want me to|shall I|should I|I can|I could|let me)\s+add\s+"
    r"(?:a |an |the |your )?(?:\w+\s+)?" + _ACT_THING + r"|"
    # states, with a helper verb: "Your timer is running", "Alright, your timer's on", "The alarm has been set"
    r"\b" + _ACT_THING + r"(?:'s|\s+is|\s+has been|\s+was|\s+will be|\s+have been)\s+(?:now\s+|all\s+)?"
    r"(?:running|on|set|started|cancel+ed|scheduled|ticking|counting|going|stopped|removed|done)\b|"
    r"\b" + _ACT_THING + r"\s+will\s+(?:ring|go off|sound|beep|remind)\b|"
    # a bare fragment: "Reminder set!", "Sure! Timer started for 10 minutes.", "Got it - reminder for 5 pm."
    r"(?:^|[.!?]\s+|\W\s)(?:(?:sure|okay|ok|done|great|got it|alright)\W+)*(?:a |an |the |your )?(?:\d+[ -]\w+\s+)?" +
    _ACT_THING + r"\s+(?:(?:set|started|cancel+ed|scheduled|removed|stopped)\b|(?:for|in|at)\s+[\w :.-]{1,20}\W*$)|"
    r"^\W*(?:(?:great|okay|ok|sure|alright|perfect|right)\W+)?(?:done|all set|consider it done)\W*$|"
    # time-keeping promises without a timer word: "10 minutes, starting now", "I'll keep track of the time for you",
    # "I'll give you a shout in 10 minutes"
    r"\bstarting now\b|\bkeep(?:ing)? track of (?:the )?time\b|\bcount(?:ing)? down\b|"
    r"\bI(?:'ll| will)\s+give you a (?:shout|call|buzz|nudge|heads[- ]up|ring)\b", _re.I | _re.M)
ACTION_NOTE = ("Just so you know, I haven't set or cancelled anything - say \"Set a timer for 10 minutes\" or "
               "\"Cancel my reminder\" to do it.")
# the same in Hindi (Hinglish captions are romanised from it like the rest of the answer); the commands stay English
ACTION_NOTE_HI = ("बस बता दूँ, मैंने कुछ भी सेट या रद्द नहीं किया है - ऐसा करने के लिए कहिए \"Set a timer for 10 minutes\" "
                  "या \"Cancel my reminder\"।")


# review 20: TOPIC-based, not a phrase list (the AI always finds new wording): the line is added whenever the
# conversation is about a timer / reminder and nothing was carried out. The claim patterns above stay only as an extra
# trigger for answers without a topic word ("I'll give you a shout in 10 minutes" asked about pasta is caught by the
# person's "10 minutes"; "Done!" by the patterns).
# Hindi / Hinglish: "याद दिला(ना / ऊँगी)" / "yaad dila" (remind) is the topic too. (No \b around Devanagari: its
# vowel signs are not word characters.)
_TOPIC_WORD = _re.compile(r"\b" + _ACT_THING + r"\b|टाइमर|रिमाइंडर|अलार्म|याद\s*दिला|\by+a+d\s+dil+a+", _re.I)
# a Hindi / Hinglish promise: "बता दूँगी", "याद दिला दूँगी", "jaga dungi" (I'll tell / remind / wake you)
_HI_CLAIM = _re.compile(r"(?:बता|याद\s*दिला|जगा|उठा)\s*(?:दूँगी|दूंगी|दूँगा|दूंगा|दिया|दी)|"
                        r"\b(?:bata|yaad\s+dila|jaga|utha)\s+(?:d[ou]+ngi|d[ou]+nga|diya|di)\b", _re.I)
# a clause about the PAST: its at / for / later time is not something to watch ("I took paracetamol at 2 pm", "I slept
# for 3 hours"). Helper words (was / were / had / did / got) are left out: "I was told to ...", "I've got to ..."
_PAST = _re.compile(r"\b(?:took|ate|drank|slept|woke|went|started|finished|used|gave|felt|"
                    r"yesterday|last night|ago|earlier|this morning)\b", _re.I)
_CLAUSES = _re.compile(r"[,;.!?]+|\band\b|\bbut\b", _re.I)
_UNITS = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?)"
_NUMW = r"(?:\d+(?:\.\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty|forty|sixty|" \
        r"half an?|a few|a couple of)"
# review 22: a time with in / after / within / needs / takes / from now is ALWAYS still to come
_TIME_AHEAD = _re.compile(r"(?<!every )(?<!each )\b(?:in|after|within|needs?|takes?)\s+" + _NUMW + r"[\s-]+" +
                          _UNITS + r"\b|\b\d+[\s-]?" + _UNITS + r"\s+(?:timer|from now)\b", _re.I)
# ... only at / for / by / later times can be in the past (then the clause says so)
_TIME_AT = _re.compile(r"(?<!every )(?<!each )\bfor\s+" + _NUMW + r"[\s-]+" + _UNITS + r"\b|\b\d+[\s-]?" + _UNITS +
                       r"\s+later\b|\b(?:at|by)\s+\d{1,2}(?::\d\d)?\s*(?:am|pm|o'?clock)?\b"
                       r"(?!\s*(?:mg|ml|%|years?|weeks?|days?))", _re.I)
# Hindi / Hinglish time still to come: "10 मिनट में", "दस मिनट बाद", "आधे घंटे बाद", "das minute baad", "10 minute mein"
# - not "हर 6 घंटे में" / "har 6 ghante mein" (every 6 hours)
_HI_NUM = (r"(?:[0-9०-९]+|एक|दो|तीन|चार|पाँच|पांच|छह|छः|सात|आठ|नौ|दस|पंद्रह|बीस|पच्चीस|तीस|चालीस|पैंतालीस|पचास|साठ|"
           r"आधा|आधे|डेढ़|ढाई|कुछ)")
_HI_NUM_R = r"(?:\d+|ek|do|teen|tin|char|chaar|paanch|panch|chhe|cheh|saat|aath|nau|das|pandrah|bees|bis|tees|chalis|" \
            r"pachas|pachaas|saath|aadha|aadhe|adha|adhe|dedh|dhai|kuch)"
_HI_TIME = _re.compile(r"(?<!हर )(?<!हर)(?<![0-9०-९])" + _HI_NUM + r"\s*(?:मिनट|घंटे|घंटा|घण्टे|घण्टा|सेकंड|सेकेंड)\s*(?:के\s*)?"
                       r"(?:में|मे|बाद)|(?<!har )(?<!every )\b" + _HI_NUM_R +
                       r"\s*(?:minute?s?|mins?|minat|ghante|ghanta|ghante|hours?|ghanton|seconds?|secs?|sec)\s+(?:ke\s+)?"
                       r"(?:mein|me|main|baad|bad)\b", _re.I)


def _time_to_come(asked):
    """A time in the person's message that is still to come / to be watched - not one in a clause about the past."""
    for c in _CLAUSES.split(asked or ""):
        if _TIME_AHEAD.search(c) or _HI_TIME.search(c) or (_TIME_AT.search(c) and not _PAST.search(c)):
            return True
    return False


def action_note_needed(text, asked=""):
    """True when the line is needed (see above): the person's message names a timer / reminder / alarm or a time still
    to come, the answer names a timer / reminder / alarm, or the answer seems to claim / promise / offer an action
    (English or Hindi / Hinglish)."""
    asked, text = asked or "", text or ""
    return bool(_TOPIC_WORD.search(asked) or _time_to_come(asked) or _TOPIC_WORD.search(text)
                or _ACT_CLAIM.search(text) or _HI_CLAIM.search(text))   # a time in the answer: not (review 23)


def with_action_note(text, asked="", hindi=False):
    """The AI's answer exactly as written, plus the one fixed line at the end when it is needed (only call this when
    nothing was carried out for the message). hindi: a Hindi / Hinglish conversation -> the line in Hindi."""
    note = ACTION_NOTE_HI if hindi else ACTION_NOTE
    if not (text or "").strip() or not action_note_needed(text, asked) or text.rstrip().endswith(note):
        return text
    return (text.rstrip() + " " + note).strip()


_GENERIC_SOURCE_WORDS = {"the", "news", "daily", "online", "com", "org", "net", "times", "post", "today", "live",
                         "media", "network", "channel", "according", "reported", "study", "research", "and", "for"}


def guard_attributions(text, allowed=()):
    """Remove "According to <Name>, ..." / "A study by <Name> found that ..." unless <Name> is one of `allowed`
    (the sources a web lookup actually returned - e.g. Wikipedia, The Hindu)."""
    def _norm(x):                             # lower case, no "the", no punctuation, single spaces
        words = _re.findall(r"[a-z0-9\u0900-\u097f]+", (x or "").lower())
        return " ".join(w for w in words if w != "the")

    names = set()
    for a in allowed:                         # "The Indian Express" -> "indian express"; "BBC News" -> "bbc"
        words = _norm(a).split()
        while len(words) > 1 and words[-1] in _GENERIC_SOURCE_WORDS:
            words.pop()                       # trailing "news", "online", "com" ... are not the name
        if words:
            names.add(" ".join(words))

    def _keep(m):
        said = " " + _norm(m.group(0)) + " "
        return m.group(0) if any(" " + n + " " in said for n in names) else ""
    for rx in _ATTRIB:
        text = rx.sub(_keep, text)
    # capitalise a sentence that now starts lower-case - not after "U.K." / "Dr." in the middle of one (review)
    import voice

    def _cap(m):
        dot = m.start(1) + m.group(1).find(".") if "." in m.group(1) else -1
        if dot >= 0 and voice.abbreviation(text, dot):
            return m.group(0)
        return m.group(1) + m.group(2).upper()
    return _re.sub(r"(^|[.!?]\s+)([a-z])", _cap, text)


def log_speech():
    """The setting "log_speech" (bridge_config.json): true = bridge_log.txt may contain what people say (development),
    false = it never does - only lengths (use false in any medical setting)."""
    return bool((STATE.get("config") or {}).get("log_speech", False))     # never the words unless switched on


def said(text, limit=None):
    """Words that came from a person (or repeat them: a reminder, a note), for the log: the text (cut to `limit`), or
    with log_speech off only its FULL length."""
    text = text or ""
    if log_speech():
        return text[:limit] if limit else text
    return f"<{len(text)} chars, not logged>"


def log_heard(e):
    log(f"heard ({e['lang']}, confidence {e['confidence']}): {said(e['text'], 80)}")
    if e.get("stopped"):
        # timing (owner 2026-11-19): from the moment the person stopped talking - the turn's end pause + Whisper
        now = time.time()
        STATE["last_heard"] = {"text": e.get("text") or "", "stopped": e["stopped"], "at": now}
        log(f"timing: text ready {now - e['stopped']:.1f} s after the person stopped ({e.get('seconds', 0):.1f} s of "
            f"speech)")


def heard_stop(text):
    """When the person stopped saying this message (a spoken turn heard in the last minute), else None."""
    h = STATE.get("last_heard")
    if h and h["text"] and h["text"].strip() in (text or "") and time.time() - h["at"] < 60:
        return h["stopped"]
    return None


JUDGE = turn_judge.TurnJudge()      # the Stop verdict per turn (shared with tools/fake_bridge.py)


def note_stop():
    """The person pressed Stop: each turn still being spoken remembers the time (its first Stop)."""
    with LOCK:
        JUDGE.note_stop()


def judge_turn(e):
    """Track the turns being spoken; a speech_end gets the Stop verdict ("stopped_before_stop"). Call before the event
    is handed to the app."""
    with LOCK:
        JUDGE.judge(e)


def speaking_turns():
    with LOCK:
        return set(JUDGE.speaking)


def mic_state(listener):
    """The state /mic reports. "hearing" comes straight from the listener (it is in a turn right now) - nothing kept
    separately that could stay "hearing" after a turn was cut off (mic off, an error, a reconnect)."""
    st = MIC["state"]
    if st in ("listening", "hearing", "off"):
        if not MIC["enabled"]:
            return "off"
        return "hearing" if getattr(listener, "state", "idle") == "hearing" else "listening"
    return st                                       # "no microphone", "error", "reconnecting", ...


def log(msg):
    try:
        print(time.strftime("%H:%M:%S"), msg, flush=True)
    except (UnicodeEncodeError, ValueError, OSError):
        try:
            enc = getattr(sys.stdout, "encoding", None) or "ascii"
            print(time.strftime("%H:%M:%S"), str(msg).encode(enc, "replace").decode(enc), flush=True)
        except Exception:  # noqa: BLE001 - logging must never take a job down
            pass


def load_config():
    with open(CONFIG_PATH, encoding="utf-8-sig") as f:
        return json.load(f)


# F24: the person's chosen pace / expression intensity, added to the persona for each message.
STYLE_PACE = {
    0: "The person chose a SLOW pace: use short, simple sentences, one idea at a time, and keep the reply brief.",
    2: "The person chose a FAST pace: be concise and get to the point quickly, without filler.",
}
STYLE_EXPRESSION = {
    0: "The person chose SUBTLE expression: keep your tone calm and understated; no exclamation marks.",
    2: ("The person chose LIVELY expression: be warm, upbeat and expressive, and show enthusiasm where it fits "
        "(an occasional exclamation mark is fine). Stay sincere, never over the top."),
}


def persona(style=None):
    with open(PERSONA_PATH, encoding="utf-8-sig") as f:
        text = f.read()
    style = style or {}
    extra = [STYLE_PACE.get(_level(style.get("pace"))), STYLE_EXPRESSION.get(_level(style.get("expression")))]
    extra = [e for e in extra if e]
    if extra:
        text += "\n\nCurrent conversation settings:\n- " + "\n- ".join(extra)
    return text


HINDI_NOTE = ("Reply in Hindi. You are a woman: use feminine verb forms for yourself (for example \"मैं बताती हूँ\", "
              "\"मैं समझ गई\"). Address the person politely as आप, and do not assume their gender. Greet only if they "
              "greet you; do not start every reply with नमस्ते. Keep the Hindi simple and natural.")
# the date/time goes only with messages that need it; otherwise the small model drags it into answers
TIME_WORDS = _re.compile(r"\b(time|date|day|today|tonight|tomorrow|yesterday|week|weekend|month|year|morning|"
                         r"evening|afternoon|night|now|current|latest|recent|news|age|old|birthday|deadline|"
                         r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|"
                         r"(आज|कल|समय|टाइम|तारीख|दिन|हफ़्ते|हफ्ते|महीने|साल|सुबह|शाम|रात|अभी)", _re.I)


# F9 adaptive explanation: signals in the person's message -> how to explain this time
CONFUSED = _re.compile(r"\b(i (still )?(don'?t|do not|didn'?t) (understand|get it|follow)|not clear|confus|too (complicated|"
                       r"technical|hard)|simpler|in simple (words|terms)|what do you mean|eli5|like i'?m (5|five|a child)|"
                       r"lost me)\b|(समझ नहीं|समझ में नहीं|आसान शब्दों|सरल भाषा)", _re.I)
EXPERT = _re.compile(r"\b(technically|in detail|detailed|mechanism|pathophysiology|as a (doctor|nurse|engineer|scientist|"
                     r"developer)|i'?m a (doctor|nurse|engineer|scientist|developer|physician)|precise|scientific(ally)?)\b", _re.I)
MORE = _re.compile(r"\b(tell me more|go on|more details?|elaborate|expand on|keep going)\b|(और बताइए|और बताओ|विस्तार से)", _re.I)


# RAG-008c: "Hello I am Nancy." only when greeted / asked who she is (the note goes with THAT message only)
GREETED_RE = _re.compile(r"^\s*(hi|hii+|hello|hey|hallo|namaste|namaskar|good (morning|afternoon|evening))\b|"
                       r"\bwho are you\b|\bwhat('?s| is) your name\b|\bintroduce yourself\b|\b(aap|tum) kaun\b|"
                       r"^\s*(नमस्ते|नमस्कार|हैलो|हेलो)|(आप|तुम) कौन", _re.I)
INTRO_WORDS = "Hello I am Nancy."
INTRO_NOTE = ('The app has already greeted the person with "Hello I am Nancy." - do not introduce yourself again; '
              'just continue warmly.')
_INTRO = _re.compile(r"^\s*(?:hello|hi)?[,!.\s]*i(?:\s+am|'m)\s+nancy\b[.!,]?\s*", _re.I)
# After the bridge's own "Hello I am Nancy." (RAG-004f, QA re-test 3 / Review 87):
_HEAD = _re.compile(r"^Hello I am Nancy\.\s*")
_LONE_GREET = _re.compile(r"^(?:hello|hi|hey|namaste|namaskar|नमस्ते|नमस्कार|हैलो)(?:\s+(?:there|ji|जी))?\s*[!.।,]\s*",
                          _re.I)                     # the AI's own "Hello!" / "Namaste!" (not said twice)
_INTRO_REPEAT = _re.compile(                          # the AI's repeat of the introduction (EN / HI / Hinglish)
    r"^(?:(?:(?:hello|hi|namaste)[,\s]+)?i(?:\s+am|'m)\s+nancy\b|(?:main|mai|mein)\s+nancy\s+(?:hoon|hun|hu)\b|"
    r"mera\s+naam\s+nancy\s+hai\b|मैं\s+नैन्सी\s+(?:हूँ|हूं|हू)|मेरा\s+नाम\s+नैन्सी\s+है)"
    # the whole sentence ONLY when the rest is a known short role phrase ("your assistant", "aapki madad ke liye");
    # otherwise just the name part (+ "and" / "aur") - the answer in that sentence always stays
    r"(?:[,\s]+(?:your\s+(?:(?:friendly|virtual|health|personal|ai|digital)\s+){0,2}(?:assistant|helper|companion)|"
    r"(?:and\s+)?(?:i'?m\s+|i\s+am\s+)?here\s+to\s+help(?:\s+you)?|aapki\s+(?:sahayak|sahayika|assistant|madad\s+ke\s+liye)|"
    r"आपकी\s+(?:सहायक|सहायिका|मदद\s+के\s+लिए))\s*[.!?।]|\s*[.!।]|[,\s]*(?:(?:and|aur|और)\s+)?)\s*", _re.I)
_HOLD_CHARS = 60      # the longest intro + role phrase is shorter: decided before any of it is shown or spoken


def strip_intro(text, greeted, streaming=False):
    """Greeting: the bridge's own "Hello I am Nancy." stays; right after it the AI's lone greeting and its repeat of
    the introduction are removed - only a known role phrase with it, never the answer. While the reply streams,
    the first words after the bridge's own are held back until that is decided, so nothing is spoken that the
    captions then drop. Anything else never starts with "(Hello) I am Nancy." (removed)."""
    text = text or ""
    if not greeted:
        return _INTRO.sub("", text, count=1)
    m = _HEAD.match(text)
    if not m:
        return text
    head, rest = text[:m.end()], text[m.end():]
    rest = _LONE_GREET.sub("", rest, count=1)
    if streaming and len(rest) < _HOLD_CHARS and not _re.search(r"[.!?।]", rest):
        return head                                   # not decided yet: hold the next words back
    cut = _INTRO_REPEAT.sub("", rest, count=1)
    if cut != rest or rest != text[m.end():]:
        cut = cut[:1].upper() + cut[1:]               # "I'm Nancy, the usual dose..." -> "The usual dose..."
    return head + cut


# LANG-001 (owner 2026-11-24): English unless the person ASKS to switch; the choice lasts for the session.
# LANG-002 (QA + Review 89): a request counts only when it is ADDRESSED to Nancy - checked clause by clause.
_LANG_NAMES = {"hi": r"(?:hindi|हिंदी|हिन्दी)", "en": r"(?:english|angrezi|angreji|अंग्रेज़ी|अंग्रेजी|इंग्लिश)"}
_FILLER = r"(?:please|pls|kindly|nancy|ok|okay|so|now|and|then|just|from\s+now\s+on|ab|abhi|aap|ji)"
_ASK_EN = (r"^(?:" + _FILLER + r"\s+)*(?:(?:can|could|would|will|shall)\s+(?:you|we)\s+(?:please\s+)?|"
           r"(?:i\s+want|i'?d\s+like|i\s+would\s+like)\s+you\s+to\s+|let'?s\s+|let\s+us\s+)?"
           # "speak Hindi" needs no "in"; LANG-003: tell / explain / say / answer (me / it) need "in" ("Explain Hindi
           # grammar" is not a request)
           r"(?:(?:speak|talk|reply|respond|chat|converse|continue|communicate)(?:\s+(?:to|with)\s+me)?(?:\s+only)?"
           r"\s+(?:in\s+|only\s+in\s+)?|(?:tell|explain|say|answer)(?:\s+(?:it|this|that))?(?:\s+(?:to\s+)?me)?"
           r"(?:\s+(?:it|this|that))?\s+(?:only\s+)?in\s+){L}\b|"
           r"^(?:" + _FILLER + r"\s+)*(?:(?:can|could|shall)\s+(?:you|we)\s+)?(?:switch|change|go)\s+(?:back\s+)?"
           r"(?:to|into)\s+{L}\b|"
           r"^(?:" + _FILLER + r"\s+)*back\s+to\s+{L}\b|"
           # "Hindi please", "English now", "Only English please" - but a bare "only English" in a remark is not
           r"^(?:" + _FILLER + r"\s+)*(?:in\s+)?(?:only\s+)?{L}(?:\s+only)?(?:\s+(?:please|pls|now))+(?:\s+nancy)?\s*$")
# Hinglish / Hindi: the REQUEST forms only ("baat karo", "bolo", "बताइए") - never "baat karti hain" (describing)
_ASK_HI = (r"{L}\s+(?:me|mein|main|mai|में)\s+(?:hi\s+|ही\s+)?(?:baat\s+(?:karo|kariye|kijiye|karein|karen|kar\s+sakti|"
           r"kar\s+sakte)|bolo|boliye|bol\s+sakti|batao|bataiye|batayein|jawab\s+(?:do|dijiye|dein|de\s+sakti)|samjhao|"
           r"samjhaiye|kaho|kahiye|बात\s+(?:करो|करें|कीजिए|करिए|कर\s+सकती)|बोलो|बोलिए|बताओ|बताइए|बताएं|"
           r"जवाब\s+(?:दो|दीजिए|दें)|समझाओ|समझाइए|कहो|कहिए)")
_TO_LANG = {k: (_re.compile(_ASK_EN.replace("{L}", v), _re.I), _re.compile(_ASK_HI.replace("{L}", v), _re.I))
            for k, v in _LANG_NAMES.items()}
_NOT_A_REQUEST = _re.compile(       # about a word / a translation, someone else, or negated -> never a request
    r"\b(?:word|words|translate|translation|meaning|means|mean|how\s+do\s+(?:i|you|we)\s+say|what\s+is|what's|"
    r"spell|write)\b|"                                                   # LANG-004: "... what bukhar means"
    r"\bi\b(?!\s+want\s+you\b|'d\s+like\s+you\b|\s+would\s+like\s+you\b)|"   # "I can speak" - not "I want you to"
    r"\bwe\b(?!\s+(?:talk|speak|go\s+back|continue|switch|chat))|"     # "can we talk in Hindi?" is a request
    r"\b(?:my|he|she|they|his|her|their|our|mother|father|son|daughter|mom|dad|can'?t|cannot|don'?t|do\s+not|"
    r"doesn'?t|never|not|no)\b|^(?:main|mai)\b|^मैं|"                    # Hinglish / Hindi "I" only at the start
    r"\b(?:meri|mera|mere|hum|woh|wo|vo|unki|uski|maa|papa|sirf|mat|nahi|nahin)\b|"   # "na" = please (karo na)
    r"मेरी|मेरा|मेरे|वह|वो|माँ|पापा|सिर्फ|केवल|मत|नहीं", _re.I)
_QUOTED = _re.compile(r"(?:(?<=\s)|^)['\"‘“][^'\"’”]{1,80}['\"’”](?=[\s?.!,;:]|$)")
_CLAUSES = _re.compile(r"[.!?;,।\n]+|\s+but\s+|\s+lekin\s+|\s+लेकिन\s+", _re.I)


def language_request(user_text):
    """LANG-002: 'hi' / 'en' when the message ASKS Nancy to speak that language, else None. The last request wins
    ("Please don't reply in English, reply in Hindi." -> 'hi')."""
    t = _QUOTED.sub(" something ", user_text or "")   # LANG-004: a word, never a gap ("say in Hindi")
    found = None
    for clause in _CLAUSES.split(t):
        c = " ".join(clause.lower().split())
        if not c or _NOT_A_REQUEST.search(c):
            continue
        for lang, (ask_en, ask_hi) in _TO_LANG.items():
            if ask_en.search(c) or ask_hi.search(c):
                found = lang
    return found


def note_language_request(user_text):
    """LANG-001: a message that ASKS for Hindi / English sets the session's reply language (else it stays)."""
    lang = language_request(user_text)
    if lang:
        with LOCK:
            STATE["reply_lang"] = lang
        log(f"reply language: {'Hindi' if lang == 'hi' else 'English'} (the person asked)")
    return lang


def reset_language():
    with LOCK:
        STATE["reply_lang"] = "en"


def reply_hindi():
    return STATE.get("reply_lang") == "hi"


def reply_roman(user_text):
    """Hindi session + a Hinglish (Latin-letter) message -> Hindi shown in Latin letters (F21, as before)."""
    return reply_hindi() and not _DEVANAGARI.search(user_text or "") and hinglish.is_roman_hindi(user_text or "")


def input_hindi(user_text):
    return bool(_DEVANAGARI.search(user_text or "")) or hinglish.is_roman_hindi(user_text or "")


HINDI_SESSION = ("\n\nThe person asked you to speak Hindi: always reply in Hindi (Devanagari script) until they ask "
                 "for English.")      # LANG-003 (Review 90: the Hindi model ignored the per-message note 2 of 3 times)
ENGLISH_NOTE = ("The person wrote in Hindi / Hinglish: understand it, but reply in English (Nancy speaks Hindi only when "
                "the person asks her to).")


KB_ONLY_NOTE = ("(Context, not written by the person: answer only this question from the documents above - do not "
                "answer or repeat earlier questions.)\n")      # QA 2026-11-24: an earlier water question leaked in
EN_FIRST_NOTE = ("\n\n(Write this answer in English, from the documents only; it is translated into Hindi "
                 "afterwards.)")
TRANSLATE_HI = ("You translate. Translate the English text the user sends into natural Hindi (Devanagari script). "
                "Translate only: add nothing, remove nothing, explain nothing, answer nothing. Keep product names, "
                "brand names, codes, numbers and units exactly as written, in Latin letters (\"Easy Flush\" stays "
                "\"Easy Flush\"); copy every [[P1]]-style placeholder exactly. Reply with the translation only.")


_NAME_RUN = _re.compile(r"\b(?:[A-Z][\w/+-]*[A-Z0-9][\w/+-]*|[A-Z][a-z]+(?:[ -][A-Z][\w/+-]*)+|[A-Za-z]*\d[\w/.+-]*)")
_NOT_NAME = {"The", "A", "An", "It", "This", "That", "These", "Its", "Yes", "No", "In", "For", "To", "If", "You"}


def protect_names(english, names=()):
    """QA 2026-11-24 (Medium): the Hindi model translated "Easy Flush" to "आसान फ्लश" (3 of 5). Product names, brand
    names and codes are swapped for [[P1]].. before translating and put back after (names = known product names;
    plus any run of capitalised words / a code in the answer)."""
    found = [n for n in names if n and n in english]
    for m in _NAME_RUN.finditer(english):
        words = m.group(0).split(" ")
        while words and words[0] in _NOT_NAME:
            words = words[1:]
        if words and (len(words) > 1 or any(c.isdigit() for c in words[0]) or sum(c.isupper() for c in words[0]) > 1):
            found.append(" ".join(words))
    names = [n for n in sorted(set(found), key=len, reverse=True) if n in english]
    if not names:
        return english, {}
    keys = {n: f"[[P{i + 1}]]" for i, n in enumerate(names)}
    # one pass, longest name first: a placeholder is never rewritten by a later short name (review 2026-11-28: the
    # codes "P1"/"P2" broke "[[P1]]")
    english = _re.sub("|".join(_re.escape(n) for n in names), lambda m: keys[m.group(0)], english)
    return english, {k: n for n, k in keys.items() if k in english}


def missing_names(text, slots):
    """Names whose placeholder the translator dropped (review 2026-11-28): said at the end, never lost silently."""
    return [n for k, n in slots.items() if k not in text]


def restore_names(text, slots):
    for key, name in slots.items():
        text = text.replace(key, name)
    return _re.sub(r"\[\[P\d+\]\]", "", text)


def hindi_from_english(p, messages, cancel, names=()):
    """QA 2026-11-24 (High): in a Hindi session the Hindi model, writing Hindi straight from English evidence, added a
    use not in the documents (urinary catheters, 2 of 4 runs). Company-document answers are therefore written in
    ENGLISH by the English model from the evidence, then only TRANSLATED (no evidence, no history) by the Hindi model."""
    msgs = [{"role": "system", "content": messages[0]["content"].replace(HINDI_SESSION, "")}] + messages[1:-1] +         [{"role": "user", "content": messages[-1]["content"] + EN_FIRST_NOTE}]
    english = "".join(ADAPTERS[p["type"]](dict(p, model_hi=None), msgs, cancel)).strip()
    if cancel.is_set() or not english:
        return
    tp = dict(p, model=p.get("model_hi") or p["model"], model_hi=None)
    english, slots = protect_names(english, names)
    buf = said = ""
    for chunk in ADAPTERS[p["type"]](tp, [{"role": "system", "content": TRANSLATE_HI},
                                          {"role": "user", "content": english}], cancel):
        buf += chunk
        said += chunk
        cut = buf.rfind("[[")                          # never yield half a placeholder
        if cut >= 0 and "]]" not in buf[cut:]:
            out, buf = buf[:cut], buf[cut:]
        else:
            out, buf = buf, ""
        if out:
            yield restore_names(out, slots)
    if buf:
        yield restore_names(buf, slots)
    lost = missing_names(said, slots)
    if lost and not cancel.is_set():
        yield " (" + ", ".join(lost) + ")"


def turn_note(user_text, spoken=None):
    """Per-message context, sent with the CURRENT message only. The system prompt and history stay identical
    between turns, so Ollama reuses its prompt cache (a clock in the system prompt changed it every minute and
    cost ~2 s of CPU prompt processing per reply). The Hindi note only goes with Hindi messages (it pulled the
    English model into Hindi when it sat in the system prompt)."""
    parts = []
    if GREETED_RE.search(user_text or ""):
        parts.append(INTRO_NOTE)
    if TIME_WORDS.search(user_text):
        now = datetime.datetime.now()
        parts.append(f"today is {now:%A %d %B %Y}, local time {now:%H:%M}.")
    if reply_hindi():                                  # LANG-001: only when the person asked for Hindi
        parts.append(HINDI_NOTE + " Write the reply in Devanagari script.")
    elif input_hindi(user_text):
        parts.append(ENGLISH_NOTE)
    meds = medicine_facts.ai_note(user_text)          # recommendation 3: checked doses next to the question
    if meds:
        parts.append(meds)
    if CONFUSED.search(user_text):
        parts.append("The person did not understand your last explanation: explain it again much more simply - short "
                     "sentences, no jargon, and one everyday example or comparison. Do not repeat the same wording.")
    elif EXPERT.search(user_text):
        parts.append("The person wants a precise, expert-level answer: use the correct technical terms and a little "
                     "more detail.")
    elif MORE.search(user_text):
        parts.append("The person wants more: go one step deeper than before, without repeating what you already said.")
    if isinstance(spoken, dict):
        # F10: speech is transcribed automatically; when the recogniser was unsure, Nancy checks instead of guessing
        if float(spoken.get("confidence", 1.0)) < 0.5:
            parts.append("The person said this out loud and the speech recognition was NOT sure it heard it correctly. "
                         "If it seems odd or unclear, say briefly what you think they meant and ask them to confirm, "
                         "or ask them to say it again.")
        else:
            parts.append("The person said this out loud (automatic transcription).")
    return f"(Context, not written by the person: {' '.join(parts)})\n" if parts else ""


def _level(v):
    try:
        return max(0, min(2, int(v)))
    except (TypeError, ValueError):
        return 1


LLM_STATE = {"down_until": 0.0, "last_error": "", "fallbacks": 0}


def stream_llm(p, messages, cancel):
    """UAV-036: the primary provider (Groq on the website); if it fails BEFORE its first words (bad/expired key, no
    credit, rate limit, network, timeout, unknown model) the configured fallback (local Ollama) answers the same
    question - nothing is said twice. A failure pauses the primary for 60 s (5 min for key/credit errors); it is then
    tried again by itself. After the first words a failure ends the answer as before (no mixed answers)."""
    fb_name = p.get("fallback")
    fb = STATE["config"]["providers"].get(fb_name) if fb_name else None
    if fb and time.time() < LLM_STATE["down_until"]:
        yield from ADAPTERS[fb["type"]](fb, messages, cancel)
        return
    started = False
    try:
        for chunk in ADAPTERS[p["type"]](p, messages, cancel):
            started = True
            yield chunk
    except Exception as e:  # noqa: BLE001
        if started or not fb:
            raise
        msg = str(e)
        LLM_STATE.update(last_error=msg[:120], fallbacks=LLM_STATE["fallbacks"] + 1,
                         down_until=time.time() + (300 if any(c in msg for c in ("401", "402", "403", "invalid", "key")) else 60))
        log(f"primary AI failed before answering ({msg[:80]}) - local {fb_name} answers")
        yield from ADAPTERS[fb["type"]](fb, messages, cancel)


def provider_cfg():
    cfg = STATE["config"]
    return STATE["provider"], cfg["providers"][STATE["provider"]]


# ---------------------------------------------------------------- provider adapters
# Each adapter yields text chunks; it must stop when STATE["cancel"] is set.

def _post_stream(url, body, headers, timeout=60):
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "NancyBridge/1.0", **headers})
    return urllib.request.urlopen(req, timeout=timeout)


def _api_key(p):
    env = p.get("api_key_env") or ""
    if not env:
        return ""
    key = os.environ.get(env, "")
    if not key:
        raise RuntimeError(f"API key missing: set the environment variable {env}")
    return key


_DEVANAGARI = _re.compile("[ऀ-ॿ]")


def pick_model(p, messages):
    """F21: a second local model for Hindi. llama3.2:3b answers English fastest (~0.1-0.3 s to the first word)
    but its Hindi is weak; gemma3:4b writes natural, correct Hindi (~10 tok/s on CPU, still faster than speech).
    Measured 2026-11-11 (CPU only, nothing else running)."""
    last = p.get("_user_text")                       # the person's own words (not web results / documents)
    if last is None:
        last = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    if p.get("model_hi") and (reply_hindi() or input_hindi(last)):     # LANG-001: a Hindi reply, or Hindi to
        return p["model_hi"]                                             # understand (replied in English)
    return p["model"]


def ollama_options(p):
    """The model options of EVERY request - questions and the start-up warm-up alike. Ollama reloads a model when
    they differ (num_thread, num_gpu), so a warm-up with other options was thrown away by the first question."""
    o = {"temperature": p.get("temperature", 0.6), "num_predict": p.get("max_tokens", 220)}
    if p.get("cpu_only"):
        o["num_gpu"] = 0      # keep the RTX 3050 for Nancy's rendering
    if p.get("num_thread"):
        o["num_thread"] = int(p["num_thread"])   # leave cores for the voice (Kokoro) and Unreal
    return o


def preload_ollama(p):
    """Load the chat models at start-up AND have them read Nancy's instructions (the persona), so the first question
    (English or Hindi) is as quick as the later ones: the persona is the start of every request and Ollama keeps what
    it has read (prompt cache). Before, only the model was loaded - the first question waited 6-13 s while the CPU
    read the persona; later ones 0.3-1 s. The same options as a question (ollama_options), one token generated."""
    for m in [x for x in (p.get("model"), p.get("model_hi")) if x]:   # English first: most questions are English
        t0 = time.perf_counter()
        body = {"model": m, "stream": False, "keep_alive": p.get("keep_alive", "30m"),
                "messages": [{"role": "system", "content": persona(None)}, {"role": "user", "content": "Hello"}],
                "options": dict(ollama_options(p), num_predict=1)}
        try:
            req = urllib.request.Request(p["base_url"].rstrip("/") + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=300).read()
            log(f"preloaded {m} with the persona in {time.perf_counter() - t0:.1f} s")
            deprioritize_llm()
        except Exception as e:  # noqa: BLE001 - not fatal, the first question just loads it
            log(f"preload {m} failed: {e}")
    if _check_cfg(p):                                  # the emergency check reads its instructions now, too
        t0 = time.perf_counter()
        ok, _ = ai_emergency_check(p, "Hello", timeout=300)
        log(f"preloaded the emergency check ({_check_cfg(p)}) in {time.perf_counter() - t0:.1f} s"
            + ("" if ok is not None else " - no answer"))


def _wait_check(out, secs):
    """Wait up to `secs` for a late emergency-check answer to land in `out`; True when it did."""
    end = time.perf_counter() + secs
    while time.perf_counter() < end:
        if "answer" in out or "error" in out:
            return True
        time.sleep(0.05)
    return False


def _check_cfg(p):
    """The model of the AI emergency check, or None when it is off (bridge_config "safety" -> "ai_check") or the
    provider is not a local Ollama model."""
    s = STATE["config"].get("safety") if isinstance(STATE["config"].get("safety"), dict) else {}
    if not s.get("ai_check", True) or (p or {}).get("type") != "ollama":
        return None
    return s.get("ai_check_model") or p.get("model_hi") or p.get("model")


def ai_emergency_check(p, text, timeout=2.0, out=None):
    """-> (True / False / None, seconds): does the message describe an emergency happening now? One word from the
    local model (safety.CHECK_SYSTEM). None = no answer within `timeout` (the reply then goes on without it), the check
    is off, or it failed. Runs in its own thread so a slow model never holds the reply longer than `timeout`."""
    model = _check_cfg(p)
    if not model:
        return None, 0.0
    out = {} if out is None else out          # a late answer still lands here (the caller may read it later)
    body = {"model": model, "stream": False, "keep_alive": p.get("keep_alive", "30m"),
            "messages": [{"role": "system", "content": safety.CHECK_SYSTEM}, {"role": "user", "content": text}],
            "options": dict(ollama_options(p), num_predict=3, temperature=0)}

    def run():
        try:
            req = urllib.request.Request(p["base_url"].rstrip("/") + "/api/chat", json.dumps(body).encode(),
                                         {"Content-Type": "application/json"})
            r = json.loads(urllib.request.urlopen(req, timeout=max(timeout, 5)).read())
            out["answer"] = (r.get("message") or {}).get("content", "")
        except Exception as e:  # noqa: BLE001
            out["error"] = str(e)
    t0 = time.perf_counter()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(timeout)
    secs = time.perf_counter() - t0
    if "answer" not in out:
        return None, secs
    return safety.check_says_emergency(out["answer"]), secs


_LLM_PRIO_DONE = set()


def deprioritize_llm():
    """The local AI (Ollama) runs on the same CPU as her voice. It usually writes far ahead of what she is saying, so
    it can afford to be a little slower: below-normal priority means Windows serves the voice first when both want
    the CPU (fewer pauses between her sentences). Unreal keeps normal priority. Config: "llm_priority": "normal" to
    switch this off. Windows only; new Ollama runner processes are caught at the next question."""
    if os.name != "nt" or STATE["config"].get("llm_priority", "below_normal") != "below_normal":
        return
    try:
        import ctypes
        import subprocess
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH", "/FI", "IMAGENAME eq ollama*"], capture_output=True,
                             text=True, timeout=5, creationflags=0x08000000).stdout
        k32 = ctypes.windll.kernel32
        for line in out.splitlines():
            parts = [x.strip('"') for x in line.split('","')]
            if len(parts) < 2 or not parts[1].isdigit():
                continue
            pid = int(parts[1])
            if pid in _LLM_PRIO_DONE:
                continue
            h = k32.OpenProcess(0x0200 | 0x0400, False, pid)            # SET_INFORMATION | QUERY_INFORMATION
            if h:
                if k32.SetPriorityClass(h, 0x4000):                       # BELOW_NORMAL_PRIORITY_CLASS
                    _LLM_PRIO_DONE.add(pid)
                    log(f"AI process {parts[0]} ({pid}) -> below-normal priority (voice first)")
                k32.CloseHandle(h)
    except Exception as e:  # noqa: BLE001 - only an optimisation
        log(f"llm priority: {e}")


def stream_ollama(p, messages, cancel):
    body = {"model": pick_model(p, messages), "messages": messages, "stream": True,
            "keep_alive": p.get("keep_alive", "30m"), "options": ollama_options(p)}
    with _post_stream(p["base_url"].rstrip("/") + "/api/chat", body, {}) as r:
        for line in r:
            if cancel.is_set():
                return
            line = line.strip()
            if not line:
                continue
            d = json.loads(line)
            if d.get("error"):
                raise RuntimeError(d["error"])
            chunk = d.get("message", {}).get("content", "")
            if chunk:
                yield chunk
            if d.get("done"):
                return


def _sse_lines(r, cancel):
    for raw in r:
        if cancel.is_set():
            return
        line = raw.decode("utf-8", "ignore").strip()
        if line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                return
            yield json.loads(data)


def stream_openai_compatible(p, messages, cancel):
    key = _api_key(p)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    body = {"model": p["model"], "messages": messages, "stream": True,
            "temperature": p.get("temperature", 0.6), "max_tokens": p.get("max_tokens", 220)}
    with _post_stream(p["base_url"].rstrip("/") + "/chat/completions", body, headers) as r:
        for d in _sse_lines(r, cancel):
            for ch in d.get("choices", []):
                chunk = (ch.get("delta") or {}).get("content") or ""
                if chunk:
                    yield chunk


def stream_anthropic(p, messages, cancel):
    key = _api_key(p)
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    msgs = [m for m in messages if m["role"] != "system"]
    body = {"model": p["model"], "system": system, "messages": msgs, "stream": True,
            "temperature": p.get("temperature", 0.6), "max_tokens": p.get("max_tokens", 220)}
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    with _post_stream(p["base_url"].rstrip("/") + "/messages", body, headers) as r:
        for d in _sse_lines(r, cancel):
            if d.get("type") == "content_block_delta":
                chunk = d.get("delta", {}).get("text", "")
                if chunk:
                    yield chunk
            elif d.get("type") == "error":
                raise RuntimeError(d.get("error", {}).get("message", "provider error"))


def stream_none(p, messages, cancel):
    yield "No AI provider is connected right now, so I can't give a real answer yet."


ADAPTERS = {"ollama": stream_ollama, "openai_compatible": stream_openai_compatible,
            "anthropic": stream_anthropic, "none": stream_none}


def check_provider():
    name, p = provider_cfg()
    t = p["type"]
    try:
        if t == "ollama":
            with urllib.request.urlopen(p["base_url"].rstrip("/") + "/api/tags", timeout=3) as r:
                models = [m["name"] for m in json.load(r).get("models", [])]
            if p["model"] not in models:
                return False, f"model {p['model']} is not downloaded"
            return True, "local model ready"
        if t in ("openai_compatible", "anthropic"):
            _api_key(p)
            return True, "configured (reachability checked on first message)"
        return True, "no provider (placeholder replies)"
    except Exception as e:  # noqa: BLE001 - report any failure as text
        return False, friendly_error(e)


def friendly_error(e):
    if isinstance(e, urllib.error.HTTPError):
        return f"provider returned HTTP {e.code}"
    if isinstance(e, (urllib.error.URLError, ConnectionError, TimeoutError)):
        return "provider not reachable"
    return str(e)[:200]


# ---------------------------------------------------------------- jobs

def tts_cfg():
    t = STATE["config"].get("tts") or {}
    return (t.get("providers") or {}).get(t.get("active", "none"))


URGENT_LEAD = (3.0, 0.8)   # s left of the voice already made (nothing else waiting): cut at a clause / at any word


def voice_running_out(job, sq):
    """How soon the voice already made ends, when no sentence waits to be spoken (owner 2026-11-21: "her voice gets
    lost in between"): 0 not soon, 1 soon (cut the next piece at a clause), 2 almost (at any word). Before her first
    sentence: 0. Each piece takes ~0.3 s per second of speech to make (Kokoro on this PC)."""
    end = job.get("_audio_end")
    if end is None or not sq.empty():
        return 0
    left = end - time.perf_counter()
    return 2 if left < URGENT_LEAD[1] else 1 if left < URGENT_LEAD[0] else 0


def speech_worker(job_id, q, cancel, pace):
    """Synthesise each finished sentence in order; Unreal fetches the chunks with /audio."""
    job = STATE["jobs"][job_id]
    seq = 0
    while True:
        item = q.get()
        if item is None or cancel.is_set():
            break
        ack = isinstance(item, tuple)                # ("ack", phrase): F25 acknowledgement, not part of the reply
        text = item[1] if ack else item
        if not ack and job.get("_stopped") and "_first_sentence" not in job:
            job["_first_sentence"] = time.time()     # the AI's first sentence is here (timing log)
        try:
            t0 = time.perf_counter()
            res = voice.synthesize(tts_cfg(), text, pace)
        except Exception as e:  # noqa: BLE001
            log(f"job {job_id} voice failed: {e}")
            res = None
        if res and not cancel.is_set():
            sr, pcm = res
            if ack:                                  # a person reacts after ~0.35 s, not at 0 ms (silence = mouth closed)
                pcm = b"\x00\x00" * int(sr * 0.35) + pcm
            with LOCK:
                shown = hinglish.to_roman(text) if job.get("roman") else text
                job["audio"].append({"seq": seq, "sr": sr, "text": "" if ack else shown, "ack": ack,
                                     "said": text,            # as SPOKEN (Hinglish captions are romanised)
                                     "gesture": "none" if ack else voice.gesture_hint(text),
                                     "plan": {} if ack else voice.sentence_plan(text, seq <= 1),
                                     "pcm": base64.b64encode(pcm).decode("ascii")})
            # playback timeline: does the next sentence arrive before the previous one has finished? (stall)
            dur = len(pcm) / 2 / sr
            ready = time.perf_counter()
            tl = job.setdefault("_timeline", {"end": None, "stall": 0.0, "slow": 0, "max": 0.0, "prev_ack": False})
            # a gap right after the acknowledgement is the AI still thinking, not the voice: only gaps between her
            # real sentences count as stalls (pauses the listener hears mid-answer)
            if tl["end"] is not None and ready > tl["end"] and not tl["prev_ack"]:
                gap = ready - tl["end"]
                tl["stall"] += gap
                tl["slow"] += 1
                tl["max"] = max(tl["max"], gap)
            tl["end"] = max(ready, tl["end"] or ready) + dur
            tl["prev_ack"] = ack
            job["_audio_end"] = tl["end"]                # when the queued voice runs out (voice_running_out)
            if seq == 0:
                log(f"job {job_id} first speech {dur:.1f} s ready in {int((ready - t0) * 1000)} ms")
            if not ack and job.get("_stopped") and not job.get("_timed"):
                job["_timed"] = True
                st, now = job["_stopped"], time.time()
                log(f"timing job {job_id}: after the person stopped - text {job['_heard'] - st:.1f} s, sent "
                    f"{job['_sent'] - st:.1f} s, AI's first sentence {job['_first_sentence'] - st:.1f} s, her voice "
                    f"ready {now - st:.1f} s")
            seq += 1
    with LOCK:
        job["audio_done"] = True
    tl = job.get("_timeline")
    if tl and seq > 1:
        log(f"job {job_id} speech: {seq} chunks, stalls {tl['slow']} (total {tl['stall']:.2f} s, longest {tl['max']:.2f} s)")


def _record_interrupted(user_text, notice, gen0, reply):
    """A message stopped before it was answered still counts (same session only, call with LOCK held): "My daughter
    is 3" followed quickly by "How much paracetamol can she take?" must keep the age."""
    if STATE["gen"] == gen0 and notice is None and user_text:
        STATE["history"].append({"role": "user", "content": user_text})
        STATE["history"].append({"role": "assistant", "content": reply})


def run_job(job_id, user_text, style=None, notice=None, gen0=None, cancel=None):
    """Never leaves a reply stuck in "thinking": any failure ends it as an error and stops its speech thread.
    gen0 / cancel: the session generation and cancel signal at the moment the message was ACCEPTED (start_job)."""
    holder = {"gen0": STATE["gen"] if gen0 is None else gen0, "cancel": cancel}
    try:
        _run_job(job_id, user_text, style, notice, holder)
    except Exception as e:  # noqa: BLE001
        log(f"job {job_id} failed: {friendly_error(e)}")
        job = STATE["jobs"].get(job_id)
        if job is not None:
            with LOCK:
                if job.get("state") in ("thinking", "streaming"):
                    job["state"] = "error"
                    job["error"] = friendly_error(e)
    finally:
        job = STATE["jobs"].get(job_id)
        if holder.get("sq") is not None:
            holder["sq"].put(None)                   # the speech thread always ends (extra None is harmless)
        elif job is not None:
            job["audio_done"] = True


def _sanitize_history(msgs):
    """Strict providers (Anthropic) need user/assistant turns alternating and starting with the user: merge two turns
    of the same role in a row, drop an assistant turn at the start."""
    out = []
    for m in msgs:
        if out and out[-1]["role"] == m["role"]:
            out[-1] = {"role": m["role"], "content": out[-1]["content"] + "\n" + m["content"]}
        else:
            out.append(dict(m))
    while out and out[0]["role"] != "user":
        out.pop(0)
    return out


def _run_job(job_id, user_text, style, notice, holder):
    job = STATE["jobs"][job_id]
    gen0 = holder["gen0"]
    # F18: a permitted action ("set a timer for 5 minutes", "open the source") or a notice (timer up) is answered
    # by the bridge itself - fixed words, no AI call, nothing done that the permissions do not allow
    fixed = notice
    early_cancel = holder["cancel"] or STATE["cancel"]
    if STATE["gen"] != gen0 or early_cancel.is_set():
        # Reset / a newer message came after this one was accepted: nothing is done for it - in particular no
        # "yes" carries out an action (open an app, set a timer) for a question from the cleared session
        with LOCK:
            job["state"] = "cancelled"
            _record_interrupted(user_text, notice, gen0, "(interrupted)")
        log(f"job {job_id} dropped before acting: cancelled or session cleared after it was sent")
        return
    if notice is None:
        note_language_request(user_text)            # LANG-001/002: "speak in Hindi" - only a message that runs
    if fixed is None:
        try:
            fixed = actions.handle(user_text, STATE["config"], STATE.get("last_sources"),
                                   answer_sources=STATE.get("answer_sources"), hindi=reply_hindi())
        except Exception as e:  # noqa: BLE001
            log(f"job {job_id} action failed: {e}")
            fixed = None
        if fixed:
            log(f"job {job_id} action: {said(fixed, 80)}")    # repeats the person's words (reminder, note)
        elif not safety.emergency_kind(user_text):
            # owner 2026-11-17: a request to insult / roast / swear is answered in fixed friendly words (manners.py)
            fixed = manners.fixed_reply(user_text, hindi=reply_hindi())
            if fixed:
                log(f"job {job_id} asked to be rude: friendly fixed reply")
    cancel = holder["cancel"] or STATE["cancel"]
    if STATE["gen"] != gen0:
        # Reset came after this message was accepted (e.g. while the previous reply was being stopped): it belongs
        # to the cleared session - never answered, never recorded
        with LOCK:
            job["state"] = "cancelled"
        log(f"job {job_id} dropped: the session was cleared after it was sent")
        return
    speak = tts_cfg() is not None and (style or {}).get("voice", 1) != 0
    sq = queue.Queue()
    holder["sq"] = sq
    splitter = voice.SentenceSplitter()
    if speak:
        threading.Thread(target=speech_worker, args=(job_id, sq, cancel, _level((style or {}).get("pace"))),
                         daemon=True).start()
    else:
        job["audio_done"] = True
    name, p = provider_cfg()
    with LOCK:
        history = list(STATE["history"])
    max_turns = STATE["config"].get("max_history_turns", 12)
    t0 = time.perf_counter()
    sources = []
    extra = ""
    mode = STATE["config"].get("web_lookup", "auto")       # auto | explicit | off   (F33)
    will_lookup = fixed is None and web_lookup.wants_lookup(user_text, "explicit" if mode == "explicit" else mode)
    # recommendation 3: an emergency gets ONE fixed safety message FIRST (Nancy's own words); the AI's answer follows
    # unchanged (docs/Listening_Rules.md "Emergencies")
    safe_msg = None
    late_check = None                                 # the AI emergency check's answer box, only when it was late
    kb_box, kb_thread, kb_fixed, kb_card, kb_general = {}, None, False, [], False
    if fixed is None:
        hi = reply_hindi()                            # LANG-001: the session's language, not the message's script
        # owner decision 2026-11-24 (LANG-002): an EMERGENCY message is in the person's own language - a safety
        # instruction they cannot understand does not help them; everything else stays in the session's language
        safe_hi = hi or input_hindi(user_text)
        safe_msg = safety.message(user_text, STATE["config"], hindi=safe_hi)
        if not safe_msg and knowledge_state_dir():
            # RAG-003d: the company search (milliseconds) runs BESIDE the AI emergency check, never after it
            with LOCK:
                hist_empty = not STATE["history"]
            kb_thread = threading.Thread(target=lambda: kb_box.update(r=knowledge_lookup(user_text, hi, hist_empty, job_id)),
                                         daemon=True)
            kb_thread.start()
        if safe_msg:
            log(f"job {job_id} emergency safety message: {safety.emergency_kind(user_text)}")
        elif (user_text or "").strip():
            # owner decision 2026-11-17: the reply WAITS for the AI emergency check (at most 2 s)
            box = {}
            verdict, secs = ai_emergency_check(p, user_text, out=box)
            if verdict:
                safe_msg = safety.general_message(STATE["config"], hindi=safe_hi)
                log(f"job {job_id} emergency safety message: AI check ({secs:.1f} s)")
            elif verdict is None and secs:
                late_check = box
                log(f"job {job_id} AI emergency check gave no answer in {secs:.1f} s - went on; a late answer is "
                    f"still used at the end of the reply")
    kb = None
    if kb_thread is not None:
        kb_thread.join(10.0)                        # search + reranker (~2.7 s, p95 4.7 s) + website (<= 2.5 s)                         # the search + at most the website budget (<= 4 s)
        kb = None if safe_msg else kb_box.get("r")   # an emergency never gets company evidence (PRD 17-19)
        if kb:
            d = kb.get("data") or {}
            log(f"job {job_id} company knowledge: " + (f"error {kb['error']}" if kb.get("error") else
                f"{d['evidence_state']}, {len(kb['prep']['selected_evidence_ids'])} items, "
                f"{kb['prep']['token_count']} tokens (estimated)") + f", {kb['ms']} ms")
        if kb and kb.get("error") and kb.get("fixed"):
            fixed, kb_fixed, will_lookup = kb["fixed"], True, False   # no usable index: honest fixed words
            kb = None
        elif kb and kb.get("data"):
            _remember_product(kb["data"], gen0, job_id)
            fact_text, fact_ids = knowledge_search.fact_answer(kb["data"], hindi=hi)
            if kb["fixed"] and kb.get("general"):
                kb_general, kb = True, None             # RAG-007: general knowledge, labelled; no company evidence
            elif kb["fixed"]:
                fixed, kb_fixed, will_lookup = kb["fixed"], True, False   # clarify / cannot verify: fixed words
            elif fact_text:
                # exact product details are READ OUT (the small AI dropped digits of 7/14 values) - no AI wait
                fixed, kb_fixed, will_lookup, kb_card = fact_text, True, False, fact_ids
            elif kb["prep"]["context_text"]:
                will_lookup = False                   # company evidence answers it (the SPM website: RAG-003e)
            else:
                kb = None
        else:
            kb = None
    greeted = bool(GREETED_RE.search(user_text or ""))   # RAG-008c
    roman = reply_roman(user_text)                    # F21 / LANG-001: Hindi session + Hinglish -> Latin letters
    if safe_msg and not roman and not _DEVANAGARI.search(user_text or "") and hinglish.is_roman_hindi(user_text or ""):
        roman = True                                  # a Hinglish emergency: its Hindi message in Latin letters (the
                                                      # English answer after it is unchanged by romanising)
    with LOCK:
        job["roman"] = roman
    if safe_msg:
        # RAG-003a (PRD #17): shown and spoken NOW - before the acknowledgement, the web lookup and any document
        # search (a message that was both an emergency and a lookup question waited for the whole lookup)
        with LOCK:
            job["raw"] = safe_msg + " "
            job["text"] = hinglish.to_roman(safe_msg) if roman else safe_msg
        if speak:
            for sentence in splitter.take(safe_msg + " "):
                sq.put(sentence)
    if kb_general and not safe_msg:
        # RAG-007: the label comes first, in the bridge's own words (never left to the AI)
        label = knowledge_search.GENERAL_PREFIX[1 if (hi or roman) else 0]
        with LOCK:
            job["raw"] = label + " "
            job["text"] = hinglish.to_roman(label) if roman else label
        if speak:
            for sentence in splitter.take(label + " "):
                sq.put(sentence)
    if greeted and fixed is None and not safe_msg and not kb_general:
        # QA 2026-11-23: the bridge says the introduction itself (the Hindi model ignored "Namaste Nancy")
        with LOCK:
            job["raw"] = INTRO_WORDS + " "
            job["text"] = INTRO_WORDS
        if speak:
            for sentence in splitter.take(INTRO_WORDS + " "):
                sq.put(sentence)
    if speak and fixed is None and not safe_msg and not greeted:
        hi_doc = bool(kb and not kb_fixed and reply_hindi())   # QA Low: a Hindi document answer (write + translate)
        ack = voice.pick_ack(user_text, lookup=will_lookup or hi_doc, hindi=reply_hindi())   # always gets a filler
        if ack:
            sq.put(("ack", ack))                     # F25: "Hmm, let me think." while the AI is still thinking
            with LOCK:
                job["ack_said"] = ack                 # (what she says - the headset leak check, nancy_text)
    if will_lookup:
        try:
            ctx, sources = web_lookup.lookup(user_text)
            # a BACKGROUND search (personal / health, not asked for) that found nothing adds no note - "say you could
            # not find it" made her refuse an ordinary health question (docs/Listening_Rules.md "Web lookup")
            background = web_lookup.background_only(user_text)
            extra = ctx or (NO_WEB_NOTE if background else "A web lookup found nothing relevant. Say so honestly.")
            log(f"job {job_id} web lookup: {len(sources)} sources in {int((time.perf_counter() - t0) * 1000)} ms")
        except Exception as e:  # noqa: BLE001
            extra = NO_WEB_NOTE if web_lookup.background_only(user_text) else (
                "The web lookup failed (no connection). Tell the person you could not check online just now and "
                "answer only if you are sure.")
            log(f"job {job_id} web lookup failed: {friendly_error(e)}")
    if cancel.is_set() or STATE["gen"] != gen0:
        # interrupted or session cleared during the lookup: end now (no late answer, no history out of order)
        with LOCK:
            job["state"] = "cancelled"
            # the emergency message was already shown and spoken (RAG-003a): it stays in the captions and history
            job["text"] = (hinglish.to_roman(safe_msg) if roman else safe_msg) if safe_msg else ""
            _record_interrupted(user_text, notice, gen0, safe_msg or "(interrupted before answering)")
        log(f"job {job_id} cancelled during the web lookup")
        return
    allowed_sources = ["Wikipedia"] + _re.findall(r"source: ([^|\n]+?) \|", extra or "") if will_lookup else []
    kb_ctx = kb["prep"]["context_text"] if kb and not kb_fixed else ""
    if kb_ctx:                                       # RAG-003d: the company evidence block - ONE injection
        extra = kb_ctx + ("\n\n" + extra if extra else "")
        sel = set(kb["prep"]["selected_evidence_ids"])
        allowed_sources = list(allowed_sources) + ["SPM"] + [e["title"] for e in kb["data"]["evidence"]
                                                             if e["evidence_id"] in sel]
    if fixed is None and not kb_ctx:                 # F18: the person's approved documents (tools/bridge/context)
        docs, files = actions.context_for(user_text, STATE["config"])
        if docs:
            extra = docs + ("\n\n" + extra if extra else "")
            log(f"job {job_id} approved context: {', '.join(files)}")
    user_text = user_text or ""
    # small models follow results better when they sit right next to the question
    asked = f"{extra}\n\nQuestion: {user_text}" if extra else user_text
    asked = turn_note(user_text, (style or {}).get("spoken")) + asked
    if WEB_WORKER:                                     # UAV-017: what she sees through the website user's camera
        _pn, _pp = provider_cfg()
        if _pp.get("type") == "ollama":
            asked = web_vision.note(user_text, "", "") + asked          # model/base set by web_vision.configure
    if kb_ctx:
        asked = KB_ONLY_NOTE + asked
    if kb_general:
        asked = f"(Context, not written by the person: {knowledge_search.GENERAL_NOTE})\n" + asked
    if safe_msg:                                     # (already shown and spoken above - RAG-003a)
        asked = f"(Context, not written by the person: {safety.AI_NOTE.format(msg=safe_msg)})\n" + asked
    system = persona(style) + (HINDI_SESSION if reply_hindi() else "")   # LANG-003: the Hindi session, always
    messages = [{"role": "system", "content": system}] + \
        _sanitize_history(history[-2 * max_turns:] + [{"role": "user", "content": asked}])
    p = dict(p, _user_text=user_text)                # model choice from the person's own words
    try:
        if fixed is not None:
            stream = iter([fixed])
        elif kb_ctx and reply_hindi():               # QA 2026-11-24: English from the evidence, then translated
            names = [c.get(k) for c in kb["data"].get("product_candidates") or []
                     for k in ("product_name", "brand_name", "product_code")]
            stream = hindi_from_english(p, messages, cancel, names)
        else:
            stream = stream_llm(p, messages, cancel)
        for chunk in stream:
            with LOCK:
                if job["first_token_ms"] is None:
                    job["first_token_ms"] = int((time.perf_counter() - t0) * 1000)
                job["raw"] = job.get("raw", "") + chunk
                text_now = strip_intro(stream_text(job["raw"], allowed_sources), greeted, streaming=True)
                job["text"] = hinglish.to_roman(text_now) if roman else text_now
                job["state"] = "streaming"
            if speak:
                for sentence in splitter.take(text_now, urgent=voice_running_out(job, sq)):
                    sq.put(sentence)
            if cancel.is_set():
                break
        with LOCK:
            spoken = strip_intro(strip_stage(guard_attributions(job.get("raw", ""), allowed_sources)).strip(), greeted)
            spoken = _re.sub(r"^([a-z])", lambda m: m.group(1).upper(), spoken)
            if fixed is None and not cancel.is_set():     # an AI answer: nothing in it is changed; the fixed line
                spoken = with_action_note(spoken, user_text,    # is added at the END (timer / reminder talk)
                                          hindi=reply_hindi())
            job["text"] = hinglish.to_roman(spoken) if roman else spoken
        if (late_check is not None and fixed is None and not safe_msg and not cancel.is_set()
                and ("answer" in late_check or "error" in late_check or _wait_check(late_check, 1.0))
                and safety.check_says_emergency(late_check.get("answer"))):
            # the check was too slow to come first: its EMERGENCY is still said - right after the answer
            late_msg = safety.general_message(STATE["config"], hindi=reply_hindi() or input_hindi(user_text))
            spoken = (spoken.rstrip() + " " + late_msg).strip()
            with LOCK:
                job["text"] = hinglish.to_roman(spoken) if roman else spoken
            log(f"job {job_id} emergency safety message: AI check, late (after the answer)")
        if speak:
            if not cancel.is_set():
                for sentence in splitter.take(spoken, final=True):
                    sq.put(sentence)
            sq.put(None)
        with LOCK:
            job["state"] = "cancelled" if cancel.is_set() else "done"
            sources = web_lookup.used_sources(sources, spoken, user_text)
            if sources and job["state"] == "done":
                # real links from the lookup, added by the bridge (the model never writes links)
                job["text"] += "\nSources: " + "  |  ".join(url for _, url in sources)
                def _title(t, u):                         # "In the news" items: use the article name
                    if t.lower().startswith("in the news") or not t.strip():
                        from urllib.parse import unquote
                        return unquote(u.rstrip("/").split("/")[-1]).replace("_", " ")
                    return t
                job["sources"] = [{"title": _title(t, u), "url": u} for t, u in sources]
                STATE["last_sources"] = job["sources"]           # F18: "open the source"
            if (kb_ctx or kb_card) and job["state"] == "done" and STATE["gen"] == gen0:
                # RAG-003d: the card shows the company documents that support what was SAID (no web address)
                used = kb_card or knowledge_search.used_evidence(spoken, kb["data"],
                                                                 kb["prep"]["selected_evidence_ids"])
                if not kb_card and knowledge_search.NOT_COVERED.search(spoken or ""):
                    used = []                               # RAG-007: "the documents don't cover it" -> no card
                items = knowledge_search.card_items(kb["data"]["evidence"], used)
                if items:
                    job["sources"] = (job.get("sources") or []) + items
                    STATE["last_sources"] = job["sources"]
            if job["state"] == "done" and STATE["gen"] == gen0 and (notice is None and (fixed is None or kb_fixed)):
                STATE["answer_sources"] = list(job.get("sources") or [])   # "where did you get that?" (this answer)
            job["total_ms"] = int((time.perf_counter() - t0) * 1000)
            # Keep the session coherent: the user's turn plus whatever Nancy actually said - unless the session
            # was cleared (/reset) while this reply was running: then it belongs to the old session.
            if STATE["gen"] == gen0:
                # a notice (timer up) is Nancy's own turn: paired with a marker turn so roles keep alternating
                STATE["history"].append({"role": "user", "content": user_text if notice is None else "(timer finished)"})
                shown = spoken + (" ..." if job["state"] == "cancelled" else "")
                if job.get("said_override") is not None:      # the person only saw this much (F24 paced captions)
                    shown = job["said_override"]
                job["recorded"] = True
                STATE["history"].append({"role": "assistant", "content": shown or "(interrupted)"})
        log(f"job {job_id} {job['state']} via {name}: first {job['first_token_ms']} ms, "
            f"total {job['total_ms']} ms, {len(job['text'])} chars")
    except Exception as e:  # noqa: BLE001
        with LOCK:
            job["state"] = "error"
            job["error"] = friendly_error(e)
            job["total_ms"] = int((time.perf_counter() - t0) * 1000)
        log(f"job {job_id} error via {name}: {job['error']}")


def mark_said(job, shown):
    """Record that the person saw only `shown` of this reply (cut off while captions were still revealing).
    Patches the history if the reply was already recorded, else the job records it when it ends."""
    shown = restore_said(job, (shown or "").strip())          # UI-002: Devanagari again for a Hindi answer
    text = shown + " ..." if shown else "(interrupted before saying anything)"
    with LOCK:
        if job.get("recorded"):
            for m in reversed(STATE["history"]):
                if m["role"] == "assistant":
                    m["content"] = text
                    break
        else:
            job["said_override"] = text


def start_job(text, said_before=None, style=None, notice=None):
    # A new message interrupts the current reply (F4).
    gen0 = STATE["gen"]                         # the session this message belongs to (a Reset later must win)
    STATE["last_question_at"] = time.time()     # (the knowledge update waits while a conversation goes on)
    prev = STATE["jobs"].get(STATE["job"])
    if prev and said_before is not None:
        mark_said(prev, said_before)
    STATE["cancel"].set()
    deadline = time.time() + 1.0      # let the interrupted reply record itself in the history
    while prev and prev["state"] in ("thinking", "streaming") and time.time() < deadline:
        time.sleep(0.02)
    cancel = threading.Event()
    with LOCK:
        # one step: whatever reply holds the current signal (also one that started during our wait) is cancelled,
        # this message gets its own signal AND the newest job id - so the message allowed to run is always the
        # current job (a /cancel naming it works), and two quick messages never leave a reply uncancellable
        STATE["cancel"].set()
        STATE["cancel"] = cancel
        if STATE["gen"] != gen0:
            cancel.set()                        # Reset during the wait above: this message is not for the new session
        STATE["job"] += 1
        STATE["last_activity"] = time.time()          # the webcam greeting never interrupts a conversation
        job_id = STATE["job"]
        STATE["jobs"] = {k: v for k, v in STATE["jobs"].items() if k > job_id - 5}
        STATE["jobs"][job_id] = {"state": "thinking", "text": "", "error": "",
                                 "first_token_ms": None, "total_ms": None, "audio": [], "audio_done": False}
        stopped = None if notice else heard_stop(text)
        if stopped:
            STATE["jobs"][job_id].update(_stopped=stopped, _heard=STATE["last_heard"]["at"], _sent=time.time())
    log(f"job {job_id} accepted: " + ("notice" if notice else
                                      f"{len(text)} chars" + (f" [{text[:30]} ... {text[-30:]}]" if log_speech()
                                                              else "")))
    threading.Thread(target=run_job, args=(job_id, text, style, notice, gen0, cancel), daemon=True).start()
    threading.Thread(target=deprioritize_llm, daemon=True).start()     # catches a newly started AI runner
    return job_id


# ---------------------------------------------------------------- HTTP

# UI-001 (QA in the app 2026-11-24): the app's fonts have no Devanagari ("�" boxes) - every text the app SHOWS is
# sent in Latin letters (as Hinglish already was); her voice keeps the Devanagari. A heard line or a notice the app
# sends back is restored to its original Devanagari, so search, emergency words and the Hindi voice get the real words.
_SHOWN_AS = {}                     # Latin-letter text shown -> the original Devanagari (newest last, at most 60)


def for_display(obj):
    """A JSON payload for the app: strings with Devanagari -> Latin letters (audio data untouched)."""
    if isinstance(obj, str):
        return hinglish.to_roman(obj) if _DEVANAGARI.search(obj) else obj
    if isinstance(obj, dict):
        return {k: (v if k == "pcm" else for_display(v)) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [for_display(v) for v in obj]
    return obj


def remember_shown(text):
    if text and _DEVANAGARI.search(text):
        shown = hinglish.to_roman(text).strip()
        with LOCK:
            _SHOWN_AS.pop(shown, None)
            _SHOWN_AS[shown] = text
            while len(_SHOWN_AS) > 60:
                _SHOWN_AS.pop(next(iter(_SHOWN_AS)))


def restore_shown(text):
    """The app sent back text it showed in Latin letters: the original Devanagari again - the WHOLE message when it is
    a remembered line, or inside a joined message a remembered line of 3+ words as whole words. Never inside a word,
    never a short line inside a longer message (Review 94: a heard "ना" -> "Na" turned "Hi Nancy" into "Hi नाncy")."""
    if not text:
        return text
    with LOCK:
        pairs = dict(_SHOWN_AS)
    whole = text.strip()
    if whole in pairs:
        return pairs[whole]
    for shown, original in sorted(pairs.items(), key=lambda kv: -len(kv[0])):
        if len(shown.split()) >= 3:
            text = _re.sub(r"(?<!\S)" + _re.escape(shown) + r"(?!\S)", lambda _m, o=original: o, text)
    return text


def restore_said(job, shown):
    """Review 94 Low: the app reports the part of an answer it SHOWED (Latin letters for Hindi): the same words of
    the original Devanagari answer, so the history keeps Devanagari."""
    job = job or {}
    orig = next((t for t in (job.get("raw"), job.get("text")) if t and _DEVANAGARI.search(t)), "")   # raw: Hinglish
    if not shown or not orig or _DEVANAGARI.search(shown):
        return shown
    target = " ".join(shown.split()).lower()
    words = orig.split()[:400]
    best = 0
    for i in range(1, len(words) + 1):
        if target.startswith(" ".join(hinglish.to_roman(" ".join(words[:i])).split()).lower()):
            best = i
    return " ".join(words[:best]) if best else shown


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet: polling is frequent
        pass

    def _send(self, obj, code=200):
        data = json.dumps(for_display(obj), ensure_ascii=False).encode("utf-8")     # UI-001: no Devanagari
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if not n:
            return {}
        raw = self.rfile.read(min(n, 1_000_000)).decode("utf-8", "ignore")
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            return {"text": raw}
        return d if isinstance(d, dict) else {}

    def _local_ok(self):
        """Only this PC's app may talk to the bridge: the Host must be 127.0.0.1/localhost on our port (stops DNS
        rebinding) and a browser page (which always sends an Origin) is refused - so no web page can make Nancy open
        apps, answer "yes" for you or switch to a paid AI provider. The Unreal plugin sends no Origin."""
        host = (self.headers.get("Host") or "").strip().lower()
        port = self.server.server_address[1]
        if WEB_WORKER and not (WORKER_TOKEN and secrets.compare_digest(self.headers.get("X-Worker-Token") or "", WORKER_TOKEN)):
            return False                                  # UAV-005: only the web backend that started this worker
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        return not self.headers.get("Origin")

    @staticmethod
    def _int(q, key, default):
        try:
            return int((q.get(key) or [default])[0] or default)
        except (TypeError, ValueError):
            raise ValueError(f"bad {key}")

    def do_GET(self):
        if not self._local_ok():
            return self._send({"error": "forbidden"}, 403)
        STATE["last_request"] = time.time()            # the app is alive (session watchdog)
        try:
            return self._get()
        except ValueError as e:
            return self._send({"error": str(e)}, 400)

    def do_POST(self):
        if not self._local_ok():
            return self._send({"error": "forbidden"}, 403)
        STATE["last_request"] = time.time()
        try:
            return self._post()
        except ValueError as e:
            return self._send({"error": str(e)}, 400)

    def _get(self):
        u = urlparse(self.path)
        if u.path == "/health":
            ok, detail = check_provider()
            name, p = provider_cfg()
            return self._send({"ok": True, "provider": name, "model": p.get("model", ""),
                               "provider_ok": ok, "detail": detail,
                               "voice": (tts_cfg() or {}).get("type", "none")})
        if u.path == "/poll":
            q = parse_qs(u.query)
            job_id = self._int(q, "job", STATE["job"])
            with LOCK:
                job = dict(STATE["jobs"].get(job_id, {"state": "unknown", "text": "", "error": ""}))
            job.pop("audio", None)                       # speech is fetched separately (/audio)
            for k in [k for k in job if k.startswith("_")]:
                job.pop(k)                               # the bridge's own bookkeeping (e.g. the set of counted voice
            job["job"] = job_id                          # chunks) is never sent - a set broke /poll (live test)
            return self._send(job)
        if u.path == "/audio":
            q = parse_qs(u.query)
            job_id = self._int(q, "job", STATE["job"])
            start = self._int(q, "from", 0)
            with LOCK:
                job = STATE["jobs"].get(job_id) or {}
                chunks = [c for c in job.get("audio", []) if c["seq"] >= start]
                done = bool(job.get("audio_done", True))
                now = time.time()
                counted = job.setdefault("_spoken_seq", set())
                for c in chunks:                              # each chunk counted once (the app may ask again after a
                    if c["seq"] in counted:                   # timeout - review 46): she speaks this long more
                        continue
                    counted.add(c["seq"])
                    secs = len(c["pcm"]) * 3 / 4 / 2 / max(1, c["sr"])
                    start = max(now, STATE.get("speaking_until", 0.0))
                    STATE["speaking_until"] = start + secs
                    said = c.get("said") or c.get("text") or (job.get("ack_said", "") if c.get("ack") else "")
                    # review 48: WHAT she says WHEN - the headset leak check compares a heard turn with this moment
                    STATE["voice_timeline"] = (STATE.get("voice_timeline", []) + [(start, start + secs, said)])[-60:]
                state = job.get("state", "unknown")
            return self._send({"job": job_id, "chunks": chunks, "done": done and not chunks, "state": state})
        if u.path == "/permissions":
            return self._send(actions.permissions(STATE["config"]))
        if u.path == "/mic":
            q = parse_qs(u.query)
            start = self._int(q, "from", 0)
            with LOCK:
                # events carry an ever-increasing id (old ones are trimmed, ids are never reused). A position beyond
                # the newest id means the bridge restarted while the app kept its old position: resync, no replay.
                ev = [e for e in MIC["events"] if e["id"] >= start] if start <= MIC["seq"] else []
                listener = MIC.get("_listener")
            for e in ev:
                if e.get("kind") in ("utterance", "notice"):
                    remember_shown(e.get("text"))           # UI-001: restored when the app sends it back
            busy = listener is not None and listener.transcribing()
            return self._send({"available": MIC["available"], "enabled": MIC["enabled"], "state": mic_state(listener),
                               "error": MIC["error"], "note": MIC.get("note", ""), "events": ev,
                               "device": getattr(MIC.get("_live"), "device", ""),
                               "camera": getattr(STATE.get("_presence"), "state", "off"),
                               "present": bool(getattr(STATE.get("_presence"), "present", False)), "next": MIC["seq"], "transcribing": busy,
                               "boot": BOOT_ID, "now": time.time()})   # now: events' "at" is on this clock
        self._send({"error": "not found"}, 404)

    def _too_large(self, n):
        """Drain a refused body (up to 4 MB) so Windows does not reset the connection mid-upload; bigger -> close."""
        left = n if 0 < n <= 4_000_000 else 0
        while left > 0:
            got = self.rfile.read(min(65536, left))
            if not got:
                break
            left -= len(got)
        if not (0 < n <= 4_000_000):
            self.close_connection = True
        return self._send({"error": "payload too large"}, 413)

    def _audio_in(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > 400_000:                          # ~12 s of audio per request at most
            return self._too_large(n)
        data = self.rfile.read(n)
        live = MIC.get("_live")
        if live is not None and hasattr(live, "push"):
            live.push(data)
        return self._send({"ok": True})

    def _frame(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0 or n > 400_000:
            return self._too_large(n)
        try:
            return self._send({"ok": True, "faces": web_vision.accept_frame(self.rfile.read(n))})
        except ValueError:
            return self._send({"error": "not an image"}, 400)

    def _post(self):
        u = urlparse(self.path)
        if u.path == "/frame":                            # UAV-017: website camera frame (memory only)
            return self._frame() if WEB_WORKER else self._send({"error": "not found"}, 404)
        if u.path == "/voice" and WEB_WORKER:              # UAV-036: Anika (Indian English) / Jade (American)
            name = str(self._body().get("voice") or "")
            t = (STATE["config"].get("tts") or {}).get("providers", {}).get("elevenlabs")
            if name not in ("anika", "jade") or not t:
                return self._send({"error": "unknown voice"}, 400)
            t["selected"] = name                           # applies from the next sentence (no overlap)
            log(f"voice selected: {name}")
            return self._send({"ok": True, "voice": name})
        if u.path == "/providers" and WEB_WORKER:          # which providers are really in use (no secrets)
            return self._send({"llm": STATE.get("provider"), "llm_paused_s": max(0, round(LLM_STATE["down_until"] - time.time())),
                               "llm_error": LLM_STATE["last_error"], "llm_fallbacks": LLM_STATE["fallbacks"],
                               "voice_used": voice.EL_STATE["used"], "voice_error": voice.EL_STATE["last_error"]})
        if u.path == "/echo_guard" and WEB_WORKER:
            ECHO_GUARD["on"] = bool(self._body().get("on", True))
            return self._send({"ok": True, "on": ECHO_GUARD["on"]})
        if u.path == "/camera_off" and WEB_WORKER:
            web_vision.camera_off()
            self._body()
            return self._send({"ok": True})
        if u.path == "/audio_in":
            return self._audio_in() if WEB_WORKER else self._send({"error": "not found"}, 404)
        b = self._body()
        if u.path == "/chat":
            if (b.get("notice") or "").strip():                   # F18: Nancy says this herself (timer up)
                style = b.get("style") if isinstance(b.get("style"), dict) else None
                notice = restore_shown(b["notice"].strip())[:500]  # UI-001: said in the original Devanagari
                return self._send({"job": start_job("", None, style, notice=notice)})
            text = restore_shown((b.get("text") or "").strip())       # UI-001: heard Hindi back to Devanagari
            if not text:
                return self._send({"error": "empty text"}, 400)
            style = b.get("style") if isinstance(b.get("style"), dict) else None
            if isinstance(b.get("spoken"), dict):                 # F3/F10: a turn heard by the microphone
                style = dict(style or {})
                style["spoken"] = b["spoken"]
            # listening reaction: her face shows concern / warmth / interest while she thinks about the message
            return self._send({"job": start_job(text[:2000], b.get("said_before"), style),
                               "react": voice.listen_reaction(text[:2000])})
        if u.path == "/mic":
            set_session(bool(b.get("enabled")))
            return self._send({"ok": True, "available": MIC["available"], "state": MIC["state"]})
        if u.path in ("/cancel", "/reset"):
            STATE["speaking_until"] = 0.0                     # she stops speaking now
            now = time.time()                                 # ... nothing after this moment will be said
            STATE["voice_timeline"] = [(a, min(b, now), t) for a, b, t in STATE.get("voice_timeline", []) if a < now]
        if u.path == "/cancel":
            if b.get("job") is not None:
                try:
                    named = int(b.get("job"))
                except (TypeError, ValueError):
                    raise ValueError("bad job")
                if named != STATE["job"]:
                    # a late cancel for an older reply: the current one (a newer message) must keep going
                    return self._send({"ok": True, "ignored": True})
            prev = STATE["jobs"].get(STATE["job"])
            if prev and b.get("said") is not None:
                mark_said(prev, b.get("said"))
            STATE["cancel"].set()
            if b.get("stop") is True:
                note_stop()                             # the person's Stop (not a barge-in): judged per turn
            return self._send({"ok": True})
        if u.path == "/reset":
            STATE["cancel"].set()
            with LOCK:
                STATE["gen"] += 1                       # replies still running cannot write into the new session
                STATE["history"].clear()
                STATE["kb_product"] = None              # RAG-003d: no follow-up product carried into a new session
                STATE["reply_lang"] = "en"              # LANG-001: a new session starts in English
                STATE["answer_sources"] = []
            actions.clear_pending()                     # a "yes" after Reset must not answer an old question
            log("session cleared")
            voice_reset("session cleared")
            return self._send({"ok": True})
        if u.path == "/restore" and WEB_WORKER:            # UAV-007: resume a saved conversation (bounded context)
            turns = [{"role": m["role"], "content": str(m.get("content") or "")[:2000]} for m in (b.get("turns") or [])
                     if isinstance(m, dict) and m.get("role") in ("user", "assistant") and m.get("content")]
            with LOCK:
                if STATE["history"]:
                    return self._send({"error": "session already has history"}, 409)
                STATE["history"][:] = _sanitize_history(turns[-RESTORE_TURNS:])
            return self._send({"ok": True, "turns": len(STATE["history"])})
        if u.path == "/audio_in" and WEB_WORKER:           # UAV-005: browser microphone audio (16 kHz PCM16)
            return self._audio_in()
        if u.path == "/provider" and WEB_WORKER:
            return self._send({"error": "forbidden"}, 403)
        if u.path == "/provider":
            name = b.get("name") or b.get("text") or ""
            try:
                cfg = load_config()
            except (OSError, ValueError) as e:
                return self._send({"ok": False, "error": f"config could not be read: {str(e)[:120]}"}, 400)
            if name not in cfg["providers"]:
                return self._send({"ok": False, "error": f"unknown provider {name}"}, 400)
            STATE["config"] = cfg
            STATE["provider"] = name
            ok, detail = check_provider()
            log(f"provider -> {name} ({detail})")
            return self._send({"ok": True, "provider": name, "provider_ok": ok, "detail": detail})
        self._send({"error": "not found"}, 404)


# ---------------------------------------------------------------- F3 / F26: Nancy's ears (tools/bridge/listen.py)
# a new id each time the bridge starts (31-bit, fits the app's int32): /mic reports it, so the app knows when
# the event ids it holds belong to an earlier run
BOOT_ID = random.SystemRandom().randrange(1, 2 ** 31 - 1)
MIC = {"available": False, "enabled": False, "state": "starting", "error": "", "note": "", "events": [], "seq": 0}


def add_event(e):
    """Append an event for the app with the next id (call with LOCK held). Old events are trimmed; ids keep counting."""
    e["id"] = MIC["seq"]
    MIC["seq"] += 1
    MIC["events"].append(e)
    if len(MIC["events"]) > 400:
        MIC["events"] = MIC["events"][-200:]


# ---------------------------------------------------------------- noticing the person (webcam, presence.py)
GREETING = "Hello! Nice to see you - I'm here whenever you'd like to talk."
GREETING_HI = "नमस्ते! आपको देखकर अच्छा लगा - जब भी बात करना चाहें, मैं यहीं हूँ।"
GREET_WAIT = 1.5             # review 40: someone who sits down and starts talking at once is not talked over
APP_GONE_AFTER = 30.0        # review 40: no request from the app for 30 s -> it crashed / closed: session off


def voice_reset(why):
    """One voice per session (docs/Listening_Rules.md): a new session learns the voice afresh."""
    vl = MIC.get("_voice_lock")
    if vl is not None and vl.learned:
        vl.reset()
        log(f"voice: forgotten ({why}) - the next clear spoken turn is learned")


def set_session(on):
    """A session on / off (the app's Start / Stop - and the watchdog when the app is gone): the microphone listens and
    the camera is open only while it is on."""
    if on and not MIC.get("enabled"):
        voice_reset("session started")
    MIC["enabled"] = on                         # before a reconnect starts: it reads this
    if on and MIC.get("_failed") and not MIC.get("_restarting"):
        MIC.update(_restarting=True, state="reconnecting", error="")
        threading.Thread(target=mic_init, daemon=True).start()
        log("microphone: reconnecting (session started)")
    with LOCK:
        live, listener = MIC.get("_live"), MIC.get("_listener")    # read together (mic_init may change them)
    if live is not None:
        live.enabled = on
    if not on and listener is not None:
        listener.reset_turn()
    if not on:
        with LOCK:
            JUDGE.clear()
            STATE["kb_product"] = None                # RAG-003d: the session's product ends with the session
            STATE["reply_lang"] = "en"                # LANG-001: the next person starts in English
            STATE["answer_sources"] = []
    if MIC["available"]:
        # QA 57: Start while every microphone still fails stays "reconnecting" (sync_trouble reported it once)
        MIC["state"] = ("reconnecting" if getattr(live, "trouble", None) else "listening") if on else "off"


def session_watchdog(now=time.time):
    """One check: the session is on but the app has not asked anything for APP_GONE_AFTER seconds (it polls several
    times a second) -> it crashed or closed without Stop: microphone and camera off. True when it switched off."""
    last = STATE.get("last_request")
    if MIC.get("enabled") and last is not None and now() - last > APP_GONE_AFTER:
        set_session(False)
        log(f"the app has not checked in for {APP_GONE_AFTER:.0f} s - session off (microphone and camera)")
        return True
    return False


def _conversation_hindi():
    """The language of the conversation: Hindi only when the person asked for it (LANG-001)."""
    return reply_hindi()


def _hearing():
    listener = MIC.get("_listener")
    return listener is not None and getattr(listener, "state", "idle") != "idle"


def camera_cfg():
    c = STATE["config"].get("camera")
    return c if isinstance(c, dict) else {}


def greet_on_arrival(away):
    """presence.Presence -> someone arrived. Greet only after NOBODY was seen for greet_after_minutes (default 2), never
    while she is answering or within 30 s of the last message (docs/Listening_Rules.md "Noticing the person")."""
    mins = float(camera_cfg().get("greet_after_minutes", 2))
    if away is None or away < mins * 60:
        return False
    voice_reset("someone arrived after nobody was there")      # maybe another person: their voice is learned
    time.sleep(GREET_WAIT)                             # (the camera thread) - they may start talking at once
    if _hearing():
        log("camera: someone arrived - no greeting (they are already talking)")
        return False
    with LOCK:
        cur = STATE["jobs"].get(STATE["job"])
        busy = cur is not None and cur["state"] in ("thinking", "streaming")
        recent = time.time() - STATE.get("last_activity", 0.0) < 30
    if busy or recent:
        log("camera: someone arrived - no greeting (a conversation is going on)")
        return False
    push_notice(GREETING_HI if _conversation_hindi() else GREETING)
    return True


def presence_init():
    """Start noticing the person (camera open only while a session is on)."""
    c = camera_cfg()
    if not c.get("enabled", True):
        log("camera: off in the settings")
        return
    try:
        import presence
        pr = presence.Presence(lambda: presence.opencv_camera(c.get("index", 0), c.get("name", "")),
                               presence.yunet_detector(), wanted=lambda: bool(MIC.get("enabled")),
                               on_arrive=greet_on_arrival, log=log, moving=presence.motion_detector())
    except Exception as e:  # noqa: BLE001 - no OpenCV: no greetings, everything else works
        log(f"camera: not available ({type(e).__name__})")
        return
    STATE["_presence"] = pr
    pr.start()


def knowledge_heartbeat():
    """RAG-003b: while a session is on, a content-free heartbeat file tells update_knowledge.py to wait (a knowledge
    update never runs during a conversation - docs/Listening_Rules.md "Company knowledge: the update command")."""
    k = (STATE.get("config") or {}).get("knowledge") or {}
    state = k.get("state_dir") or ".rag"
    path = os.path.join(state if os.path.isabs(state) else os.path.join(HERE, state), "session.heartbeat")
    try:
        typed = time.time() - float(STATE.get("last_question_at") or 0) < 300.0   # QA: typed conversations too
        if MIC.get("enabled") or typed:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"{time.time():.0f}\n")              # a time only - no content
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def knowledge_state_dir():
    """RAG-003d: the knowledge index folder when company knowledge is switched on, else None."""
    k = (STATE.get("config") or {}).get("knowledge") or {}
    if not k.get("enabled"):
        return None
    state = k.get("state_dir") or ".rag"
    return state if os.path.isabs(state) else os.path.join(HERE, state)


_SITES = {}


def website():
    """RAG-003e: the SPM website checker from `knowledge.website` - or None (switched off)."""
    w = ((STATE.get("config") or {}).get("knowledge") or {}).get("website") or {}
    if not w.get("enabled"):
        return None
    key = (w.get("base") or spm_site.BASE, float(w.get("budget_seconds") or spm_site.BUDGET_S),
           int(w.get("max_pages") or spm_site.MAX_PAGES))
    if key not in _SITES:
        _SITES[key] = spm_site.Site(base=key[0], budget_s=min(key[1], 4.0), max_pages=min(key[2], 3))
    return _SITES[key]


def knowledge_lookup(user_text, hindi, history_empty, job_id=None):
    """RAG-003d: company evidence for one question (docs/Listening_Rules.md "Company knowledge in Nancy's answers").
    -> None (not a company question / knowledge off) or {"data", "prep", "fixed", "ms"} or {"error", "ms"}.
    Only local, read-only, no model call; nothing about the question or the evidence is logged."""
    sd = knowledge_state_dir()
    if not sd or not (user_text or "").strip():
        return None
    t0 = time.perf_counter()
    try:
        with LOCK:
            prod = dict(STATE.get("kb_product") or {}) or None
        if prod and (job_id is None or prod.pop("await_job", None) != job_id - 1):
            prod.pop("fields", None)                    # Review 85: the asked detail only for the very next message
        site = website()
        names = []
        if site is not None:
            known = spm_site.cached_names(site)        # the site's product names - from memory, never a request
            if not known and not getattr(site, "_prefetching", False):
                site._prefetching = True
                spm_site.prefetch(site)
            names = spm_site.names_in(user_text, known)
        if knowledge_search.route(sd, user_text, prod, history_empty, site_names=names) != "company":
            return None
        lang = "hi" if _DEVANAGARI.search(user_text) else "hinglish" if hinglish.is_roman_hindi(user_text) else "en"
        r = knowledge_search.retrieve(sd, user_text, lang, product=prod)
        ms = int((time.perf_counter() - t0) * 1000)
        if not r["ok"]:
            fixed = knowledge_search.unavailable_reply(hindi) if r["error"]["code"] in (
                "INDEX_UNAVAILABLE", "INDEX_ERROR") else None
            return {"error": r["error"]["code"], "ms": ms, "fixed": fixed}
        if "INDEX_FALLBACK" in r["warnings"]:
            log("company knowledge: using the previous index (the active one failed its check)")
        data, web_state = r["data"], None
        if names and not data.get("brands"):
            data = dict(data, brands=names[:1])         # the product named = the identity the page must show
        if site is not None and knowledge_search.wants_website(data):
            w = site.lookup(data.get("query_words") or [], data.get("brands") or [])
            web_state = w["state"]
            data = knowledge_search.add_web(data, w["evidence"])
            log(f"SPM website: {w['state']}, {w['pages']} pages, {w['ms']} ms")      # never an address or words
        prep = knowledge_search.prepare_context(data)
        return {"data": data, "prep": prep, "fixed": knowledge_search.fixed_reply(data, prep, hindi, web_state),
                "general": knowledge_search.general_allowed(data, names),       # RAG-007: labelled general answer
                "ms": int((time.perf_counter() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001 - company knowledge never breaks a reply
        return {"error": type(e).__name__, "ms": int((time.perf_counter() - t0) * 1000)}


def _remember_product(data, gen0, job_id=None):
    """RAG-003d: a company answer about ONE product code is this session's product (follow-ups, PRD 8). When Nancy
    asks "India or Export?", the asked detail is kept for the NEXT message only (RAG-004d)."""
    codes = {c["product_code"] for c in data.get("product_candidates") or []}
    if len(codes) != 1:
        return
    markets = {c["market"] for c in data["product_candidates"]}
    prod = {"product_code": codes.pop(), "market": markets.pop() if len(markets) == 1 else "unknown"}
    if data.get("clarification_reason") == "MARKET_AMBIGUOUS" and job_id is not None:
        # QA 2026-11-23: "India" after "India or Export?" is read out exactly (the AI rewrote it and lost numbers);
        # Review 85: only for the very next message - any later market mention is an ordinary question
        prod["fields"] = [f for f in data.get("asked_fields") or [] if f != "unit_price"]
        prod["await_job"] = job_id
    with LOCK:
        if STATE["gen"] == gen0:
            STATE["kb_product"] = prod


def watchdog_loop():
    while True:
        time.sleep(5)
        try:
            session_watchdog()
        except Exception as e:  # noqa: BLE001
            log(f"watchdog: {type(e).__name__}")
        knowledge_heartbeat()


def push_notice(text):
    """F18: something Nancy should say without being asked (a timer is up) -> an event for the app, which asks
    for it with POST /chat {"notice"} as soon as she is free."""
    with LOCK:
        add_event({"kind": "notice", "text": text})
    log(f"notice: {said(text)}")                       # a reminder notice repeats its text


def listening_cfg():
    """bridge_config.json "listening": "microphone" (part of its name, "" = the Windows default), "languages" (what
    people speak - Whisper only chooses among these), "stt_model", "stt_threads"."""
    c = (STATE.get("config") or {}).get("listening")
    return c if isinstance(c, dict) else {}


def sync_trouble(live, told):
    """Every microphone failed: the panel note says it is reconnecting (tried every 5 s); cleared when one works."""
    trouble = getattr(live, "trouble", None)
    if trouble and "trouble" not in told:
        told.add("trouble")
        with LOCK:
            MIC["note"] = trouble
            if MIC["state"] in ("listening", "hearing", "off"):
                MIC["state"] = "reconnecting"              # review 56: never "hearing" while no microphone works;
            #                                                the app forgets its turns on "reconnecting"
        log(f"microphone WARNING: {trouble}")
    elif "trouble" in told and not trouble:
        told.discard("trouble")
        with LOCK:
            if MIC.get("note", "").startswith("the microphone is reconnecting"):
                MIC["note"] = ""
            if MIC["state"] == "reconnecting" and not MIC.get("_restarting"):
                MIC["state"] = "listening"                # mic_state() says "off" / "hearing" as before
        log("microphone: working again")


def sync_echo_note(live, told):
    """The panel's "no echo cancellation" warning follows the listener: set when its echo reference is missing,
    cleared when the speaker's sound can be captured again (QA 43: headphones plugged in mid-session)."""
    if getattr(live, "no_echo_ref", None) and "echo" not in told:
        told.add("echo")
        with LOCK:
            MIC["note"] = live.no_echo_ref
        log(f"microphone WARNING: {live.no_echo_ref}")
    elif "echo" in told and not getattr(live, "no_echo_ref", None):
        told.discard("echo")
        with LOCK:
            if not MIC.get("note", "").startswith("the microphone is reconnecting"):
                MIC["note"] = ""
        log("microphone: the speaker's sound can be captured again - echo cancellation is back")


SPEAKING_TAIL = 0.4          # after her last sound: room / earcup leak still dying away


def nancy_speaking():
    """Nancy's voice is playing now (from the voice chunks handed to the app; cleared by Stop / Reset)."""
    return time.time() < STATE.get("speaking_until", 0.0) + SPEAKING_TAIL


LEAK_BEFORE = 1.0            # seconds before a heard turn whose words still count as "being said" (QA 49)


def nancy_text(start=None, end=None):
    """What Nancy was saying (headset leak check, docs/Listening_Rules.md "Headsets"). With the heard turn's times:
    only the voice chunks playing from LEAK_BEFORE s before it to its end (review 48: a person repeating part of her
    answer says it LATER than she did). Without: this reply so far + the acknowledgement she said."""
    if start is not None:
        end = end if end is not None else time.time()
        with LOCK:
            tl = list(STATE.get("voice_timeline", []))
        # QA 49: each word placed in time within its sentence (her pace is steady) - only the words she said from
        # LEAK_BEFORE s before the turn to its end count (a 5-10 s sentence no longer counts whole)
        said = []
        for a, b, t in tl:
            words = (t or "").split()
            if not words or b < start - LEAK_BEFORE or a > end:
                continue
            step = (b - a) / len(words)
            said += [w for k, w in enumerate(words) if start - LEAK_BEFORE <= a + (k + 0.5) * step <= end]
        return " ".join(said)
    with LOCK:
        job = STATE["jobs"].get(STATE["job"]) or {}
        parts = [str(job.get(f, "")) for f in ("ack_said", "raw", "text")]
    return " ".join(p for p in parts if p)


def mic_init():
    """Start the listener if this PC has a microphone (otherwise: typed input only, nothing loaded)."""
    try:
        import listen
        test_wav = os.environ.get("NANCY_MIC_TEST")
        live = listen.StreamInput(None) if WEB_WORKER else listen.FileInput(None, test_wav, float(os.environ.get("NANCY_MIC_TEST_DELAY", "20"))) if test_wav             else listen.LiveInput(None, listening_cfg().get("microphone", ""))
        if not live.available():
            MIC.update(state="no microphone", error=live.error or "no microphone", _restarting=False,
                       _failed=True, available=False)        # Start tries again (a microphone plugged in later)
            log("microphone: none found (typed input only)")
            return
        with LOCK:
            old = MIC.pop("_listener", None)
        if old is not None:
            old.stop()                                  # its worker thread ends (no growth per reconnect)
        lc = listening_cfg()
        trans = MIC.get("_transcriber") or listen.Transcriber(       # reused when reconnecting
            lc.get("stt_model", "small"), threads=int(lc.get("stt_threads", 12)),
            languages=lc.get("languages", ["en", "hi"]), device=lc.get("stt_device", "cpu"),
            cpu_model=lc.get("stt_cpu_model", "small"))
        log(f"speech recognition: Whisper {lc.get('stt_model', 'small')} on the "
            f"{'graphics card' if getattr(trans, 'device', 'cpu') == 'cuda' else 'CPU'}")
        MIC["_transcriber"] = trans
        if WEB_WORKER:   # UAV-033: English sessions skip the ~1 s language check when the English reading is sure
            trans.fast_en_fn = lambda: WEB_FAST_EN if STATE.get("reply_lang", "en") == "en" else 0.0
        # owner brief 2026-11-20: English-first recognition, vocabulary hints (off unless listed), speech padding
        trans.mode = lc.get("stt_language_mode", "english_first")
        trans.diag = bool(lc.get("stt_diagnostics", True))
        kept, refused = trans.set_hints(lc.get("stt_hints") or [])
        if kept or refused:
            log(f"speech recognition: vocabulary hints {kept}" + (f" - refused (calls for help are never hints): "
                                                                   f"{refused}" if refused else ""))
        log(f"speech recognition: language mode {trans.mode}, languages {trans.languages}")
        # UAV-030/031: with a headset there is no echo, so in website workers Nancy's own playback must not raise the
        # barge-in bar (it blocked genuine interruptions). With speakers + a room mic the guard stays ON (the browser
        # may not cancel her voice fully). The browser reports the mic type (POST /echo_guard).
        listener = listen.Listener(trans, background=True,
                                   nancy_speaking=(lambda: ECHO_GUARD["on"] and nancy_speaking()) if WEB_WORKER else nancy_speaking,
                                   end_pause=float(lc.get("end_pause", 0.75)),
                                   pad_before=float(lc.get("vad_pad_before", 0.5)),
                                   pad_after=float(lc.get("vad_pad_after", 0.3)))
        listener.nancy_text = nancy_text
        if lc.get("one_voice", True):
            if "_voice_lock" not in MIC:                # loaded once, reused when reconnecting
                import speaker_id
                vl, why = speaker_id.load()
                MIC["_voice_lock"] = vl
                log("voice: only the voice of the person talking is answered (learned from the session's first clear "
                    "turn)" if vl is not None else f"voice: every voice is answered - {why}")
            if MIC["_voice_lock"] is not None:
                MIC["_voice_lock"].reset()              # a new microphone: the voice through it is learned afresh
                listener.voice = MIC["_voice_lock"]
        live.listener = listener
        with LOCK:
            # one step with /mic: the new device gets the CURRENT on/off state (a /mic off during the reconnect is
            # not missed) and /mic never sees a device without its listener
            live.enabled = MIC["enabled"]
            JUDGE.clear()                               # the old listener's turns will never end
            MIC.update(available=True, _live=live, _listener=listener,
                       state="listening" if MIC["enabled"] else "off", _failed=False, _restarting=False, error="",
                       note="")
        live.start()
        log(f"microphone: listening ready (echo cancellation, noise floor, VAD, Whisper {lc.get('stt_model', 'small')})")
        told = set()
        gap_t = time.time()
        while True:
            try:
                e = listener.events.get(timeout=1.0)
            except queue.Empty:
                e = None
            if getattr(live, "fallback", None) and "fallback" not in told:
                told.add("fallback")
                log(f"microphone: opened another way ({live.fallback})")
            if getattr(live, "mic_missing", None) and "missing" not in told:
                told.add("missing")
                log(f"microphone WARNING: {live.mic_missing}")
            sync_echo_note(live, told)
            for note in (trans.take_notes() if hasattr(trans, "take_notes") else []):
                log(note)                                 # "speech recognition moved to ... the CPU (...)"
            for note in (listener.take_headset_notes() if hasattr(listener, "take_headset_notes") else []):
                log(f"microphone: {note}")                # review 50: each headset decision with its loudness margin
            for note in (live.take_notes() if hasattr(live, "take_notes") else []):
                log(f"microphone: {note}")                # "using Headset (...)", "... sends only silence - trying another"
            if getattr(live, "headset", False) and "headset" not in told:
                told.add("headset")
                log("microphone: a headset (mic + sound in one) - its sound is not captured, no echo to cancel")
            if time.time() - gap_t >= 60:
                gap_t = time.time()
                gaps = listen.gaps_taken()
                lost = live.take_lost() if hasattr(live, "take_lost") else None
                lvl = listener.take_levels() if hasattr(listener, "take_levels") else None
                if lvl:
                    log(f"microphone {lvl}")
                if gaps or (lost or 0) >= 50:
                    # the audio engine's glitch flags (also of the speaker capture) and the sound REALLY lost from
                    # the microphone (audio received against the time passed, docs/Listening_Rules.md)
                    log(f"microphone: {gaps} glitches flagged in the last minute" +
                        (f"; about {lost:.0f} ms of the microphone's sound lost" if lost is not None else ""))
            sync_trouble(live, told)
            if live.error or (e and e["kind"] == "error"):
                # capture thread died (microphone unplugged, driver error): say so instead of "listening"
                err = live.error or e.get("text", "microphone error")
                with LOCK:
                    MIC.update(state="error", available=False, _failed=True, _restarting=False,
                               error=f"{err} - check the microphone, then press Start to reconnect")
                    MIC.pop("_live", None)
                    if MIC.get("_listener") is listener:
                        MIC.pop("_listener", None)
                listener.stop()
                log(f"microphone stopped: {err}")
                return
            if e is None:
                continue
            judge_turn(e)                               # speech_end gets the Stop verdict (bridge clock)
            with LOCK:
                add_event(e)
            if e["kind"] == "utterance":
                log_heard(e)
    except Exception as ex:  # noqa: BLE001 - the app keeps working with typed input
        with LOCK:
            old_live, old_listener = MIC.pop("_live", None), MIC.pop("_listener", None)
        if old_live is not None:
            old_live.running = False                    # its capture thread ends
        if old_listener is not None:
            old_listener.stop()                         # its worker thread ends (no leak on this error path either)
        with LOCK:
            MIC.update(state="error", error=str(ex)[:200], available=False, _failed=True, _restarting=False)
        log(f"microphone: {ex}")


def main():
    if "--if-free" in sys.argv:   # started early by the app: if a bridge already runs, leave it alone (no duplicate)
        import socket
        try:
            port0 = int(load_config().get("port", 8765))
            with socket.create_connection(("127.0.0.1", port0), timeout=0.3):
                return
        except OSError:
            pass
    for stream in (sys.stdout, sys.stderr):            # Devanagari on a non-UTF-8 console: replace, never crash
        try:
            stream.reconfigure(errors="replace")
        except Exception:  # noqa: BLE001
            pass
    if "--log" in sys.argv:   # started hidden by Unreal (pythonw has no console)
        f = open(sys.argv[sys.argv.index("--log") + 1], "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
    STATE["config"] = load_config()
    if WEB_WORKER:
        if not WORKER_TOKEN:
            raise SystemExit("--web-worker needs NANCY_WORKER_TOKEN")
        worker_config(STATE["config"])
        Handler.timeout = WORKER_READ_TIMEOUT          # a stalled upload cannot hold a handler thread forever
        _vp = STATE["config"]["providers"].get(STATE["config"]["active_provider"], {})
        if _vp.get("type") == "ollama":              # UAV-023: camera descriptions use the local multimodal model
            web_vision.configure(_vp.get("base_url", ""), os.environ.get("NANCY_VISION_MODEL", "moondream"))   # owner: moondream
    STATE["provider"] = STATE["config"]["active_provider"]
    if "--provider" in sys.argv:
        STATE["provider"] = sys.argv[sys.argv.index("--provider") + 1]
    port = int(STATE["config"].get("port", 8765))
    if "--port" in sys.argv:          # e.g. test a new bridge next to the running one
        port = int(sys.argv[sys.argv.index("--port") + 1])
    ok, detail = check_provider()
    voice.warm(tts_cfg())
    actions.init(push_notice)
    threading.Thread(target=mic_init, daemon=True).start()
    if not WEB_WORKER:                                 # the host's webcam is never used for website sessions
        presence_init()
    emb = ((STATE.get("config") or {}).get("knowledge") or {}).get("embedding") or {}
    if knowledge_state_dir() and emb.get("enabled", True) and emb.get("use_in_search"):
        profile = emb.get("model") or "e5-small"                 # RAG-005d: bge-m3 + reranker, loaded once, early
        md = emb.get("model_dir") or os.path.join("embed_models", knowledge_search.MODEL_DIRS.get(profile, profile))
        knowledge_search.configure_embedding(md if os.path.isabs(md) else os.path.join(HERE, md),
                                             emb.get("query_threads") or 2, use_in_search=True, profile=profile)
        rr = ((STATE.get("config") or {}).get("knowledge") or {}).get("rerank") or {}
        if rr.get("enabled"):
            rd = rr.get("model_dir") or os.path.join("embed_models", "bge-reranker-v2-m3")
            knowledge_search.configure_rerank(rd if os.path.isabs(rd) else os.path.join(HERE, rd),
                                              threads=rr.get("threads") or 12, variant=rr.get("variant") or "int8",
                                              use=True, level=rr.get("level", 0.05), candidates=rr.get("candidates") or 8,
                                              max_tokens=rr.get("max_tokens") or 512,
                                              level_without_product=rr.get("level_without_product", 0.5))
        threading.Thread(target=lambda: (knowledge_search.embedder(), knowledge_search.reranker()),
                         daemon=True).start()
    if website() is not None:                         # RAG-003e: the SPM page list (public files only), in memory
        spm_site.prefetch(website())
        website()._prefetching = True
    threading.Thread(target=watchdog_loop, daemon=True).start()
    p = STATE["config"]["providers"].get(STATE["provider"], {})
    if p.get("type") == "ollama":
        threading.Thread(target=preload_ollama, args=(p,), daemon=True).start()
    log(f"Nancy bridge on http://127.0.0.1:{port}  provider={STATE['provider']} ({detail})  "
        f"voice={(STATE['config'].get('tts') or {}).get('active', 'none')}")
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
