"""Summary table of stt_bench.py runs (work/stt_testset/results.jsonl). Hinglish is scored on the English words in
EITHER script - "headache" or "हेडेक" are both a correct transcription of what was said (a Hindi reading writes
English words in Devanagari).  Usage: python stt_bench_report.py"""
import difflib
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from stt_bench import ROOT, words  # noqa: E402

DEVA = {"headache": "हेडेक", "paracetamol": "पैरासिटामोल", "mother": "मदर", "diabetes": "डायबिटीज", "diet": "डाइट",
        "please": "प्लीज", "doctor": "डॉक्टर", "appointment": "अपॉइंटमेंट", "sugar": "शुगर", "level": "लेवल",
        "check": "चेक", "best": "बेस्ट", "time": "टाइम", "thank": "थैंक", "you": "यू", "nancy": "नैंसी",
        "explanation": "एक्सप्लेनेशन"}


def norm_deva(t):
    return re.sub("[़ँं]", "", t)        # nukta / candrabindu / anusvara spelled either way


def hinglish_missed(rows, index):
    miss = n = 0
    for name, hyp in rows:
        if not name.startswith("hinglish"):
            continue
        keys = words(index[name])
        got_l = set(words(hyp))
        got_d = norm_deva(hyp or "")
        deva_words = re.findall(r"[ऀ-ॿ]+", got_d)
        for k in keys:
            n += 1
            want = norm_deva(DEVA.get(k, ""))
            # a Hindi reading spells English words its own way (हेडिक for हेडेक): similar enough counts
            close = want and any(difflib.SequenceMatcher(None, want, w).ratio() >= 0.6 for w in deva_words)
            if k not in got_l and not close:
                miss += 1
    return miss, n


def main():
    runs = [json.loads(line) for line in open(os.path.join(ROOT, "results.jsonl"), encoding="utf-8")]
    print(f"{'setting':34s} {'English':>8s} {'Indian En':>9s} {'office':>7s} {'Hinglish':>9s} {'invented':>8s} "
          f"{'1st/last word wrong':>19s} {'Whisper':>8s}")
    for r in runs:
        idx = json.load(open(os.path.join(ROOT, r["set"], "index.json"), encoding="utf-8"))
        index = {i["name"]: i["ref"] for i in idx}
        k = r["kinds"]

        def pct(kind):
            s = k.get(kind)
            return f"{100 * s['err'] / max(1, s['n']):.1f}%" if s else "-"
        hm, hn = hinglish_missed(r["rows"], index)
        clipped = sum(k[x]["clipped"] for x in k if x not in ("noise", "hinglish"))
        clips = sum(k[x]["clips"] for x in k if x not in ("noise", "hinglish"))
        inv = k.get("noise", {})
        name = f"{r['model']}, {r['mode']}" + (", hints" if r["hints"] else "") + \
            (", card" if r.get("card_path") else "") + (" OLD CODE" if "baseline" in r["tag"] else "")
        print(f"{name[:34]:34s} {pct('en'):>8s} {pct('en_in'):>9s} {pct('en_in_office'):>7s} "
              f"{(f'{100 * hm / hn:.0f}% miss' if hn else '-'):>9s} {inv.get('invented', 0)}/{inv.get('clips', 0):<6} "
              f"{clipped:>13}/{clips:<5} {r['whisper_median_s']:>6.1f} s")


if __name__ == "__main__":
    main()
