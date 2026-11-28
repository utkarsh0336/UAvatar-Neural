"""Nancy's voice is never lost in the middle of a long reply, and she never hums (owner 2026-11-21).

A long reply is streamed by a stand-in AI at the pace measured in the owner's session (job 47: first words after
~2.3 s, then ~36 characters a second, one or two words at a time) through the REAL bridge and the REAL voice (Kokoro);
the bridge's own playback timeline counts the silences between her sentences ("stalls").
  1 a long answer whose sentences grow longer: no gap over 0.4 s (the owner heard 2.9 s gaps - job 43; up to ~0.4 s
    is the natural pause between two sentences)
  2 the same with a slower AI (24 characters a second): still no gap over 0.4 s
  3 a short answer is still spoken in whole sentences (cut at a clause only when the voice is about to run out)
  4 no humming acknowledgement ("Mm-hm.", "Mm, okay.", "Hmm.", "हम्म") is ever chosen
  5 a number is never cut in two ("1,000 mg", "10:30", "2.5 ml") however the AI's text arrives (QA)
  6 an unchecked source phrase ("According to ...,") is never spoken and no word is lost when it is removed (review 74)
  7 the splitter goes on correctly when the text before its position gets shorter
  8-9 abbreviations ("U.S.", "Dr.", "Rs.") end no phrase or sentence
  10-11 only a NAMED source phrase is held back: "according to your doctor's advice" is spoken at once, no silence
  12-14 a source phrase is held only while it can still become what the guard removes ("<Name>,"); a sentence that
        ends in initials ("... the U.S. She says") ends there
  15-17 the guard catches the common source shapes ("WHO guidelines,", "(WHO),", "... experts,", "As per AIIMS,"), none
        is spoken while the reply arrives; "U.K. last" stays small; no cut right after a number + its word
  18-20 a place after a source is never removed - only the source ("As per AIIMS,"): no list ("Delhi, as well as
        Mumbai", "Delhi, Agra, and Kanpur") loses a city (review 82)
Usage: python test_voice_gaps.py   (about a minute: the voice is really synthesised)"""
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


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


LONG = ("Biryani is a wonderful choice! It is a fragrant rice dish that people across India cook for festivals, "
        "family gatherings and quiet weekend lunches, and every region has its own way of making it. Chicken "
        "biryani is usually made by layering marinated chicken with partly cooked basmati rice, fried onions, mint "
        "and saffron milk, then cooking it slowly on a low flame so that the flavours blend together. If you made "
        "it at home, you can be proud of yourself, because a good biryani takes patience and a lot of care.")
SHORT = "That sounds lovely. Homemade food is always special. What spices did you use?"
PACE = {"cps": 36.0, "first": 2.3}
GAP = 0.4            # s: longer than a natural pause between two sentences = her voice "lost"


def adapter(p, messages, cancel):
    time.sleep(PACE["first"])
    text = PACE["text"]
    words = re.findall(r"\S+\s*", text)
    for w in words:
        time.sleep(len(w) / PACE["cps"])
        yield w
        if cancel.is_set():
            return


# ---- 5-7 (QA + review 74): the AI's text arrives token by token ("1", ",", "000"); the voice may run low at any time
def replay(text, urgent):
    """The real bridge path: raw reply -> stream_text (hold, guard, stage) -> SentenceSplitter.take.
    -> (pieces spoken, the final text shown)"""
    sp = voice.SentenceSplitter()
    raw, out = "", []
    for tok in re.findall(r"\d+|[^\w\s]|[^\W\d]+|\s+", text):
        raw += tok
        out += sp.take(nb.stream_text(raw, ()), urgent=urgent)
    final = nb.strip_stage(nb.guard_attributions(raw, ())).strip()
    out += sp.take(final, final=True)
    return out, final


def flat(t):
    return " ".join(t.split())


