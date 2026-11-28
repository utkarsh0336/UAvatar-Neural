"""F18: approved context and permitted actions.

Nancy can DO a few things on this computer, each only with the permission set in bridge_config.json
("integration" -> "actions"):  "allow" = just do it,  "ask" = she asks first and waits for yes / no,
"off" = she says she is not allowed to.  Actions are recognised and carried out by this code (not by the
language model), so they are reliable and nothing happens that the settings do not permit.

  timer      "set a timer for 5 minutes", "remind me in 10 minutes to call Asha"  -> she tells you when it is up
  note       "take a note: buy bandages", "note that the meeting is at 4", "read my notes"
             (written to tools/bridge/notes/notes_<date>.md - a file you asked for, not her memory)
  open_link  "open the source", "open that link"  -> the last source link in your browser
  open_app   "open notepad"  -> only apps listed in "apps" (nothing else can be started)

Approved context: text / markdown files you put in the "context" folder (tools/bridge/context) are the only
documents she may use besides her own knowledge and the web lookup; the parts that match the question are
given to her with the question.

Other programs (other platforms, a phone app, a web page) can use the same features through the bridge's HTTP
API: POST /chat, GET /permissions, and the events of GET /mic (timer notices)."""
import datetime
import os
import re
import subprocess
import threading
import time
import webbrowser

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULTS = {"timer": "allow", "note": "allow", "open_link": "ask", "open_app": "ask"}
DEFAULT_APPS = {"notepad": "notepad.exe", "calculator": "calc.exe"}

_notify = None                 # function(text): Nancy says this unprompted (a timer is up)
_pending = None                # {"what": "...", "do": callable, "until": t} - waiting for yes / no
_timers = []                   # [{"at": t, "label": str, "timer": threading.Timer}]
_lock = threading.Lock()


def init(notify):
    global _notify
    _notify = notify


def cfg(config):
    c = (config or {}).get("integration") or {}
    acts = dict(DEFAULTS)
    acts.update(c.get("actions") or {})
    return {"actions": acts, "apps": c.get("apps") or DEFAULT_APPS,
            "context_dir": os.path.join(HERE, c.get("context_dir", "context")),
            "notes_dir": os.path.join(HERE, c.get("notes_dir", "notes"))}


def permissions(config):
    c = cfg(config)
    return {"actions": c["actions"], "apps": sorted(c["apps"]), "context_dir": c["context_dir"],
            "context_files": [f for f in _context_files(c["context_dir"])], "timers": timers_left()}


# ---------------------------------------------------------------- recognising requests
_NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
        "nine": 9, "ten": 10, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "forty-five": 45, "sixty": 60,
        "couple of": 2, "few": 3}
_N = r"(\d+(?:\.\d+)?|half an?|a couple of|a few|forty-five|" + "|".join(k for k in _NUM if " " not in k) + r")"
_UNIT = r"(seconds?|secs?|minutes?|mins?|hours?|hrs?)"
TIMER = re.compile(r"\b(?:set|start|put on|make)\s+(?:me\s+)?(?:a|an|the)?\s*(?:timer|alarm|countdown)\s+(?:for\s+)?"
                   + _N + r"\s+" + _UNIT + r"\b|\b(?:timer|alarm|countdown)\s+(?:for\s+)?" + _N + r"\s+" + _UNIT + r"\b|"
                   r"\b" + _N + r"[\s-]" + _UNIT + r"\s+(?:timer|alarm|countdown)\b", re.I)
REMIND = re.compile(r"\b(?:remind me|(?:a |an )?reminder)\s+(?:in\s+" + _N + r"\s+" + _UNIT +
                    r"(?:\s+(?:(?P<c1>to|that|about)\s+)?(?P<w1>.+))?|"
                    r"(?P<c2>to|that|about)\s+(?P<w2>.+?)\s+in\s+" + _N + r"\s+" + _UNIT + r")\s*[.!?]*$", re.I)
# "In 10 minutes, remind me to ..." is read as "remind me to ... in 10 minutes"
_IN_FIRST = re.compile(r"^(\W*)in\s+(" + _N[1:-1] + r")\s+(" + _UNIT[1:-1] + r")\s*,?\s*((?:please\s+)?remind me\b.*?)\s*[.!?]*$",
                       re.I)
# what is cancelled comes right after the verb ("Stop asking about my reminder" cancels nothing); the noun says
# which kind: timer / alarm / countdown, reminder, or everything / all of them (docs/Listening_Rules.md)
TIMER_CANCEL = re.compile(r"\b(?:cancel|stop|delete|remove|turn off|switch off)\s+(?:(?:all|the|my|that|this|those|these|both|of)\s+){0,3}"
                          r"(?:\d+[\s-]\w+\s+|\w+\s+)?(?P<kind>timers?|alarms?|countdowns?|reminders?)\b|"
                          r"\b(?:cancel|stop|delete|remove|turn off|switch off)\s+(?P<all>everything|all of them|them all|both of them|both|all)\s*$",
                          re.I)
