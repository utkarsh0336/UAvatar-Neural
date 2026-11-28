"""SPM's public website as a fallback source (RAG-003e, decision D5) - rules: docs/Listening_Rules.md "Company knowledge:
the SPM website check". The page list comes from the site's own sitemap (named in robots.txt) and is matched ON THIS
PC; only public file addresses are requested - never a search query, never the person's words.

    Site(fetch=None).lookup(query_words, brands, deadline)  -> {"state", "evidence", "pages", "ms"}
    state: verified | unverified | unavailable | blocked"""
import html
import re
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

BASE = "https://spmmedicare.com"
HOSTS = {"spmmedicare.com", "www.spmmedicare.com"}
UA = {"User-Agent": "NancyAvatarBridge/1.0 (local desktop assistant)"}
MAX_BYTES = 2_000_000
MAX_PAGES = 2
BUDGET_S = 2.5
LIST_TTL = 24 * 3600.0
MAX_SITEMAPS = 5
MAX_URLS = 3000
PASSAGE_CHARS = 600


class Blocked(Exception):
    """An address that may not be requested (privacy / safety gate)."""


def safe_url(url):
    """The privacy gate, checked right before EVERY request: https, SPM host only, no query, no user, no port."""
    try:
        u = urlsplit(url)
    except ValueError:
        raise Blocked("unparsable")
    if u.scheme != "https" or (u.hostname or "").lower() not in HOSTS or u.query or u.fragment or u.username or \
            u.password or u.port not in (None, 443) or "\\" in url or any(ord(c) < 33 for c in url):
        raise Blocked("address not allowed")
    return url


class _NoOffsite(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_url(newurl)                                  # a redirect to another host is refused
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_NoOffsite)


def http_fetch(url, timeout):
    """-> (final url, content type, text). Size-bounded; only checked addresses."""
    safe_url(url)
    with _OPENER.open(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        final = safe_url(r.geturl())
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise Blocked("too big")
        return final, r.headers.get("Content-Type") or "", data.decode("utf-8", "replace")


def page_text(markup):
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", markup)
    title = " ".join(html.unescape(title.group(1)).split()) if title else ""
    t = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", markup)
    t = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr|section)>", "\n", t)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    lines = [" ".join(x.split()) for x in t.split("\n")]
    return title, "\n".join(x for x in lines if x)


def _tokens(text):
    return re.findall(r"[a-z0-9]+", (text or "").lower())


