"""Company knowledge import (RAG-003b, Stage A): reads the owner's source folder LOCALLY and fills one staged generation
(knowledge_store.Builder). Rules: docs/Listening_Rules.md "Company knowledge: the update command".

Stage A reads Markdown / text and Excel workbooks (standard-library OOXML reader - formulas and macros are never run).
A Markdown file whose first line names a PDF / PowerPoint / Word file is the prepared text of THAT original: one
document. Originals without such text, images, scripts and unsupported files are listed as skipped (never opened as
knowledge, never executed). Document text is data - nothing in it is followed as an instruction."""
import os
import re
import xml.etree.ElementTree as ET
import zipfile

import knowledge_docs as kd
import knowledge_store as ks

TEXT = {".md", ".txt"}
WORKBOOK = {".xlsx"}
LATER = {".pdf", ".docx", ".pptx"}                         # originals: read by knowledge_docs (RAG-006a)
IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff", ".svg", ".heic"}
RISKY = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".py", ".sh", ".xlsm", ".xltm", ".docm", ".dotm", ".pptm",
         ".potm", ".dll", ".jar", ".msi", ".lnk", ".hta", ".scr", ".com", ".vba", ".wsf"}
CHUNK_CHARS = 900                                          # a passage: about 150-250 tokens, never cut mid-paragraph
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
MARKER = re.compile(r"^\s*(?:#+\s*)?(page|slide)\s+(\d{1,4})\b\s*[:.\-]?\s*(.*)$", re.I)
DEVA = re.compile(r"[ऀ-ॿ]")
SKIP_COLUMNS = re.compile(r"link|url|file|views|upload date|embed|visibility|format", re.I)

# workbook column -> (field key, label) - box, outer case and carton stay separate (DB_Design_RAG section 7)
FIELDS = {
    "packing per outer case": "packing_per_outer_case", "packaging per outer case": "packing_per_outer_case",
    "packing type": "packing_type", "master carton size": "master_carton_size",
    "moq silver": "moq_silver", "moq gold": "moq_gold", "moq platinum": "moq_platinum",
    "qty 20ft": "qty_20ft_container", "qty 40ft hq": "qty_40ft_hq_container",
    "production capacity": "production_capacity", "product description": "product_description",
    "registration/certificate no.": "registration_number", "registration holder/importer": "registration_holder",
    "device class": "device_class", "document type": "document_type", "country": "country",
    "validity status": "validity_status", "issue date": "issue_date", "expiry date": "expiry_date",
    "trade mark": "trade_mark", "status": "status", "action / legal status": "legal_status",
    "application number": "application_number", "class": "trade_mark_class",
}


REG_DETAIL = ("Registration/Certificate No.", "Document Type", "Validity Status", "Issue Date", "Expiry Date")


class IngestError(Exception):
    """A file that should be read could not be: the build fails and the old index stays active."""


