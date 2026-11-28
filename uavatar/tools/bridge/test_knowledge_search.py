"""Finding company evidence (RAG-003c; docs/Listening_Rules.md "Company knowledge: finding the evidence").
Synthetic fixtures only (made-up DEMO/... products, knowledge_fixtures.py) - no company data.
Usage: python test_knowledge_search.py"""
import contextlib
import io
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
TODAY = "2026-11-21"


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


try:
    import knowledge_search as ksr
except ImportError as e:                                  # (before RAG-003c the module did not exist)
    check("the knowledge search module exists", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
from knowledge_fixtures import make_search_corpus  # noqa: E402

tmp = tempfile.mkdtemp(prefix="nancy_kbs_test_")
src = os.path.join(tmp, "src")
state = os.path.join(tmp, "state")
os.makedirs(src)
make_search_corpus(src)
cfg = os.path.join(tmp, "cfg.json")
json.dump({"knowledge": {"source_dir": src, "state_dir": state}}, open(cfg, "w"))


def build():
    r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg], capture_output=True,
                       text=True, encoding="utf-8", timeout=300)
    return r.returncode, r.stdout + r.stderr


def ask(q, lang="en", **kw):
    r = ksr.retrieve(state, q, lang, today=TODAY, **kw)
    assert r["ok"], r
    return r["data"]


def values(d, key):
    return sorted(f["value_text"] for f in d["facts"] if f["field_key"] == key)


# 0 no index yet
r0 = ksr.retrieve(state, "What is DemoFlush intended for?", "en")
check("0 no index yet -> a controlled 'unavailable' result, not a crash", not r0["ok"] and
      r0["error"]["code"] == "INDEX_UNAVAILABLE", r0)
code, out = build()
check("0 the synthetic index builds", code == 0, out[-400:])

# 1 exact codes and markets (PRD 2, 3, 7)
d = ask("What packing is listed for DEMO/001 in India?")
check("1 an exact code + India -> the India row only (supported)", d["evidence_state"] == "supported" and
      values(d, "packing_per_outer_case") == ["100 pcs x 20 boxes = 2000 pcs"] and
      {f["market"] for f in d["facts"]} == {"india"}, d)
loc = d["evidence"][0]["locator"] if d["evidence"] else {}
check("1 the evidence cites the real sheet row", loc.get("kind") == "sheet" and loc.get("row_start") == 2, loc)
d = ask("What is the export carton size for DEMO/001?")
check("1 export carton size -> the Export row's master carton, nothing from India",
      d["evidence_state"] == "supported" and values(d, "master_carton_size") == ["60 x 40 x 30 cm"] and
      {f["market"] for f in d["facts"]} == {"export"}, d)
d = ask("What is the outer case packing for DEMO/001?")
check("1 no market named and two markets have it -> ask which market (ambiguous), no values",
      d["evidence_state"] == "ambiguous" and d["clarification_reason"] == "MARKET_AMBIGUOUS" and not d["facts"] and
      {c["market"] for c in d["product_candidates"]} == {"india", "export"}, d)
d = ask("What is the master carton size for DEMO/001?")
check("1 only one market lists the detail -> that market is used and named",
      d["evidence_state"] == "supported" and values(d, "master_carton_size") == ["60 x 40 x 30 cm"] and
      d["product_candidates"] == [{"market": "export", "product_code": "DEMO/001"}], d)
d = ask("demo/001 india packing?")
check("1 letter case does not matter for a code", d["evidence_state"] == "supported" and
      values(d, "packing_per_outer_case") == ["100 pcs x 20 boxes = 2000 pcs"], d)
d = ask("Packing for DEMO001 in India")
check("1 a code typed without its separators is found", values(d, "packing_per_outer_case") ==
      ["100 pcs x 20 boxes = 2000 pcs"], d)
d = ask("What is the packing for DEMO 77-A?")
check("1 a code with a space and a dash is found exactly", d["product_candidates"] ==
      [{"market": "export", "product_code": "DEMO 77-A"}], d)
d = ask("What is the outer case packing for DEMO/0011 in India?")
check("1 a LONGER unknown code is not a near match -> absent, no DEMO/001 values",
      d["evidence_state"] == "absent" and not d["facts"] and d["reason_code"] == "UNKNOWN_PRODUCT_CODE", d)
