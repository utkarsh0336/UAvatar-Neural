"""Semantic search with a reranker (RAG-005d; docs/Listening_Rules.md "Company knowledge: semantic search with a
reranker"). Real local models (bge-m3 + bge-reranker-v2-m3 int8, pinned) on synthetic fixtures only.
Usage: python test_knowledge_rerank.py"""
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
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


try:
    import knowledge_rerank as kr
except ImportError as e:                                  # (before RAG-005d the module did not exist)
    check("the reranker module exists", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
import knowledge_embed as ke  # noqa: E402
import knowledge_search as ksr  # noqa: E402
from knowledge_fixtures import make_search_corpus  # noqa: E402

BGE = os.path.join(HERE, "embed_models", "bge-m3")
RR = os.path.join(HERE, "embed_models", "bge-reranker-v2-m3")
ok1, ok2 = ke.available(BGE, "bge-m3"), kr.available(RR, "int8")
check("0 the pinned bge-m3 and reranker files are on this PC and match their hashes", ok1[0] and ok2[0], (ok1, ok2))
if not (ok1[0] and ok2[0]):
    print(f"\n{fails} failed")
    sys.exit(1)

# 1 the reranker itself
r = kr.Reranker(RR, threads=8, variant="int8")
sc = r.score("What is the capital of France?", ["Paris is the capital and largest city of France.", "Bananas are yellow."])
check("1 the reranker scores a passage that answers the question high and an unrelated one near zero",
      sc[0] > 0.9 and sc[1] < 0.01, sc)
check("1 it runs on the CPU only", r.session.get_providers() == ["CPUExecutionProvider"], r.session.get_providers())

# 2 an index built with bge-m3
tmp = tempfile.mkdtemp(prefix="nancy_kbrr_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
make_search_corpus(src)
cfg = os.path.join(tmp, "cfg.json")
json.dump({"knowledge": {"source_dir": src, "state_dir": state, "ocr": {"enabled": False},
                         "embedding": {"model": "bge-m3", "model_dir": BGE}}}, open(cfg, "w"))
p = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg], capture_output=True,
                   text=True, encoding="utf-8", timeout=900)
check("2 the index builds with bge-m3 meaning vectors", p.returncode == 0 and "meaning vectors" in p.stdout,
      (p.stdout + p.stderr)[-300:])
ksr.configure_embedding(BGE, 4, use_in_search=True, profile="bge-m3")
ksr.configure_rerank(RR, threads=8, variant="int8", use=True, level=0.05, candidates=8, level_without_product=0.5)
ksr.embedder()
ksr.reranker()


def ask(q, lang="en"):
    res = ksr.retrieve(state, q, lang, today="2026-11-23")
    assert res["ok"], res
    return res


res = ask("What do clinicians use DemoFlush for?")
d = res["data"]
top = d["evidence"][0] if d["evidence"] else {}
check("2 natural wording ('what do clinicians use it for') -> the intended-use passage first, with its relevance",
      d["evidence_state"] == "supported" and "intended for" in top.get("text", "") and top.get("relevance", 0) >= 0.05,
      (d["evidence_state"], top.get("relevance"), top.get("text", "")[:60]))
d = ask("डेमोफ्लश का इस्तेमाल किस लिए किया जाता है?", "hi")["data"]
check("2 Hindi -> the English intended-use passage first", d["evidence"] and "intended for" in d["evidence"][0]["text"],
      [e["text"][:40] for e in d["evidence"]])
d = ask("What is SPM's policy on staff travel reimbursement?")["data"]
check("2 an unanswerable company question -> ABSENT (nothing scores at the relevance level)",
      d["evidence_state"] == "absent", (d["evidence_state"], [e.get("relevance") for e in d["evidence"]]))
ksr.configure_rerank(RR, threads=8, variant="int8", use=True, level=0.05, candidates=8, level_without_product=0.0)
d0 = ask("What is SPM's policy on staff travel reimbursement?")["data"]
ksr.configure_rerank(RR, threads=8, variant="int8", use=True, level=0.05, candidates=8, level_without_product=0.5)
check("2 a question naming NO product needs the higher bar (with no bar it would get some passage; with 0.5 none)",
      d0["evidence"] and d["evidence_state"] == "absent", (len(d0["evidence"]), d["evidence_state"]))
d = ask("Is there anything I should be careful about with DemoFlush?")["data"]
check("2 every passage used scores at least the relevance level, best first",
      d["evidence"] and all(e.get("relevance", 0) >= 0.05 for e in d["evidence"]) and
      [e["relevance"] for e in d["evidence"]] == sorted([e["relevance"] for e in d["evidence"]], reverse=True),
      [e.get("relevance") for e in d["evidence"]])
check("2 a named product keeps its identity: no passage from another document (the office note)",
      not any("office is open" in e["text"] for e in d["evidence"]), [e["title"] for e in d["evidence"]])
d = ask("What packing is listed for DEMO/001 in India?")["data"]
check("2 exact product codes keep their exact rules (the India row, no reranking)", d["evidence_state"] == "supported"
      and any(f["value_text"] == "100 pcs x 20 boxes = 2000 pcs" for f in d["facts"]) and
      all("relevance" not in e for e in d["evidence"]), d["evidence_state"])
t0 = time.perf_counter()
ask("Where should DemoFlush be kept before use?")
ms = (time.perf_counter() - t0) * 1000
check(f"2 a reranked question on this PC takes {ms:.0f} ms (bound 8,000 ms)", ms < 8000, ms)

# 3 no reranker -> keyword search, visible warning
ksr.configure_rerank(os.path.join(tmp, "no_reranker"), use=True, level=0.05, candidates=8)
res = ask("What is DemoFlush intended for?")
check("3 a missing reranker -> keyword search as before + warning RERANK_UNAVAILABLE",
      "RERANK_UNAVAILABLE" in res["warnings"] and res["data"]["evidence"] and
      "intended for" in res["data"]["evidence"][0]["text"], res["warnings"])
ksr.configure_rerank(use=False)
ksr.configure_embedding(None, 2)

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
