"""F18 checks (no Unreal, no AI): permitted actions and approved context, with a temporary config.
Usage: python test_actions.py"""
import os
import shutil
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8")
import actions  # noqa: E402

tmp = tempfile.mkdtemp()
os.makedirs(os.path.join(tmp, "context"))
with open(os.path.join(tmp, "context", "ward_rules.md"), "w", encoding="utf-8") as f:
    f.write("# Ward 3 rules\n\nVisiting hours on Ward 3 are 4 pm to 7 pm, two visitors per patient.\n\n"
            "Hand gel must be used when entering and leaving the ward.\n")
with open(os.path.join(tmp, "context", "_README.txt"), "w", encoding="utf-8") as f:
    f.write("ignored file: visiting hours are midnight\n")


def conf(**acts):
    return {"integration": {"context_dir": os.path.join(tmp, "context"), "notes_dir": os.path.join(tmp, "notes"),
                            "actions": acts, "apps": {"notepad": "notepad.exe"}}}


said = []
actions.init(said.append)
fails = 0


def check(name, got, want):
    global fails
    ok = want(got) if callable(want) else (want in (got or ""))
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}\n     -> {got!r}")


allow = conf(timer="allow", note="allow", open_link="ask", open_app="off")
check("timer allowed", actions.handle("Can you set a timer for 2 seconds?", allow), "timer set for 2 seconds")
check("remind me", actions.handle("Remind me in 10 minutes to call my mother.", allow),
      "remind you in 10 minutes to call your mother")
check("remind me (other order)", actions.handle("remind me to take my tablets in half an hour", allow),
      "30 minutes to take your tablets")
check("timers left", actions.handle("How much time is left?", allow), "left")
time.sleep(2.4)
check("timer fired -> notice", said[:1], lambda s: bool(s) and "timer for 2 seconds is up" in s[0])
check("cancel timers", actions.handle("Cancel my reminders", allow), "cancelled")
check("note", actions.handle("Take a note: buy more bandages.", allow), "Noted: buy more bandages")
check("read notes", actions.handle("Read my notes", allow), "buy more bandages")
check("non-web link refused", actions.handle("open the source", allow, [{"title": "X", "url": "file:///C:/Windows"}]),
      "won't open it")
check("open link asks first", actions.handle("open the source", allow, [{"title": "Moon", "url": "https://example.org/moon"}]),
      "Shall I open \"Moon\"")
check("... 'no' -> nothing done", actions.handle("no thanks", allow), "won't")
check("open link without sources", actions.handle("open that link", allow), "no source link")
check("app switched off", actions.handle("open notepad", allow), "not allowed")
check("app not on the list", actions.handle("open photoshop", conf(open_app="allow")), "only allowed to open")
check("timer off", actions.handle("set a timer for 5 minutes", conf(timer="off")), "not allowed")
ask = conf(timer="ask")
check("timer ask", actions.handle("set a timer for 3 minutes", ask), "Shall I set a timer for 3 minutes")
check("... yes -> set", actions.handle("yes please", ask), "timer set for 3 minutes")
actions.handle("cancel the timer", ask)
check("ask, then another question -> question forgotten",
      [actions.handle("set a timer for 3 minutes", ask), actions.handle("What is the capital of France?", ask)],
      lambda r: r[1] is None)
for q in ("How do I start running safely?", "Start explaining photosynthesis", "What's the source of the Nile?",
          "Can you note how vaccines work?", "I set an alarm for 6 am every day, is that healthy?",
          "Tell me about notepad history"):
    check(f"normal question not an action: {q}", actions.handle(q, allow), lambda r: r is None)
docs, files = actions.context_for("What are the visiting hours on ward 3?", allow)
check("approved context found", docs, "4 pm to 7 pm")
check("files starting with _ ignored", docs, lambda d: "midnight" not in d)
check("unrelated question -> no context", actions.context_for("How do vaccines work?", allow)[0], lambda d: d == "")
# yes / no replies to "Shall I ...?": the full table is in test_replies.py (docs/Listening_Rules.md)

