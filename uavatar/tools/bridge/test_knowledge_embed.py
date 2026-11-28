"""Meaning vectors for every passage (RAG-005a; docs/Listening_Rules.md "Company knowledge: meaning vectors for every
passage"). Uses the real local model file (tools/bridge/embed_models, pinned) and synthetic fixtures only.
Usage: python test_knowledge_embed.py"""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


try:
    import knowledge_embed as ke
except ImportError as e:                                  # (before RAG-005a the module did not exist)
    check("the embedding module exists", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
import knowledge_store as ks  # noqa: E402
from knowledge_fixtures import make_search_corpus  # noqa: E402

MODEL = os.path.join(HERE, "embed_models", "multilingual-e5-small")
ok, why = ke.available(MODEL)
check("0 the pinned model file is on this PC and its SHA-256 matches", ok, why)
if not ok:
    print("\n(download: see docs/System_Design.md 'knowledge_embed.py')\n1 failed")
    sys.exit(1)

# 1 the vectors
e = ke.Embedder(MODEL, threads=2)
P = e.encode(["DemoFlush is intended for flushing catheters.", "The demo office is open from 9 to 5.",
              "Do not reuse. Store below 30 C."])
check("1 one float32 row of 384 numbers per passage, each of length 1", P.dtype == np.float32 and P.shape == (3, 384)
      and ke.check_matrix(P, 3) == [], (P.dtype, P.shape))
check("1 the same text gives the same vector (deterministic)", np.allclose(P[0], e.encode(
    ["DemoFlush is intended for flushing catheters."])[0], atol=1e-6))
best = {q: int(np.argmax(P @ e.encode([q], "query")[0])) for q in (
    "What is DemoFlush used for?", "डेमोफ्लश का उपयोग किस लिए होता है?", "DemoFlush ka use kya hai?",
    "When is the office open?", "How should it be stored?")}
check("1 meaning matches across languages: English, Hindi and Hinglish 'what is it for' -> the intended-use passage",
      [best[q] for q in best] == [0, 0, 0, 1, 2], best)
check("1 the model runs on the CPU only", e.session.get_providers() == ["CPUExecutionProvider"], e.session.get_providers())
bad = P.copy()
bad[1] *= 2
check("1 a damaged matrix is caught (shape / not finite / not length 1)",
      ke.check_matrix(P, 4) == ["EMBEDDINGS_SHAPE"] and "EMBEDDINGS_NOT_NORMALISED" in ke.check_matrix(bad, 3) and
      "EMBEDDINGS_NOT_FINITE" in ke.check_matrix(np.full((3, 384), np.nan, dtype=np.float32), 3), "")

# 2 the update stores them with the generation
tmp = tempfile.mkdtemp(prefix="nancy_kbe_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
make_search_corpus(src)


def build(*args, model=MODEL, env=None):
    cfg = os.path.join(tmp, "cfg.json")
    json.dump({"knowledge": {"source_dir": src, "state_dir": state, "embedding": {"model_dir": model}}}, open(cfg, "w"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg, *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=600, env=dict(os.environ, **(env or {})))
    return r.returncode, r.stdout + r.stderr


def gen():
    a = ks.read_active(state)
    return a["generation_id"], ks.gen_dir(state, a["generation_id"])


code, out = build()
gid, gdir = gen()
con = sqlite3.connect(os.path.join(gdir, "knowledge.sqlite"))
meta = con.execute("SELECT retrieval_mode, embedding_model_id, embedding_revision, embedding_dimension, embedding_dtype, "
                   "embedding_file_sha256 FROM index_metadata").fetchone()
n = con.execute("SELECT count(*) FROM chunks").fetchone()[0]
rows = con.execute("SELECT count(*) FROM embedding_rows").fetchone()[0]
con.close()
m = np.load(os.path.join(gdir, "embeddings.npy"), allow_pickle=False)
check("2 the update builds a HYBRID generation: one vector per passage, model + revision + hash recorded",
      code == 0 and meta[0] == "hybrid" and meta[1] == ke.MODEL_ID and meta[2] == ke.REVISION and meta[3] == 384 and
      meta[4] == "float32" and meta[5] == ks.sha256_file(os.path.join(gdir, "embeddings.npy")) and rows == n and
      m.shape == (n, 384) and ke.check_matrix(m, n) == [], (code, out[-300:], meta, rows, n))
man = json.load(open(os.path.join(gdir, "manifest.json"), encoding="utf-8"))
check("2 the manifest records the embedding settings (prefixes, pooling, model hash)", man["retrieval_mode"] == "hybrid"
      and man["embedding"] == ke.SETTINGS, man.get("embedding"))
check("2 the screen report counts the vectors (no content)", "meaning vectors" in out and "(0 reused)" in out, out[-300:])
code2, out2 = build("--rebuild")
check("2 a rebuild REUSES every unchanged passage's vector (nothing re-encoded)", code2 == 0 and f"({n} reused)" in out2,
      out2[-300:])
code3, out3 = build()
check("2 nothing changed -> 'unchanged' (the model is part of the fingerprint, stable)", code3 == 0 and "unchanged" in
      out3, out3[-200:])

# 3 no model, no failure
code4, out4 = build(model=os.path.join(tmp, "no_model"))
gid4, gdir4 = gen()
con = sqlite3.connect(os.path.join(gdir4, "knowledge.sqlite"))
mode4 = con.execute("SELECT retrieval_mode FROM index_metadata").fetchone()[0]
rows4 = con.execute("SELECT count(*) FROM embedding_rows").fetchone()[0]
con.close()
check("3 a missing model -> a KEYWORD index with the warning EMBEDDING_UNAVAILABLE (the update still works)",
      code4 == 0 and "EMBEDDING_UNAVAILABLE" in out4 and mode4 == "keyword" and rows4 == 0 and
      not os.path.exists(os.path.join(gdir4, "embeddings.npy")), (code4, out4[-300:], mode4))
code5, out5 = build()
check("3 with the model back, the next update builds hybrid again", code5 == 0 and json.load(open(os.path.join(
    gen()[1], "manifest.json"), encoding="utf-8"))["retrieval_mode"] == "hybrid", out5[-300:])
code6, out6 = build("--rebuild", env={"NANCY_KB_TEST_EMBED_FAIL": "1"})
g6 = gen()[1]
check("3 an encoding error -> keyword index + warning, never half-hybrid", code6 == 0 and "EMBEDDING_UNAVAILABLE" in out6
      and json.load(open(os.path.join(g6, "manifest.json"), encoding="utf-8"))["retrieval_mode"] == "keyword" and
      not os.path.exists(os.path.join(g6, "embeddings.npy")), out6[-300:])

# 4 a damaged file never activates
st = os.path.join(tmp, "stage_check")
os.makedirs(st)
b = ks.Builder(os.path.join(st, "k.sqlite"), "gen-test", "0" * 64)
cid = b.chunk("h", "some passage text here", "", "en", context="x")
doc = b.document("t", "md", "1" * 64)
b.file(doc, "x.md", "original", "1" * 64, 1)
b.chunk_source(cid, b.location(doc, "document"), 0, "prepared_text", "usable")
mat = e.encode(["h\nsome passage text here"])
np.save(os.path.join(st, "e.npy"), mat, allow_pickle=False)
b.set_embeddings([cid], ke.MODEL_ID, ke.REVISION, ke.DIM, "f" * 64)              # wrong hash on purpose
problems = b.validate(os.path.join(st, "e.npy"))
b.close()
check("4 a matrix file whose hash does not match the index is caught before switching", "EMBEDDINGS_FILE" in problems,
      problems)

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
