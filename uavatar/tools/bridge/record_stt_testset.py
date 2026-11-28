"""Record the REAL speech-recognition test set in the owner's own voice (Indian English + Hinglish), through the same
microphone path Nancy uses (listen._SdRecorder: the device's own rate -> 16 kHz mono). ~3 minutes.

  python record_stt_testset.py [--mic C270]
For each line: press Enter, read the line aloud in your normal voice, then stay quiet - recording stops after 1.2 s of
silence (or 12 s). "r" + Enter records the line again, "s" + Enter skips it. Two "room" recordings (just stay quiet)
check that nothing is invented. Writes work/stt_testset/real/ (not in git; nothing is sent anywhere).
Then: python stt_bench.py --set real"""
import argparse
import json
import os
import sys
import time
import wave

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import listen  # noqa: E402

SR = listen.SR
OUT = os.path.join(HERE, "..", "..", "work", "stt_testset", "real")
LINES = [("en_in", "Hello Nancy, how are you today?"),
         ("en_in", "Can I take paracetamol and ibuprofen together?"),
         ("en_in", "My iron levels are low, should I take iron tablets?"),
         ("en_in", "I need to see a doctor, my chest hurts."),
         ("en_in", "Remind me in thirty minutes to take my tablets."),
         ("en_in", "What is a normal blood pressure for my age?"),
         ("en_in", "I work at SPM Medicare in the quality team."),
         ("en_in", "Is Nancy built with MetaHuman in Unreal Engine?"),
         ("en_in", "Does Ollama run the language model on this computer?"),
         ("en_in", "I have been feeling tired for two weeks and I sleep badly."),
         ("en_in", "What foods are good for vitamin D?"),
         ("en_in", "Yes, please."),
         ("en_in", "No."),
         ("en_in", "Okay, thank you, that is fine."),
         ("hinglish", "Mujhe kal se headache hai, kya main paracetamol le sakta hoon?", "headache paracetamol"),
         ("hinglish", "Meri mother ko diabetes hai, unke liye kaunsa diet accha hai?", "mother diabetes diet"),
         ("hinglish", "Please mujhe doctor ka appointment yaad dilana.", "please doctor appointment"),
         ("hinglish", "Sugar level check karne ka best time kya hai?", "sugar level check best time"),
         ("hinglish", "Thank you Nancy, bahut accha explanation tha.", "thank you nancy explanation"),
         ("noise", "(stay quiet for 4 seconds)", ""),
         ("noise", "(stay quiet for 4 seconds - colleagues may talk)", "")]


def record(rec, quiet_only=False):
    """Record until 1.2 s of silence after speech (or 12 s); a room recording: 4 s."""
    vad = listen.SileroVAD()
    out, heard, quiet, t0 = [], False, 0.0, time.time()
    while True:
        x = rec.record(listen.FRAME)[:, 0].astype(np.float32)
        out.append(x)
        if quiet_only:
            if len(out) * listen.FRAME >= 4 * SR:
                break
            continue
        if vad(x) > 0.5:
            heard, quiet = True, 0.0
        elif heard:
            quiet += listen.FRAME / SR
        if (heard and quiet >= 1.2) or time.time() - t0 > 12:
            break
    return np.concatenate(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mic", default="")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    index = []
    with listen._SdRecorder(a.mic) as rec:
        print(f"microphone: {getattr(rec, 'dev_name', '?')} ({rec.rate} Hz, {getattr(rec, 'channels', 1)} ch -> 16 kHz "
              f"mono)\n")
        for k, line in enumerate(LINES):
            kind, text = line[0], line[1]
            ref = line[2] if len(line) > 2 else text
            while True:
                ans = input(f"[{k + 1}/{len(LINES)}] {text}\n   Enter = record, s = skip: ").strip().lower()
                if ans == "s":
                    break
                rec.record(int(0.2 * SR))                     # drop what was buffered while waiting
                print("   recording ...", flush=True)
                x = record(rec, quiet_only=kind == "noise")
                peak = float(np.max(np.abs(x)))
                print(f"   {len(x) / SR:.1f} s, peak {20 * np.log10(max(peak, 1e-6)):.0f} dBFS")
                if input("   Enter = keep, r = again: ").strip().lower() != "r":
                    name = f"{kind}_{k:02d}"
                    with wave.open(os.path.join(OUT, name + ".wav"), "wb") as w:
                        w.setnchannels(1)
                        w.setsampwidth(2)
                        w.setframerate(SR)
                        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
                    index.append({"name": name, "kind": kind, "ref": ref})
                    break
    with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, indent=1)
    print(f"\n{len(index)} recordings -> {os.path.normpath(OUT)}\nnext: python stt_bench.py --set real")


if __name__ == "__main__":
    main()
