"""Local OCR of scanned PDF pages (RAG-006b, decision E3) - rules: docs/Listening_Rules.md "Company knowledge: reading
scanned pages on this PC". pypdfium2 renders a page, Tesseract 5 (eng+hin) reads it with word confidences. Update
time only; nothing leaves the PC; results cached per file content under <state>/ocr/.

    Ocr(settings, cache_dir).read_pages(pdf_path, file_sha, page_numbers)  -> {page_no: {"text", "quality", "flags"}}"""
import concurrent.futures
import hashlib
import json
import os
import subprocess
import tempfile

DEFAULT_EXE = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
DPI = 300
PAGE_TIMEOUT = 60
MEAN_OK = 85.0                       # average word confidence for a "usable" page
DIGIT_OK = 90.0                      # every word with a digit at least this sure


def page_quality(words):
    """words: [(text, confidence 0-100)] -> ("usable" | "uncertain", flags). Numbers are never trusted when unsure."""
    real = [(w, c) for w, c in words if w.strip() and c >= 0]
    if not real:
        return "uncertain", ["OCR_DERIVED", "OCR_EMPTY"]
    mean = sum(c for _, c in real) / len(real)
    unsure_digit = any(any(ch.isdigit() for ch in w) and c < DIGIT_OK for w, c in real)
    if mean >= MEAN_OK and not unsure_digit:
        return "usable", ["OCR_DERIVED"]
    return "uncertain", ["OCR_DERIVED", "OCR_LOW_CONFIDENCE"]


def parse_tsv(tsv):
    """Tesseract TSV -> (page text with line breaks, [(word, confidence)])."""
    lines, words, cur = [], [], None
    for row in tsv.splitlines()[1:]:
        f = row.split("\t")
        if len(f) < 12 or f[0] != "5":
            continue
        key = (f[2], f[3], f[4])                      # block, paragraph, line
        text = f[11].strip()
        try:
            conf = float(f[10])
        except ValueError:
            conf = -1.0
        if not text:
            continue
        if key != cur:
            lines.append([])
            cur = key
        lines[-1].append(text)
        words.append((text, conf))
    return "\n".join(" ".join(x) for x in lines), words


class Ocr:
    def __init__(self, settings, cache_dir):
        self.exe = settings.get("tesseract") or DEFAULT_EXE
        self.tessdata = settings.get("tessdata")
        self.langs = settings.get("languages") or "eng+hin"
        self.dpi = int(settings.get("dpi") or DPI)
        self.threads = max(1, min(int(settings.get("threads") or 6), 16))
        self.cache_dir = cache_dir
        self.key = hashlib.sha256(json.dumps({"langs": self.langs, "dpi": self.dpi, "mean": MEAN_OK, "digit": DIGIT_OK,
                                              "v": 1}, sort_keys=True).encode()).hexdigest()[:16]

    def available(self):
        if not os.path.isfile(self.exe):
            return False
        try:
            out = subprocess.run([self.exe] + (["--tessdata-dir", self.tessdata] if self.tessdata else []) +
                                 ["--list-langs"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            return False
        have = set(out.split())
        return all(lang in have for lang in self.langs.split("+"))

    def settings_sha(self):
        return self.key

    def read_pages(self, pdf_path, file_sha, pages):
        """-> {page_no: {"text", "quality", "flags"}} for the asked pages; failed pages are missing (+ "_failed")."""
        cache = os.path.join(self.cache_dir, f"{file_sha}-{self.key}.json")
        try:
            with open(cache, encoding="utf-8") as f:
                done = {int(k): v for k, v in json.load(f).items()}
        except (OSError, ValueError):
            done = {}
        todo = [p for p in pages if p not in done]
        failed = []
        if todo:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(pdf_path)
            tmp = tempfile.mkdtemp(prefix="nancy_ocr_")
            images = {}
            try:
                for p in todo:                                   # render in this thread (pdfium is not thread-safe)
                    img = pdf[p - 1].render(scale=self.dpi / 72).to_pil()
                    path = os.path.join(tmp, f"p{p}.png")
                    img.save(path)
                    images[p] = path
                pdf.close()
                with concurrent.futures.ThreadPoolExecutor(self.threads) as pool:
                    for p, res in zip(todo, pool.map(self._one, [images[p] for p in todo])):
                        if res is None:
                            failed.append(p)
                        else:
                            done[p] = res
            finally:
                for path in images.values():
                    try:
                        os.remove(path)
                    except OSError:
                        pass
                try:
                    os.rmdir(tmp)
                except OSError:
                    pass
            os.makedirs(self.cache_dir, exist_ok=True)
            with open(cache + ".tmp", "w", encoding="utf-8") as f:
                json.dump({str(k): v for k, v in done.items()}, f, ensure_ascii=False)
            os.replace(cache + ".tmp", cache)
        out = {p: done[p] for p in pages if p in done}
        out["_failed"] = failed
        return out

    def _one(self, image):
        env = dict(os.environ, OMP_THREAD_LIMIT="1")
        cmd = [self.exe, image, "stdout", "-l", self.langs] + (["--tessdata-dir", self.tessdata] if self.tessdata
                                                                 else []) + ["-c", "tessedit_create_tsv=1"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=PAGE_TIMEOUT, env=env,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:
            return None
        text, words = parse_tsv(r.stdout.decode("utf-8", "replace"))
        quality, flags = page_quality(words)
        return {"text": text, "quality": quality, "flags": flags}
