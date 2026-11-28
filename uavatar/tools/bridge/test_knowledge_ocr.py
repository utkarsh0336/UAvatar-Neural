"""Reading scanned pages on this PC (RAG-006b; docs/Listening_Rules.md "Company knowledge: reading scanned pages on this
PC"). Real scanned pages are made from text images by this test (synthetic content); uses the local Tesseract.
Usage: python test_knowledge_ocr.py"""
import io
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
    import knowledge_ocr as ko
except ImportError as e:                                  # (before RAG-006b the module did not exist)
    check("the OCR module exists", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
import knowledge_store as ks  # noqa: E402
import knowledge_search as ksr  # noqa: E402
from knowledge_fixtures import make_corpus, make_pdf  # noqa: E402

TESSDATA = os.path.join(HERE, "ocr_models", "tessdata")

# 1 the confidence rule (deterministic)
check("1 sure words and sure numbers -> usable", ko.page_quality([("Store", 96), ("below", 95), ("25", 97)]) ==
      ("usable", ["OCR_DERIVED"]))
check("1 a number read with < 90 % confidence -> uncertain (PRD 27: never a definite value)",
      ko.page_quality([("Volume", 97), ("1O.5", 71), ("ml", 96)])[0] == "uncertain" and
      "OCR_LOW_CONFIDENCE" in ko.page_quality([("Volume", 97), ("1O.5", 71), ("ml", 96)])[1])
check("1 words averaging < 85 % -> uncertain even without numbers",
      ko.page_quality([("blurry", 60), ("text", 70)])[0] == "uncertain")
check("1 nothing readable -> OCR_EMPTY", "OCR_EMPTY" in ko.page_quality([])[1])
tsv = ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
       "5\t1\t1\t1\t1\t1\t0\t0\t1\t1\t95.5\tStore\n5\t1\t1\t1\t1\t2\t0\t0\t1\t1\t94\tbelow\n"
       "5\t1\t1\t1\t2\t1\t0\t0\t1\t1\t88\t25C\n")
check("1 Tesseract's word table -> lines + word confidences", ko.parse_tsv(tsv) == ("Store below\n25C", [
    ("Store", 95.5), ("below", 94.0), ("25C", 88.0)]), ko.parse_tsv(tsv))

o = ko.Ocr({"tessdata": TESSDATA, "languages": "eng+hin"}, tempfile.mkdtemp())
check("1 Tesseract with English + Hindi is installed on this PC", o.available())
if not o.available():
    print(f"\n{fails} failed")
    sys.exit(1)

# 2 real scanned pages
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import pypdf  # noqa: E402


def scan_page(lines):
    img = Image.new("RGB", (1700, 2200), "white")
    d = ImageDraw.Draw(img)
    f = ImageFont.truetype(r"C:\Windows\Fonts\arial.ttf", 48)
    for k, t in enumerate(lines):
        d.text((150, 200 + 100 * k), t, fill="black", font=f)
    b = io.BytesIO()
    img.save(b, "PDF", resolution=200)
    return pypdf.PdfReader(io.BytesIO(b.getvalue())).pages[0]


tmp = tempfile.mkdtemp(prefix="nancy_kbo_test_")
src, state = os.path.join(tmp, "src"), os.path.join(tmp, "state")
os.makedirs(src)
kb, _ = make_corpus(src)
D = os.path.join(kb, "files", "Scans")
T = os.path.join(kb, "nancy_context", "documents_text")
os.makedirs(D)
w = pypdf.PdfWriter()
w.add_page(scan_page(["DemoScan leaflet cover page."]))
w.add_page(scan_page(["DemoScan cap must be stored below 25 C.", "Keep the DemoScan box dry."]))
w.write(os.path.join(D, "Scan Leaflet.pdf"))
open(os.path.join(T, "Scan Leaflet.md"), "w", encoding="utf-8").write(
    "# Scan Leaflet.pdf\n\nThis text was read by OCR.\n\nPrepared copy sentence quokkacopy.\n")