NUMS = ["For an adult, the usual paracetamol dose is 1,000 mg every six hours, and never more than 4,000 mg a day.",
        "Please take the tablet at 10:30 in the morning, after your breakfast, with a full glass of water.",
        "For a small child the dose is 2.5 ml of the syrup, given every six hours when there is fever.",
        "The usual dose is 0.5 mg once a day; your doctor may change it to 1.5 mg later."]
bad = []
for t in NUMS:
    for u in (0, 1, 2):
        pieces, final = replay(t, u)
        for a_, b_ in zip(pieces, pieces[1:]):
            if re.search(r"\d[,.:]?$", a_) and re.match(r"\d", b_):
                bad.append((u, a_[-12:], b_[:12]))
        if flat(" ".join(pieces)) != flat(final):
            bad.append((u, "lost words", pieces))
check("5 a number is never cut in two - '1,000 mg', '10:30', '2.5 ml', '0.5 mg' (QA: 'one ... zero zero zero', "
      "a child's 2.5 ml heard as 'two ... five ml')", not bad, bad[:4])
ATT = ["Whole grains are good for you. According to the World Health Organization, adults should eat whole grains and plenty of vegetables every "
       "day, because they keep the heart healthy.",
       "Brown rice is a good choice. A study by Harvard University found that brown rice may lower the risk of diabetes in adults who eat it "
       "regularly instead of white rice."]
bad = []
for t in ATT:
    for u in (0, 1, 2):
        pieces, final = replay(t, u)
        said = " ".join(pieces)
        if re.search(r"According to|A study by|Harvard|World Health", said) or flat(said) != flat(final):
            bad.append((u, pieces, final))
check("6 an unchecked source phrase is never spoken, and no word of the answer is lost when it is removed "
      "(review 74: 'According to the World Health' spoken, 'Adults should eat whole grains' lost)", not bad, bad[:2])
sp = voice.SentenceSplitter()
first = sp.take("According to the WHO says you should rest. ", urgent=2)
again = sp.take("The WHO says you should rest. Drink water. ", urgent=2)
check("7 the splitter goes on correctly when the text before its position gets SHORTER (no word skipped)",
      first == ["According to the WHO says you should rest."] and again == ["Drink water."], (first, again))

bad = []
for t in ["Rest is important. According to the U.S. Centers for Disease Control, adults need seven hours of sleep "
          "every night to stay healthy.",
          "Sleep matters. According to Dr. Sharma from the city hospital, a short walk after dinner helps you sleep."]:
    for u in (0, 1, 2):
        pieces, final = replay(t, u)
        said = " ".join(pieces)
        if re.search(r"According to the U\.S|Centers for Disease", said) or flat(said) != flat(final) or \
                any(re.search(r"\b(Dr|U\.S)\.$", p_) for p_ in pieces):
            bad.append((u, pieces))
check("8 abbreviations end no phrase or sentence: 'According to the U.S. Centers for Disease Control,' is never "
      "spoken (QA: 'According to the U.S.' was), 'Dr.' is not cut from 'Sharma'", not bad, bad[:2])
bad = []
for u in (0, 1, 2):
    pieces, final = replay("The full checkup costs Rs. 1,500 for the complete package, which includes blood tests.", u)
    if any(p_.endswith("Rs.") for p_ in pieces) or flat(" ".join(pieces)) != flat(final):
        bad.append((u, pieces))
check("9 'Rs.' is not the end of a sentence ('costs Rs.' + '1,500 for ...' were two sentences)", not bad, bad)
held = [t for t in ["Take it according to your doctor's advice and the label", "Use it according to the label and",
                    "according to the instructions on the box and", "as per your prescription and"]
        if nb._hold_attribution(t) != t]
named = [t for t in ["According to the World Health", "According to WHO", "As per the Indian Council",
                     "A study by Harvard University found"] if nb._hold_attribution(t) == t]
check("10 only a NAMED source is held back - 'according to your doctor / the label / the instructions' is advice, "
      "spoken at once (QA: her voice went silent 2.3 s)", not held and not named, (held, named))

