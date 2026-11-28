"""UAV-035: the whole-turn reading at the pause is only used when it can be reused as the final text. A turn whose
parts were already read while the person talked ("Stop." ...) is joined from those parts - a whole reading there
would be a wasted extra pass (it slowed interruptions 3.1 s -> 4.4 s). Run: python test_whole_read.py"""
import numpy as np

import listen

FAILS = []


def check(name, ok, got=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  (got {got})" if not ok else ""))
    if not ok:
        FAILS.append(name)


calls = []


def fake(audio, quick=False):
    calls.append(("quick" if quick else "whole", round(len(audio) / listen.SR, 1)))
    return ("hello", "en", 0.9)


turn = np.zeros(int(2.0 * listen.SR), np.float32)          # a 2 s turn: short enough for a whole reading
L = listen.Listener(fake)                                   # inline (no worker thread)
L._quick(turn)
check("no parts read: the pause check reads the WHOLE turn (reused as the final text)", calls == [("whole", 2.0)], calls)

calls.clear()
L = listen.Listener(fake)
L._parts_n = 1                                              # "Stop." already read while the person talked
L._quick(turn)
check("a part already read: only the quick tail check (one pass, never a wasted whole reading)", calls == [("quick", 2.0)], calls)

calls.clear()
L = listen.Listener(fake, nancy_speaking=lambda: True)
L._quick(turn)
check("over Nancy's voice: only the quick tail check", calls == [("quick", 2.0)], calls)

print("\nALL PASS" if not FAILS else f"\n{len(FAILS)} FAILED")
raise SystemExit(1 if FAILS else 0)
