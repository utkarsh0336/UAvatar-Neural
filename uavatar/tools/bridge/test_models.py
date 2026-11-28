"""Bridge check for F21 language routing + latency (no Unreal needed, voice off). Bridge must be running.
English goes to the main model, Devanagari Hindi to model_hi; replies must stay in the person's language.
Usage: python test_models.py"""
import json
import re
import sys
import time
import urllib.request

import hinglish

B = "http://127.0.0.1:8765"
DEV = re.compile("[ऀ-ॿ]")
sys.stdout.reconfigure(encoding="utf-8")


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


time.sleep(5)                                   # let the bridge preload both models
CASES = [("reset", "What is one simple tip to sleep better?", "en"),
         ("", "And what should I avoid in the evening?", "en"),
         ("reset", "Is coffee bad for health? Give me a short answer.", "en"),
         ("reset", "मुझे अच्छी नींद के लिए एक आसान सुझाव दीजिए।", "en"),     # LANG-001: English unless asked
         ("reset", "Please speak in Hindi with me.", "hi"),                # ... the person asks: Hindi from now on
         ("", "मुझे अच्छी नींद के लिए एक आसान सुझाव दीजिए।", "hi"),
         ("", "और शाम को किन चीज़ों से बचना चाहिए?", "hi"),
         ("reset", "Thanks Nancy, how are you today?", "en"),
         ("reset", "What day of the week is it today?", "en:" + time.strftime("%A")),
         ("reset", "Mujhe raat ko neend nahi aati, kya karun?", "en"),       # LANG-001: English unless asked
         ("reset", "Hindi mein baat karo.", "hinglish"),                    # asked in Hinglish: Latin-letter Hindi
         ("", "Mujhe raat ko neend nahi aati, kya karun?", "hinglish"),
         ("", "Aur subah jaldi kaise uthun?", "hinglish")]
fails = 0
for reset, q, want in CASES:
    if reset:
        post("/reset", {})
    r = ask(q)
    want, must = (want.split(":") + [""])[:2]
    got = "hi" if len(DEV.findall(r["text"])) > len(r["text"]) / 4 else \
        "hinglish" if hinglish.is_roman_hindi(r["text"]) else "en"
    ok = r["state"] == "done" and got == want and must.lower() in r["text"].lower()
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'} [{want}->{got}] first word {r.get('first_token_ms')} ms, total {r.get('total_ms')} ms"
          f"\n   Q: {q}\n   A: {r['text'][:300]}")
print("all passed" if not fails else f"{fails} failed")