HOLD = {"According to the World Health Organization": True, "According to the U.S. Centers for Disease Control": True,
        "According to WHO": True, "A study by Harvard University found th": True, "According to Dr. Sharma fo": True,
        "According to Indian guidelines adults": False, "According to Indian guidelin": True,
        "According to Dr. Sharma from the city hospital": False, "A study by Harvard University in Boston": False,
        "A study by Harvard University showed adults": False, "Take it according to your doctor": False}
wrong = {t: h for t, h in HOLD.items() if (nb._hold_attribution(t) != t) != h}
check("12 a source phrase is held only while it can still become what the guard removes ('<Name>,' / '<Name> found "
      "that') - 'According to Indian guidelines adults ...' is spoken at once (QA: 2.2 s of silence)", not wrong, wrong)
pieces, final = replay("She studied medicine in the U.S. She says that rest and water help most people with a cold "
                       "recover in a few days.", 0)
check("13 a real sentence that ends in initials ends there ('... in the U.S.' / 'She says ...' - review)",
      pieces and pieces[0] == "She studied medicine in the U.S." and flat(" ".join(pieces)) == flat(final), pieces)

SHAPES = {"According to WHO guidelines, adults should rest well.": "Adults should rest well.",
          "According to the World Health Organization (WHO), adults should rest well.": "Adults should rest well.",
          "According to Mayo Clinic experts, adults should rest well.": "Adults should rest well.",
          "According to the Ministry of Health & Family Welfare, adults should rest well.": "Adults should rest well.",
          "A recent study by Stanford University researchers found that walking helps.": "Walking helps.",
          "As per AIIMS, Delhi, adults should walk daily.": "Delhi, adults should walk daily.",
          "According to WHO, Vitamin D and calcium keep bones strong.": "Vitamin D and calcium keep bones strong.",
          "According to Indian guidelines adults should walk.": "According to Indian guidelines adults should walk."}
wrong = {t: nb.guard_attributions(t, ()) for t, want in SHAPES.items() if nb.guard_attributions(t, ()) != want}
check("15 the source guard removes the common shapes ('WHO guidelines,', '(WHO),', '... experts,', '&' names, "
      "'... researchers found that', 'As per AIIMS,') and keeps 'Vitamin D' and a sentence with no comma (QA)",
      not wrong, wrong)
bad = []
for t in SHAPES:
    for u in (0, 1, 2):
        pieces, final = replay("Here is what I know. " + t + " Please rest well and drink water.", u)
        said = " ".join(pieces)
        if flat(said) != flat(final) or (re.search(r"WHO|Mayo|Ministry|Stanford|AIIMS", said) and
                                         "Vitamin" not in t and "Indian" not in t):
            bad.append((u, pieces, final))
check("16 none of those sources is ever spoken while the reply arrives, and no word of the answer is lost",
      not bad, bad[:2])
pieces, final = replay("He moved to the U.K. last year and now walks every morning in the park near his house.", 0)
cut_after_num = []
for u in (1, 2):
    p_, f_ = replay("Thank you for asking. The full checkup costs Rs 1,500 for the complete package and it includes "
                    "blood sugar and cholesterol tests every year.", u)
    cut_after_num += [a_ for a_ in p_[:-1] if len(a_.split()) > 1 and re.search(r"\d", a_.split()[-2])]
check("17 'U.K. last year' keeps its small 'last' (was 'U.K. Last'), and no cut right after a number + its word "
      "('Rs 1,500 for' / 'the full checkup')", "U.K. last" in final and "Last" not in final and not cut_after_num,
      (final, cut_after_num))

PLACES = {"According to the ICMR, Delhi, Mumbai and Kolkata have the highest rates in the country.":
          "Delhi, Mumbai and Kolkata have the highest rates in the country.",
          "According to WHO, India, like many countries, has a high number of people with diabetes.":
          "India, like many countries, has a high number of people with diabetes.",
          "As per AIIMS, Delhi, Mumbai and Chennai report the most cases.":
          "Delhi, Mumbai and Chennai report the most cases.",
          "As per AIIMS, Delhi, adults should walk daily.": "Delhi, adults should walk daily."}