# a QUESTION about the running timers ("How much time is left?", "Do I have any reminders?"); "Don't cancel my
# reminder" only mentions one and goes to the AI
TIMER_ASK = re.compile(r"\bhow (much|long) (time )?(is )?(left|remaining)\b|"
                       r"^\W*(?:(?:ok(?:ay)?|so|hey|nancy|please)\W+)*(?:do i have|have i got|are there|is there|what(?:'s| is|"
                       r" are)?|which|show(?: me)?|list|tell me|check|read)\b.*\b(any|my) (timers?|reminders?)\b|"
                       r"^\W*any (timers?|reminders?)\b", re.I)
NOTE = re.compile(r"^\W*(?:please\s+)?(?:can you\s+|could you\s+)?(?:take|make|write|add)\s+(?:a\s+)?note\s*"
                  r"(?:that|saying|:|-|,)?\s*(?P<n>.+)$|^\W*note (?:that|down)\s*:?\s*(?P<m>.+)$|"
                  r"^\W*(?:please\s+)?(?:write|jot) (?:this |that )?down\s*:?\s*(?P<k>.+)$", re.I)
NOTES_READ = re.compile(r"\b(read|what are|show|tell me|open)\b.*\bmy notes\b|\bwhat did i (ask you to )?note\b|"
                        r"^\W*(?:please\s+)?(?:open|show|read)\s+(?:the\s+)?notes\b", re.I)
# RAG-003d (PRD 21): "Where did you get that?" -> the real sources of the last answer (never a made-up one)
WHERE_FROM = re.compile(r"\bwhere (did|do) you (get|find|read|learn) (that|this|it)\b|\bwhat('?s| is| was) (the|your) "
                        r"sources?\b|\bsources? (of|for) (that|this)( answer| information)?\b|\bhow do you know (that|this)"
                        r"\b|\bkahan se (pata|mila|jaana|liya)|\bsource kya (hai|tha)|(स्रोत|सोर्स) क्या|कहाँ से (पता|मिली|मिला)",
                        re.I)
OPEN_LINK = re.compile(r"\bopen\b.*\b(source|link|article|page|website)\b|\bshow me (the|that) (source|article|page)\b", re.I)
OPEN_APP = re.compile(r"^\W*(?:please\s+)?(?:can you\s+|could you\s+)?(?P<verb>open|start|launch|run)\s+(?:the\s+|my\s+)?"
                      r"(?P<app>[a-z][\w .+-]{1,30}?)\s*(?:app|application|program)?\s*(?:for me|please)?\W*$", re.I)
# Answers to "Shall I ...?". Devanagari words end with (?!\w) - \b never matches after a vowel sign (ँ, ं, ी).
_DEV_END = r"(?![\w\u0900-\u097f])"
YES = re.compile(r"^\W*((actually|well|oh|um+|hmm+|so)\W+)?((yes|yeah|yep|sure|ok(ay)?|go ahead|do it|please do|"
                 r"of course|haan|han)\b|(जी|हाँ|हां|हा)" + _DEV_END + r")|^\W*please\W*$", re.I)
# friendly phrases that contain "no"/"not"/"don't"/"wait"/"stop"/"later" but mean yes (or are not about the action):
# removed before anything else is looked at. ("No worries" / "Don't worry" are NOT here: in answer to "Shall I ...?"
# they usually mean "never mind".)
BENIGN = re.compile(r"\b(no problem|not at all a problem|not a problem|why not|can'?t wait|cannot wait|hardly wait|can barely wait|"
                    r"no doubt|don'?t mind|why don'?t you|stop asking)\b", re.I)
# "later" phrases that are not about the action: a goodbye, or the person doing something later themselves. Removed
# like the friendly phrases, but on their own they are NOT a yes ("See you later" -> she asks again).
NEUTRAL = re.compile(r"\b((see|talk to|catch) you later|talk later|i'?ll (check|look at|read|see) (it |that |this )?"
                     r"later)\b", re.I)