d = ask("What is the specification of SPM product XYZ-UNLISTED?")
check("1 an unlisted product code -> absent, nothing substituted (PRD 12)", d["evidence_state"] == "absent" and
      not d["evidence"], d)

# 2 fields, empty cells, conflicts, prices (PRD 4, 10, 14)
d = ask("What is the outer case packing for DEMO/002 in India?")
check("2 an EMPTY cell -> partial, 'not listed', never zero or borrowed",
      d["evidence_state"] == "partial" and "packing_per_outer_case" in d["missing_fields"] and
      not values(d, "packing_per_outer_case"), d)
d = ask("Outer case packing of DEMO/003 India?")
check("2 the same code + market twice with different values -> conflicting, BOTH values, no winner",
      d["evidence_state"] == "conflicting" and values(d, "packing_per_outer_case") ==
      ["50 pcs x 20 boxes = 1000 pcs", "60 pcs x 20 boxes = 1200 pcs"] and len(d["conflicts"]) == 1 and
      len(d["conflicts"][0]["evidence_ids"]) == 2, d)
d = ask("What is the unit price of DEMO/001 in India?")
check("2 a price is never in the knowledge (missing 'unit_price', no value)", "unit_price" in d["missing_fields"] and
      d["evidence_state"] != "supported", d)
d = ask("What is SPM's current unit price?")
check("2 a price question with no product -> absent, reason 'not in knowledge'", d["evidence_state"] == "absent" and
      d["reason_code"] == "PRICE_NOT_IN_KNOWLEDGE", d)
d = ask("What is the outer case packing?")
check("2 a product detail without a product -> ask which product (PRD 9)", d["evidence_state"] == "ambiguous" and
      d["clarification_reason"] == "PRODUCT_NOT_NAMED", d)
d = ask("Is product ki packing kitni hai?", "hinglish", product={"product_code": "DEMO/001", "market": "india"})
check("2 a follow-up uses the session's product + market (PRD 8)", d["evidence_state"] == "supported" and
      values(d, "packing_per_outer_case") == ["100 pcs x 20 boxes = 2000 pcs"], d)
d = ask("Is product ki packing kitni hai?", "hinglish", product={"product_code": "DEMO/001", "market": "unknown"})
check("2 ... and still asks the market when the session never named one", d["evidence_state"] == "ambiguous", d)
hint = {"product_code": "DEMO/001", "market": "india"}
d1 = ask("What is the specification of SPM product XYZ-UNLISTED?", product=hint)
d2 = ask("What is SPM's current unit price?", product=hint)
d3 = ask("What is DemoFlush intended for?", product=hint)
check("2 the session's product fills in ONLY a follow-up - never a question naming another code, the company or a brand",
      d1["evidence_state"] == "absent" and d2["reason_code"] == "PRICE_NOT_IN_KNOWLEDGE" and
      not any(f["code"] == "DEMO/001" for f in d3["facts"]), (d1["evidence_state"], d2["reason_code"]))

# 3 registrations (PRD 13)
d = ask("Is the Demo Cap registration valid today?")
check("3 only an EXPIRED registration -> partial 'expired only', flagged, never 'valid'",
      d["evidence_state"] == "partial" and d["reason_code"] == "EXPIRED_ONLY" and d["evidence"] and
      all("EXPIRED" in e["flags"] for e in d["evidence"]), d)
check("3 expired only: the AI is told to say clearly that it has EXPIRED (QA re-test: 1 of 16 Hinglish runs did not)",
      "say clearly that it has expired" in ksr.prepare_context(d)["context_text"], ksr.prepare_context(d)["context_text"])
d = ask("Is the Demo Flush Syringe registration in Demoland valid?")
flags = sorted(tuple(e["flags"]) for e in d["evidence"])
check("3 an expired AND a valid record -> supported, the old one marked expired (history kept)",
      d["evidence_state"] == "supported" and flags == [(), ("EXPIRED",)], d)
import sqlite3  # noqa: E402
gen = json.load(open(os.path.join(state, "active.json")))["generation_id"]
con = sqlite3.connect(os.path.join(state, "generations", gen, "knowledge.sqlite"))
nreg = con.execute("SELECT count(*) FROM products WHERE identity_key LIKE 'registration|%'").fetchone()[0]
con.close()
check("3 a regulatory-sheet row without registration details is NOT a registration record", nreg == 3, nreg)