# Is the message a REQUEST (carry it out) or does it only MENTION an action (answer normally)? One table for every
# case from reviews 13-15 and QA (docs/Listening_Rules.md "An action is carried out only when the message ASKS").
# set = a new timer/reminder starts, cancel = the running reminder is cancelled, open = the source link is opened,
# mention = nothing happens and the message goes to the AI.
REQUESTS = [
    ("Set a timer for 5 minutes", "set"),
    ("remind me in 30 minutes to take my tablets", "set"),
    ("Can you remind me in 10 minutes to call mom", "set"),
    ("Remind me in 10 minutes to not open the door", "set"),
    ("Remind me in 10 minutes to take my tablets, I will forget otherwise", "set"),
    ("Don't forget to remind me in 10 minutes to take my tablets", "set"),
    ("Please don't forget to set a timer for 5 minutes", "set"),
    ("Don't forget, set a timer for 5 minutes", "set"),
    ("Set a timer for 5 minutes, I'll wait", "set"),
    ("Set a timer for 5 minutes, I'll be in the shower", "set"),
    ("Set a timer for 10 minutes, I will check the rice", "set"),
    ("Set a timer for 20 minutes, I already put the rice on", "set"),
    ("Please set a timer for 3 minutes, I already took the tablet", "set"),
    ("I'll need a timer for 10 minutes", "set"),
    ("I will need you to set a timer for 10 minutes", "set"),
    ("I'll need a reminder in 4 hours to take my next tablet", "set"),
    ("I will be cooking, set a timer for 20 minutes", "set"),
    ("I already took one, remind me in 4 hours to take the next", "set"),
    ("Set a timer for 1.5 minutes", "set"),
    ("Would you mind setting a timer for 5 minutes?", "set"),
    ("Hey Nancy, could you please set a timer for 2 minutes", "set"),
    ("Never mind, cancel my reminder", "cancel reminder"),
    ("Cancel my reminder, I already took the tablets", "cancel reminder"),
    ("Cancel the timer, I will take them now", "cancel timer"),
    ("Cancel my timer, I'll set a new one", "cancel timer"),
    ("Okay, stop the timer", "cancel timer"),
    ("Stop my reminder", "cancel reminder"),
    ("Cancel all my timers", "cancel timer"),
    ("Cancel everything", "cancel all"),
    ("Cancel all of them", "cancel all"),
    ("Don't cancel my reminder but stop the timer", "cancel timer"),
    ("Cancel all my timers and reminders", "cancel all"),              # QA 17: both kinds named -> both
    ("Cancel my timer and my reminder", "cancel all"),
    ("Cancel the reminder and the timer", "cancel all"),
    ("Cancel the 10 minute timer", "cancel timer"),
    ("Cancel my timer and keep the reminder", "cancel timer"),
    ("Cancel my timer and set a reminder in 2 hours to eat", "cancel timer"),
    ("Cancel the timer and the reminder can stay", "cancel timer"),         # review 18, F10
    ("Cancel the timer and my reminder is fine", "cancel timer"),
    ("Stop the timer and the reminder stays on", "cancel timer"),
    ("Stop the pasta timer and keep the reminder", "cancel timer"),
    ("Turn off the alarm", "cancel timer"),                                 # backlog
    ("Timer 10 minutes please Nancy", "set"),                               # QA 18
    ("Timer for 5 minutes for the pasta", "set"),
    ("10 minute timer please", "set"),                                      # backlog
    ("Set a 5-minute timer", "set"),
    ("In 10 minutes remind me to take my tablets", "set"),
    ("In 10 minutes, please remind me to call mom", "set"),
    ("Remind me in 10 minutes", "set"),
    # neither clearly asked nor clearly a mention: Nancy asks first (yes / no) - never guesses
    ("Could you maybe set a timer for 10 minutes", "ask"),
    ("Please could you just quickly set a timer for 10 minutes", "ask"),
    ("Nancy, maybe a timer for 10 minutes would be good", "ask"),
    ("Kill the timer", "ask"),
    ("Okay so remind me to take my tablets in 4 hours if you can", "ask"),
    # just the action and its time, or filler / "give me" (QA 16, review 16 F6)
    ("Timer for 5 minutes", "set"),
    ("Timer for 10 minutes please", "set"),
    ("Okay Nancy, timer for two minutes please", "set"),
    ("Nancy, timer for 3 minutes", "set"),
    ("Nancy timer 5 minutes", "set"),
    ("Just set a timer for 5 minutes", "set"),
    ("Kindly set a timer for 5 minutes", "set"),
    ("Give me a timer for 5 minutes", "set"),
    ("A reminder in 10 minutes to take my tablets", "set"),
    ("Open the link", "open"),
    # only mentions
    ("Don't cancel my reminder", "mention"),
    ("Please don't stop my timer", "mention"),
    ("Ok please don't cancel my reminder", "mention"),
    ("OK don't cancel my reminder", "mention"),
    ("Don't open the link", "mention"),
    ("Don't set a timer for 5 minutes", "mention"),
    ("How do I stop the alarm on my phone?", "mention"),
    ("Hmm, how do I stop the alarm on my phone?", "mention"),
    ("Should I remove the timer battery?", "mention"),
    ("Should I set a timer for 10 minutes for the pasta?", "mention"),
    ("I'll stop the alarm later", "mention"),
    ("Ok, I'll stop the alarm later", "mention"),
    ("So I'll stop the alarm later", "mention"),
    ("Oh I'll cancel the reminder myself", "mention"),
    ("I already set a timer for 20 minutes", "mention"),
    ("Fine, I already stopped the alarm", "mention"),
    ("Stop, I don't want a timer", "mention"),
    ("Please stop asking about my reminder", "mention"),
    ("Stop asking me about the reminder", "mention"),
    ("Stop worrying about my reminder", "mention"),
    ("No, don't cancel the reminder", "mention"),                       # review 19, F11
    ("Nope, don't cancel my reminder", "mention"),
    ("Nah, don't stop the timer", "mention"),
    ("The timer for 20 minutes didn't go off", "mention"),              # review 17, F9: more than the action
    ("The timer for 10 minutes was too short", "mention"),
    ("A timer for 5 minutes is not enough for pasta", "mention"),
    ("Alarm for 7 hours is what I need to sleep", "mention"),
]
actions._cancel_timers()
actions.clear_pending()
allow = {"integration": {"actions": {"timer": "allow", "note": "allow", "open_link": "allow"}, "notes_dir": tmp}}
opened = []
real_open = actions.webbrowser.open
actions.webbrowser.open = lambda url, *a, **k: opened.append(url)   # never a real browser tab from a test
wrong = []
for msg, want in REQUESTS:
    actions._cancel_timers()
    actions.handle("remind me in 30 minutes to take my tablets", allow)   # a medication reminder is running
    actions.handle("set a timer for 10 minutes", allow)                   # and a kitchen timer
    opened.clear()
    r = actions.handle(msg, allow, [{"title": "x", "url": "https://example.org"}])
    left = actions.timers_left()
    timers, reminders = sum(1 for x in left if not x["label"]), sum(1 for x in left if x["label"])
    asked = bool(r) and r.startswith(("Shall I", "Do you want me"))
    if asked:
        actions.clear_pending()
    got = {(2, 1): "set", (1, 2): "set", (0, 1): "cancel timer", (1, 0): "cancel reminder", (0, 0): "cancel all"}.get(
        (timers, reminders)) or ("open" if opened else "ask" if asked else "mention" if r is None else f"reply {r!r}")
    if got != want:
        wrong.append(f"{msg!r}: expected {want}, got {got}")