_DEV_START = r"(?<![\u0900-\u097f])"          # whole Devanagari word: "सहमत" (agree) must not match "मत"
# A CLEAR no, whatever else the reply says: a "no" first, "don't", "not now", a correction ("OK no", "I mean no",
# "actually no", "no wait"), putting it off explicitly ("maybe later", "do it later"), changing one's mind.
STRONG_NO = re.compile(r"^\W*((no|nope|nah|cancel|never mind|not now|nahi|nahin)\b|(नहीं|नही|मत)" + _DEV_END + r")|"
                       r"\b(don'?t|do not|no thanks|no thank you|not now|never mind|changed? my mind|rather not|"
                       r"maybe later|later maybe|do (it|that|this) later|another time|some other time|"
                       r"no,?\s+wait|i mean,?\s+no|(ok(ay)?|yes|sure|hmm+)\W+no\b(?!\s+(rush|hurry|worries|stress|need|problem))|"
                       r"(of course|sure|yes|ok(ay)?)\W+not|not that)\b|"
                       r"\bactually\W+(no|nope|not|never|let'?s not|forget it|skip it|leave it)\b|"
                       + _DEV_START + r"(नहीं|नही|मत)" + _DEV_END, re.I)
# no-LIKE words: alone they mean no ("later", "wait", "stop"); next to a yes ("Sure, later", "OK wait", "yes cancel")
# the reply is unclear - Nancy asks again instead of guessing
SOFT_NO = re.compile(r"\b(later|wait|hold on|stop|cancel|on second thoughts?|not at all)\b", re.I)
# a question about the action still left after the friendly phrases were removed ("Yes. Can you do it at 5, why not?",
# "Yes, is that no problem?"): she asks again instead of acting on half an answer
QUESTION_CLAUSE = re.compile(r"(^|[.,;:!?]\s*)((can|could|would|will|should|shall|is|are|was)\s+"
                             r"(you|i|we|it|that|this|there|they|he|she)|(do|does|did)\s+(you|i|we|they|he|she)|"
                             r"what|when|where|how|which|who)\b", re.I)
# any no / not / never left after the friendly phrases are removed ("I don't mind", "no problem" are already gone)
NEGATION = re.compile(r"\b(no|not|nope|never|forget it)\b|n't\b", re.I)
# a clear yes ANYWHERE in the reply - only used to decide "unclear, ask again" ("Not at all, go ahead"), never to act
YES_ANY = re.compile(r"\b(yes|yeah|yep|sure|ok(ay)?|go ahead|please do|do it|of course|haan)\b", re.I)
# a reply that is itself a question is not an answer ("What about later today?"): it is answered normally
QUESTION = re.compile(r"^\W*(what|when|where|why|how|who|which|can|could|would|will|is|are|do|does|should|shall)\b"
                      r".*\?\s*$", re.I)
FILLER = {"i", "it", "that", "really", "at", "all", "totally", "honestly", "oh", "well"}
# words that may come with a yes and keep it a clear yes ("Yes please, that would be really nice of you"); any other
# word makes Nancy ask "yes or no?" ("Sure, tomorrow", "Yes in a minute", "okay hang on")
YES_WORDS = FILLER | set("""yes yeah yep yup ya yah sure ok okay please do go ahead of course absolutely definitely
certainly thanks thank you thx that'd that's would be great good perfect lovely nice kind fine sounds cool alright right
very much so a lot dear nancy you it's this set the timer reminder remind me start now just haan han ji hmm hm um uh
actually is appreciate for and go on can help helps helpful useful need want""".split())


# An action is carried out only when the message ASKS Nancy to do it (docs/Listening_Rules.md): some part of it (split
# at punctuation - not a decimal point - "and", "but"), after optional filler and a polite opener, starts with the
# action verb or says "I need a timer". "Don't cancel my reminder", "Hmm, how do I stop ...?", "Oh I'll cancel it
# myself" only MENTION an action and are answered normally.
_FILL = (r"(?:ok(?:ay)?|so|oh|hmm+|um+|fine|well|right|alright|also|then|now|please|just|kindly|hey|hi|nancy|yes|yeah|"
         r"sure|actually|never mind)")
_POLITE = (r"(?:can|could|would|will) you(?: please)?|please|(?:would|do) you mind|(?:please )?(?:don'?t|do not) forget to|"
           r"i(?:'d| would| will|'ll)? (?:like|need|want) you to|let'?s")
_VERB = (r"(?:set|start|remind|cancel|stop|delete|remove|open|show|end|make|put|create|add|turn off|give|get)\b|"
         r"(?:setting|starting|reminding|cancell?ing|stopping|deleting|removing|opening|showing|ending|making|putting)\b")
_NEED = (r"i(?:'ll| will|'d| would)? (?:need|want|like)(?: to have)? (?:a |an |the |my )?(?:\w+[ -])?(?:reminder|timer|alarm|countdown)|"
         r"i(?:'d| would)? (?:need|want|like) to (?:set|start|cancel|stop|delete|remove|open|end)\b")