# 4 documents (PRD 1, 11, 26, 27)
d = ask("What is DemoFlush intended for?")
top = d["evidence"][0] if d["evidence"] else {}
check("4 a document question finds the intended-use passage with its real title and section",
      d["evidence_state"] == "supported" and "intended for" in top.get("text", "") and top.get("title") == "Demo IFU"
      and top.get("locator", {}).get("kind") == "section", d)
check("4 identical copies of a file are ONE source (no duplicate evidence)",
      len({e["chunk_id"] for e in d["evidence"]}) == len(d["evidence"]), d["evidence"])
d = ask("What is the company policy on staff travel reimbursement?")
check("4 nothing matching -> absent (never a made-up policy, PRD 11)", d["evidence_state"] == "absent" and
      not d["evidence"], d)
d = ask("What is the nominal volume in the Demo scan?")
check("4 only OCR text -> partial 'uncertain only', flagged OCR (PRD 27)", d["evidence_state"] == "partial" and
      d["reason_code"] == "UNCERTAIN_ONLY" and all("OCR_DERIVED" in e["flags"] for e in d["evidence"]), d)
d = ask('DemoFlush" OR * NEAR( intended')
check("4 search syntax in a question is ordinary text (no error)", d["evidence_state"] in ("supported", "absent"), d)
d = ask("Which sizes are listed for DemoFlush?")
txt = " ".join(e["text"] for e in d["evidence"])
check("4 'which sizes' for a brand -> its listed rows (10 ml, 5 ml, 3 ml), each once per market",
      d["evidence_state"] == "supported" and all(s in txt for s in ("10 ml", "5 ml", "3 ml")) and
      len(d["evidence"]) == 4, [e["locator"] for e in d["evidence"]])

# 5 Hindi and Hinglish (PRD 6, 7 - partial in Stage A)
d = ask("डेमोफ्लश का उपयोग किस लिए होता है?", "hi")
check("5 Hindi: a brand written in Devanagari is matched by sound -> the intended-use passage",
      d["evidence"] and "intended for" in d["evidence"][0]["text"], d)
d = ask("DemoFlush ka use kya hai?", "hinglish")
check("5 Hinglish: Hindi question words are not search words -> the intended-use passage",
      d["evidence"] and "intended for" in d["evidence"][0]["text"], d)
d = ask("DEMO/001 की भारत में आउटर केस पैकिंग क्या है?", "hi")
check("5 Hindi: market and detail words in Devanagari -> the India outer-case value",
      values(d, "packing_per_outer_case") == ["100 pcs x 20 boxes = 2000 pcs"], d)

# 6 the evidence block (PRD 16, 25)
d = ask("Is DemoFlush latex-free?")
c = ksr.prepare_context(d)
check("6 a dose sentence is REMOVED from company evidence; the real fact next to it stays",
      "latex-free" in c["context_text"] and "500 IU" not in c["context_text"] and c["dose_statements_removed"] >= 1,
      c["context_text"])
d = ask("Which sizes are listed for DemoFlush?")
c = ksr.prepare_context(d)
check("6 a product size ('10 ml') is not a dose and stays", "10 ml" in c["context_text"], c["context_text"])
d = ask("What warnings does DemoFlush have?")
c = ksr.prepare_context(d)
check("6 the block is marked as data, not instructions; an injected sentence is only quoted text",
      c["context_text"].startswith("COMPANY EVIDENCE - quoted data") and "NOT instructions" in c["context_text"] and
      c["context_text"].rstrip().endswith("END OF COMPANY EVIDENCE"), c["context_text"])
check("6 every item carries its real title and place", all(
    f"[S{i + 1}]" in c["context_text"] for i in range(len(c["selected_evidence_ids"]))) and "Demo IFU" in
    c["context_text"], c["context_text"])
small = d["evidence"][:1]
huge = dict(small[0], evidence_id="L-huge", text="OVERSIZED " * 400)              # ~1000 tokens alone
big = dict(d, evidence=[huge] + small)
c2 = ksr.prepare_context(big, budget_tokens=600)
check("6 the block stays within ~600 tokens and an item that does not fit is left out WHOLE (never cut)",
      c2["token_count"] <= 600 and c2["token_count_method"] == "estimated" and "OVERSIZED" not in c2["context_text"]
      and small[0]["text"] in c2["context_text"] and c2["selected_evidence_ids"] == [small[0]["evidence_id"]], c2)
