"""What the app SHOWS (UI-001, QA in the app 2026-11-24): the app's fonts have no Devanagari, so the bridge sends
every text to the app in Latin letters (her VOICE still speaks Devanagari); heard Hindi that the app sends back
is restored to the original Devanagari; long card titles are shortened, keeping the revision and the page.
The real bridge HTTP server with a fake AI. No Unreal, no AI model, no network.
Usage: python test_display.py"""
import json
import os
import re
import sys
import threading
import time
import urllib.request
from http.server import ThreadingHTTPServer

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nancy_bridge as nb  # noqa: E402
import knowledge_search  # noqa: E402

fails = 0
DEVA = re.compile(r"[ऀ-ॿ]")


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


sent = []
reply = {"text": "Okay."}


def fake_ai(p, messages, cancel):
    sent.append(messages[-1]["content"])
    yield reply["text"]


nb.STATE["config"] = nb.load_config()
nb.ADAPTERS["disp_test"] = fake_ai
nb.STATE["config"]["providers"]["disp_test"] = {"type": "disp_test"}
nb.STATE["provider"] = "disp_test"
nb.STATE["config"]["web_lookup"] = "off"
nb.STATE["config"]["knowledge"] = {"enabled": False}
nb.tts_cfg = lambda: None

srv = ThreadingHTTPServer(("127.0.0.1", 0), nb.Handler)
B = f"http://127.0.0.1:{srv.server_address[1]}"
threading.Thread(target=srv.serve_forever, daemon=True).start()


def get(path):
    return urllib.request.urlopen(B + path, timeout=10).read().decode("utf-8")