# just the action and its time: "Timer for 5 minutes", "Nancy, timer 5 minutes", "a reminder in 10 minutes to ..."
_TAIL = r"(?:\W+(?:please|thanks|thank you|nancy|now|ok(?:ay)?))*"
_PURPOSE = r"(?:\s+for\s+(?:the |my |a |an |some )?\w+(?:\s+\w+){0,2})?"
_BARE = (r"(?:(?:a |an |the )?(?:timer|alarm|countdown)\s+(?:for\s+)?" + _N + r"\s+" + _UNIT +
         r"|(?:a |an )?" + _N + r"[\s-]" + _UNIT + r"\s+(?:timer|alarm|countdown))" + _TAIL + _PURPOSE + _TAIL + r"\W*$"
         r"|(?:a |an )?reminder\s+(?:for\s+|in\s+)?" + _N + r"\s+" + _UNIT +
         r"(?:" + _TAIL + r"\W*$|\s+(?:to|that|about)\b.*)")
# more kinds named after a cancel, joined by "and": "Cancel all my timers and reminders", "... timer and my reminder"
_CANCEL_MORE = re.compile(r"\s*,?\s*(?:and|&)\s+(?:also\s+)?(?:(?:all|the|my|your|those|these|of)\s+){0,3}"
                          r"(?:\d+[\s-]\w+\s+|\w+\s+)?(?P<kind>timers?|alarms?|countdowns?|reminders?)\b"
                          r"(?:\s+(?:please|now|too|as well))?(?=\s*(?:[.,;!?]|\band\b|$))", re.I)
_REQUEST = re.compile(rf"^(?:{_FILL}\W+)*(?:(?:{_POLITE})\W+)?(?:{_VERB}|{_NEED}|{_BARE})", re.I)
# Neither a clear request nor this -> Nancy ASKS before doing anything ("Shall I set a timer for 10 minutes?"), so a
# phrasing nobody tested can cost one question, never a wrong action or a silently ignored one. Clearly only a
# MENTION: saying not to, a question, telling about oneself or describing a timer ("The timer didn't go off").
_MENTION = re.compile(rf"^(?:(?:{_FILL}|no|nope|nah)\W+)*(?:don'?t|do not|never|no need|how|what|why|when|where|which|who|whose|"
                      r"should|shall i|can i(?! have| get)|could i(?! have| get)|may i|do i|did i|does|is|was|are|were|"
                      r"i(?!'d like| would like| need| want)\b|my|the|it|its|it's|that|this|our|his|her|their|we|they)\b"
                      r"|\b(?:stop|quit)\s+\w+ing\b"
                      r"|\b(?:timers?|alarms?|reminders?|countdowns?)\b(?:\s+\S+){0,3}?\s+(?:is|was|were|are|isn'?t|"
                      r"wasn'?t|didn'?t|doesn'?t|don'?t|won'?t|went|goes|keeps?|kept|rang|has|had|never)\b", re.I)
_POLITE_TAIL = re.compile(r"(?:\W+(?:if you can|if possible|if you could|if you don'?t mind|please|thanks|thank you|"
                          r"ok(?:ay)?|nancy))+\W*$", re.I)
_LOOSE_CANCEL = re.compile(r"\b(?:cancel|stop|delete|remove|turn off|switch off|end|kill)\b.*?"
                           r"\b(?P<kind>timers?|alarms?|countdowns?|reminders?)\b", re.I)
_PARTS = re.compile(r"(?:[,;!?:]|\.(?!\d))+|\band\b|\bbut\b", re.I)


def _request_parts(t):
    """-> (start, end) of each part of the message that asks Nancy to do something."""
    out, pos = [], 0
    for m in list(_PARTS.finditer(t)) + [None]:
        end = m.start() if m else len(t)
        part = t[pos:end]
        lead = len(part) - len(part.lstrip())
        if part.strip() and _REQUEST.search(part.strip()):
            out.append((pos + lead, end))
        pos = m.end() if m else end
    return out


def _requested(pattern, t, parts, run_on=False):
    """The action's match inside a request part (run_on: it may continue to the end - a reminder's text), else None."""
    for a, b in parts:
        m = pattern.search(t[a:] if run_on else t[a:b])
        if m and m.start() < b - a:
            return m
    return None


def _timer_seconds(m):
    g = [x for x in m.groups() if x]
    return _seconds(g[0], g[1])