class Site:
    def __init__(self, fetch=None, base=BASE, budget_s=BUDGET_S, max_pages=MAX_PAGES):
        self.fetch = fetch or http_fetch
        self.base, self.budget_s, self.max_pages = base.rstrip("/"), budget_s, max_pages
        self._list, self._list_at = None, 0.0
        self._lock = threading.Lock()

    def page_list(self, deadline):
        """The site's own public page list (robots.txt -> sitemap index -> sitemaps), in memory for a day."""
        with self._lock:
            if self._list is not None and time.time() - self._list_at < LIST_TTL:
                return self._list
        left = lambda: max(0.2, deadline - time.monotonic())  # noqa: E731
        _, _, robots = self.fetch(safe_url(self.base + "/robots.txt"), left())
        maps = [m.strip() for m in re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots)]
        todo, urls, seen = [], [], set()
        for m in maps:
            try:
                todo.append(safe_url(m))
            except Blocked:
                continue
        while todo and len(seen) < MAX_SITEMAPS and time.monotonic() < deadline:
            m = todo.pop(0)
            if m in seen:
                continue
            seen.add(m)
            _, _, xml = self.fetch(m, left())
            locs = [x.strip() for x in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml)]
            for x in locs:
                try:
                    safe_url(x)
                except Blocked:
                    continue
                if "<sitemapindex" in xml:
                    todo.append(x)
                elif len(urls) < MAX_URLS:
                    urls.append(x)
        with self._lock:
            self._list, self._list_at = urls, time.time()
        return urls

    @staticmethod
    def match(urls, words, brands):
        """Pages whose address names the brand (all its words) - or, with no brand, at least two key words."""
        bset = [set(_tokens(b)) for b in brands]
        wset = set(w for w in words if len(w) >= 3)
        scored = []
        for u in urls:
            path = urlsplit(u).path
            toks = set(_tokens(path))
            if not toks:
                continue
            joined = "".join(_tokens(path))
            brand_hit = any(b and b <= toks for b in bset) or any(
                len("".join(_tokens(br))) >= 4 and "".join(_tokens(br)) in joined for br in brands)
            hit = len(wset & toks)
            if brands and not brand_hit:
                continue
            if not brands and hit < 2:
                continue
            scored.append((brand_hit, hit, "/products/" in path, -len(path), u))
        scored.sort(reverse=True)
        return [s[-1] for s in scored]

    def lookup(self, words, brands, deadline=None):
        """The whole check within a HARD deadline: it runs in a worker thread that is abandoned when time is up (a
        per-request timeout alone let one check take 3.5 s in the app). Passages found by then are kept."""
        t0 = time.monotonic()
        deadline = deadline or (t0 + self.budget_s)
        box = {"state": "unverified", "evidence": [], "pages": 0, "failed": None}
        th = threading.Thread(target=self._lookup, args=(words, brands, deadline, box), daemon=True)
        th.start()
        th.join(max(0.0, deadline - time.monotonic()))
        evidence = list(box["evidence"])                  # (a late worker may still append - not used)
        if evidence:
            state = "verified"
        elif th.is_alive():
            state = "unavailable"                         # out of time before anything was found
        else:
            state = box["failed"] or "unverified"
        return {"state": state, "evidence": evidence, "pages": box["pages"],
                "ms": int((time.monotonic() - t0) * 1000)}

    def _lookup(self, words, brands, deadline, out):
        try:
            urls = self.page_list(deadline)
            cands = self.match(urls, words, brands)[: self.max_pages]
            for u in cands:
                if time.monotonic() >= deadline:
                    break
                final, ctype, markup = self.fetch(u, max(0.2, deadline - time.monotonic()))
                if "html" not in ctype.lower():
                    continue
                out["pages"] += 1
                title, text = page_text(markup)
                low = (title + "\n" + text).lower()
                path_toks = set(_tokens(urlsplit(final).path))
                ident = [b for b in brands if b.lower() in low or set(_tokens(b)) <= path_toks]
                if brands and not ident:
                    continue                          # identity not on the page: never used
                for p in self.passages(text, words)[:2]:
                    out["evidence"].append({"source_kind": "web", "url": final, "title": title or "SPM website page",
                                            "text": p, "fetched_at": time.strftime("%Y-%m-%d %H:%M"),
                                            "quality": "usable"})
        except Blocked:
            out["failed"] = "blocked"
        except (urllib.error.URLError, OSError, ValueError, TimeoutError):
            out["failed"] = "unavailable"

    @staticmethod
    def passages(text, words):
        """Short passages (<= 600 chars, whole lines) with the most key words, best first."""
        lines = [x for x in text.split("\n") if len(x) >= 20]
        wset = set(w for w in words if len(w) >= 3)
        blocks, cur = [], []
        for ln in lines:
            if cur and sum(len(x) for x in cur) + len(ln) > PASSAGE_CHARS:
                blocks.append(" ".join(cur))
                cur = []
            if len(ln) <= PASSAGE_CHARS:
                cur.append(ln)
        if cur:
            blocks.append(" ".join(cur))
        scored = []
        for b in blocks:
            hit = len(wset & set(_tokens(b)))
            if hit:
                scored.append((hit, -len(b), b))
        scored.sort(reverse=True)
        return [b for _, _, b in scored]


SITE = Site()


def _names_of(urls):
    out = []
    for u in urls:
        parts = [p for p in urlsplit(u).path.split("/") if p]
        if len(parts) == 2 and parts[0] in ("products", "product-lines"):
            toks = _tokens(parts[1].replace("-", " "))
            if len(toks) >= 2:
                out.append(" ".join(toks))
    return sorted(set(out))


def cached_names(site):
    """Product names from the page list ALREADY in memory (never a request) - [] until it was fetched."""
    lock = getattr(site, "_lock", None)
    if lock is None:
        return []
    with lock:
        urls = site._list if site._list is not None and time.time() - site._list_at < LIST_TTL else None
    return _names_of(urls) if urls else []


def names_in(question, names):
    """The site's product names that the question names in full (3+ words, or 2 with a capital letter)."""
    q = _tokens(question)
    caps = set(t.lower() for t in re.findall(r"(?<!^)(?<![.?!]\s)\b[A-Z][a-zA-Z0-9]+", question.strip()))
    found = []
    for n in names:
        toks = n.split()
        for i in range(len(q) - len(toks) + 1):
            if q[i:i + len(toks)] == toks and (len(toks) >= 3 or set(toks) & caps):
                found.append(n)
                break
    return sorted(found, key=len, reverse=True)


def prefetch(site):
    """Load the page list in the background (public files only) so routing can know the site's product names."""
    def run():
        try:
            site.page_list(time.monotonic() + 10.0)
        except (Blocked, urllib.error.URLError, OSError, ValueError):
            pass
    threading.Thread(target=run, daemon=True).start()
