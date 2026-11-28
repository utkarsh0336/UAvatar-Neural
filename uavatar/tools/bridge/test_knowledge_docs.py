"""Reading the original documents (RAG-006a; docs/Listening_Rules.md "Company knowledge: reading the original
documents"). Real tiny PDF / PowerPoint / Word files made by this test - synthetic content only.
Usage: python test_knowledge_docs.py"""
import json
import os
import shutil
import sqlite3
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


try:
    import knowledge_docs as kd
except ImportError as e:                                  # (before RAG-006a the module did not exist)
    check("the original-document readers exist", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
import knowledge_store as ks  # noqa: E402
import knowledge_search as ksr  # noqa: E402
from knowledge_fixtures import make_corpus, make_docx, make_pdf, make_pptx  # noqa: E402

tmp = tempfile.mkdtemp(prefix="nancy_kbd_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
kb, _ = make_corpus(src)
D = os.path.join(kb, "files", "Originals")
T = os.path.join(kb, "nancy_context", "documents_text")
os.makedirs(D)
make_pdf(os.path.join(D, "Solo Guide.pdf"), [["Solo Guide for the DemoCart trolley."],
                                             ["The DemoCart wheels lock with the red pedal on page two."]])
make_pdf(os.path.join(D, "Text Leaflet.pdf"), [["Text Leaflet: DemoValve opens at low pressure."],
                                               ["DemoValve must be replaced every 72 hours."]])
open(os.path.join(T, "Text Leaflet.md"), "w", encoding="utf-8").write(
    "# Text Leaflet.pdf\n\nPrepared copy only sentence zebracopy.\n")
make_pdf(os.path.join(D, "Mixed Sheet.pdf"), [["Mixed Sheet: DemoPump flow settings."], []])
open(os.path.join(T, "Mixed Sheet.md"), "w", encoding="utf-8").write(
    "# Mixed Sheet.pdf\n\nThis text was read by OCR.\n\nPage 1\n\nDemoPump flow settings from the prepared copy.\n")
make_pdf(os.path.join(D, "Scan Only.pdf"), [[], []])
make_pdf(os.path.join(D, "Pump Guide Rev 1.pdf"), [["Pump Guide for the DemoPump. Date: 10/01/2022",
                                                    "The DemoPump maximum flow setting is 5 ml per hour."]])
make_pdf(os.path.join(D, "Pump Guide Rev 2.pdf"), [["Pump Guide for the DemoPump. Date: 15/06/2024",
                                                    "The DemoPump maximum flow setting is 8 ml per hour."]])
make_pdf(os.path.join(D, "Size Chart.pdf"), [
    ["DemoTube size chart for the DemoTube range.",
     "Size        Volume      Box qty",
     "Small       3 ml        100",
     "Medium      5 ml        100",
     "Large       10 ml       50"],
    ["Left column prose about DemoTube use that is long     Right column prose about storage that is long",
     "continues here with more words about the tubing set     and continues here with more words as well",
     "and ends here with a final sentence for the left side    and the right side ends here as well"]])
open(os.path.join(D, "Broken.pdf"), "wb").write(b"%PDF-1.4 this is not really a pdf")
make_pptx(os.path.join(D, "Demo Deck.pptx"), [("Welcome", ["DemoDeck overview"]),
                                              ("Sizes", ["DemoCart comes in small and large frames."])])
make_docx(os.path.join(D, "Demo Policy.docx"), [("h", "Returns"), ("p", "DemoCart returns are accepted within 30 days."),
                                                ("t", [["Item", "Window"], ["DemoCart", "30 days"]])])
make_docx(os.path.join(D, "Huge.docx"), [("p", "too big")], pad_mb=201)
cfg = os.path.join(tmp, "cfg.json")
json.dump({"knowledge": {"source_dir": src, "state_dir": state, "embedding": {"enabled": False}, "ocr": {"enabled": False}}}, open(cfg, "w"))
r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg], capture_output=True,
                   text=True, encoding="utf-8", timeout=600)
check("0 the index builds with the originals", r.returncode == 0, (r.stdout + r.stderr)[-400:])
g = ks.gen_dir(state, ks.read_active(state)["generation_id"])
con = sqlite3.connect(os.path.join(g, "knowledge.sqlite"))
q = con.execute


def where(phrase):
    return q("""SELECT l.kind, l.page_start, l.slide_number, l.section_label, s.extraction_method, d.source_format,
                       d.source_title FROM chunks c JOIN chunk_sources s ON s.chunk_rowid = c.chunk_rowid
                JOIN source_locations l ON l.location_id = s.location_id JOIN documents d ON d.document_id = l.document_id
                WHERE c.body LIKE ?""", (f"%{phrase}%",)).fetchall()


rep = json.load(open(os.path.join(g, "validation.json"), encoding="utf-8"))
skipped = {s["rel"].split("/")[-1]: s["reason"] for s in rep["skipped"]}
issues = {(i["code"], i["rel"].split("/")[-1]) for i in rep["issues"]}

# 1 PDF
w = where("wheels lock with the red pedal")
check("1 a text PDF with no prepared copy is read from the original: the passage cites its REAL page (page 2)",
      w and w[0][:2] == ("page", 2) and w[0][4] == "native" and w[0][5] == "pdf", w)
w = where("replaced every 72 hours")
z = where("zebracopy")
check("1 a text PDF WITH a prepared copy: read from the original (page 2); the copy is not indexed twice",
      w and w[0][:2] == ("page", 2) and w[0][4] == "native" and not z, (w, z))