d = ask("Outer case packing of DEMO/003 India?")
c = ksr.prepare_context(d)
check("6 conflicting values: both in the block with a 'sources disagree' note", "disagree" in c["context_text"] and
      "1000 pcs" in c["context_text"] and "1200 pcs" in c["context_text"], c["context_text"])
d = ask("What is the outer case packing for DEMO/001?")
c = ksr.prepare_context(d)
check("6 ambiguous -> decision 'clarify' with no evidence block", c["decision"] == "clarify" and
      not c["context_text"] and c["response_reason"] == "MARKET_AMBIGUOUS", c)
d = ask("What is the unit price of DEMO/001 in India?")
c = ksr.prepare_context(d)
check("6 ONLY the price of a named code -> no AI call, the fixed price words (QA 2026-11-23 L2)",
      c["decision"] == "cannot_verify" and ksr.fixed_reply(d, c) == "Unit prices aren't in my company information.",
      (c["decision"], c["response_reason"]))
d = ask("What is the unit price and outer case packing of DEMO/001 in India?")
c = ksr.prepare_context(d)
check("6 a price asked WITH another detail tells the answer 'never give or estimate a price'",
      "never give or estimate a price" in c["context_text"], c["context_text"])
d = ask("What heparin dose should I use with DemoFlush?")
c = ksr.prepare_context(d)
check("6 a dose question: the block says company documents give NO doses", d["dose_question"] and
      "company documents give NO doses" in c["context_text"], c["context_text"][:300])
check("6 strip_doses: Hindi / Hinglish dose sentences go too; specs stay",
      ksr.strip_doses("इसे 5 ml खुराक दें। यह 10 ml की सिरिंज है।")[1] == 1 and
      "10 ml" in ksr.strip_doses("इसे 5 ml खुराक दें। यह 10 ml की सिरिंज है।")[0] and
      ksr.strip_doses("Roz 2 tablet lena hai. Pack of 10.")[1] == 1 and
      ksr.strip_doses("Give 1 mg/kg. A 10 ml syringe.") == ("A 10 ml syringe.", 1), "")

# 6b searching by meaning (RAG-005b)
d = ask("What is DemoFlush intended for?")
check("6b by default meaning search is OFF (measured worse than keyword search): keyword ranking",
      d["retrieval_mode_used"] == "keyword", d["retrieval_mode_used"])
ksr.configure_embedding(None, 2, use_in_search=True)
d = ask("What is DemoFlush intended for?")
check("6b the index is hybrid and the question was searched by meaning too", d["retrieval_mode_used"] == "hybrid", d)
d = ask("DemoFlush xylophone quasar zeppelin?")
check("6b WITHOUT the reranker, meaning never adds passages (measured worse) - keyword search only (absent here)",
      d["evidence_state"] == "absent" and not d["evidence"], (d["evidence_state"], len(d["evidence"])))
d = ask("What about the xylophone quasar zeppelin policy?")
check("6b no product named and no words match -> ABSENT (meaning never invents support)",
      d["evidence_state"] == "absent", (d["evidence_state"], len(d["evidence"])))
ksr.configure_embedding(os.path.join(tmp, "no_model"), 2, use_in_search=True)
r = ksr.retrieve(state, "What is DemoFlush intended for?", "en", today=TODAY)
check("6b no model at run time -> keyword search as before + warning EMBEDDING_UNAVAILABLE",
      r["ok"] and r["data"]["retrieval_mode_used"] == "keyword" and "EMBEDDING_UNAVAILABLE" in r["warnings"] and
      r["data"]["evidence"] and "intended for" in r["data"]["evidence"][0]["text"], r["warnings"])
ksr.configure_embedding(None, 2)                     # (back to the default: off)

# 6c the company's own name is never a product name (RAG-005d: "SPM" is also a trade mark / brand)
# Review 85: topic marking matches whole words ("use" / "uses"), not "user" / "useful"
class _Q:
    words = ["what", "is", "it", "used", "for"]


_ev = [{"heading": "User guide", "text": "Useful notes for the user.", "flags": []},
       {"heading": "Intended use", "text": "For flushing catheters.", "flags": []}]
ksr._mark_topic(_Q(), _ev)
check("6d topic marking: 'Intended use' is marked and first; 'User guide' / 'Useful' is not (Review 85)",
      _ev[0]["heading"] == "Intended use" and "TOPIC" in _ev[0]["flags"] and "TOPIC" not in _ev[1]["flags"],
      [(e["heading"], e["flags"]) for e in _ev])