def _remind_args(m):
    """-> (seconds, label, how) or None"""
    d = m.groupdict()
    g = [x for x in m.groups() if x]
    nums = [x for x in g if re.fullmatch(_N, x, re.I)]
    units = [x for x in g if re.fullmatch(_UNIT, x, re.I)]
    if not (nums and units):
        return None
    how = (d.get("c1") or d.get("c2") or "to").lower()
    label = (d.get("w1") or d.get("w2") or "").strip().rstrip(".!?")
    label = re.sub(r"^(?:to\b\s*)+", "", label, flags=re.I) if how == "to" else label  # "to to take", a bare "to"
    # the reminder's text ends where the person starts talking about themselves ("..., I will forget otherwise")
    label = re.split(r"\s*[,;]\s*(?=(?:i|i'll|i'm|i've|i will|i already|because|since|as|so|it|it's|otherwise|thanks|"
                     r"thank you|please|nancy)\b)", label, maxsplit=1, flags=re.I)[0].strip()
    label = re.sub(r"\bmy\b", "your", re.sub(r"\bme\b", "you", label))
    return _seconds(nums[0], units[0]), label, how


def _unclear(c, t):
    """Not a clear request and not clearly a mention, but it names a timer / reminder: ask once (yes / no) instead of
    guessing. -> what Nancy says, or None"""
    global _pending
    if _MENTION.search(t) or c["actions"].get("timer") == "off":
        return None
    pos = 0
    for m in list(_PARTS.finditer(t)) + [None]:          # "cancel ... reminder" within one part of the message
        part = t[pos:m.start() if m else len(t)]
        pos = m.end() if m else pos
        cm = _LOOSE_CANCEL.search(part)
        if cm:
            kind = _kind(cm.group("kind"))
            running = [x for x in timers_left() if (kind == "reminder") == bool(x["label"])]
            if not running:
                return None
            what = "cancel your " + (f"reminder {_phrase(running[0]['label'], running[0]['how'])}"
                                     if kind == "reminder" and len(running) == 1 else
                                     f"{kind}" if len(running) == 1 else f"{len(running)} {kind}s")
            _pending = {"what": what, "do": lambda: _cancel_timers(kind), "until": time.time() + 60, "done": "Okay."}
            return f"Do you want me to {what}?"
    m = TIMER.search(t)
    if m:
        sec = _timer_seconds(m)
        return _ask_timer(c, sec, "") if 1 <= sec <= 24 * 3600 else None
    m = REMIND.search(_POLITE_TAIL.sub("", t))           # "... in 4 hours if you can"
    a = _remind_args(m) if m else None
    if a and 1 <= a[0] <= 24 * 3600:
        return _ask_timer(c, *a)
    return None


def _kind(word):
    return "reminder" if word.lower().startswith("reminder") else "timer"


def _cancel_kinds(t, parts):
    """-> the kinds a request part asks to cancel ({"timer"}, {"reminder"}, both) or an empty set."""
    for a, b in parts:
        m = TIMER_CANCEL.search(t[a:b])
        if not m:
            continue
        if m.group("all"):
            return {"timer", "reminder"}
        kinds, pos = {_kind(m.group("kind"))}, a + m.end()
        while True:                                   # "... timers and reminders": the next kind has no verb of its own
            more = _CANCEL_MORE.match(t, pos)
            if not more:
                return kinds
            kinds.add(_kind(more.group("kind")))
            pos = more.end()
    return set()


def _answer(t):
    """The reply to "Shall I ...?" -> "yes", "no", "ask" (unclear: ask once more) or None (not an answer).
    The rules and a table of real replies: docs/Listening_Rules.md, test_replies.py."""
    # a friendly phrase goes WITH its own "?" / "!" ("Sure, why not?" is not a question about the action)
    friendly = re.sub(BENIGN.pattern + r"[\s?!.]*", " ", t, flags=re.I)
    rest = NEUTRAL.sub(" ", friendly)
    only_filler = all(w in FILLER for w in re.findall(r"[a-z']+", rest.lower()))
    if friendly != t and only_filler:
        return "yes"                                       # only a friendly phrase: "No problem", "Why not?"
    if rest != friendly and only_filler:
        return "ask"                                       # only a goodbye: "See you later" - not an answer yet
    if STRONG_NO.search(rest):
        return "no"                                        # a clear no wins ("do it later", "OK no")
    # a friendly phrase is itself a yes ("Not at all, I don't mind" -> yes + "not at all" -> ask)
    yes = bool(YES.search(t) or YES.search(rest)) or friendly != t
    if yes and (rest.rstrip().endswith("?") or QUESTION_CLAUSE.search(rest)):
        return "ask"                                       # "Yes. Is it 3 minutes?" - a question about it first
    if QUESTION.search(t):
        return None
    if yes and NEGATION.search(rest):
        return "ask"                                       # "Yeah no", "Okay but not today", "Sure, never"
    if SOFT_NO.search(rest):
        return "ask" if (yes or YES_ANY.search(rest)) else "no"
    if not yes:
        return None
    extra = [w for w in re.findall(r"[a-z']+", rest.lower()) if w not in YES_WORDS]
    return "ask" if extra else "yes"                       # "Sure, tomorrow", "Yes in a minute" -> yes or no?


