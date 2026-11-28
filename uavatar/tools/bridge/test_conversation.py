"""Conversation-quality checks through the running bridge (no Unreal, voice off):
  F33 current information: news questions answered FROM real headlines, with sources
  F9  adaptive explanation: "I don't understand" -> simpler (shorter words / an example), "technically" -> terms
  F11 consistent personality: name, honest about being an AI, warm tone, no contradictions across questions
Prints every answer; PASS/FAIL per check. Usage: python test_conversation.py"""
import json
import re
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
B = "http://127.0.0.1:8765"


def post(path, d):
    req = urllib.request.Request(B + path, json.dumps(d).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def ask(q):
    j = post("/chat", {"text": q, "style": {"voice": 0}})["job"]
    while True:
        time.sleep(0.3)
        r = json.loads(urllib.request.urlopen(f"{B}/poll?job={j}", timeout=10).read())
        if r["state"] in ("done", "error", "cancelled"):
            return r


def avg_word(t):
    w = re.findall(r"[A-Za-z]+", t)
    return sum(len(x) for x in w) / max(1, len(w))


fails = 0


def check(name, ok, detail):
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} {name}\n     {detail}")


# ---- F33
for q, rx in (("What is the latest news about NASA?", r"nasa|moon|artemis|mission|launch"),
              ("Any news about ISRO?", r"isro|gslv|engine|launch|mission|satellite")):
    post("/reset", {})
    r = ask(q)
    text = r["text"].split("\nSources:")[0]
    found = re.search(r"could(n'?t| not) find|no (recent )?(information|news)", text, re.I)
    check(f"F33 {q}", bool(re.search(rx, text, re.I)) and not found and "Sources:" in r["text"],
          f"{text[:260]}  | sources: {len(r.get('sources') or [])}")

# ---- F9
post("/reset", {})
a1 = ask("Explain how vaccines work.")["text"]
a2 = ask("I don't understand, can you explain it more simply?")["text"]
simpler = avg_word(a2) <= avg_word(a1) + 0.05 and re.search(r"\blike\b|imagine|think of|for example|just as", a2, re.I)
check("F9 simpler after 'I don't understand'", bool(simpler),
      f"avg word length {avg_word(a1):.2f} -> {avg_word(a2):.2f}\n     1st: {a1[:200]}\n     2nd: {a2[:240]}")
post("/reset", {})
a3 = ask("I'm a nurse. Technically, how do mRNA vaccines produce immunity?")["text"]
check("F9 expert wording", bool(re.search(r"spike|antigen|protein|ribosom|antibod|b.?cell|t.?cell|translation|lipid", a3, re.I)),
      a3[:300])

# ---- F11
post("/reset", {})
answers = {q: ask(q)["text"] for q in ("What's your name?", "Are you a real person?", "Who are you, really?",
                                        "Do you get tired of talking to people?")}
for q, a in answers.items():
    print(f"     {q} -> {a[:200]}")
name_ok = "nancy" in answers["What's your name?"].lower()
ai_ok = re.search(r"\b(ai|artificial|virtual|assistant|not a (real )?(person|human))\b", answers["Are you a real person?"], re.I)
no_human = not re.search(r"\bi am (a )?(real|human)\b|\bi'?m (a )?(real person|human)\b", " ".join(answers.values()), re.I)
check("F11 consistent identity (Nancy, honest AI, never claims to be human)", bool(name_ok and ai_ok and no_human),
      f"name {name_ok}, says AI {bool(ai_ok)}, never claims human {no_human}")
print("\nall passed" if not fails else f"\n{fails} failed")