files = q("""SELECT f.file_role FROM document_files f JOIN documents d ON d.document_id = f.document_id
             WHERE d.source_title = 'Text Leaflet.pdf' ORDER BY f.file_role""").fetchall()
check("1 the original and its prepared copy are ONE document", files == [("extracted_text",), ("original",)], files)
w = where("DemoPump flow settings from the prepared copy")
check("1 a mixed PDF (a page without text) keeps its prepared OCR text until local OCR (RAG-006b)",
      w and w[0][4] == "prepared_text", w)
check("1 a scanned PDF without a prepared copy is listed 'not read yet'", skipped.get("Scan Only.pdf") == "not_read_yet",
      skipped)
check("1 a damaged PDF is reported (ORIGINAL_UNREADABLE) and listed 'unreadable' - never silently dropped",
      ("ORIGINAL_UNREADABLE", "Broken.pdf") in issues and skipped.get("Broken.pdf") == "unreadable", (issues, skipped))

w = where("Size: Small; Volume: 3 ml; Box qty: 100")
check("1 a table in a PDF: each row keeps its column headings, cited with its real page",
      w and w[0][:2] == ("page", 1) and w[0][4] == "native", w)
heading = q("SELECT heading FROM chunks WHERE body LIKE '%Size: Large; Volume: 10 ml; Box qty: 50%'").fetchone()
check("1 ... as an EXTRA passage 'Table on page 1' - the page's own text is still there unchanged",
      heading and heading[0] == "Table on page 1" and where("DemoTube size chart for the DemoTube range"), heading)
check("1 two-column prose is NOT a table", not where("Left column prose about DemoTube use that is long:"),
      where("Left column prose"))

# 2 PowerPoint / Word
w = where("comes in small and large frames")
check("2 PowerPoint: each slide's text cites its slide number (slide 2)", w and w[0][2] == 2 and w[0][0] == "slide" and
      w[0][5] == "pptx", w)
heading = q("SELECT c.heading FROM chunks c WHERE c.body LIKE '%small and large frames%'").fetchone()
check("2 PowerPoint: the slide title is the passage heading", heading and heading[0] == "Sizes", heading)
w = where("returns are accepted within 30 days")
check("2 Word: paragraphs cite their heading's section, never a page", w and w[0][0] == "section" and
      w[0][3] == "Returns" and w[0][1] is None, w)
check("2 Word: a table row carries its header ('Item: DemoCart; Window: 30 days')",
      where("Item: DemoCart; Window: 30 days"), "")
check("2 an Office file over 200 MB unpacked is not opened (reported unreadable)",
      ("ORIGINAL_UNREADABLE", "Huge.docx") in issues, issues)
check("2 the reader never runs anything: the planted script was not run",
      not os.path.exists(os.path.join(src, "SCRIPT_WAS_RUN")), "")
con.close()

# 2b versions of one document (RAG-008b)
con2 = sqlite3.connect(os.path.join(g, "knowledge.sqlite"))
q2 = con2.execute
revs = dict(q2("SELECT source_title, revision_label FROM documents WHERE source_title LIKE 'Pump Guide%'").fetchall())
dates = dict(q2("SELECT source_title, effective_date FROM documents WHERE source_title LIKE 'Pump Guide%'").fetchall())
check("2b the revision and date are read from the file name / first page (day first)",
      revs == {"Pump Guide Rev 1.pdf": "Rev. 1", "Pump Guide Rev 2.pdf": "Rev. 2"} and
      dates.get("Pump Guide Rev 2.pdf") == "2024-06-15", (revs, dates))
con2.close()
ksr.configure_embedding(None, 2)
dv = ksr.retrieve(state, "What is the maximum flow setting of the DemoPump?", "en")["data"]
ev = dv["evidence"]
check("2b two versions found -> the NEWEST first, the older flagged OLDER_REVISION",
      len(ev) >= 2 and ev[0]["revision"] == "Rev. 2" and "OLDER_REVISION" in ev[1]["flags"] and
      "OLDER_REVISION" not in ev[0]["flags"], [(e.get("revision"), e["flags"]) for e in ev])
cb = ksr.prepare_context(dv)
check("2b the block tells the AI a newer version exists (prefer it, say if they differ) and shows the revisions",
      "a newer version of this document exists" in cb["context_text"] and "(Rev. 2)" in cb["context_text"],
      cb["context_text"][:400])
items = ksr.card_items(ev, [e["evidence_id"] for e in ev])
check("2b the card shows the revision; the plain title stays for attribution ('According to the Pump Guide')",
      items and "(Rev. 2)" in items[0]["title"] and ev[0]["title"] == "Pump Guide Rev 2", (items[:1], ev[0]["title"]))

# 3 search cites the real page
ksr.configure_embedding(None, 2)
d = ksr.retrieve(state, "How do the DemoCart wheels lock?", "en")["data"]
top = d["evidence"][0] if d["evidence"] else {}
check("3 a question finds the original PDF passage and its real page", top.get("locator", {}).get("kind") == "page" and
      top["locator"]["page_start"] == 2 and top.get("title") == "Solo Guide", (d["evidence_state"], top.get("locator")))
check("3 readers are bounded and safe on garbage (no crash)", kd.read_pdf(os.path.join(D, "Broken.pdf"))["status"] ==
      "unreadable" and kd.read_pptx(os.path.join(D, "Broken.pdf"))["status"] == "unreadable" and
      kd.read_docx(os.path.join(D, "Broken.pdf"))["status"] == "unreadable", "")

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