def _amount(n):
    n = n.lower().strip()
    if n.startswith("half"):
        return 0.5
    if n in ("a couple of", "a few"):
        return _NUM[n[2:]]
    return float(n) if re.match(r"\d", n) else float(_NUM.get(n, 1))


def _seconds(n, unit):
    u = unit.lower()
    mult = 1 if u.startswith("s") else 3600 if u.startswith("h") else 60
    return _amount(n) * mult


def _say_span(sec):
    if sec < 60:
        v, u = round(sec), "second"
    elif sec < 3600:
        v, u = sec / 60, "minute"
    else:
        v, u = sec / 3600, "hour"
    if abs(v - round(v)) < 0.01:
        v = int(round(v))
        return f"{v} {u}{'' if v == 1 else 's'}"
    if abs(v - 0.5) < 0.01:
        return f"half an {u}" if u == "hour" else f"half a {u}"
    return f"{v:.1f} {u}s"


# ---------------------------------------------------------------- doing them
def _phrase(label, how="to"):
    """"to take your tablets", "about the meeting", "that the oven is on" """
    return f"{how} {label}" if label else ""


def _start_timer(sec, label, how="to"):
    def fire():
        with _lock:
            _timers[:] = [t for t in _timers if t["timer"] is not th]
        what = (f" Time to {label}." if how == "to" else f" You asked me to remind you {how} {label}.") if label else ""
        if _notify:
            _notify(f"Your {'reminder' if label else 'timer'} for {_say_span(sec)} is up.{what}")
    th = threading.Timer(sec, fire)
    th.daemon = True
    with _lock:
        _timers.append({"at": time.time() + sec, "label": label, "how": how, "timer": th, "span": sec})
    th.start()
    if label:
        return f"Okay, I'll remind you in {_say_span(sec)} {_phrase(label, how)}."
    return f"Okay, timer set for {_say_span(sec)}. I'll tell you when it's up."


def timers_left():
    with _lock:
        return [{"seconds_left": round(t["at"] - time.time()), "label": t["label"], "how": t.get("how", "to")}
                for t in _timers]


def _cancel_timers(kind=None):
    """kind "timer" (no label), "reminder" (with a label) or None (both). Only the named kind is cancelled; when none
    of it is running, Nancy says what IS still set (a medication reminder is never removed by "cancel the timer")."""
    with _lock:
        hit = [t for t in _timers if kind is None or (kind == "reminder") == bool(t["label"])]
        for t in hit:
            t["timer"].cancel()
        _timers[:] = [t for t in _timers if t not in hit]
        rest = [_phrase(t["label"], t.get("how", "to")) for t in _timers]
    word = kind or "timer"
    if hit:
        said = []
        for w, n in (("timer", sum(1 for t in hit if not t["label"])), ("reminder", sum(1 for t in hit if t["label"]))):
            if n:
                said.append(f"your {w}" if n == 1 else f"all {n} {w}s")
        return f"Done, I've cancelled {' and '.join(said)}."
    if not rest:
        return f"You don't have any {word}s running."
    other = "reminder" if kind == "timer" else "timer"
    what = f" {rest[0]}" if kind == "timer" and len(rest) == 1 else ""
    return (f"You don't have a {word} running. Your {other}{what} is still set - say 'cancel my {other}' to cancel it."
            if len(rest) == 1 else
            f"You don't have a {word} running. Your {len(rest)} {other}s are still set - say 'cancel my {other}s' to "
            f"cancel them.")


def _notes_file(c):
    os.makedirs(c["notes_dir"], exist_ok=True)
    return os.path.join(c["notes_dir"], f"notes_{datetime.date.today().isoformat()}.md")


def _add_note(c, text):
    text = text.strip().rstrip(".")
    with open(_notes_file(c), "a", encoding="utf-8") as f:
        f.write(f"- {datetime.datetime.now():%H:%M} {text}\n")
    return f"Noted: {text}."


def _read_notes(c):
    p = _notes_file(c)
    if not os.path.exists(p):
        return "You haven't asked me to note anything today."
    items = [re.sub(r"^- \d\d:\d\d ", "", l.strip()) for l in open(p, encoding="utf-8") if l.strip()]
    if not items:
        return "You haven't asked me to note anything today."
    if len(items) == 1:
        return f"You have one note today: {items[0]}."
    return f"You have {len(items)} notes today. " + " ".join(f"{i + 1}: {t}." for i, t in enumerate(items[-6:]))


def _run_app(path):
    subprocess.Popen([path], close_fds=True)


