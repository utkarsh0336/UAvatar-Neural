"""When the company index is damaged or missing (RAG-006c; docs/Listening_Rules.md "Company knowledge: when the index is
damaged or missing"). Synthetic fixtures; index files are damaged on purpose in a temporary folder.
Usage: python test_knowledge_recovery.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


import knowledge_store as ks  # noqa: E402
import knowledge_search as ksr  # noqa: E402
from knowledge_fixtures import make_search_corpus  # noqa: E402

if not hasattr(ks, "remove_leftovers"):                   # (before RAG-006c)
    check("the recovery functions exist", False)

tmp = tempfile.mkdtemp(prefix="nancy_kbr_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
make_search_corpus(src)
cfg = os.path.join(tmp, "cfg.json")
json.dump({"knowledge": {"source_dir": src, "state_dir": state, "embedding": {"enabled": False},
                         "ocr": {"enabled": False}}}, open(cfg, "w"))


def cli(*args):
    r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg, *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=600)
    return r.returncode, r.stdout + r.stderr


def damage(gid, how="truncate"):
    p = os.path.join(ks.gen_dir(state, gid), "knowledge.sqlite")
    data = open(p, "rb").read()
    if how == "truncate":
        open(p, "wb").write(data[: len(data) // 3])
    else:
        open(p, "wb").write(data[:4096] + os.urandom(len(data) - 4096))


Q = "What packing is listed for DEMO/001 in India?"
cli()
cli("--rebuild")
act = ks.read_active(state)
gid, prev = act["generation_id"], act["previous_generation_id"]

# 1 a damaged active index -> the previous one
damage(gid)
r = ksr.retrieve(state, Q, "en")
check("1 a damaged active index is not used: the PREVIOUS index answers, with the warning INDEX_FALLBACK",
      r["ok"] and r["data"]["generation_id"] == prev and "INDEX_FALLBACK" in r["warnings"] and
      r["data"]["evidence_state"] == "supported", (r.get("error"), r.get("warnings")))
code, out = cli("--status")
check("1 --status shows the active index FAILED its check and the previous one passed (no document content)",
      code == 0 and "active:" in out and "check FAILED" in out and "check passed" in out and "DEMO" not in out and
      "DemoFlush" not in out, out)

# 2 nothing usable -> honest fixed words for company questions
damage(prev, "garbage")
ks._BAD.clear()
ks._CHECKED.clear()
r = ksr.retrieve(state, Q, "en")
check("2 no usable index -> INDEX_UNAVAILABLE (not a crash)", not r["ok"] and r["error"]["code"] == "INDEX_UNAVAILABLE",
      r.get("error"))
check("2 ... a company question is still recognised (code / SPM) - a general one is not",
      ksr.route(state, Q) == "company" and ksr.route(state, "What does SPM make?") == "company" and
      ksr.route(state, "What is the capital of France?") == "general", "")
import nancy_bridge as nb  # noqa: E402
nb.STATE["config"] = {"knowledge": {"enabled": True, "state_dir": state}}
kb = nb.knowledge_lookup(Q, False, True)
check("2 the bridge answers a company question with fixed words: 'SPM's company information isn't available' - "
      "never an AI guess", kb and kb.get("fixed", "").startswith("Sorry, SPM's company information isn't available"),
      kb)
check("2 ... in Hindi too", "उपलब्ध नहीं" in (nb.knowledge_lookup("DEMO/001 की भारत में पैकिंग क्या है?", True, True)
                                             or {}).get("fixed", ""))
check("2 a general question is answered as usual (no company reply)",
      nb.knowledge_lookup("What is the capital of France?", False, True) is None)
code, out = cli("--status")
check("2 --status with no usable index -> exit 2", code == 2 and out.count("check FAILED") == 2, out)

# 3 the next update repairs it; leftovers of a stopped update are removed
os.makedirs(os.path.join(state, "generations", "gen-20990101-000000-abcdef.building"))
open(os.path.join(state, "generations", "gen-20990101-000000-abcdef.building", "knowledge.sqlite"), "w").write("x")
code, out = cli("--rebuild")
ks._BAD.clear()
ks._CHECKED.clear()
r = ksr.retrieve(state, Q, "en")
check("3 the next update builds a good index again and it is used", code == 0 and r["ok"] and
      r["data"]["evidence_state"] == "supported" and not r["warnings"].count("INDEX_FALLBACK"), (code, out[-200:]))
check("3 a half-built folder of a stopped update is removed at the start of the next update",
      "removed 1 half-built" in out and not any(d.endswith(".building") for d in
                                                os.listdir(os.path.join(state, "generations"))), out[-300:])

# 4 a search that fails on a seemingly good index -> marked bad, previous used
cli("--rebuild")
act = ks.read_active(state)
r1 = ksr.retrieve(state, Q, "en")                         # checked and cached as good
damage(act["generation_id"], "garbage")
r2 = ksr.retrieve(state, Q, "en")
check("4 an index that breaks AFTER its check: the failing search marks it bad and the previous index answers",
      r1["ok"] and r2["ok"] and r2["data"]["generation_id"] == act["previous_generation_id"] and
      "INDEX_FALLBACK" in r2["warnings"], (r2.get("error"), r2.get("warnings")))

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
