"""Readers for original company documents (RAG-006a, decisions E2 / E4) - rules: docs/Listening_Rules.md "Company
knowledge: reading the original documents". Documents are DATA: nothing is run, no link is followed.

    read_pdf(path)  -> {"status": "text"|"mixed"|"scanned"|"unreadable", "pages": [(page_no, text)]}
    read_pptx(path) -> {"status": "text"|"empty"|"unreadable", "slides": [(slide_no, title, text)]}
    read_docx(path) -> {"status": "text"|"empty"|"unreadable", "sections": [(heading, text)]}"""
import logging
import re
import xml.etree.ElementTree as ET
import zipfile

MAX_PAGES = 2000
MAX_UNPACKED = 200 * 1024 * 1024          # Office files: at most 200 MB unpacked (zip-bomb guard)
MIN_PAGE_CHARS = 10                       # a page with less text than this has no text layer (a scan; a short real page has more)
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _clean(text):
    lines = [" ".join(x.split()) for x in (text or "").replace("\r", "\n").split("\n")]
    return "\n".join(x for x in lines if x)


# ---------------------------------------------------------------- PDF
def read_pdf(path):
    try:
        import pypdf
        logging.getLogger("pypdf").setLevel(logging.ERROR)
        r = pypdf.PdfReader(path, strict=False)
        if r.is_encrypted:
            try:
                if not r.decrypt(""):
                    return {"status": "unreadable", "pages": []}
            except Exception:  # noqa: BLE001
                return {"status": "unreadable", "pages": []}
        n = len(r.pages)
        if n == 0 or n > MAX_PAGES:
            return {"status": "unreadable", "pages": []}
        pages, tables = [], []
        for i in range(n):
            try:
                text = _clean(r.pages[i].extract_text() or "")
            except Exception:  # noqa: BLE001 - one broken page: no text for it
                text = ""
            pages.append((i + 1, text))
            if len(text) >= MIN_PAGE_CHARS:            # RAG-008a: tables on text pages (never on scans)
                try:
                    for rows in find_tables(r.pages[i].extract_text(extraction_mode="layout") or ""):
                        tables.append((i + 1, rows))
                except Exception:  # noqa: BLE001 - layout mode failed on this page: no table, text unchanged
                    pass
    except Exception:  # noqa: BLE001 - damaged / not a PDF
        return {"status": "unreadable", "pages": [], "tables": []}
    good = sum(1 for _, t in pages if len(t) >= MIN_PAGE_CHARS)
    status = "text" if good == len(pages) else "scanned" if good == 0 else "mixed"
    return {"status": status, "pages": pages, "tables": tables}


TABLE_MIN_ROWS = 3                       # heading row + at least 2 rows (rules: "Company knowledge: tables inside PDFs")
TABLE_MAX_CELL = 40
TABLE_ALIGN = 3


def _cells(line):
    """[(start column, text)] of a layout line, split at gaps of 3+ spaces."""
    out = []
    for m in re.finditer(r"\S+(?: {1,2}\S+)*", line):
        out.append((m.start(), m.group(0)))
    return out


def find_tables(layout):
    """-> [rows as "Heading: value; ..." strings] for each real table in a page's layout text (strict rules)."""
    lines = [ln.rstrip() for ln in layout.splitlines()]
    found, i = [], 0
    while i < len(lines):
        head = _cells(lines[i])
        if len(head) < 2 or any(len(t) > TABLE_MAX_CELL for _, t in head):
            i += 1
            continue
        block, j = [head], i + 1
        while j < len(lines):
            c = _cells(lines[j])
            if len(c) != len(head) or any(len(t) > TABLE_MAX_CELL for _, t in c) or \
                    any(abs(a[0] - b[0]) > TABLE_ALIGN for a, b in zip(c, head)):
                break
            block.append(c)
            j += 1
        body = block[1:]
        if len(block) >= TABLE_MIN_ROWS and sum(1 for row in body if any(re.search(r"\d", t) for _, t in row)) * 2 >= \
                len(body):
            heads = [t for _, t in head]
            found.append(["; ".join(f"{h}: {t}" for h, (_, t) in zip(heads, row)) for row in body])
            i = j
        else:
            i += 1
    return found


# ---------------------------------------------------------------- Office (standard library)
def _open_zip(path):
    z = zipfile.ZipFile(path)
    if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
        z.close()
        raise ValueError("too large unpacked")
    return z


def _rels(z, part):
    folder, name = part.rsplit("/", 1)
    p = f"{folder}/_rels/{name}.rels"
    if p not in z.namelist():
        return {}
    return {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read(p)).iter(PKG_REL + "Relationship")}