def _gate(c, kind, what, do, done_text):
    """Apply the permission for this kind of action -> what Nancy says."""
    global _pending
    p = c["actions"].get(kind, "off")
    if p == "allow":
        do()
        return done_text
    if p == "ask":
        _pending = {"what": what, "do": do, "done": done_text, "until": time.time() + 60}
        return f"Shall I {what}?"
    return f"Sorry, I'm not allowed to {what} - that's switched off in my settings."


def clear_pending():
    """Forget an open "Shall I ...?" question (the session was cleared)."""
    global _pending
    _pending = None


def where_from(answer_sources, hindi=False):
    """RAG-003d: the sources of the LAST answer, in words (company documents by name and place; web pages by title)."""
    if not answer_sources:
        return ("यह जानकारी मेरी सामान्य जानकारी से थी - किसी कंपनी दस्तावेज़ या वेब पेज से नहीं।" if hindi else
                "That came from my general knowledge - not from a company document or a web page I looked up.")
    local = [s["title"] for s in answer_sources if s.get("kind") == "local_document"]
    web = [s["title"] for s in answer_sources if s.get("kind") != "local_document"]
    parts = []
    if local:
        parts.append(("SPM के दस्तावेज़: " if hindi else "SPM's documents: ") + "; ".join(local))
    if web:
        parts.append(("वेब पेज: " if hindi else "the web pages ") + "; ".join(web))
    return ("मैंने यह यहाँ से लिया: " if hindi else "I got that from ") + (" और " if hindi else " and ").join(parts) + "."


def handle(text, config, last_sources=None, answer_sources=None, hindi=None):
    """-> what Nancy says if this message is an action request / an answer to her question, else None."""
    global _pending
    c = cfg(config)
    t = text.strip()
    if _pending:
        pend, _pending = _pending, None
        if time.time() < pend["until"]:
            # a reply over 6 words is not an answer: the question is dropped and the message - often a new
            # question of its own - is answered normally (nothing is done)
            ans = _answer(t)
            if len(t.split()) > 6 and ans != "yes":
                ans = None                                        # only a long, clearly friendly yes acts
            if ans == "no":                                       # a clear refusal wins over a "yes" in the same reply
                return "Okay, I won't."
            if ans == "ask":
                if pend.get("asked"):
                    return "Okay, I won't."                       # unclear twice: the safe choice is not to do it
                pend.update(asked=True, until=time.time() + 60)
                _pending = pend
                return f"Sorry, I'm not sure - should I {pend['what']}? Yes or no?"
            if ans == "yes":
                try:
                    r = pend["do"]()
                    return r if isinstance(r, str) else pend["done"]
                except Exception as e:  # noqa: BLE001
                    return f"Sorry, that didn't work: {str(e)[:80]}."
        # anything else: forget the question and treat the message normally
    if NOTE.search(t):                                    # "Take a note: reminder in 10 minutes ..." is a note
        return _note(c, NOTE.search(t))
    t = _IN_FIRST.sub(lambda m: f"{m.group(1)}{m.group(4)} in {m.group(2)} {m.group(3)}", t)
    parts = _request_parts(t)                             # only what the message ASKS for is carried out
    kinds = _cancel_kinds(t, parts)
    if kinds:
        return _cancel_timers(kinds.pop() if len(kinds) == 1 else None)
    m = _requested(TIMER, t, parts)
    if m:
        sec = _timer_seconds(m)
        if not 1 <= sec <= 24 * 3600:
            return "I can set timers from one second up to 24 hours."
        perm = c["actions"].get("timer")
        if perm == "allow":
            return _start_timer(sec, "")
        if perm == "ask":
            return _ask_timer(c, sec, "")
        return "Sorry, I'm not allowed to set timers - that's switched off in my settings."
    m = _requested(REMIND, t, parts, run_on=True)
    a = _remind_args(m) if m else None
    if a:
        sec, label, how = a
        if True:
            if not 1 <= sec <= 24 * 3600:
                return "I can set reminders from one second up to 24 hours."
            perm = c["actions"].get("timer")
            if perm == "allow":
                return _start_timer(sec, label, how)
            if perm == "ask":
                return _ask_timer(c, sec, label, how)
            return "Sorry, I'm not allowed to set reminders - that's switched off in my settings."
    if TIMER_ASK.search(t):
        left = timers_left()
        if not left:
            return "You don't have any timers running."
        parts = [f"{_say_span(max(1, x['seconds_left']))} left" +
                 ("" if not x["label"] else f" to {x['label']}" if x["how"] == "to" else
                  f" on your reminder {_phrase(x['label'], x['how'])}") for x in left]
        return "You have " + ", and ".join(parts) + "."
    r = _unclear(c, t)
    if r:
        return r
    if NOTES_READ.search(t):
        return _gate(c, "note", "read your notes", lambda: None, _read_notes(c)) if c["actions"].get("note") != "off" \
            else "Sorry, I'm not allowed to use notes - that's switched off in my settings."
    if WHERE_FROM.search(t) and answer_sources is not None:
        return where_from(answer_sources, hindi=bool(re.search(r"[\u0900-\u097f]", t)) if hindi is None else hindi)
    if _requested(OPEN_LINK, t, parts):
        if not last_sources:
            return "There's no source link to open yet. Ask me about something and I'll find one."
        title, url = last_sources[0]["title"], last_sources[0]["url"]
        if last_sources[0].get("kind") == "local_document":   # RAG-003d: a company document is never opened
            return f"That source is in SPM's company documents: {title}. I can't open company files from here."
        if not re.match(r"^https?://", url or "", re.I):
            return "Sorry, that link doesn't look like a normal web page, so I won't open it."
        return _gate(c, "open_link", f"open \"{title}\" in your browser", lambda: webbrowser.open(url),
                     f"Opening \"{title}\" in your browser.")
    m = OPEN_APP.search(t)
    if m:
        name = m.group("app").strip().lower()
        app = next((k for k in c["apps"] if k.lower() == name or k.lower() in name.split()), None)
        if app is None:
            # "start explaining ..." is not an app request: only "open/launch <short name>" gets an answer
            if m.group("verb").lower() not in ("open", "launch") or len(name.split()) > 2 or \
                    name in ("it", "that", "this", "up"):
                return None
            allowed = ", ".join(sorted(c["apps"])) or "none"
            return f"Sorry, I'm only allowed to open these apps: {allowed}."
        return _gate(c, "open_app", f"open {app}", lambda: _run_app(c["apps"][app]), f"Opening {app}.")
    return None