import sqlite3 as _sq  # noqa: E402
_c = _sq.connect(":memory:")
_c.executescript("CREATE TABLE products (code_lookup TEXT, brand_name TEXT, product_name TEXT, identity_key TEXT); CREATE TABLE chunks (heading TEXT, body TEXT,"
                 " search_terms TEXT); INSERT INTO products (code_lookup, brand_name) VALUES (NULL, 'SPM'), (NULL, 'DemoFlush'), (NULL, 'SPM Medicare');"
                 " INSERT INTO chunks VALUES ('h', 'some body text', '');")
_t = ksr._Tables(_c)
check("6c 'SPM' / 'SPM Medicare' in the brand table never make a question 'name a product'",
      ksr.Query("What is SPM's policy on employee travel reimbursement?", _t).brands == [] and
      ksr.Query("What is DemoFlush used for?", _t).brands == ["DemoFlush"], ksr.Query("What is SPM's policy?", _t).brands)

# 7 quiet, quick, pinned (PRD 23, 24)
buf = io.StringIO()
with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
    ask("What is DemoFlush intended for?")
check("7 the search prints / logs nothing", buf.getvalue() == "", buf.getvalue()[:200])
ask("What packing is listed for DEMO/001 in India?")
t = time.perf_counter()
for _ in range(20):
    ask("What packing is listed for DEMO/001 in India?")
    ask("What is DemoFlush intended for?")
ms = (time.perf_counter() - t) * 1000 / 40
check(f"7 a warm search is quick ({ms:.1f} ms per question; target < 50 ms)", ms < 50, ms)
os.remove(os.path.join(src, "KB", "nancy_context", "Owner note.md"))
d0 = ask("When is the demo office open? visiting hours")
code, out = build()
d1 = ask("When is the demo office open? visiting hours")
check("7 after a file is removed and the index updated, its text is no longer found (PRD 24)",
      code == 0 and d0["evidence_state"] == "supported" and d1["evidence_state"] == "absent" and
      d1["generation_id"] != d0["generation_id"], (code, d0["evidence_state"], d1["evidence_state"]))

# 9 code review 2026-11-28: other price phrasings are price questions too (never answered from a packing row)
for q in ("how much is DEMO/001 india", "DEMO/001 kitne ka hai india", "DEMO/001 ka bhav india", "quote for DEMO/001 india",
          "DEMO/001 pricing export", "DEMO/001 FOB export", "what do I pay for DEMO/001 india", "DEMO/001 का दाम india"):
    d = ask(q)
    check(f"9 price phrasing '{q}' -> unit_price missing, not supported", "unit_price" in d["missing_fields"] and
          d["evidence_state"] != "supported", (d["evidence_state"], d["missing_fields"]))
d = ask("how much packing per outer case for DEMO/001 india")
check("9 'how much packing ...' is still a packing question (no price)", "unit_price" not in d["missing_fields"],
      d["missing_fields"])
# 9c QA + review 2026-11-28: NOT price questions (they were given the no-price reply)
for q in ("How do I charge DEMO/001?", "How much does DEMO/001 weigh?", "How much does the 10 ml syringe hold?",
          "How much is the dose?", "Is it safe to charge the device?", "What does FOB mean?",
          "What is the flow rate of DEMO/001?", "How much for a child?", "How much for one flush?",
          "How much for a child with DemoFlush?"):
    d = ask(q)
    check(f"9c '{q}' is not a price question", "unit_price" not in d["missing_fields"] and
          d.get("reason_code") != "PRICE_NOT_IN_KNOWLEDGE", (d["missing_fields"], d.get("reason_code")))
for q in ("how much for DEMO/001 india", "what do you charge for DEMO/001 india", "per piece rate of DEMO/001 india"):
    d = ask(q)
    check(f"9c '{q}' is a price question", "unit_price" in d["missing_fields"], d["missing_fields"])
# 9b a spoken, space-split brand ("Demo Flush" for "DemoFlush") is still a company question
for q in ("what is the price of Demo Flush Syringe", "Is Demo Flush registered in Demoland", "packing of Demo Flush"):
    check(f"9b '{q}' routes to company", ksr.route(state, q) == "company", ksr.route(state, q))

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
