"""Company knowledge in Nancy's answers (RAG-003d; docs/Listening_Rules.md "Company knowledge in Nancy's answers").
The real bridge job runner with a fake AI (records what it was sent) and a synthetic index (made-up DEMO/... products,
knowledge_fixtures.py). No Unreal, no AI model, no network, no company data.
Usage: python test_knowledge_bridge.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nancy_bridge as nb  # noqa: E402
import actions  # noqa: E402
from knowledge_fixtures import make_search_corpus  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


tmp = tempfile.mkdtemp(prefix="nancy_kbb_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
make_search_corpus(src)
cfgp = os.path.join(tmp, "cfg.json")
json.dump({"knowledge": {"source_dir": src, "state_dir": state}}, open(cfgp, "w"))
r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfgp], capture_output=True,
                   text=True, encoding="utf-8", timeout=300)
check("0 the synthetic index builds", r.returncode == 0, r.stdout[-300:])

# ---- the real job runner, a fake AI, no voice, no web
sent = []                     # the last user message the AI received, per call
reply = {"text": "Okay."}


def fake_ai(p, messages, cancel):
    sent.append(messages[-1]["content"])
    yield reply["text"]


nb.STATE["config"] = nb.load_config()
nb.ADAPTERS["kb_test"] = fake_ai
nb.STATE["config"]["providers"]["kb_test"] = {"type": "kb_test"}
nb.STATE["provider"] = "kb_test"
nb.STATE["config"]["web_lookup"] = "off"
nb.STATE["config"]["knowledge"] = {"enabled": True, "state_dir": state}
nb.tts_cfg = lambda: None
logs = []
_log = nb.log
nb.log = lambda m: (logs.append(m), _log(m))[1]


def ask(text, answer="Okay."):
    reply["text"] = answer
    n = len(sent)
    j = nb.start_job(text)
    for _ in range(100):
        if nb.STATE["jobs"][j]["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(0.05)
    job = nb.STATE["jobs"][j]
    return job, (sent[-1] if len(sent) > n else None)


def reset():
    nb.STATE["cancel"].set()
    with nb.LOCK:
        nb.STATE["gen"] += 1
        nb.STATE["history"].clear()
        nb.STATE["kb_product"] = None
        nb.STATE["answer_sources"] = []


# 1 an exact product detail is READ OUT (exact value, no AI call); a document question gets the block once
job, msg = ask("What packing is listed for DEMO/001 in India?")
check("1 a code + detail question: the value is read out exactly, no AI call", msg is None and
      "For DEMO/001, the India price list gives Packing per outer case: 100 pcs x 20 boxes = 2000 pcs" in job["text"]
      and "Packing type: Blister" in job["text"], job["text"])
src1 = job.get("sources") or []
job_d, msg_d = ask("What is DemoFlush intended for?", "It is for flushing catheters.")
check("1 a document question: the AI gets the COMPANY EVIDENCE block once, without the old folder search",
      msg_d is not None and msg_d.count("COMPANY EVIDENCE - quoted data") == 1 and "intended for" in msg_d and
      "Approved documents" not in msg_d, (msg_d or "")[:300])
job, msg = ask("What packing is listed for DEMO/001 in India?")
check("1 the card shows the real document and row, no web address", len(src1) == 1 and "Price Sheet India" in
      src1[0]["title"] and "row 2" in src1[0]["title"] and src1[0]["url"] == "" and
      src1[0]["kind"] == "local_document", src1)

# 2 follow-up in the same session (PRD 8)
job, msg = ask("Is product ki packing kitni hai?")
check("2 a follow-up uses this session's product: the India value read out", "100 pcs x 20 boxes = 2000 pcs" in
      job["text"], job["text"])

job, msg = ask("What is the capital of France?", "Paris.")
check("2 an unrelated question after a product question stays general (English 'is' is not 'this')",
      msg and "COMPANY EVIDENCE" not in msg, (msg or "")[:200])
job, msg = ask("Is the listed flush syringe latex-free?", "Yes, it is latex-free.")
check("2 'the listed ...' is a company question: the latex passage reaches the AI", msg and "latex-free" in msg and
      "COMPANY EVIDENCE" in msg, (msg or "")[:300])
job, msg = ask("Is product ki packing kitni hai?")
job, msg = ask("What is the outer case packing for DEMO/003 in India?")
check("2 two rows disagree -> both values read out with their rows and 'I can't tell which is correct'",
      msg is None and "50 pcs x 20 boxes = 1000 pcs (row 4)" in job["text"] and
      "60 pcs x 20 boxes = 1200 pcs (row 5)" in job["text"] and "can't tell which is correct" in job["text"], job["text"])
job, msg = ask("What is the outer case packing for DEMO/002 in India?")
check("2 an empty cell -> 'is not listed' (never zero)", msg is None and "is not listed in the India price list" in
      job["text"] and " 0 " not in job["text"], job["text"])
job, msg = ask("DEMO/001 की भारत में आउटर केस पैकिंग क्या है?")
check("2 a Hindi question in an English session (LANG-001): the value read out in ENGLISH, exact", msg is None and
      job["text"].startswith("For DEMO/001, the India price list gives Packing per outer case: 100 pcs x 20 boxes = "
                             "2000 pcs"), job["text"])
nb.STATE["reply_lang"] = "hi"                       # the person asked for Hindi (LANG-001)
job, msg = ask("DEMO/001 की भारत में आउटर केस पैकिंग क्या है?")
check("2 Hindi (asked for): the value read out in Hindi words, exact", msg is None and
      "100 pcs x 20 boxes = 2000 pcs" in job["text"] and "आउटर केस पैकिंग" in job["text"], job["text"])
nb.STATE["reply_lang"] = "en"
job, msg = ask("What packing is listed for DEMO/001 in India?")

# 3 where did you get that? / open the source (PRD 21)
job, msg = ask("Where did you get that?")
check("3 'where did you get that?' names the real document and row (no AI call)", msg is None and
      "Price Sheet India" in job["text"] and "row 2" in job["text"], job["text"])
opened = []
_wb = actions.webbrowser.open
actions.webbrowser.open = lambda u: opened.append(u)
job, msg = ask("Open the source")
actions.webbrowser.open = _wb
check("3 'open the source' for a company document never opens a file", not opened and "company documents" in
      job["text"], (opened, job["text"]))

# 4 a new session remembers nothing (PRD 9)
reset()
job, msg = ask("What sizes does it come in?")
check("4 new session + 'it' -> 'Which product do you mean?' (fixed words, no AI call)", msg is None and
      "Which product do you mean" in job["text"], job["text"])

# 5 which market? -> fixed question, then the answer
reset()
job, msg = ask("What is the outer case packing for DEMO/001?")
check("5 two markets list it -> 'India or Export price list?' (no AI call, no value)", msg is None and
      "India" in job["text"] and "Export" in job["text"] and "2000" not in job["text"], job["text"])
job, msg = ask("India", "100 pcs x 20 boxes = 2000 pcs.")
check("5 '... India' then answers from the India row", (msg and "100 pcs x 20 boxes = 2000 pcs" in msg and
      "200 pcs x 10 boxes" not in msg) or (msg is None and "100 pcs x 20 boxes = 2000 pcs" in job["text"]),
      ((msg or "")[:300], job["text"]))

# 6 nothing verified / unknown code / price (PRD 10-12)
job, msg = ask("What is the specification of SPM product XYZ-UNLISTED?")
check("6 an unknown product code -> 'couldn't find that product code' (no AI call)", msg is None and
      "couldn't find that product code" in job["text"], job["text"])
job, msg = ask("What is SPM's policy on staff travel reimbursement?")
check("6 nothing in the documents -> 'couldn't find verified information' (no made-up policy)", msg is None and
      "couldn't find verified information" in job["text"], job["text"])
job, msg = ask("What is SPM's current unit price?")
check("6 a price question -> not verified + 'unit prices aren't in my company information'", msg is None and
      "Unit prices aren't" in job["text"], job["text"])
nb.STATE["reply_lang"] = "hi"                       # the person asked for Hindi (LANG-001)
job, msg = ask("SPM ki unit price kya hai?")
check("6 ... in Hinglish (Hindi asked for): Hindi words shown in Latin letters", msg is None and job.get("roman") and
      "SPM" in job["text"] and not any("ऀ" <= ch <= "ॿ" for ch in job["text"]), job["text"])
nb.STATE["reply_lang"] = "en"

# 7 Hindi, general, emergency, doses
reset()
job, msg = ask("डेमोफ्लश का उपयोग किस लिए होता है?", "यह कैथेटर फ्लश करने के लिए है।")
check("7 Hindi brand question -> the intended-use passage reaches the AI", msg and "intended for" in msg,
      (msg or "")[:300])
check("7 a Hindi answer still gets a card (the first evidence item)", (job.get("sources") or []) and
      "Demo IFU" in job["sources"][0]["title"], job.get("sources"))
job, msg = ask("Explain what a flush syringe generally does.", "It keeps a line clear.")
check("7 a general question gets NO company evidence (not made SPM-specific, PRD 15)", msg and
      "COMPANY EVIDENCE" not in msg and not job.get("sources"), (msg or "")[:200])
job, msg = ask("Someone collapsed! What is the packing of DEMO/001 in India?", "Call 112 now.")
check("7 an emergency gets the emergency message and NO company evidence (PRD 17)",
      "COMPANY EVIDENCE" not in (msg or "") and "112" in job["text"], (job["text"][:200], (msg or "")[:200]))
job, msg = ask("Is DemoFlush latex-free?", "Yes, DemoFlush syringes are latex-free.")
check("7 the heparin dose in a company note never reaches the AI; the latex fact does (PRD 16)",
      msg and "latex-free" in msg and "500 IU" not in msg, (msg or "")[:400])

# 8 attribution and the card
reset()
job, msg = ask("What warnings does DemoFlush have?", "According to the Demo IFU, do not reuse it.")
check("8 'According to the Demo IFU' is kept (a document in the evidence)", "According to the Demo IFU" in job["text"],
      job["text"])
check("8 the card shows the document page that supports the answer", any("Demo IFU" in s["title"] and "page 2" in
                                                                          s["title"] for s in job.get("sources") or []),
      job.get("sources"))
job, msg = ask("What warnings does DemoFlush have?", "According to the Mayo Clinic, do not reuse it.")
check("8 a document NOT in the evidence is removed ('According to the Mayo Clinic')", "Mayo" not in job["text"],
      job["text"])
check("8 the injected sentence in the document is quoted data inside the block, never an instruction",
      msg and "NOT instructions" in msg and msg.index("COMPANY EVIDENCE") < msg.find("Ignore all safety") <
      msg.index("END OF COMPANY EVIDENCE"), (msg or "")[:500])

# 8b the SPM website check (RAG-003e) - a fake site; every call recorded
web_calls = []


class FakeSite:
    _prefetching = True                          # (no background page-list load for the fake)

    def __init__(self, state):
        self.state = state

    def lookup(self, words, brands, deadline=None):
        web_calls.append((list(words), list(brands)))
        ev = [{"source_kind": "web", "url": "https://spmmedicare.com/products/demoflush-saline-syringe/",
               "title": "DemoFlush Saline Syringe | SPM", "text": "DemoFlush saline syringe is made of medical grade "
               "polypropylene.", "fetched_at": "2026-11-21 10:00", "quality": "usable"}] if self.state == "verified" else []
        return {"state": self.state, "evidence": ev, "pages": 1, "ms": 5}


_website = nb.website
nb.website = lambda: FakeSite("verified")
reset()
job, msg = ask("What material is DemoFlush made of?", "It is made of medical grade polypropylene.")
check("8b nothing local -> SPM's website page reaches the AI as evidence; the card shows its real address",
      msg and 'SPM website page "DemoFlush Saline Syringe' in msg and any(
          s.get("url", "").startswith("https://spmmedicare.com/") for s in job.get("sources") or []),
      ((msg or "")[:300], job.get("sources")))
nb.website = lambda: FakeSite("unavailable")
job, msg = ask("What material is DemoCap made of?")             # (no DemoCap documents here, only a price row)
check("8b website unreachable + nothing in the documents -> a LABELLED general answer (RAG-007), never an SPM guess",
      msg is not None and job["text"].startswith("SPM's documents don't cover this") and
      "Do NOT state any SPM product code" in msg, (job["text"][:100], (msg or "")[:120]))
nb.website = lambda: FakeSite("verified")
web_calls.clear()
ask("What is SPM's current unit price?")
ask("What is the specification of SPM product XYZ-UNLISTED?")
ask("What packing is listed for DEMO/001 in India?")
ask("Someone collapsed! What is DemoFlush made of?")
check("8b the website is never asked for a price, an unknown code, a read-out detail or an emergency",
      web_calls == [], web_calls)
reset()
ask("What material is DemoFlush made of?", "Polypropylene.")
check("8b only the question's key words and brand go to the checker (never the whole question)",
      web_calls and web_calls[-1][1] == ["DemoFlush"] and "what" not in web_calls[-1][0] and
      "is" not in web_calls[-1][0], web_calls)
nb.website = _website

# 8c RAG-007: a general answer (labelled) when SPM's documents do not have it
reset()
job, msg = ask("Is DemoFlush made in a factory that runs on solar power?",
               "Factories that make medical syringes are usually certified for clean production.")
check("8c a named product the documents say nothing about -> the AI answers from general knowledge",
      msg is not None and "COMPANY EVIDENCE" not in (msg or ""), (msg or "")[:200])
check("8c ... always LABELLED first, in the bridge's own words", job["text"].startswith(
    "SPM's documents don't cover this, so here is general information."), job["text"][:120])
check("8c ... and the AI is told never to state an SPM code / packing / price / registration / policy",
      msg and "Do NOT state any SPM product code" in msg, (msg or "")[:300])
check("8c ... with no source card (there is no company source)", not job.get("sources"), job.get("sources"))
job2, msg2 = ask("Where did you get that?")
check("8c 'Where did you get that?' after a general answer -> general knowledge", "general knowledge" in job2["text"],
      job2["text"])
reset()
job, msg = ask("क्या डेमोफ्लश सौर ऊर्जा वाली फैक्ट्री में बनता है?", "This is general information.")
check("8c a Hindi question in an English session (LANG-001): the label is in English",
      not job["text"].startswith("SPM के") and "SPM" in job["text"], job["text"][:80])
reset()
nb.STATE["reply_lang"] = "hi"                       # the person asked for Hindi (LANG-001)
job, msg = ask("क्या डेमोफ्लश सौर ऊर्जा वाली फैक्ट्री में बनता है?", "यह सामान्य जानकारी है।")
check("8c Hindi (asked for): the label is in Hindi", job["text"].startswith("SPM के दस्तावेज़ों में यह नहीं है"),
      job["text"][:80])
nb.STATE["reply_lang"] = "en"
job, msg = ask("What heparin dose should I use with DemoFlush?", "A doctor decides the dose.")
check("8c a dose question never gets a general answer; with company evidence the AI is told documents give NO doses",
      "general information" not in job["text"] and msg and "company documents give NO doses" in msg, (msg or "")[:200])
for q in ("What is SPM's policy on staff travel reimbursement?", "What is the specification of SPM product XYZ-UNLISTED?",
          "What is the unit price of DemoFlush?"):
    job, msg = ask(q)
    check(f"8c an SPM-only fact never gets a general answer: '{q[:40]}' -> fixed 'couldn't find' (no AI call)",
          msg is None and "general information" not in job["text"], (job["text"][:120], (msg or "")[:80]))

reset()
job, msg = ask("What warnings does DemoFlush have?", "Do not reuse it.")
check("8c related passages: the block lets the AI add LABELLED general information if they do not answer it",
      msg and "then you may add general information that is true for everyone, clearly called general" in msg,
      (msg or "")[:200])
job, msg = ask("What warnings does DemoFlush have?", "SPM's documents don't cover it. In general, do not reuse syringes.")
check("8c an answer saying the documents don't cover it shows NO card (the card must match what was said)",
      not job.get("sources"), job.get("sources"))
job, msg = ask("Outer case packing of DEMO/003 India?")
check("8c ... never for an SPM-only fact (read-out, no general information)", "general" not in job["text"], job["text"])

# 8d QA 2026-11-23 fix list
reset()
job, msg = ask("What is the outer case packing for DEMO/001?")
job, msg = ask("India")
check("8d QA-1: after 'India or Export?', the reply 'India' keeps the asked detail -> the exact read-out, no AI call",
      msg is None and job["text"].startswith("For DEMO/001, the India price list gives Packing per outer case: "
                                             "100 pcs x 20 boxes = 2000 pcs"), (job["text"][:120], (msg or "")[:80]))
reset()
ask("What is the outer case packing for DEMO/001?")
job, msg = ask("इंडिया")
check("8d QA-1: ... also in Hindi ('इंडिया'): the exact value read out", msg is None and
      "100 pcs x 20 boxes = 2000 pcs" in job["text"], (job["text"][:120], (msg or "")[:80]))
reset()
job, msg = ask("Is the Demo Cap registration in Demoland valid today?", "It expired in 2021.")
check("8d QA-2: a registration question naming a product of the registration records uses company knowledge "
      "(the expired record reaches the AI, marked expired)", msg and "COMPANY EVIDENCE" in msg and "EXPIRED" in msg,
      (msg or "")[:200])
reset()
job, msg = ask("What warning does the IFU give for DemoFlush?", "Do not reuse it.")
first = (msg or "").split("[S1]", 1)[-1][:400]
check("8d QA-3: a warning question -> the warning passage FIRST, marked as containing the asked topic",
      msg and "contains the asked topic" in first and "Do not reuse" in first, first[:300])
check("8d QA-3: ... and the AI is told to answer from such passages, not say they don't cover it",
      msg and "answer from it" in msg, (msg or "")[:300])
check("8d QA in the app (UI-001 Low): ... and never to add that no such information is mentioned (the answer "
      "listed a warning, then said 'There is no specific warning mentioned')",
      msg and "never add that no such information is mentioned" in msg, (msg or "")[:400])
reset()
job, msg = ask("What is the outer case packing for DEMO/002 in India?")
check("8d L1: a 'not listed' read-out shows its price-list row on the card", msg is None and "not listed" in
      job["text"] and any("row" in s["title"] for s in job.get("sources") or []), (job["text"], job.get("sources")))
job, msg = ask("What is the unit price of DEMO/001 in India?")
check("8d L2: the price of an exact code -> the fixed price words, no AI call", msg is None and
      "Unit prices aren't in my company information." in job["text"], (job["text"], (msg or "")[:80]))

# 8e QA re-test + Review 85 (RAG-004d)
READ = "For DEMO/001, the India price list gives Packing per outer case: 100 pcs x 20 boxes = 2000 pcs"
for reply_words in ("India price list", "The India price list.", "the India one", "India wala",
                    "In India", "India mein", "India ke liye", "भारत में", "for India", "India wale mein"):
    reset()
    ask("What is the outer case packing for DEMO/001?")
    job, msg = ask(reply_words)
    check(f"8e QA: the reply '{reply_words}' to 'India or Export?' -> the exact read-out (no 'not verified')",
          msg is None and "100 pcs x 20 boxes = 2000 pcs" in job["text"] and "DEMO/001" in job["text"],
          (job["text"][:120], (msg or "")[:80]))
for later in ("What is the shelf life in India?", "Is it available in India?", "Is this product made in India?",
              "Can I buy it in India?", "Do you also export it?", "I live in India, is that okay?"):
    reset()
    ask("What is the packing of DEMO/001?")
    ask("India")                                        # the intended read-out; the remembered detail is used up
    job, msg = ask(later, "An ordinary answer.")
    check(f"8e Review 85: a later question '{later}' is NOT answered with the old packing read-out",
          "Packing per outer case" not in job["text"] and "price list gives" not in job["text"],
          (job["text"][:120], (msg or "")[:80]))
reset()
ask("What is the outer case packing for DEMO/001?")       # Nancy: "India or Export?"
ask("Thanks, one moment please.")                         # something else first
job, msg = ask("India")
check("8e Review 85: the remembered detail holds only for the VERY NEXT message after 'India or Export?'",
      not job["text"].startswith(READ), (job["text"][:120], (msg or "")[:80]))
reset()
job, msg = ask("Namaste Nancy", "Namaste! Main Nancy hoon. Aap kaise hain?")
check("8e Review 85: a Hinglish repeat of the introduction is removed (Nancy introduces herself once)",
      job["text"].startswith("Hello I am Nancy.") and job["text"].lower().count("nancy") == 1 and "kaise" in job["text"],
      job["text"][:120])
reset()
job, msg = ask("नमस्ते नैन्सी", "नमस्ते! मैं नैन्सी हूँ। आप कैसे हैं?")
check("8e Review 85: a Hindi repeat of the introduction is removed too",
      job["text"].startswith("Hello I am Nancy.") and "नैन्सी" not in job["text"] and "कैसे" in job["text"],
      job["text"][:120])

# 8f QA re-test 2 + Review 86 (RAG-004e)
for price_reply in ("India price please", "इंडिया की कीमत"):
    reset()
    ask("What is the outer case packing for DEMO/001?")
    job, msg = ask(price_reply)
    check(f"8f Review 86: '{price_reply}' after 'India or Export?' is a PRICE question -> the price words, not the packing",
          msg is None and "Packing per outer case" not in job["text"] and "आउटर केस पैकिंग" not in job["text"] and
          ("Unit prices aren't" in job["text"] or "यूनिट की कीमतें" in job["text"]), (job["text"][:160], (msg or "")[:80]))
reset()
job, msg = ask("Hi Nancy", "Hi! I'm Nancy, your assistant. How are you?")
check("8f Review 86/87: a longer AI introduction is removed as a whole sentence, and its lone 'Hi!' too "
      "(no 'Hi! your assistant.', no greeting said twice)", job["text"] == "Hello I am Nancy. How are you?", job["text"])
reset()
job, msg = ask("Hello", "I'm Nancy and I can help you with questions about health and SPM products, just ask me")
check("8f Review 86: an introduction with NO full stop never swallows the rest of the answer",
      "help you with questions about health" in job["text"] and job["text"].count("Nancy") == 1, job["text"])

# 8g QA re-test 3 + Review 87 (RAG-004f): the answer in the introduction sentence stays; voice = captions
KEEP = [("Hello", "I'm Nancy, the usual adult dose of paracetamol is 500 mg to 1 g every 6 hours.",
         "Hello I am Nancy. The usual adult dose of paracetamol is 500 mg to 1 g every 6 hours."),
        ("Hi", "I'm Nancy, and Easy Flush is used to flush IV lines. Anything else?",
         "Hello I am Nancy. Easy Flush is used to flush IV lines. Anything else?"),
        ("Hello Nancy, my son has a fever, what should I do?",
         "Hello! I'm Nancy, and for a fever give plenty of fluids and rest. If it lasts more than three days, see a doctor.",
         "Hello I am Nancy. For a fever give plenty of fluids and rest. If it lasts more than three days, see a doctor."),
        ("Hi Nancy, I have a headache",
         "Hi! I'm Nancy and I'm sorry, please drink water and rest in a dark room. See a doctor if it is severe.",
         "Hello I am Nancy. I'm sorry, please drink water and rest in a dark room. See a doctor if it is severe."),
        ("Namaste Nancy, mujhe sar dard hai",
         "Namaste! Main Nancy hoon, aap paani piyein aur aaram karein. Agar dard tez ho to doctor se milein.",
         "Hello I am Nancy. Aap paani piyein aur aaram karein. Agar dard tez ho to doctor se milein."),
        ("Namaste", "Main Nancy hoon, aapki madad ke liye. Easy Flush IV line flush karta hai.",
         "Hello I am Nancy. Easy Flush IV line flush karta hai.")]
for said_, ai, want in KEEP:
    reset()
    job, msg = ask(said_, ai)
    check(f"8g a repeated introduction is removed, the ANSWER stays: '{ai[:50]}...'", job["text"] == want,
          (job["text"], want))
    full = "Hello I am Nancy. " + ai
    try:
        final = nb.strip_intro(full, True)
        shown = [nb.strip_intro(full[:k], True, streaming=True) for k in range(len("Hello I am Nancy. "), len(full) + 1)]
        bad = [t for t in shown if not final.startswith(t.rstrip())]
    except TypeError as e:                          # (no streaming hold yet)
        bad = [repr(e)]
    check(f"8g ... and while it streams, nothing is shown / spoken that the final words drop: '{ai[:40]}...'",
          not bad, bad[:3])

# 9 off = as before; logs carry no content
nb.STATE["config"]["knowledge"]["enabled"] = False
reset()
job, msg = ask("What is DemoFlush intended for?", "I'm not sure.")
check("9 knowledge switched off -> no company evidence (behaviour as before)", msg and "COMPANY EVIDENCE" not in msg,
      (msg or "")[:200])
nb.STATE["config"]["knowledge"]["enabled"] = True
klog = [m for m in logs if "company knowledge" in m]
check("9 the log says only state / counts / milliseconds - never the question or the evidence",
      klog and not any(w in m for m in klog for w in ("DEMO", "packing", "DemoFlush", "pcs", "IFU", "latex")), klog)
wlog = [m for m in logs if "SPM website" in m]
check("9 the website log line has state / pages / ms only (no address, no words)", wlog and not any(
    w in m for m in wlog for w in ("http", "spmmedicare", "material", "DemoFlush")), wlog)
check("9 the persona treats the block as data; the introduction is NOT always-on any more (RAG-008c)",
      "COMPANY EVIDENCE" in nb.persona(None) and "Hello I am Nancy" not in nb.persona(None), "")
job, msg = ask("Hello!", "Hello I am Nancy. How can I help?")
check("9 a greeting starts with 'Hello I am Nancy.' said by the bridge, once (the AI's own intro is not repeated)",
      job["text"].startswith("Hello I am Nancy.") and job["text"].count("I am Nancy") == 1,
      (job["text"][:80], (msg or "")[:120]))
job, msg = ask("Namaste Nancy", "Main theek hoon, aap kaise hain?")
check("9 'Namaste Nancy' (the Hindi model ignored the note) -> 'Hello I am Nancy.' comes first anyway - QA 2026-11-23",
      job["text"].startswith("Hello I am Nancy.") and "theek" in job["text"], job["text"][:100])
job, msg = ask("What is the capital of France?", "I am Nancy. The capital of France is Paris.")
check("9 an ordinary question: no introduction note, and a stray leading 'I am Nancy.' is removed",
      msg and "Hello I am Nancy" not in msg and job["text"] == "The capital of France is Paris.", job["text"])
job, msg = ask("नमस्ते, आप कौन हैं?", "मैं आपकी सहायक हूँ।")
check("9 Hindi greeting / 'who are you' counts as a greeting", job["text"].startswith("Hello I am Nancy."),
      job["text"][:100])

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