def _note(c, m):
    body = next(x for x in (m.group("n"), m.group("m"), m.group("k")) if x)
    if not re.search(r"\w", body):
        return "What should I note down?"                     # "Take a note:" with nothing after it
    if c["actions"].get("note") == "allow":
        return _add_note(c, body)
    return _gate(c, "note", f"note that down: {body.strip().rstrip('.')}", lambda: _add_note(c, body), "Noted.")


def _ask_timer(c, sec, label, how="to"):
    global _pending
    what = f"remind you in {_say_span(sec)} {_phrase(label, how)}" if label else f"set a timer for {_say_span(sec)}"
    _pending = {"what": what, "do": lambda: _start_timer(sec, label, how), "until": time.time() + 60,
                "done": "Okay."}
    return f"Shall I {what}?"


# ---------------------------------------------------------------- approved context
_WORD = re.compile(r"[a-z0-9\u0900-\u097f]{3,}")
_STOP = set("""the and for are but not you your with this that what when where which who how why can could would should
have has had was were will shall from about into than then them they their there here also just like does did
done any all its it's our out get got tell me please know want need some more most very much many make made one
two use used using been being over under after before such each other same only own between because while""".split())
_cache = {"key": None, "chunks": []}


def _context_files(d):
    if not os.path.isdir(d):
        return []
    return sorted(f for f in os.listdir(d) if f.lower().endswith((".txt", ".md")) and not f.startswith("_"))


def _chunks(d):
    files = _context_files(d)
    key = tuple((f, os.path.getmtime(os.path.join(d, f))) for f in files)
    if key != _cache["key"]:
        chunks = []
        for f in files:
            text = open(os.path.join(d, f), encoding="utf-8-sig", errors="replace").read()
            for para in re.split(r"\n\s*\n", text):
                para = " ".join(para.split())
                if len(para) >= 20:
                    chunks.append((f, para[:900], set(_WORD.findall(para.lower())) - _STOP))
        _cache.update(key=key, chunks=chunks)
    return _cache["chunks"]


def context_for(question, config, k=2):
    """-> (prompt text, [file names]) with the approved-document passages that match the question, or ("", [])."""
    c = cfg(config)
    chunks = _chunks(c["context_dir"])
    if not chunks:
        return "", []
    q = set(_WORD.findall(question.lower())) - _STOP
    if not q:
        return "", []
    import math
    df = {}
    for _, _, ws in chunks:
        for w in ws:
            df[w] = df.get(w, 0) + 1
    n = len(chunks)
    scored = []
    for f, para, ws in chunks:
        hit = q & ws
        if len(hit) >= 2 or (len(q) == 1 and hit):
            scored.append((sum(math.log(1 + n / df[w]) for w in hit), f, para))
    scored.sort(reverse=True)
    top = scored[:k]
    if not top:
        return "", []
    lines = [f"[{f}] {para}" for _, f, para in top]
    files = sorted({f for _, f, _ in top})
    return ("Approved documents (from the person's own files - prefer these over your general knowledge when they "
            "answer the question, and say it comes from their documents):\n" + "\n".join(lines)), files
