"""Exercise the running Nancy bridge: health, streamed reply timing, continuity, reset, interruption,
provider switching and failure. Usage: python test_bridge.py [quick|f24] [--port N]"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")   # Review 85: Hindi answers printed on a Windows console
PORT = sys.argv[sys.argv.index("--port") + 1] if "--port" in sys.argv else "8765"
BASE = f"http://127.0.0.1:{PORT}"


def call(path, body=None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def ask(text, show=True, poll=0.15, limit=120, style=None):
    body = {"text": text}
    if style:
        body["style"] = style
    job = call("/chat", body)["job"]
    t0 = time.time()
    while time.time() - t0 < limit:
        p = call(f"/poll?job={job}")
        if p["state"] in ("done", "error", "cancelled"):
            break
        time.sleep(poll)
    if show:
        print(f"YOU:   {text}\nNANCY: {p['text'] or p['error']}\n       [{p['state']}, first token "
              f"{p['first_token_ms']} ms, total {p['total_ms']} ms]\n")
    return p


print("health:", call("/health"))
if len(sys.argv) > 1 and sys.argv[1] == "f24":
    # F24: same question at each pace / expression; then a reply cut off after only a few shown words.
    q = "What should I keep in mind when I start running?"
    for st in ({"pace": 0, "expression": 1}, {"pace": 2, "expression": 1},
               {"pace": 1, "expression": 0}, {"pace": 1, "expression": 2}):
        call("/reset", {})
        p = ask(q, show=False, style=st)
        print(f"{st}: {len(p['text'].split())} words, {p['text'].count('!')} '!'\n   {p['text']}\n")
    # Interruption while captions were still revealing: the person saw only the first 6 words.
    call("/reset", {})
    first = ask("Tell me about the history of tea in three sentences.", show=False)
    shown = " ".join(first["text"].split()[:6])
    print("generated:", first["text"], "\nshown only:", shown)
    job = call("/chat", {"text": "Sorry, I cut you off. Quote exactly what you had said so far about tea.",
                         "said_before": shown})["job"]
    while call(f"/poll?job={job}")["state"] in ("thinking", "streaming"):
        time.sleep(0.2)
    print("NANCY:", call(f"/poll?job={job}")["text"])
    sys.exit()
ask("Hi Nancy! My name is Asha.")
ask("What's my name?")
if len(sys.argv) > 1 and sys.argv[1] == "quick":
    sys.exit()
ask("Can you explain what blood pressure is?")
ask("I didn't understand that, can you make it simpler?")
ask("aap kaise ho?")
ask("Who won the most recent football World Cup final?")
ask("whta tmie is it in tokoy rihgt nwo")
call("/reset", {})
ask("Do you remember my name?")
# interruption
job = call("/chat", {"text": "Tell me a long story about the ocean."})["job"]
time.sleep(4)
p1 = call(f"/poll?job={job}")
ask("Sorry to interrupt - what is 7 times 8?")
p1 = call(f"/poll?job={job}")
print("interrupted job state:", p1["state"], "| text so far:", p1["text"][:80], "\n")
# provider switching + failure
print("switch:", call("/provider", {"name": "local_openai_api"}))
ask("Say hello in five words.")
print("switch:", call("/provider", {"name": "openai"}))
ask("Hello?")
print("switch:", call("/provider", {"name": "none"}))
ask("Hello?")
print("switch:", call("/provider", {"name": "local"}))