text_pdf = os.path.join(tmp, "t.pdf")
make_pdf(text_pdf, [["Mixed Manual: the DemoMix pump has a native text first page."]])
w = pypdf.PdfWriter()
w.add_page(pypdf.PdfReader(text_pdf).pages[0])
w.add_page(scan_page(["DemoMix pump flow is set with the left dial."]))
w.write(os.path.join(D, "Mixed Manual.pdf"))
cfg = os.path.join(tmp, "cfg.json")


def build(ocr_settings, *args):
    json.dump({"knowledge": {"source_dir": src, "state_dir": state, "embedding": {"enabled": False},
                             "ocr": ocr_settings}}, open(cfg, "w"))
    r = subprocess.run([sys.executable, os.path.join(HERE, "update_knowledge.py"), "--config", cfg, *args],
                       capture_output=True, text=True, encoding="utf-8", timeout=900)
    return r.returncode, r.stdout + r.stderr


OCR = {"enabled": True, "tessdata": TESSDATA, "languages": "eng+hin", "threads": 4}
code, out = build(OCR)
check("2 the index builds with OCR", code == 0, out[-400:])
g = ks.gen_dir(state, ks.read_active(state)["generation_id"])
con = sqlite3.connect(os.path.join(g, "knowledge.sqlite"))


def where(phrase):
    return con.execute("""SELECT l.kind, l.page_start, s.extraction_method, s.quality, s.quality_flags_json
                          FROM chunks c JOIN chunk_sources s ON s.chunk_rowid = c.chunk_rowid
                          JOIN source_locations l ON l.location_id = s.location_id WHERE c.body LIKE ?""",
                       (f"%{phrase}%",)).fetchall()


wq = where("stored below 25")
check("2 a scanned PDF is read on this PC: the passage cites its REAL page (2), method ocr, flagged OCR",
      wq and wq[0][:3] == ("page", 2, "ocr") and "OCR_DERIVED" in wq[0][4], wq)
check("2 clear printed text with sure numbers counts as readable (usable)", wq and wq[0][3] == "usable", wq)
check("2 its prepared Markdown copy is not indexed twice", not where("quokkacopy"), where("quokkacopy"))
w1, w2 = where("native text first page"), where("set with the left dial")
check("2 a mixed PDF: the text page stays native (page 1), the scanned page is OCR-read (page 2)",
      w1 and w1[0][:3] == ("page", 1, "native") and w2 and w2[0][:3] == ("page", 2, "ocr"), (w1, w2))
con.close()
cache = os.listdir(os.path.join(state, "ocr"))
check("2 OCR results are cached on this PC per file content", len(cache) == 2, cache)
stamp = {c: os.path.getmtime(os.path.join(state, "ocr", c)) for c in cache}
code2, out2 = build(OCR, "--rebuild")
check("2 a rebuild reuses the cache (no file is read by OCR again)", code2 == 0 and all(
    os.path.getmtime(os.path.join(state, "ocr", c)) == t for c, t in stamp.items()), out2[-300:])
d = ksr.retrieve(state, "How should the DemoScan cap be stored?", "en")["data"]
top = d["evidence"][0] if d["evidence"] else {}
check("2 search finds the OCR page with its real page; the block says it was read by OCR",
      top.get("locator", {}).get("page_start") == 2 and "read by OCR" in ksr.prepare_context(d)["context_text"],
      (d["evidence_state"], top.get("locator")))

# 3 no Tesseract, no failure
code3, out3 = build(dict(OCR, tesseract=os.path.join(tmp, "no_tesseract.exe")), "--rebuild")
check("3 no Tesseract -> the update still works, says OCR_UNAVAILABLE, scanned PDFs keep their prepared text",
      code3 == 0 and "OCR_UNAVAILABLE" in out3, out3[-300:])

shutil.rmtree(tmp, ignore_errors=True)
print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