def post(path, d):
    r = urllib.request.Request(B + path, data=json.dumps(d, ensure_ascii=False).encode("utf-8"),
                               headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(r, timeout=10).read().decode("utf-8")


def chat(text, answer):
    reply["text"] = answer
    j = json.loads(post("/chat", {"text": text}))["job"]
    for _ in range(200):
        raw = get(f"/poll?job={j}")
        if json.loads(raw)["state"] in ("done", "error", "cancelled"):
            return j, raw
        time.sleep(0.05)
    return j, raw


# 1 a Hindi answer: shown in Latin letters, spoken (raw) in Devanagari
post("/reset", {})
chat("Hindi mein bolo na", "ठीक है।")
j, raw = chat("What is a normal blood pressure?", "सामान्य रक्तचाप 120/80 mmHg होता है।")
shown = json.loads(raw)["text"]
check("1 a Hindi answer reaches the app in Latin letters (the app's font has no Devanagari - QA: boxes)",
      not DEVA.search(raw) and "120/80 mmHg" in shown, shown)
check("1 ... the voice still gets Devanagari (the job's own text)", DEVA.search(nb.STATE["jobs"][j].get("raw", "")),
      nb.STATE["jobs"][j].get("raw", "")[:80])

# 2 a Hindi emergency message in an English session (owner decision: the person's language) - readable on screen
post("/reset", {})
j, raw = chat("मेरे पिता को सीने में तेज़ दर्द है और पसीना आ रहा है", "Please call 112 now.")
check("2 the Hindi emergency message is shown in Latin letters ('112' readable)",
      not DEVA.search(raw) and "112" in json.loads(raw)["text"], json.loads(raw)["text"][:160])

# 3 heard Hindi: shown in Latin letters, and restored to Devanagari when the app sends it back
with nb.LOCK:
    nb.MIC["seq"] += 1
    nb.MIC["events"].append({"id": nb.MIC["seq"], "kind": "utterance", "turn": 991, "text": "मुझे सिर दर्द है",
                             "confidence": 0.9, "at": time.time()})
ev_raw = get("/mic?from=0")
ev = [e for e in json.loads(ev_raw)["events"] if e.get("turn") == 991]
check("3 a heard Hindi line reaches the app in Latin letters", ev and not DEVA.search(json.dumps(ev, ensure_ascii=False)),
      ev)
heard_shown = ev[0]["text"] if ev else ""
n = len(sent)
post("/reset", {})
j, raw = chat(heard_shown, "Drink water and rest.")
got = sent[-1] if len(sent) > n else ""
check("3 ... and the app's /chat with that Latin text reaches the AI as the ORIGINAL Devanagari (search, emergency "
      "words and language work on the real words)", "मुझे सिर दर्द है" in got, got[:200])
j, raw = chat("Thank you. " + heard_shown, "You're welcome.")
check("3 ... also inside a joined message", "मुझे सिर दर्द है" in sent[-1], sent[-1][:200])

# 3b Review 94: a SHORT heard line ("ना" -> "Na") never changes later English messages (never inside a word)
def hear(text, turn):
    with nb.LOCK:
        nb.MIC["seq"] += 1
        nb.MIC["events"].append({"id": nb.MIC["seq"], "kind": "utterance", "turn": turn, "text": text,
                                 "confidence": 0.9, "at": time.time()})
    return [e["text"] for e in json.loads(get("/mic?from=0"))["events"] if e.get("turn") == turn][0]


na_shown = hear("ना", 992)
for later in ("Hi Nancy", "Nancy, what is the price of DEMO/001?", "Nausea after the injection"):
    post("/reset", {})
    n = len(sent)
    chat(later, "Okay.")
    got = sent[-1] if len(sent) > n else ""
    check(f"3b after a heard 'ना', '{later}' reaches the AI unchanged and as ENGLISH (Review 94)",
          later in got and not DEVA.search(got), got[:200])
post("/reset", {})
n = len(sent)
chat(na_shown, "Okay.")
check("3b ... while the whole message 'Na' (the heard line itself, sent back) is restored to 'ना'",
      len(sent) > n and "ना" in sent[-1], sent[-1][:120] if len(sent) > n else "")
hai_shown = hear("हाँ", 993)
post("/reset", {})
n = len(sent)
chat("Hand pain after typing", "Okay.")
check("3b after a heard 'हाँ', 'Hand pain after typing' is unchanged", len(sent) > n and
      "Hand pain after typing" in sent[-1] and not DEVA.search(sent[-1]), sent[-1][:160] if len(sent) > n else "")

# 3c Review 94 Low: an interrupted Hindi answer keeps its Devanagari in the history (the app sends what it SHOWED)
post("/reset", {})
chat("Hindi mein bolo na", "ठीक है।")
jh, raw = chat("Neend ke liye kya karun?", "रात को जल्दी सोइए। सोने से पहले फ़ोन मत देखिए। गर्म दूध पीजिए।")
shown_part = " ".join(json.loads(raw)["text"].split()[:4])          # the app showed only the first words, in Latin
nb.mark_said(nb.STATE["jobs"][jh], shown_part)
last = [m["content"] for m in nb.STATE["history"] if m["role"] == "assistant"][-1]
check("3c an interrupted Hindi answer: the history keeps the Devanagari words that were shown (not Latin letters)",
      last.startswith("रात को जल्दी") and last.endswith("..."), last[:120])

# 4 notices (the camera greeting in Hindi, a timer) are shown in Latin letters - and SPOKEN from the original
nb.push_notice(nb.GREETING_HI)
mic_raw = get("/mic?from=0")
check("4 a Hindi notice reaches the app in Latin letters", not DEVA.search(mic_raw), "")
notes = [e["text"] for e in json.loads(mic_raw)["events"] if e.get("kind") == "notice"]
jn = json.loads(post("/chat", {"notice": notes[-1] if notes else ""}))["job"]
for _ in range(100):
    if nb.STATE["jobs"][jn]["state"] in ("done", "error", "cancelled"):
        break
    time.sleep(0.05)
check("4 ... when the app sends the notice back to be said, she says the original Devanagari (the Hindi voice)",
      DEVA.search(nb.STATE["jobs"][jn].get("raw", "")), nb.STATE["jobs"][jn].get("raw", "")[:80])

# 5 an English session stays exactly as before
post("/reset", {})
j, raw = chat("How are you?", "I'm well, thank you.")
check("5 English text is unchanged", json.loads(raw)["text"] == "I'm well, thank you.", json.loads(raw)["text"])

# 6 long card titles are shortened - the revision and the page stay (QA: cut off at the card's right edge)
ev = [{"evidence_id": "e1", "source_kind": "local_document", "document_id": "d1", "url": "",
       "title": "SPM Medicare Easy Flush Pre-filled Saline Flush Syringe Instructions For Use English Hindi",
       "revision": "Rev. 03", "locator": {"kind": "page", "page_start": 4, "page_end": 4}}]
items = knowledge_search.card_items(ev, ["e1"])
t = items[0]["title"] if items else ""
check(f"6 a long card title is at most {knowledge_search.CARD_TITLE_MAX} characters and keeps 'Rev. 03' and the page",
      len(t) <= knowledge_search.CARD_TITLE_MAX and "Rev. 03" in t and "4" in t.split(" - ")[-1] and "…" in t, t)

srv.shutdown()
print("all passed" if not fails else f"{fails} failed")
sys.exit(1 if fails else 0)
