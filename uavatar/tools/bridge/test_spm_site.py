"""SPM website check (RAG-003e; docs/Listening_Rules.md "Company knowledge: the SPM website check").
A fake transport records EVERY address requested (the privacy gate) and serves a made-up site. No network.
Usage: python test_spm_site.py"""
import os
import sys
import time
import urllib.error

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}" + (f"\n     {detail}" if not ok else ""))


try:
    import spm_site
except ImportError as e:                                  # (before RAG-003e the module did not exist)
    check("the SPM website module exists", False, e)
    print(f"\n{fails} failed")
    sys.exit(1)
import knowledge_search as ksr  # noqa: E402

B = "https://spmmedicare.com"
PAGES = {
    B + "/products/demoflush-saline-syringe/": (
        "<html><head><title>DemoFlush Saline Syringe | SPM</title><script>var x='ignore';</script></head><body>"
        "<h1>DemoFlush Saline Syringe</h1><p>DemoFlush saline syringe is made of medical grade polypropylene.</p>"
        "<p>Give 5 ml heparin after each use to lock the line.</p><p>Store DemoFlush below 30 C in a dry place.</p>"
        "</body></html>"),
    B + "/products/othercath-catheter/": (
        "<html><head><title>OtherCath Catheter | SPM</title></head><body><p>OtherCath catheter material is "
        "silicone and it is made for long use.</p></body></html>"),
    B + "/products/democap-cap/": "<html><head><title>Cap | SPM</title></head><body><p>A cap made of plastic material "
                                  "for general use on lines.</p></body></html>",
}
SITE = {
    B + "/robots.txt": "User-agent: *\nSitemap: https://spmmedicare.com/sitemap-index.xml\n",
    B + "/sitemap-index.xml": "<sitemapindex><sitemap><loc>https://spmmedicare.com/sitemap-0.xml</loc></sitemap>"
                              "<sitemap><loc>https://evil.example/sitemap.xml</loc></sitemap></sitemapindex>",
    B + "/sitemap-0.xml": "<urlset>" + "".join(f"<url><loc>{u}</loc></url>" for u in PAGES) +
                          "<url><loc>https://evil.example/products/demoflush/</loc></url>"
                          "<url><loc>https://spmmedicare.com/products/demoflush-x/?q=1</loc></url></urlset>",
}
SITE.update(PAGES)
asked = []


def fake(url, timeout, delay=0.0, fail=False):
    spm_site.safe_url(url)                     # the real gate runs first, like http_fetch
    asked.append(url)
    if delay:
        time.sleep(delay)
    if fail:
        raise urllib.error.URLError("no connection")
    if url not in SITE:
        raise urllib.error.HTTPError(url, 404, "not found", {}, None)
    return url, "text/html" if "/products/" in url else "application/xml", SITE[url]


# 1 the privacy gate
bad = ["http://spmmedicare.com/x", "https://evil.example/x", "https://spmmedicare.com/x?q=easy+flush",
       "https://user:pw@spmmedicare.com/x", "https://spmmedicare.com:8443/x", "https://spmmedicare.com/x#frag",
       "https://spmmedicare.com.evil.example/x", "javascript:alert(1)"]
blocked = []
for u in bad:
    try:
        spm_site.safe_url(u)
    except spm_site.Blocked:
        blocked.append(u)
check("1 only https SPM addresses without query / user / port / fragment pass the gate", blocked == bad and
      spm_site.safe_url(B + "/products/x/") and spm_site.safe_url("https://www.spmmedicare.com/a/"),
      [u for u in bad if u not in blocked])
try:
    spm_site._NoOffsite().redirect_request(None, None, 302, "", {}, "https://evil.example/landing")
    redir = False
except spm_site.Blocked:
    redir = True
check("1 a redirect to another host is refused", redir)

# 2 a lookup
site = spm_site.Site(fetch=fake)
r = site.lookup(["material", "made"], ["DemoFlush"])
check("2 the brand's page is found in the site's own list and verified", r["state"] == "verified" and
      r["evidence"] and all(e["url"] == B + "/products/demoflush-saline-syringe/" for e in r["evidence"]), r)
check("2 the passage is the page's own text (title kept, script dropped)", r["evidence"] and
      "medical grade polypropylene" in r["evidence"][0]["text"] and "ignore" not in r["evidence"][0]["text"] and
      r["evidence"][0]["title"].startswith("DemoFlush Saline Syringe"), r["evidence"][:1])
listed = set(SITE) - set(PAGES)
check("2 PRIVACY: only robots.txt, the sitemaps and pages FROM the sitemap were requested - no query, no question "
      "words, nothing off-site", set(asked) <= listed | set(PAGES) and not any("?" in u or "evil" in u for u in asked)
      and not any(w in u for u in asked for w in ("material", "made")), asked)
n = len(asked)
site.lookup(["material"], ["DemoFlush"])
check("2 the page list is kept in memory (not fetched again for the next question)",
      not any(u.endswith(("robots.txt", ".xml")) for u in asked[n:]), asked[n:])
r2 = site.lookup(["material", "made"], ["OtherBrand"])
check("2 a brand with no page of its own -> unverified, nothing used (no other product's page)",
      r2["state"] == "unverified" and not r2["evidence"], r2)
r3 = site.lookup(["material", "made"], [])
check("2 without a brand, a page needs two key words in its address -> none here", r3["state"] == "unverified", r3)

