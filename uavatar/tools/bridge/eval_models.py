"""F17: compare free local models on general knowledge (24 questions with known answers, auto-checked), speed
(first word, tokens/s) and answer length - with Nancy's real persona, CPU only, 8 threads (the app's setting).
Usage: python eval_models.py model1 model2 ..."""
import json
import re
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
SYS = open("persona.txt", encoding="utf-8").read()
QA = [("What is the capital of Australia?", r"canberra"),
      ("How many bones are in the adult human body?", r"206"),
      ("Who wrote Pride and Prejudice?", r"austen"),
      ("What is the boiling point of water at sea level in Fahrenheit?", r"212"),
      ("Which gas do plants take in for photosynthesis?", r"carbon dioxide|co2|co₂"),
      ("Roughly how fast does light travel, in kilometres per second?", r"300[, ]?000|299[, ]?792|3 ?[x×] ?10"),
      ("Who was the first person to walk on the Moon?", r"armstrong"),
      ("What is the largest planet in our solar system?", r"jupiter"),
      ("What is 15 percent of 240?", r"\b36\b"),
      ("In which year did India become independent?", r"1947"),
      ("Which organ in the body makes insulin?", r"pancreas"),
      ("What is a normal resting heart rate for adults?", r"60.{0,12}100"),
      ("What is the chemical symbol for gold?", r"\bau\b"),
      ("Who painted the Mona Lisa?", r"leonardo|vinci"),
      ("What does DNA stand for?", r"deoxyribonucleic"),
      ("What is the longest river in India?", r"ganga|ganges"),
      ("How many minutes of moderate exercise per week does the WHO recommend for adults?", r"150"),
      ("What is the main language spoken in Brazil?", r"portuguese"),
      ("A train travels 60 km in 45 minutes. What is its average speed in km per hour?", r"\b80\b"),
      ("Which vitamin does our skin make from sunlight?", r"vitamin d\b|\bd\b"),
      ("Who discovered penicillin?", r"fleming"),
      ("What is the smallest prime number?", r"\b2\b|\btwo\b"),
      ("भारत की राजधानी क्या है?", r"दिल्ली|delhi"),
      ("एक साल में कितने महीने होते हैं?", r"12|बारह")]


def ask(model, q):
    body = {"model": model, "stream": True, "keep_alive": "10m",
            "options": {"num_gpu": 0, "num_thread": 8, "temperature": 0.6, "num_predict": 160},
            "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": q}]}
    req = urllib.request.Request("http://127.0.0.1:11434/api/chat", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    first, text, ev = None, "", None
    with urllib.request.urlopen(req, timeout=300) as r:
        for line in r:
            ev = json.loads(line)
            c = ev.get("message", {}).get("content", "")
            if c and first is None:
                first = time.time() - t0
            text += c
    tps = ev["eval_count"] / (ev["eval_duration"] / 1e9) if ev.get("eval_duration") else 0
    return first or 0, tps, text.strip()


for model in sys.argv[1:]:
    ask(model, "Hi.")                                       # load
    ok, firsts, tpss, lens, wrong = 0, [], [], [], []
    for q, rx in QA:
        f, tps, a = ask(model, q)
        good = re.search(rx, a.lower()) is not None
        ok += good
        firsts.append(f)
        tpss.append(tps)
        lens.append(len(a))
        if not good:
            wrong.append((q, a[:140].replace("\n", " ")))
    firsts.sort()
    print(f"\n== {model}: {ok}/{len(QA)} correct | first word median {firsts[len(firsts) // 2]:.2f} s | "
          f"{sum(tpss) / len(tpss):.1f} tok/s | answer length median {sorted(lens)[len(lens) // 2]} chars")
    for q, a in wrong:
        print(f"   WRONG  {q}  ->  {a}")