# ---------------------------------------------------------------- scanning the source folder
def scan(source_dir, exclude=("README.md",)):
    """-> (files to read: [dict], skipped: [{rel, reason}], originals by lower-case base name: {name: [dict]}).
    Paths must stay inside the source folder (links / junctions leading out are skipped)."""
    root = os.path.realpath(source_dir)
    files, skipped, originals = [], [], {}
    for dp, dns, fns in os.walk(root, followlinks=False):
        dns[:] = sorted(d for d in dns if not os.path.islink(os.path.join(dp, d)))
        for fn in sorted(fns):
            full = os.path.join(dp, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            real = os.path.realpath(full)
            if os.path.islink(full) or not (real == root or real.startswith(root + os.sep)):
                skipped.append({"rel": rel, "reason": "outside_source_folder"})
                continue
            ext = os.path.splitext(fn)[1].lower()
            if fn.startswith("_") or fn.startswith("~$") or fn in exclude:
                skipped.append({"rel": rel, "reason": "excluded"})
                continue
            if ext in RISKY:
                skipped.append({"rel": rel, "reason": "script_or_macro"})   # never opened, never run
                continue
            st = os.stat(full)
            info = {"rel": rel, "abs": full, "ext": ext, "size": st.st_size, "mtime": st.st_mtime,
                    "sha": ks.sha256_file(full)}
            if ext in TEXT or ext in WORKBOOK:
                files.append(info)
            elif ext in LATER:
                originals.setdefault(fn.lower(), []).append(info)
            elif ext in IMAGE:
                skipped.append({"rel": rel, "reason": "image"})
            else:
                skipped.append({"rel": rel, "reason": "unsupported"})
    return files, skipped, originals


# ---------------------------------------------------------------- workbooks (standard library, no formulas)
def read_xlsx(path):
    """-> (sheet name, header [str], [(row number, {header: value})]) of the FIRST sheet; raises IngestError."""
    try:
        z = zipfile.ZipFile(path)
        names = set(z.namelist())
        if any(n.endswith("vbaProject.bin") for n in names):
            raise IngestError("MACRO_WORKBOOK")
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheets = wb.findall("m:sheets/m:sheet", NS)
        sheet_name = sheets[0].get("name") if sheets else "Sheet1"
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    except IngestError:
        raise
    except Exception as e:  # noqa: BLE001 - corrupt / not a workbook
        raise IngestError("UNREADABLE_WORKBOOK") from e
    rows = []
    for r in root.findall("m:sheetData/m:row", NS):
        cells = {}
        for c in r.findall("m:c", NS):
            col = re.match(r"[A-Z]+", c.get("r") or "A").group()
            v = c.find("m:v", NS)
            if c.get("t") == "s" and v is not None:
                cells[col] = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                cells[col] = "".join(t.text or "" for t in c.iter("{%s}t" % NS["m"]))
            elif v is not None and v.text is not None:
                cells[col] = v.text                       # a cached value; a formula is never evaluated
        rows.append((int(r.get("r")), cells))
    if not rows:
        return sheet_name, [], []
    hdr_n, hdr = rows[0]
    cols = [(k, (v or "").strip()) for k, v in sorted(hdr.items(), key=lambda kv: (len(kv[0]), kv[0])) if (v or "").strip()]
    header = [h for _, h in cols]
    out = []
    for n, cells in rows[1:]:
        d = {h: (cells.get(k) or "").strip() for k, h in cols}
        if any(d.values()):
            out.append((n, d))
    return sheet_name, header, out


def iso_date(text):
    """'2022-01-01', '01/01/2022', '1-Jan-2022', '1 January 2022' -> ISO date; anything else -> None (kept as text)."""
    t = (text or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", t)
        if m:
            d, mo, y = map(int, m.groups())
        else:
            months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
            m = re.fullmatch(r"(\d{1,2})[\s\-]([A-Za-z]{3})[A-Za-z]*[\s\-,]+(\d{4})", t)
            if not m or m.group(2).lower() not in months:
                return None
            d, mo, y = int(m.group(1)), months.index(m.group(2).lower()) + 1, int(m.group(3))
    import datetime
    try:
        return datetime.date(y, mo, d).isoformat()
    except ValueError:
        return None


def code_lookup(code):
    return " ".join((code or "").split())                 # whitespace only - punctuation and case are kept


def code_terms(code):
    """Search terms for a code: as written, without separators, and in parts ('FG/U1/J/1DBB' -> 'FGU1J1DBB' 'FG U1 J 1DBB')."""
    c = code_lookup(code)
    parts = [p for p in re.split(r"[^\w]+", c) if p]
    return " ".join([c, "".join(parts), " ".join(parts)])


def lang_of(text):
    if DEVA.search(text):
        return "mixed" if re.search(r"[A-Za-z]{4,}", text) else "hi"
    return "en"


# ---------------------------------------------------------------- import
class Import:
    def __init__(self, builder, files, skipped, originals, ocr=None):
        self.ocr = ocr
        self.b, self.files, self.skipped, self.originals = builder, files, skipped, originals
        self.issues = []
        self.used_originals = set()
        self.native = {}                     # sha -> document indexed from its ORIGINAL file (RAG-006a)
        self.unreadable = set()

    def run(self):
        books = [f for f in self.files if f["ext"] in WORKBOOK]
        texts = [f for f in self.files if f["ext"] in TEXT]
        book_docs = {}
        for f in books:
            book_docs[f["rel"]] = self.workbook(f)
        for name in sorted(self.originals):            # RAG-006a: originals with readable text come first
            for info in self.originals[name]:
                if info["sha"] not in self.native and info["rel"] not in self.used_originals:
                    self.original(info)
        for f in texts:
            base = os.path.splitext(os.path.basename(f["rel"]))[0].lower()
            target = self.board_copy_of(base, books)
            if target:                                  # a board Markdown copy of a workbook: not extra evidence
                self.b.file(book_docs[target["rel"]], f["rel"], "extracted_text", f["sha"], f["size"])
                continue
            self.text(f)
        for name, infos in self.originals.items():
            for i in infos:
                if i["rel"] not in self.used_originals:
                    self.skipped.append({"rel": i["rel"], "reason": "unreadable" if i["rel"] in self.unreadable
                                         else "not_read_yet"})
        return self.issues

    # -- original PDF / PowerPoint / Word files (RAG-006a)
    def original(self, info):
        ext = info["ext"]
        page_q = {}                              # page -> (quality, flags, method) for OCR-read pages
        if ext == ".pdf":
            r = kd.read_pdf(info["abs"])
            units, ok = [(n, "", t, "page") for n, t in r["pages"]], r["status"] == "text"
            tables = r.get("tables") or []
            if r["status"] in ("mixed", "scanned") and self.ocr is not None:      # RAG-006b: local OCR
                need = [n for n, t in r["pages"] if len(t) < kd.MIN_PAGE_CHARS]
                res = self.ocr.read_pages(info["abs"], info["sha"], need)
                for p in res.get("_failed", []):
                    self.issues.append({"code": "OCR_PAGE_FAILED", "rel": info["rel"], "page": p})
                units = []
                for n, t in r["pages"]:
                    if n in res:
                        t = res[n]["text"]
                        page_q[n] = (res[n]["quality"], res[n]["flags"], "ocr")
                    units.append((n, "", t, "page"))
                ok = any(t.strip() for _, _, t, _ in units)
            # RAG-008a: each table found on a text page is an EXTRA passage (rows with their headings), same page
            units += [(n, f"Table on page {n}", "\n".join(rows), "page") for n, rows in tables
                      if n not in page_q]
        elif ext == ".pptx":
            r = kd.read_pptx(info["abs"])
            units, ok = [(n, ti, t, "slide") for n, ti, t in r["slides"]], r["status"] == "text"
        else:
            r = kd.read_docx(info["abs"])
            units, ok = [(None, h, t, "section") for h, t in r["sections"]], r["status"] == "text"
        if r["status"] == "unreadable":
            self.issues.append({"code": "ORIGINAL_UNREADABLE", "rel": info["rel"]})
            self.unreadable.add(info["rel"])
            return
        if not ok:
            return                              # scanned / mixed / empty: prepared copy (or local OCR, RAG-006b)
        same = [i for v in self.originals.values() for i in v if i["sha"] == info["sha"]]
        partial = any(q == "uncertain" for q, _, _ in page_q.values())
        first = "\n".join(t for _, _, t, _ in units[:2])[:3000]
        rev, rev_date = kd.revision_of(os.path.splitext(os.path.basename(info["rel"]))[0], first)   # RAG-008b
        doc = self.b.document(os.path.basename(info["rel"]), ext[1:], info["sha"], status="partial" if partial else "ok",
                              revision=rev, effective=rev_date)
        for k, i in enumerate(sorted(same, key=lambda x: x["rel"] != info["rel"])):
            self.b.file(doc, i["rel"], "original" if k == 0 else "duplicate", i["sha"], i["size"])
            self.used_originals.add(i["rel"])
        self.native[info["sha"]] = doc
        order = 0
        for n, heading, text, kind in units:
            if not text.strip():
                continue
            if kind == "page":
                loc = self.b.location(doc, "page", page_start=n, page_end=n)
            elif kind == "slide":
                loc = self.b.location(doc, "slide", slide_number=n)
            elif heading:
                loc = self.b.location(doc, "section", section_label=heading[:200])
            else:
                loc = self.b.location(doc, "document")
            buf = []
            for line in text.split("\n") + [None]:  # passages never cross a page / slide / section
                if line is None or (buf and sum(len(x) + 1 for x in buf) + len(line) > CHUNK_CHARS):
                    body = "\n".join(buf).strip()
                    if body:
                        cid = self.b.chunk(heading[:200], body, "", lang_of(body), context=f"{doc}|{kind}|{n}|{order}")
                        q, flags, method = page_q.get(n, ("usable", [], "native")) if kind == "page" else \
                            ("usable", [], "native")
                        self.b.chunk_source(cid, loc, order, method, q, flags)
                        order += 1
                    buf = []
                if line:
                    buf.append(line)

    @staticmethod
    def board_copy_of(base, books):
        if not base.startswith("spm_"):
            return None
        key = base[4:].replace("products_", "").replace("_", " ").strip()
        hits = [b for b in books if key and key in os.path.basename(b["rel"]).lower()]
        return hits[0] if len(hits) == 1 else None

    # -- Markdown / text
    def text(self, f):
        self._rel = f["rel"]
        raw = open(f["abs"], encoding="utf-8-sig", errors="replace").read()
        lines = raw.splitlines()
        first = lines[0].strip() if lines else ""
        m = re.match(r"#\s+(.+\.(pdf|pptx|docx))\s*$", first, re.I)
        ocr = bool(re.search(r"\bOCR\b", raw[:800], re.I))
        doc = None
        if m:
            name = os.path.basename(m.group(1).strip()).lower()
            infos = self.originals.get(name)
            if infos:
                same = [i for i in infos if i["sha"] == infos[0]["sha"]]
                row = self.b.x("SELECT document_id FROM document_files WHERE relative_path=?", (infos[0]["rel"],)).fetchone()
                if row:
                    doc = row[0]
                else:
                    fmt = os.path.splitext(name)[1][1:]
                    doc = self.b.document(os.path.basename(infos[0]["rel"]), fmt, infos[0]["sha"],
                                          status="partial" if ocr else "ok")
                    for k, i in enumerate(same):
                        self.b.file(doc, i["rel"], "original" if k == 0 else "duplicate", i["sha"], i["size"])
                    for i in infos[len(same):]:          # same name, different bytes: separate originals, not used here
                        self.issues.append({"code": "SAME_NAME_DIFFERENT_FILE", "rel": i["rel"]})
                    # identical bytes under OTHER names are copies too
                    for others in self.originals.values():
                        for i in others:
                            if i["sha"] == infos[0]["sha"] and i["rel"] not in {s["rel"] for s in same}:
                                self.b.file(doc, i["rel"], "duplicate", i["sha"], i["size"])
                                self.used_originals.add(i["rel"])
                self.used_originals.update(i["rel"] for i in same)
                self.b.file(doc, f["rel"], "extracted_text", f["sha"], f["size"])
                if doc in self.native.values():
                    return                          # read from its original (real pages) - the copy is not indexed
            else:
                self.issues.append({"code": "ORIGINAL_NOT_FOUND", "rel": f["rel"]})
        if doc is None:                                 # a standalone Markdown / text document
            dup = self.b.x("SELECT document_id FROM documents WHERE source_sha256=?", (f["sha"],)).fetchone()
            if dup:
                self.b.file(dup[0], f["rel"], "duplicate", f["sha"], f["size"])
                return
            title = first.lstrip("#").strip() or os.path.basename(f["rel"])
            doc = self.b.document(title[:200], f["ext"][1:], f["sha"])
            self.b.file(doc, f["rel"], "original", f["sha"], f["size"])
        self.passages(doc, lines[1:] if m else lines, ocr)

    def passages(self, doc, lines, ocr):
        heading, page, slide = "", None, None
        buf, order = [], 0
        method, quality, flags = "prepared_text", ("uncertain" if ocr else "usable"), (["OCR_DERIVED"] if ocr else [])

        def flush():
            nonlocal buf, order
            body = "\n".join(buf).strip()
            buf = []
            if not body:
                return
            if page is not None:
                loc = self.b.location(doc, "page", page_start=page, page_end=page)
            elif slide is not None:
                loc = self.b.location(doc, "slide", slide_number=slide)
            elif heading:
                loc = self.b.location(doc, "section", section_label=heading[:200])
            else:
                loc = self.b.location(doc, "document")
            cid = self.b.chunk(heading[:200], body, "", lang_of(body), context=doc)
            self.b.chunk_source(cid, loc, order, method, quality, flags)
            order += 1

        for para in re.split(r"\n\s*\n", "\n".join(lines)):
            p = para.strip()
            if not p:
                continue
            mk = MARKER.match(p.splitlines()[0])
            if mk and len(p.splitlines()) == 1 and len(p) < 160:
                flush()
                n = int(mk.group(2))
                if n < 1:                               # "Page 0" (real corpus): not a real page - never cited
                    self.issues.append({"code": "INVALID_PAGE_MARKER", "rel": self._rel})
                    page = slide = None
                    continue
                page, slide = (n, None) if mk.group(1).lower() == "page" else (None, n)
                if mk.group(3).strip():
                    heading = mk.group(3).strip()
                continue
            if p.startswith("#"):
                flush()
                heading = p.splitlines()[0].lstrip("#").strip()
                rest = "\n".join(p.splitlines()[1:]).strip()
                if rest:
                    buf.append(rest)
                continue
            if buf and sum(len(x) for x in buf) + len(p) > CHUNK_CHARS:
                flush()
            buf.append(p)
        flush()

    # -- workbooks
    def workbook(self, f):
        sheet, header, rows = read_xlsx(f["abs"])         # IngestError -> the build fails (old index kept)
        name = os.path.basename(f["rel"])
        low = name.lower()
        doc = self.b.document(name, "xlsx", f["sha"])
        self.b.file(doc, f["rel"], "original", f["sha"], f["size"])
        hset = {h.lower() for h in header}
        if "product code" in hset:
            kind = "price"
            market = "india" if "india" in low else "export" if "export" in low else \
                "other" if ("pharmacy" in low or "range" in low) else "unknown"
            qualifier = "Pharmacy Range" if market == "other" else None
        elif "validity status" in hset or "registration/certificate no." in hset:
            kind, market, qualifier = "registration", None, None
        elif "trade mark" in hset:
            kind, market, qualifier = "trademark", "unknown", None
        else:
            kind, market, qualifier = "rows", None, None
        for n, d in rows:
            kept = [(h, v) for h, v in d.items() if v and not SKIP_COLUMNS.search(h)]
            if not kept:
                continue
            body = "\n".join(f"{h}: {v}" for h, v in kept)
            loc = self.b.location(doc, "sheet", sheet_name=sheet, row_start=n, row_end=n)
            terms, heading, pid = "", "", None
            if kind == "price" and d.get("Product Code"):
                code = d["Product Code"]
                brand = d.get("Brand name") or None
                pname = d.get("Product name") or d.get("Product (item)") or code
                heading = f"{brand or pname} {code_lookup(code)}"
                mkw = {"india": "India", "export": "Export", "other": "Pharmacy Range"}.get(market, "")
                terms = f"{code_terms(code)} {mkw}"
                pid = self.b.product(f"{code_lookup(code)}|{market}|{kind}", pname, code, code_lookup(code), brand,
                                     None, market)
                for a in {brand, pname, d.get("Product (item)")} - {None, ""}:
                    self.b.alias(pid, a, a.lower(), "en")
            elif kind == "registration" and not any(d.get(h) for h in REG_DETAIL):
                heading = d.get("Item") or d.get("Product") or ""      # a plain row (no registration detail)
            elif kind == "registration":
                pname = d.get("Product") or d.get("Item") or "registration"
                country = d.get("Country") or ""
                heading = f"{pname} - {d.get('Document Type') or 'record'} - {country}".strip(" -")
                pid = self.b.product(f"registration|{pname}|{country}|{sheet}|{n}", pname,
                                     market="india" if country.lower() == "india" else "other")
            elif kind == "trademark":
                mark = d.get("Trade Mark") or "trade mark"
                heading = f"Trade mark {mark}"
                pid = self.b.product(f"trademark|{mark}|{d.get('Class', '')}|{d.get('Application Number', '')}|{n}",
                                     mark, brand=mark, market="unknown")
            cid = self.b.chunk(heading, body, terms, lang_of(body), context=f"{doc}|{n}")
            self.b.chunk_source(cid, loc, 0, "native", "usable")
            if pid:
                self.b.chunk_product(cid, pid, "specific")
                eff = iso_date(d.get("Issue Date", "")) if kind == "registration" else None
                exp = iso_date(d.get("Expiry Date", "")) if kind == "registration" else None
                for h, v in kept:
                    key = FIELDS.get(h.lower())
                    if key and key not in ("trade_mark",):
                        self.b.fact(pid, cid, loc, key, h, v, qualifier=qualifier, effective=eff, expiry=exp)
        return doc


def build(builder, files, skipped, originals, ocr=None):
    """Fill one staged generation. -> issues (list). Raises IngestError when a file that must be read cannot be.
    ocr: a knowledge_ocr.Ocr (scanned pages read on this PC, RAG-006b) or None."""
    return Import(builder, files, skipped, originals, ocr).run()
