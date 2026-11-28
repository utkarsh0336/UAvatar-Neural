"""Yes / no answers to Nancy's "Shall I ...?" - ONE table of real replies and what must happen for each
(docs/Listening_Rules.md). A change that breaks an earlier case fails here at once.
  yes = she does it   no = "Okay, I won't."   ask = she asks once more "yes or no?" (also when the reply is only a goodbye, or a yes with a question)   new = not an answer (the question
  is dropped and the message is answered normally)
Usage: python test_replies.py   (exit code 1 on failure)"""
import os
import shutil
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import actions  # noqa: E402

REPLIES = [
    # clearly yes
    ("yes", "yes"), ("ok", "yes"), ("sure", "yes"), ("please do", "yes"), ("go ahead", "yes"), ("please", "yes"),
    ("haan", "yes"), ("हाँ", "yes"), ("हां", "yes"), ("जी", "yes"), ("जी हाँ", "yes"), ("हाँ, मैं सहमत हूँ", "yes"),
    ("Sure, why not", "yes"), ("Why not?", "yes"), ("Yes, no problem", "yes"), ("No problem", "yes"),
    ("Not a problem", "yes"), ("I don't mind", "yes"), ("yes, I don't mind", "yes"), ("why don't you", "yes"),
    ("Yes please, I can't wait", "yes"), ("Yes, I can hardly wait", "yes"), ("Actually yes, please", "yes"),
    ("Actually, yes", "yes"), ("actually sure, go ahead", "yes"), ("Yes, actually do it", "yes"),
    ("Yes, actually", "yes"), ("Yes, actually that helps", "yes"), ("Sure, I actually need it", "yes"),
    ("well, ok", "yes"), ("um yes", "yes"), ("Yes, stop asking, just do it", "yes"),
    ("Yes please, see you later", "yes"), ("ok, I'll check it later", "yes"), ("Sure, I'll look at it later", "yes"),
    ("Yes, talk to you later", "yes"), ("yes, why not", "yes"), ("sure, no problem", "yes"),
    ("Sure, why not?", "yes"), ("Yes, why don't you?", "yes"), ("Ok, no problem!", "yes"), ("Sure, why not?!", "yes"),
    ("Sure, not at all a problem", "yes"),
    # owner's decision 2026-11-16: a yes with anything but friendly words -> she asks "yes or no?"; a long reply
    # acts only when it is such a friendly yes (anything else in it: not an answer, the AI answers)
    ("Yes please, that would be really nice of you", "yes"), ("Sure, tomorrow", "ask"), ("Yes in a minute", "ask"),
    ("okay hang on", "ask"), ("Sure, let me think", "ask"), ("Yes, no rush", "ask"), ("Yes, no worries", "ask"),
    ("Okay, sounds good, thank you so much Nancy", "yes"),
    ("Sure, but first tell me about my blood pressure readings", "new"),
    # clearly no
    ("no", "no"), ("nope", "no"), ("nahi", "no"), ("नहीं", "no"), ("मत करो", "no"), ("no thanks", "no"),
    ("not now", "no"), ("never mind", "no"), ("please don't", "no"), ("Please do not", "no"), ("ok no", "no"),
    ("yes, I mean no", "no"), ("sure... actually no", "no"), ("go ahead, no wait", "no"), ("No worries", "no"),
    ("Don't worry", "no"), ("OK no worries", "ask"), ("sure, don't worry", "no"), ("cancel", "no"), ("stop", "no"),
    ("cancel that", "no"), ("hold on", "no"), ("later", "no"), ("maybe later", "no"), ("not now, later", "no"),
    ("do it later", "no"), ("Ok, do it later", "no"), ("on second thought", "no"),
    ("actually I changed my mind", "no"), ("actually nope", "no"), ("actually I'd rather not", "no"),
    ("actually maybe later", "no"), ("actually no thanks", "no"), ("actually, let's not", "no"),
    ("Of course not", "no"), ("Of course not.", "no"), ("Sure not", "no"), ("Yes, not that", "no"),
    ("Okay, not now", "no"), ("Not at all", "no"), ("not at all.", "no"),
    # a yes word AND a no-like word: she asks again instead of guessing
    ("Sure, later", "ask"), ("yes later", "ask"), ("Yes, 10 minutes later", "ask"), ("Sure, set it for later", "ask"),
    ("OK wait", "ask"), ("Yes, stop", "ask"), ("Sure, cancel that", "ask"), ("yes actually wait", "ask"),
    ("ok cancel", "ask"), ("yes cancel", "ask"), ("sure, cancel", "ask"), ("haan, cancel", "ask"),
    ("yes, hold on", "ask"), ("ok, on second thoughts", "ask"),
    # only a goodbye / "I'll do it later" - not an answer to the question: she asks again
    ("See you later", "ask"), ("Talk later", "ask"), ("Catch you later", "ask"), ("I'll check it later", "ask"),
    # a yes with a question about it: she asks again rather than acting on half an answer
    ("Yes. Is it 3 minutes?", "ask"), ("Sure, for how long?", "ask"), ("Ok, will it beep?", "ask"),
    ("Yes, is that no problem?", "ask"),
    # a yes together with a no ("Yeah no", "Okay forget it"): unclear - she asks again
    ("Yeah no", "ask"), ("Yes, I guess not", "ask"), ("Okay but not today", "ask"), ("Okay forget it", "ask"),
    ("Sure, never", "ask"),
    # "not at all" next to a yes: unclear - she asks again (alone it is a no)
    ("Not at all, go ahead", "ask"), ("Not at all, I don't mind", "ask"),
    # not an answer: a new question / something else -> answered normally
    ("What about later today?", "new"), ("How long does it take?", "new"), ("Is that safe for children?", "new"),
    ("Tell me about vaccines instead", "new"),
    # a longer reply with a new question: the question is answered (nothing is done)
    ("Sure, and how do I take paracetamol after food?", "new"), ("Okay, what is the weather in Delhi tomorrow?", "new"),
    ("Yes. Can you do it at 5, why not?", "new"),
]

tmp = tempfile.mkdtemp()
CFG = {"integration": {"actions": {"timer": "ask"}, "notes_dir": tmp}}
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    if not ok:
        print(f"FAIL {name}\n     {detail}")


def outcome(reply):
    actions._cancel_timers()
    actions.clear_pending()
    q = actions.handle("set a timer for 3 minutes", CFG)
    assert q.startswith("Shall I"), q
    r = actions.handle(reply, CFG)
    did = bool(actions.timers_left())
    if r is None:
        return "new" if not did else "?"
    if did:
        return "yes"
    if r == "Okay, I won't.":
        return "no"
    if "yes or no" in r.lower():
        return "ask"
    return f"? ({r[:50]})"


for reply, want in REPLIES:
    got = outcome(reply)
    check(f"'{reply}' -> {want}", got == want, f"got {got}")

# asking again: a clear answer then decides; still unclear -> she does not do it
for second, want in (("yes", "yes"), ("no", "no"), ("Sure, later", "no")):
    actions._cancel_timers()
    actions.clear_pending()
    actions.handle("set a timer for 3 minutes", CFG)
    first = actions.handle("Sure, later", CFG)
    r = actions.handle(second, CFG)
    got = "yes" if actions.timers_left() else ("no" if r == "Okay, I won't." else f"? {r}")
    check(f"asked again ('{first}') -> '{second}' -> {want}", got == want, f"got {got}")
actions._cancel_timers()
shutil.rmtree(tmp, ignore_errors=True)
print(f"{len(REPLIES) + 3} replies checked: " + ("all passed" if not fails else f"{fails} failed"))
sys.exit(1 if fails else 0)