def read_pptx(path):
    try:
        z = _open_zip(path)
        with z:
            pres = ET.fromstring(z.read("ppt/presentation.xml"))
            rels = _rels(z, "ppt/presentation.xml")
            order = [rels.get(s.get(R + "id")) for s in pres.iter(P + "sldId")]
            slides = []
            for n, target in enumerate(order, 1):
                if not target:
                    continue
                t = target.lstrip("/")
                part = t if t.startswith("ppt/") else "ppt/" + t.replace("../", "")
                root = ET.fromstring(z.read(part))
                title, lines = "", []
                for sp in root.iter(P + "sp"):
                    ph = sp.find(f".//{P}nvPr/{P}ph")
                    paras = []
                    for para in sp.iter(A + "p"):
                        t = "".join(x.text or "" for x in para.iter(A + "t")).strip()
                        if t:
                            paras.append(t)
                    if ph is not None and ph.get("type") in ("title", "ctrTitle") and paras and not title:
                        title = " ".join(paras)[:200]
                    else:
                        lines += paras
                slides.append((n, title, _clean("\n".join(lines))))
    except Exception:  # noqa: BLE001 - damaged / not a pptx
        return {"status": "unreadable", "slides": []}
    return {"status": "text" if any(t or ti for _, ti, t in slides) else "empty", "slides": slides}


def read_docx(path):
    try:
        z = _open_zip(path)
        with z:
            root = ET.fromstring(z.read("word/document.xml"))
    except Exception:  # noqa: BLE001
        return {"status": "unreadable", "sections": []}
    body = root.find(W + "body")
    sections, heading, buf = [], "", []

    def flush():
        nonlocal buf
        text = _clean("\n".join(buf))
        if text or heading:
            if text:
                sections.append((heading, text))
        buf = []

    for el in list(body) if body is not None else []:
        if el.tag == W + "p":
            style = el.find(f"{W}pPr/{W}pStyle")
            text = "".join(t.text or "" for t in el.iter(W + "t")).strip()
            if style is not None and re.match(r"(?i)heading|title", style.get(W + "val") or "") and text:
                flush()
                heading = text[:200]
            elif text:
                buf.append(text)
        elif el.tag == W + "tbl":
            rows = []
            for tr in el.iter(W + "tr"):
                cells = [" ".join("".join(t.text or "" for t in tc.iter(W + "t")).split()) for tc in tr.iter(W + "tc")]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:                                 # each row with its header: "Size: 10 ml; Volume: 5 ml"
                head = rows[0].split(" | ")
                lines = [rows[0]] if len(rows) == 1 else [
                    "; ".join(f"{h}: {v}" if h else v for h, v in zip(head + [""] * 99, r.split(" | ")) if v)
                    for r in rows[1:]]
                buf.append("\n".join(lines))
    flush()
    return {"status": "text" if sections else "empty", "sections": sections}


# ---------------------------------------------------------------- revisions (RAG-008b)
REV = re.compile(r"\b(rev(?:ision)?|version|ver|issue)\.?\s*(?:no\.?)?\s*[:#-]?\s*([0-9]{1,3}(?:\.[0-9]{1,2})?|[A-Z])\b",
                 re.I)
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                      "dec"], 1)}
DATE = re.compile(r"\b(\d{1,2})[./-](\d{1,2})[./-]((?:19|20)\d{2})\b|\b((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})\b|"
                  r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ ,.-]+((?:19|20)\d{2})\b", re.I)


def revision_of(title, first_text):
    """-> (label like "Rev. 03" or None, ISO date or None) from the file name / first page - never guessed."""
    label = None
    for src in (title or "", first_text or ""):
        m = REV.search(src)
        if m:
            word = {"rev": "Rev.", "revision": "Rev.", "version": "Version", "ver": "Version",
                    "issue": "Issue"}[m.group(1).lower()]
            label = f"{word} {m.group(2)}"
            break
    date = None
    for m in DATE.finditer(first_text or ""):
        try:
            if m.group(3):
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))     # day first (India)
            elif m.group(4):
                y, mo, d = int(m.group(4)), int(m.group(5)), int(m.group(6))
            else:
                y, mo, d = int(m.group(8)), MONTHS[m.group(7).lower()[:3]], 1
            if 1 <= mo <= 12 and 1 <= d <= 31:
                date = f"{y:04d}-{mo:02d}-{d:02d}"
                break
        except (ValueError, KeyError):
            continue
    return label, date


def revision_rank(label):
    """A sortable number for a revision label (higher = newer); None when there is none."""
    if not label:
        return None
    v = label.split()[-1]
    try:
        return float(v)
    except ValueError:
        return float(ord(v.upper()) - 64) if len(v) == 1 and v.isalpha() else None


def family_key(title):
    """The document's name without revision / version / date / copy marks (versions of one document share it)."""
    t = re.sub(r"\.(pdf|pptx|docx|xlsx|md|txt)$", "", (title or "").lower())
    t = re.sub(r"\(\d+\)|\s-\s*copy", " ", t)               # "name (1)", "name - Copy"
    t = REV.sub(" ", t)
    t = DATE.sub(" ", t)
    t = re.sub(r"\b(v\d+(?:\.\d+)?|r\d+|copy|final|new|old|updated|latest|\(\d+\)|(?:19|20)\d{2})\b", " ", t)
    return " ".join(re.findall(r"[a-z0-9]+", t))