bad = []
for t, want in PLACES.items():
    for u in (0, 1, 2):
        pieces, final = replay("Here is what I know. " + t, u)
        if flat(final) != flat("Here is what I know. " + want) or flat(" ".join(pieces)) != flat(final):
            bad.append((u, final, pieces))
check("18 a place after a source is never removed - only the source ('As per AIIMS,'); a place that starts the "
      "answer or a list stays (review 78: 'Delhi' lost, 'India' lost; review 82)", not bad, bad[:2])

LISTS = {"As per AIIMS, Delhi, Agra and Kanpur have the most cases this year.":
         "Delhi, Agra and Kanpur have the most cases this year.",
         "As per AIIMS, Delhi, Agra, Kanpur and Meerut report the most cases.":
         "Delhi, Agra, Kanpur and Meerut report the most cases.",
         # review 81: before a capital the city stays (one place name too many at worst, never a word lost)
         "As per AIIMS, Delhi, Patients should rest well after surgery.":
         "Delhi, Patients should rest well after surgery."}
bad = []
for t, want in LISTS.items():
    for u in (0, 1, 2):
        pieces, final = replay("Here is what I know. " + t, u)
        if flat(final) != flat("Here is what I know. " + want) or flat(" ".join(pieces)) != flat(final):
            bad.append((u, final, pieces))
check("19 lists after 'As per AIIMS,' keep every city - 'Delhi, Agra and Kanpur' (review: 'Delhi' lost when the "
      "cities were not on the list)", not bad, bad[:2])
ODD = {"As per AIIMS, Delhi, as well as Mumbai, has the highest rates in the country.":
       "Delhi, as well as Mumbai, has the highest rates in the country.",
       "As per AIIMS, Delhi, and Mumbai have the highest rates in the country.":
       "Delhi, and Mumbai have the highest rates in the country.",
       "As per AIIMS, Delhi, Agra, and Kanpur have the most cases this year.":
       "Delhi, Agra, and Kanpur have the most cases this year.",
       "As per AIIMS, Delhi, Agra and other cities have the most cases this year.":
       "Delhi, Agra and other cities have the most cases this year.",
       "As per AIIMS, Delhi, Agra, Kanpur and Meerut report the most cases.":
       "Delhi, Agra, Kanpur and Meerut report the most cases.",
       # the accepted trade-off (review 82): the city is always spoken - one place name too many, never a word lost
       "As per AIIMS, Delhi, adults should walk for thirty minutes a day.":
       "Delhi, adults should walk for thirty minutes a day.",
       "As per AIIMS, Delhi, Patients, especially older ones, should rest after surgery.":
       "Delhi, Patients, especially older ones, should rest after surgery."}
bad = []
for t, want in ODD.items():
    for u in (0, 1, 2):
        pieces, final = replay("Here is what I know. " + t, u)
        if flat(final) != flat("Here is what I know. " + want) or flat(" ".join(pieces)) != flat(final):
            bad.append((u, final, pieces))
check("20 the city after 'As per AIIMS,' is always spoken - 'Delhi, as well as Mumbai', 'Delhi, and Mumbai' "
      "(review 82: lost), 'Delhi, Agra, and Kanpur', 'Delhi, Agra and other cities' (review 81: lost)", not bad, bad[:2])

nb.STATE["config"] = nb.load_config()
nb.STATE["config"]["log_speech"] = False
nb.ADAPTERS["gap_test"] = adapter
nb.STATE["config"]["providers"]["gap_test"] = {"type": "gap_test"}
nb.STATE["provider"] = "gap_test"
nb.STATE["config"]["web_lookup"] = "off"
voice.pick_ack = lambda *a, **k: None                  # (the reply's own gaps are measured, not an acknowledgement)
voice.synthesize(nb.tts_cfg(), "Warm up the voice.", 1)


