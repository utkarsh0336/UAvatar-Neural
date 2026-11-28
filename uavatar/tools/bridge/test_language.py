"""Reply language (LANG-001, owner 2026-11-24; docs/Listening_Rules.md "Reply language: English unless the person asks
to switch"): Nancy answers in English - also to Hindi / Hinglish - and switches only when the person asks.
The real bridge job runner with a fake AI (records what it was sent). No Unreal, no AI model, no network.
Usage: python test_language.py"""
import os
import re
import sys
import time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nancy_bridge as nb  # noqa: E402
import voice  # noqa: E402

fails = 0
DEVA = re.compile(r"[ऀ-ॿ]")


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


sent = []                     # the messages the AI received, per call
reply = {"text": "Okay."}


def fake_ai(p, messages, cancel):
    sent.append(messages)
    yield reply["text"]


nb.STATE["config"] = nb.load_config()
nb.ADAPTERS["lang_test"] = fake_ai
nb.STATE["config"]["providers"]["lang_test"] = {"type": "lang_test"}
nb.STATE["provider"] = "lang_test"
nb.STATE["config"]["web_lookup"] = "off"
nb.STATE["config"]["knowledge"] = {"enabled": False}
nb.tts_cfg = lambda: None


def ask(text, answer="Okay."):
    reply["text"] = answer
    n = len(sent)
    j = nb.start_job(text)
    for _ in range(200):
        if nb.STATE["jobs"][j]["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.05)
    job = nb.STATE["jobs"][j]
    msgs = sent[-1] if len(sent) > n else None
    return job, (msgs[-1]["content"] if msgs else None)


def reset():
    nb.STATE["cancel"].set()
    with nb.LOCK:
        nb.STATE["gen"] += 1
        nb.STATE["history"].clear()
    nb.reset_language()


HINDI_NOTE = "Reply in Hindi"
EN_NOTE = "reply in English"

# 1 Hindi / Hinglish in, nothing asked -> English
reset()
check("1 a new session starts in English", nb.STATE.get("reply_lang") == "en", nb.STATE.get("reply_lang"))
job, msg = ask("मुझे सिर दर्द है, क्या करूँ?", "Drink water and rest.")
check("1 a Hindi message, no switch asked -> the AI is told to reply in ENGLISH (not Hindi)",
      msg and EN_NOTE in msg and HINDI_NOTE not in msg, (msg or "")[:300])
check("1 ... and the captions are not romanised Hindi", not job.get("roman"), job.get("roman"))
job, msg = ask("Mujhe raat ko neend nahi aati, kya karun?", "Try a fixed bedtime.")
check("1 a Hinglish message, no switch asked -> English too", msg and EN_NOTE in msg and HINDI_NOTE not in msg and
      not job.get("roman"), ((msg or "")[:300], job.get("roman")))
check("1 the language stays English", nb.STATE.get("reply_lang") == "en", nb.STATE.get("reply_lang"))
job, msg = ask("How are you today?", "I'm well, thank you.")
check("1 an English message: no language note at all", msg and EN_NOTE not in msg and HINDI_NOTE not in msg,
      (msg or "")[:200])

# 2 fixed words follow the session language, not the message's script
reset()
job, msg = ask("मेरे पिता को सीने में तेज़ दर्द है और पसीना आ रहा है", "Please call 112 now.")
check("2 an emergency in Hindi (English session) -> the safety message in HINDI, the person's own language "
      "(owner 2026-11-24), the answer after it in English",
      job["text"].startswith(nb.safety.message("मेरे पिता को सीने में तेज़ दर्द है और पसीना आ रहा है", nb.STATE["config"],
                                               hindi=True).split("।")[0]) and "Please call 112 now." in job["text"]
      and nb.STATE["reply_lang"] == "en", job["text"][:200])
reset()
job, msg = ask("Mere papa ko seene mein tez dard hai aur pasina aa raha hai", "Please call 112 now.")
check("2 a Hinglish emergency (English session) -> the safety message in Hindi shown in Latin letters, the answer in "
      "English", not DEVA.search(job["text"]) and "Please call 112 now." in job["text"] and
      not job["text"].startswith(nb.safety.message("chest pain and sweating", nb.STATE["config"], hindi=False)[:20]),
      job["text"][:200])
reset()
job, msg = ask("My father has severe chest pain and is sweating", "Please call 112 now.")
check("2 an English emergency (English session) -> English", not DEVA.search(job["text"]), job["text"][:200])
check("2 the acknowledgement for a Hinglish message is English in an English session",
      voice.pick_ack("mujhe batao aaj mausam kaisa rahega yahan par", rnd=0.9, hindi=False) in
      sum(voice.ACKS.values(), []), "")
nb.STATE["history"].append({"role": "user", "content": "मुझे नींद नहीं आती"})
check("2 the camera greeting in an English session after a Hindi message is English",
      not nb._conversation_hindi(), "")

# 3 the person asks -> Hindi from that message on
for ask_hi in ("Please speak in Hindi", "Can you talk to me in Hindi?", "Hindi mein baat karo", "हिंदी में बात करो",
               "Switch to Hindi please", "Reply in Hindi from now on"):
    reset()
    job, msg = ask(ask_hi, "ठीक है।")
    check(f"3 '{ask_hi}' switches to Hindi - that reply already in Hindi",
          nb.STATE.get("reply_lang") == "hi" and msg and HINDI_NOTE in msg, (nb.STATE.get("reply_lang"), (msg or "")[:200]))
reset()
ask("Please speak in Hindi", "ठीक है।")
job, msg = ask("How do I sleep better?", "जल्दी सोइए।")
check("3 after the switch, even an English message gets a Hindi reply", msg and HINDI_NOTE in msg, (msg or "")[:200])
job, msg = ask("Mujhe neend nahi aati", "Roz ek samay par soiye.")
check("3 ... a Hinglish message in a Hindi session: Latin-letter captions as before", job.get("roman"), job.get("roman"))
for ask_en in ("Speak in English please", "English mein bolo", "अंग्रेज़ी में बात करो"):
    reset()
    ask("Please speak in Hindi", "ठीक है।")
    job, msg = ask(ask_en, "Sure.")
    check(f"3 '{ask_en}' switches back to English", nb.STATE.get("reply_lang") == "en" and msg and
          HINDI_NOTE not in msg, (nb.STATE.get("reply_lang"), (msg or "")[:200]))

# 4 questions ABOUT Hindi are not a switch
for q in ("What is the Hindi word for fever?", "Translate 'thank you' into Hindi", "Do you know Hindi films?",
          "My mother speaks Hindi at home"):
    reset()
    ask(q, "Okay.")
    check(f"4 '{q}' does not switch the language", nb.STATE.get("reply_lang") == "en", nb.STATE.get("reply_lang"))

# 4b LANG-002 (QA + Review 89): only a request ADDRESSED to Nancy switches - checked on the request detector
def switch_of(text, start="en"):
    nb.STATE["reply_lang"] = start
    nb.note_language_request(text)
    got = nb.STATE["reply_lang"]
    nb.STATE["reply_lang"] = "en"
    return got


for text, start, want in [
        # short commands (QA issue 1)
        ("Please speak Hindi", "en", "hi"), ("Speak Hindi please", "en", "hi"), ("Speak English", "hi", "en"),
        ("Back to English", "hi", "en"), ("Back to Hindi please", "en", "hi"),
        # still recognised
        ("Speak in Hindi", "en", "hi"), ("Can you talk to me in Hindi?", "en", "hi"), ("Hindi please", "en", "hi"),
        ("Hindi mein bolo", "en", "hi"), ("हिंदी में बात करो", "en", "hi"), ("Aap Hindi mein baat kar sakti hain?", "en", "hi"),
        ("English please", "hi", "en"), ("English mein bolo", "hi", "en"), ("अंग्रेज़ी में बात करो", "hi", "en"),
        ("Continue in English please", "hi", "en"), ("Nancy, reply in Hindi from now on", "en", "hi"),
        ("Not English, speak in Hindi please", "en", "hi"),
        # negation: the language that is NOT negated wins (Review 89)
        ("Please don't reply in English, reply in Hindi.", "en", "hi"),
        ("Don't speak in Hindi", "en", "en"),
        # remarks / questions ABOUT a language never switch (QA issue 2, Review 89)
        ("My son can't talk in Hindi, only English.", "en", "en"), ("Can you write the word fever in Hindi?", "en", "en"),
        ("I can speak in Hindi too.", "en", "en"), ("How do I say 'speak slowly' in Hindi?", "en", "en"),
        ("What is 'please talk to me' in Hindi?", "en", "en"),
        ("My mother can only talk in Hindi, what should I tell her doctor?", "en", "en"),
        ("Can you write it in Hindi for my mother?", "en", "en"), ("Do you speak Hindi?", "en", "en"),
        ("Meri maa sirf Hindi mein baat karti hain", "en", "en"), ("मेरी माँ हिंदी में बात करती हैं", "en", "en"),
        ("How do you say thank you in Hindi?", "en", "en"), ("My father speaks English only", "hi", "hi"),
        # LANG-003 (QA + Review 90): the polite "na", tell / explain / say / answer me, "X now", we-forms, let's
        ("Hindi mein bolo na", "en", "hi"), ("Hindi mein baat karo na", "en", "hi"), ("Hindi mein batao na please", "en", "hi"),
        ("Hindi mein baat karo na please", "en", "hi"), ("English mein bolo na", "hi", "en"), ("हिंदी में बात करो ना", "en", "hi"),
        ("Tell me in Hindi", "en", "hi"), ("Can you tell me in Hindi?", "en", "hi"), ("Please explain in Hindi", "en", "hi"),
        ("Can you please explain in Hindi?", "en", "hi"), ("Answer me in Hindi please", "en", "hi"),
        ("Say it in Hindi", "en", "hi"), ("Okay, English now", "hi", "en"), ("Hindi now", "en", "hi"),
        ("Nancy, can we talk in Hindi?", "en", "hi"), ("Can we speak in Hindi?", "en", "hi"),
        ("Can we go back to English?", "hi", "en"), ("Let's talk in Hindi", "en", "hi"), ("Shall we speak in English?", "hi", "en"),
        # ... and still NOT a request
        ("We speak Hindi at home", "en", "en"), ("Explain Hindi grammar to me", "en", "en"),
        ("Tell me about Hindi films", "en", "en"), ("Say Hindi is easy", "en", "en"), ("Hindi mein mat bolo", "en", "en"), ("Hindi mein nahi bolna", "en", "en"),
        ("My son can't talk in Hindi, only English.", "hi", "hi"),        # a remark - not "speak English" (QA Low)
        ("Only English please", "hi", "en"),
        # LANG-004 (QA + Review 91): a quoted phrase to say / tell in Hindi is a translation, never a switch
        ("Say 'thank you' in Hindi", "en", "en"), ("Can you say 'thank you' in Hindi?", "en", "en"),
        ("Say 'good morning' in Hindi", "en", "en"), ('Can you say "I am fine" in Hindi?', "en", "en"),
        ("Tell me 'fever' in Hindi", "en", "en"), ("Can you say thank you in Hindi?", "en", "en"),
        ("Tell me in Hindi what bukhar means", "en", "en"),
        ("I want you to speak in Hindi", "en", "hi"), ("I'd like you to reply in English", "hi", "en"),
        ("Hindi main bolo", "en", "hi"), ("Main Hindi mein baat kar sakti hoon", "en", "en"),
        ("मैं हिंदी में बात कर सकती हूँ", "en", "en")]:
    got = switch_of(text, start)
    check(f"4b '{text}' ({start} session) -> {want}", got == want, got)

# 4c a cancelled / superseded message never switches the language (Review 89 Low 2)
reset()
nb.STATE["cancel"].set()
held = nb.STATE["gen"]
with nb.LOCK:
    nb.STATE["gen"] += 1                               # a Reset came after the message was accepted
try:
    nb.STATE["jobs"][9999] = {"state": "thinking"}
    nb._run_job(9999, "Please speak in Hindi", None, None, {"gen0": held, "cancel": None})
except Exception as e:  # noqa: BLE001
    print("     (_run_job:", type(e).__name__, e, ")")
check("4c a message dropped because of a Reset / newer message does not switch the language",
      nb.STATE["reply_lang"] == "en", nb.STATE["reply_lang"])
nb.STATE["jobs"].pop(9999, None)

# 4d a Hindi session also reminds the AI in the system prompt (Review 90 Low: the AI ignored the note 2 of 3 times)
reset()
ask("Please speak in Hindi", "ठीक है।")
ask("How do I sleep better?", "जल्दी सोइए।")
sys_hi = sent[-1][0]["content"]
reset()
ask("How do I sleep better?", "Go to bed early.")
sys_en = sent[-1][0]["content"]
check("4d Hindi session: the system prompt says to reply in Hindi; an English session's prompt does not",
      "always reply in Hindi" in sys_hi and "always reply in Hindi" not in sys_en, (sys_hi[-160:], sys_en[-80:]))

# 5 the choice lasts for the session only
reset()
ask("Please speak in Hindi", "ठीक है।")
nb.reset_language()
check("5 Reset returns to English", nb.STATE.get("reply_lang") == "en", nb.STATE.get("reply_lang"))
ask("Please speak in Hindi", "ठीक है।")
try:
    nb.set_session(False)
except Exception as e:  # noqa: BLE001 - no microphone in the test
    print("     (set_session:", type(e).__name__, ")")
check("5 the end of a session returns to English", nb.STATE.get("reply_lang") == "en", nb.STATE.get("reply_lang"))
src = open(os.path.join(HERE, "nancy_bridge.py"), encoding="utf-8").read()
reset_block = src[src.index('if u.path == "/reset":'):][:600]
check("5 the /reset request returns to English", 'STATE["reply_lang"] = "en"' in reset_block, "")

# 6 the model: a Hindi message still goes to the model that understands Hindi; an English one to the English model
p = {"model": "en-model", "model_hi": "hi-model"}
nb.reset_language()
check("6 English session, Hindi message -> the Hindi model (understanding), told to reply in English",
      nb.pick_model(dict(p, _user_text="मुझे सिर दर्द है"), []) == "hi-model", "")
check("6 English session, English message -> the English model",
      nb.pick_model(dict(p, _user_text="I have a headache"), []) == "en-model", "")
nb.STATE["reply_lang"] = "hi"
check("6 Hindi session, English message -> the Hindi model (the reply is Hindi)",
      nb.pick_model(dict(p, _user_text="I have a headache"), []) == "hi-model", "")
nb.reset_language()

# 7 QA (Hindi session): a company-document answer is written in ENGLISH from the evidence, then only translated
calls = []


def two_step_ai(p, messages, cancel):
    calls.append((nb.pick_model(p, messages), messages))
    yield ("Easy Flush is used to flush IV catheters." if len(calls) % 2 else "ईज़ी फ्लश का उपयोग IV कैथेटर फ्लश करने के लिए होता है।")


KB = {"data": {"evidence_state": "found", "evidence": [{"evidence_id": "e1", "title": "Easy Flush IFU"}], "facts": []},
      "prep": {"selected_evidence_ids": ["e1"], "token_count": 9, "context_text": "Documents: Easy Flush flushes IV catheters."},
      "fixed": None, "ms": 1}
real_lookup, real_dir, real_fact = nb.knowledge_lookup, nb.knowledge_state_dir, nb.knowledge_search.fact_answer
nb.knowledge_lookup = lambda *a, **k: KB
nb.knowledge_state_dir = lambda: "x"
nb.knowledge_search.fact_answer = lambda *a, **k: ("", [])
nb._remember_product = lambda *a, **k: None
nb.ADAPTERS["lang_test"] = two_step_ai
nb.STATE["config"]["providers"]["lang_test"] = {"type": "lang_test", "model": "en-model", "model_hi": "hi-model"}
reset()
nb.STATE["reply_lang"] = "hi"
job, _ = ask("What is Easy Flush used for?")
check("7 Hindi session + documents: two AI calls - the English model answers, the Hindi model translates",
      [c[0] for c in calls] == ["en-model", "hi-model"], [c[0] for c in calls])
if len(calls) == 2:
    tr = calls[1][1]
    check("7 the translation step gets ONLY the English answer (no evidence, no history) and 'add nothing' rules",
          len(tr) == 2 and tr[1]["content"] == nb.protect_names("Easy Flush is used to flush IV catheters.")[0] and
          "add nothing" in tr[0]["content"].lower() and "product names" in tr[0]["content"].lower(), tr)
    check("7 the English step has no 'speak Hindi' instruction", nb.HINDI_SESSION.strip() not in
          calls[0][1][0]["content"] and "English" in calls[0][1][-1]["content"], calls[0][1][-1]["content"][-200:])
check("7 the person gets the Hindi translation", DEVA.search(job.get("raw", "")) is not None, job.get("raw"))
calls.clear()
reset()
job, _ = ask("What is Easy Flush used for?")
check("7 English session + documents: one call, the English model", [c[0] for c in calls] == ["en-model"],
      [c[0] for c in calls])
check("7 (QA Low) a document answer is told to answer only this question, not earlier ones",
      calls and "only this question" in calls[0][1][-1]["content"], calls[0][1][-1]["content"][:300] if calls else "")
# 7b QA (Medium): the product name stays "Easy Flush" in the HINDI-SCRIPT text (the voice and the history)
def translit_ai(p, messages, cancel):
    calls.append((nb.pick_model(p, messages), messages))
    if len(calls) % 2:
        yield "Easy Flush (code EF-10) is used to flush IV catheters."
    else:   # a translator that copies placeholders - and would otherwise translate the name
        t = messages[-1]["content"]
        yield t.replace("Easy Flush", "आसान फ्लश").replace(" is used to flush IV catheters.", " IV कैथेटर फ्लश करने के ")
        yield "लिए उपयोग होता है।"


nb.ADAPTERS["lang_test"] = translit_ai
calls.clear()
reset()
nb.STATE["reply_lang"] = "hi"
job, _ = ask("What is Easy Flush used for?")
raw = job.get("raw", "")
check("7b the Hindi answer keeps 'Easy Flush' and the code in Latin letters, never 'आसान'",
      "Easy Flush" in raw and "EF-10" in raw and "आसान" not in raw and "[[" not in raw, raw)
check("7b the translator never sees the product name (placeholders)", len(calls) == 2 and
      "Easy Flush" not in calls[1][1][1]["content"] and "[[P" in calls[1][1][1]["content"], calls[-1][1][1]["content"])
eng, slots = nb.protect_names("The Easy Flush is sterile. It holds 10 ml.")
check("7b names: 'Easy Flush' protected; 'The', 'It' and plain words are not", sorted(slots.values()) ==
      ["10", "Easy Flush"] or sorted(slots.values()) == ["Easy Flush"], slots)
check("7b a Hindi document answer always gets the 'let me look' filler (the English step + translation take ~8 s)",
      "hi_doc" in open(nb.__file__, encoding="utf-8").read(), "")
nb.reset_language()

nb.knowledge_lookup, nb.knowledge_state_dir, nb.knowledge_search.fact_answer = real_lookup, real_dir, real_fact
nb.reset_language()

# 7c code review 2026-11-28: placeholders never collide with short codes; a dropped one is never lost silently
eng, slots = nb.protect_names("Code P1 and P2 are listed; Easy Flush packs 100 pcs.", ["P1", "P2", "Easy Flush"])
back = nb.restore_names(eng, slots)
check("7c protecting names 'P1', 'P2' never breaks the placeholders (restores to the original)",
      back == "Code P1 and P2 are listed; Easy Flush packs 100 pcs.", (eng, back))
eng, slots = nb.protect_names("For DEMO/001 the packing is 100 pcs.")
dropped = " ".join(k for k in slots if slots[k] != "DEMO/001")     # the translator dropped the code
check("7c a placeholder the translator dropped: its name is still said (missing_names)",
      nb.missing_names(dropped, slots) == ["DEMO/001"], nb.missing_names(dropped, slots))

print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