n0 = len(asked)
cold = spm_site.Site(fetch=fake)
names0 = spm_site.cached_names(cold)
names1 = spm_site.cached_names(site)
check("2 the site's product names come from the page list in MEMORY (no request; none before it was loaded)",
      names0 == [] and "demoflush saline syringe" in names1 and len(asked) == n0, names1)
check("2 a question names a site product only in full: 3+ words, or 2 with a capital letter",
      spm_site.names_in("What is the DemoFlush Saline Syringe made of?", names1) == ["demoflush saline syringe"] and
      spm_site.names_in("what is a cap made of", ["democap cap", "saline syringe"]) == [] and
      spm_site.names_in("Is the Saline Syringe sterile?", ["saline syringe"]) == ["saline syringe"], "")

# 3 bounds and failures
asked.clear()
site_down = spm_site.Site(fetch=lambda u, t: fake(u, t, fail=True))
r4 = site_down.lookup(["material"], ["DemoFlush"])
check("3 no connection -> 'unavailable' (never a guess)", r4["state"] == "unavailable" and not r4["evidence"], r4)
slow = spm_site.Site(fetch=lambda u, t: fake(u, t, delay=0.6), budget_s=1.5)
t0 = time.monotonic()
r5 = slow.lookup(["material"], ["DemoFlush"])
check("3 the whole check stops at its time budget", time.monotonic() - t0 < 2.6, (time.monotonic() - t0, r5["state"]))
very_slow = spm_site.Site(fetch=lambda u, t: fake(u, t, delay=1.2), budget_s=1.5)
t0 = time.monotonic()
r7 = very_slow.lookup(["material"], ["DemoFlush"])
check("3 the budget is a HARD stop: requests slower than what is left are abandoned (app: one check took 3.5 s)",
      time.monotonic() - t0 < 1.8 and r7["state"] == "unavailable" and not r7["evidence"],
      (round(time.monotonic() - t0, 2), r7["state"]))
calls = {"n": 0}


def first_page_then_fail(u, t):
    if "/products/" in u:
        calls["n"] += 1
        if calls["n"] > 1:
            raise urllib.error.URLError("dropped")
    return fake(u, t)


SITE[B + "/products/demoflush-saline-kit/"] = PAGES[B + "/products/demoflush-saline-syringe/"]
SITE[B + "/sitemap-0.xml"] = SITE[B + "/sitemap-0.xml"].replace("</urlset>", "<url><loc>" + B +
                                                                "/products/demoflush-saline-kit/</loc></url></urlset>")
r8 = spm_site.Site(fetch=first_page_then_fail).lookup(["material", "made"], ["DemoFlush"])
check("3 passages found before a later request failed are kept, and the check counts as verified",
      r8["state"] == "verified" and r8["evidence"], (r8["state"], len(r8["evidence"])))
SITE[B + "/products/demoflush-gel/"] = PAGES[B + "/products/demoflush-saline-syringe/"]
SITE[B + "/products/demoflush-kit/"] = PAGES[B + "/products/demoflush-saline-syringe/"]
SITE[B + "/sitemap-0.xml"] = SITE[B + "/sitemap-0.xml"].replace("</urlset>", "<url><loc>" + B + "/products/demoflush-gel/"
                                                                "</loc></url><url><loc>" + B + "/products/demoflush-kit/"
                                                                "</loc></url></urlset>")
asked.clear()
many = spm_site.Site(fetch=fake)
r6 = many.lookup(["material"], ["DemoFlush"])
check("3 at most 2 pages are fetched", len([u for u in asked if "/products/" in u]) <= 2, asked)

# 4 into the evidence block
data = {"generation_id": "g", "evidence_state": "absent", "retrieval_mode_used": "keyword", "evidence": [], "facts": [],
        "product_candidates": [], "missing_fields": [], "conflicts": [], "clarification_reason": None,
        "reason_code": "NO_MATCHING_PASSAGE", "dose_question": False, "brands": ["DemoFlush"],
        "query_words": ["material", "made"]}
check("4 missing local evidence + a brand -> the website is asked", ksr.wants_website(data))
check("4 never for a price, an unknown code or a read-out", not ksr.wants_website(dict(data, missing_fields=["unit_price"]))
      and not ksr.wants_website(dict(data, reason_code="UNKNOWN_PRODUCT_CODE")) and
      not ksr.wants_website(dict(data, evidence_state="supported", reason_code=None)), "")
web = spm_site.Site(fetch=fake).lookup(["heparin", "lock", "material"], ["DemoFlush"])
d2 = ksr.add_web(data, web["evidence"])
c = ksr.prepare_context(d2)
check("4 website passages join the block as 'SPM website page ... checked <date>', doses removed",
      d2["evidence_state"] == "supported" and 'SPM website page "DemoFlush Saline Syringe' in c["context_text"] and
      "5 ml heparin" not in c["context_text"], c["context_text"])
items = ksr.card_items(d2["evidence"], c["selected_evidence_ids"])
check("4 the card shows the page title with its real address", items and items[0]["url"].startswith(B) and
      items[0]["kind"] == "web", items)
c3 = ksr.prepare_context(data)
check("4 website down -> 'I couldn't check SPM's website just now ...'",
      "couldn't check SPM's website" in ksr.fixed_reply(data, c3, web_state="unavailable"), "")

print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