actions.webbrowser.open = real_open
actions._cancel_timers()
check(f"request or mention: {len(REQUESTS)} messages", wrong, lambda w: not w)
for w in wrong:
    print("     ", w)
actions.handle("remind me in 30 minutes to take my tablets", allow)
actions.handle("set a timer for 10 minutes", allow)
check("cancelling both says both", actions.handle("Cancel everything", allow),
      lambda r: r and "timer" in r and "reminder" in r)
actions.handle("remind me in 30 minutes to take my tablets", allow)       # ONLY a reminder running
check("'Cancel the timer' with only a reminder: it stays, and Nancy says so",
      (actions.handle("Cancel the timer", allow), len(actions.timers_left())),
      lambda v: v[1] == 1 and "still set" in v[0] and "take your tablets" in v[0])
actions._cancel_timers()
check("asked first, then 'yes' sets the timer", (actions.handle("Could you maybe set a timer for 10 minutes", allow),
                                                  actions.handle("yes", allow), len(actions.timers_left())),
      lambda v: v[0].startswith("Shall I") and "timer set" in v[1] and v[2] == 1)
actions._cancel_timers()
actions.handle("remind me in 30 minutes to take my tablets", allow)
check("asked first, then 'no' keeps the reminder", (actions.handle("Kill the reminder", allow),
                                                    actions.handle("no", allow), len(actions.timers_left())),
      lambda v: "cancel your reminder to take your tablets" in v[0] and v[1] == "Okay, I won't." and v[2] == 1)
actions._cancel_timers()
check("a reminder keeps 'about' / 'that' and drops a doubled 'to'",
      [actions.handle(m, allow) for m in ("Remind me in 10 minutes about the meeting",
                                          "Remind me in 10 minutes to to take my tablets")],
      lambda r: "in 10 minutes about the meeting" in r[0] and "to take your tablets" in r[1] and "to to" not in r[1])
actions._cancel_timers()
check("a reminder's text ends where the person talks about themselves",
      actions.handle("Remind me in 10 minutes to take my tablets, I will forget otherwise", allow),
      lambda r: r == "Okay, I'll remind you in 10 minutes to take your tablets.")
actions._cancel_timers()
check("'Take a note: reminder in 10 minutes to call mom' saves a note, sets nothing",
      (actions.handle("Take a note: reminder in 10 minutes to call mom", allow), len(actions.timers_left())),
      lambda v: v[0].startswith("Noted:") and "call mom" in v[0] and v[1] == 0)
actions._cancel_timers()
check("no reminder in 0 minutes", actions.handle("remind me in 0 minutes to eat", allow), lambda r: "up to 24" in r)
check("'Take a note:' with nothing after it saves nothing", actions.handle("Take a note:", allow),
      lambda r: r == "What should I note down?")
for m in ("Open my notes", "open notes"):
    check(f"'{m}' reads them", actions.handle(m, allow), lambda r: "note" in r.lower() and "only allowed to open" not in r)
check("'remind me in 5 minutes to' (nothing after 'to') is a plain timer, not 'to to'",
      actions.handle("remind me in 5 minutes to", allow), lambda r: "to to" not in r and "5 minutes" in r)
actions._cancel_timers()
check("a reminder's text runs on past 'and'", actions.handle("Remind me in 1 hour to call mom and dad", allow),
      lambda r: r and "mom and dad" in r)
actions._cancel_timers()
shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