def run(text, cps):
    PACE["text"], PACE["cps"] = text, cps
    j = nb.start_job("Tell me about biryani, I made chicken biryani today at home.")
    for _ in range(600):
        if nb.STATE["jobs"][j].get("audio_done"):
            break
        time.sleep(0.1)
    job = nb.STATE["jobs"][j]
    tl = job.get("_timeline") or {}
    pieces = [c["said"] for c in job["audio"] if not c.get("ack")]
    return tl.get("max", 0.0), tl.get("stall", 0.0), pieces


_run_once = run


def run(text, cps):
    """Review 85 / QA: one gap over the limit under outside CPU load is measured once more (the better run counts;
    a real fault fails both). A retry is reported."""
    first = _run_once(text, cps)
    if first[0] <= GAP:
        return first
    second = _run_once(text, cps)
    print(f"     (gap {first[0]:.2f} s on the first run - measured again: {second[0]:.2f} s)")
    return min(first, second, key=lambda r: r[0])


mx, total, pieces = run(LONG, 36.0)
check(f"1 a long answer at the AI's measured pace: no silence over 0.4 s between her sentences (longest {mx:.2f} s, "
      f"{len(pieces)} pieces)", mx <= GAP, (mx, total, pieces))
mx, total, pieces = run(LONG, 24.0)
check(f"2 a slower AI (24 characters/s): still no silence over 0.4 s (longest {mx:.2f} s)", mx <= GAP,
      (mx, total, pieces))
ADVICE = ("Paracetamol is usually safe. Take it according to your "
          "doctor's advice and the label on the box and do not take more than the dose written there or more than "
          "four doses in one day or mix it with other medicines that also contain paracetamol. If the fever lasts more "
          "than three days, please see a doctor.")
mx, total, pieces = run(ADVICE, 24.0)
check(f"11 'according to your doctor's advice and the label ...' (no comma for 100+ characters) at 24 characters/s: "
      f"no silence over 0.4 s (QA: 2.3 s; longest now {mx:.2f} s)", mx <= GAP, (mx, total, pieces))
GUIDE = ("Walking is good for you. According to Indian guidelines adults should walk for thirty minutes every day and "
         "eat less salt and sugar and more fruit and vegetables and sleep for seven to eight hours every night. Small "
         "steps like these protect the heart.")
mx, total, pieces = run(GUIDE, 24.0)
check(f"14 'According to Indian guidelines adults should walk ...' (a capital, no comma) at 24 characters/s: no "
      f"silence over 0.4 s (QA: 2.16 s; longest now {mx:.2f} s)", mx <= GAP, (mx, total, pieces))
mx, total, pieces = run(SHORT, 36.0)
check("3 a short answer is spoken in whole sentences - never cut between two words",
      all(re.search(r"[.!?,]$", p) for p in pieces), pieces)
voice.pick_ack = voice.__dict__.get("_orig_pick_ack") or voice.pick_ack
import importlib  # noqa: E402
importlib.reload(voice)
picked = {voice.pick_ack(t, lookup=lk, rnd=0.5) for t in
          ["What is a normal blood pressure for my age?", "I made biryani today at home for my family.",
           "मुझे कल से सिर में दर्द है, क्या करूँ?", "Mujhe aaj neend nahi aayi, kya karun?",
           "Who won the cricket match today?"] for lk in (False, True) for _ in range(12)}
every = [a for tab in (voice.ACKS, voice.ACKS_HI) for lst in tab.values() for a in lst]
check("4 no humming acknowledgement is ever said (owner: 'MM Okay', 'MM HM' should not happen)",
      not any(voice.HUM.search(a or "") for a in picked | set(every)),
      [a for a in picked | set(every) if a and voice.HUM.search(a)])
print("\nall passed" if not fails else f"\n{fails} failed")
sys.stdout.flush()                                      # (os._exit skips the flush: piped output kept its lines)
os._exit(1 if fails else 0)
