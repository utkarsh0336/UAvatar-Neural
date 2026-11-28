"""F33 web lookup without the network: google_news / wiki_news / wiki_search are replaced by fakes that record how they
were called (docs/Listening_Rules.md "Web lookup"). Run: python test_web_lookup.py"""
import sys
sys.stdout.reconfigure(encoding="utf-8")        # Hindi in the output: a normal Windows console must not crash (review 69)

import web_lookup as w

fails = 0


def check(name, ok, detail=None):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    if not ok:
        fails += 1
        print("    ", detail)


calls = []


bing_on = {"on": True, "articles": True}


def fake_google(query=None, n=4, window="7d"):
    calls.append(("google", query) if window == "7d" or query is None else ("google_any_date", query))
    if query and "empty week" in query and window == "7d":
        return []
    if query is None:
        return [{"title": f"Top story {i}", "text": f"Top story {i} (Agency, Thu, 19 Nov)", "url": f"https://g/top{i}",
                 "source": "Agency"} for i in range(n)]
    return [{"title": f"India beat Pakistan in U19 Asia Cup final {i}", "text": f"India beat Pakistan ({i})",
             "url": f"https://g/u19-{i}", "source": "India Today"} for i in range(n)]


def fake_wiki_news(n=5):
    calls.append(("wiki_news", n))
    return [{"title": "In the news", "text": f"Unrelated headline {i}", "url": f"https://w/news{i}",
             "source": "Wikipedia In the news (19 Nov 2026)"} for i in range(n)]


def fake_wiki_search(query, n=3, chars=700):
    calls.append(("wiki_search", query))
    return [{"title": f"Article {i}", "text": "Background.", "url": f"https://w/a{i}", "source": "Wikipedia"}
            for i in range(n)]


def fake_bing(query, n=4):
    calls.append(("bing", query))
    if not bing_on["on"]:
        raise TimeoutError("no connection")
    return [{"title": f"India vs Pakistan U19 Asia Cup Final 2026 {i}", "text": f"India defeated Pakistan by 1 wicket "
             f"({i}) (Jagran Josh, Sun, 15 Nov 2026)", "url": f"https://jagranjosh.com/u19-{i}",
             "source": "Jagran Josh"} for i in range(n)]


def fake_article(url, timeout=3, chars=400):
    calls.append(("article", url))
    if not bing_on["articles"]:
        raise PermissionError("403 Forbidden")
    return "Vaibhav Sooryavanshi made 95 as India chased 241 in Muscat."


def broken(*a, **k):
    calls.append(("google", "raised"))
    raise TimeoutError("no connection")


w.google_news, w.wiki_news, w.wiki_search = fake_google, fake_wiki_news, fake_wiki_search
w.bing_news, w.article_summary = fake_bing, fake_article          # never the network in tests


def run(q):
    calls.clear()
    ctx, src = w.lookup(q)
    return ctx or "", src, list(calls)


def items(ctx):
    return [line for line in ctx.splitlines() if line.startswith("[")]


# the owner's question 2026-11-19: Google News for the topic, first; no unrelated "In the news" headlines
q1 = "who is the winner of under-19 asia game 2026 ?"
ctx1, src1, c1 = run(q1)
topics1 = [q for kind, q in c1 if kind == "google"]
it1 = items(ctx1)
check("a time-sensitive question with a topic gets topic news (no 'news' needed), listed first; the generic "
      "'In the news' feed is skipped",
      w.wants_lookup(q1) and topics1 and "under-19 asia" in (topics1[0] or "").lower() and it1
      and "Wikipedia" not in it1[0] and not any(k == "wiki_news" for k, _ in c1) and len(it1) <= 6, (c1, it1))
bing1 = [q for kind, q in c1 if kind == "bing"]
check("option 1: Google News AND Bing News are asked for the topic; Bing's summary (with the details and the date) "
      "comes first, with the top article's own summary; Google's headlines follow; ONE Wikipedia article as background",
      bing1 and "under-19 asia" in bing1[0].lower() and "1 wicket" in it1[0] and "15 Nov 2026" in it1[0]
      and "Sooryavanshi made 95" in it1[0] and any("India Today" in x for x in it1)
      and sum("source: Wikipedia |" in x for x in it1) == 1, it1)
check("the AI is told to name the source at the start of the line it used, and to prefer the newest dated result",
      "start of THAT line" in ctx1 and "newest" in ctx1, ctx1[:400])

q2 = "who won the IPL final"
_ctx2, _src2, c2 = run(q2)
topics2 = [q for kind, q in c2 if kind == "google"]
check("'who won the IPL final' gets topic Google News", w.wants_lookup(q2) and topics2 and topics2[0]
      and "ipl" in topics2[0].lower(), c2)

ctx3, _src3, c3 = run("what is the latest news")
check("a generic news question still gets the top headlines (no topic) + Wikipedia 'In the news'",
      ("google", None) in c3 and any(k == "wiki_news" for k, _ in c3) and len(items(ctx3)) <= 6, c3)

small = ["how are you today", "How are you today?", "did I win?", "Did I win the argument?",
         "Is this the final dose?", "When is the final dose of antibiotics?", "What is the title of this leaflet?"]
check("small talk, 'the final dose' and 'the title of this leaflet' trigger no lookup", not any(w.wants_lookup(t) for t in small),
      [t for t in small if w.wants_lookup(t)])

cues = ["Who is the winner of the Asia Cup?", "Which team won the final?", "Who are the champions this season?",
        "What was the score in the match?", "Election results", "Who wins the title?"]
check("winner / won / wins / champion(s) / final / title / score / results are time cues",
      all(w.wants_lookup(t) for t in cues), [t for t in cues if not w.wants_lookup(t)])

affairs = ["Who is the chief minister of Bihar now?", "Why did the Nvidia CEO resign?", "Who is the new governor of RBI?",
           "Has the new government been sworn in?", "Was the minister arrested?", "Which phone was launched this week?"]
check("current affairs without a time word are looked up ('now', office titles, resigned / appointed / arrested ...)",
      all(w.wants_lookup(t) for t in affairs), [t for t in affairs if not w.wants_lookup(t)])
everyday = ["What are the signs of a heart attack?", "Can I take paracetamol now?", "I feel dizzy right now",
            "My grandfather passed away last year, I feel sad", "How do I know if I am having a stroke?",
            "Is it safe to exercise now that my fever is gone?"]
check("everyday health talk is not looked up ('heart attack', 'now' with I / my)",
      not any(w.wants_lookup(t) for t in everyday), [t for t in everyday if w.wants_lookup(t)])

medical = ["What is a normal result for HbA1c?", "What does a high score on PHQ-9 mean?",
           "What do the results of a CBC test show?"]
med_calls = {t: run(t)[2] for t in medical}
check("a health question with 'score' / 'result' keeps its Wikipedia background (as before) and gets NO news "
      "headlines (they are about recent events, not health facts)",
      all(any(k == "wiki_search" for k, _ in c) and not any(k in ("google", "wiki_news") for k, _ in c)
          for c in med_calls.values()), med_calls)

w.google_news = broken
bing_on["on"] = False
ctx5, src5, c5 = run(q1)
w.google_news = fake_google
bing_on["on"] = True
check("both news feeds failing keeps the Wikipedia results", ("google", "raised") in c5 and items(ctx5) and src5,
      (c5, ctx5))

w.google_news = broken
ctx7, _src7, c7 = run(q1)
w.google_news = fake_google
check("Google News failing keeps Bing's news (each feed may fail alone)", "1 wicket" in ctx7, ctx7[:300])

bing_on["articles"] = False
ctx8, _src8, _c8 = run(q1)
bing_on["articles"] = True
check("an article site blocking programs keeps Bing's summary", "1 wicket" in ctx8 and "Sooryavanshi" not in ctx8,
      ctx8[:300])

orig_article = w.article_summary
w.article_summary = lambda url, timeout=3, chars=400: "India defeated Pakistan by 1 wicket (0) and more words after it."
ctx10, _s10, _c10 = run(q1)
w.article_summary = orig_article
check("the article's own summary is not added when it repeats the feed's summary (context stays short)",
      ctx10.count("India defeated Pakistan by 1 wicket (0)") == 1, items(ctx10)[:1])

_ctx9, _src9, c9 = run("who won the empty week cup final")
check("Google News with nothing in the last 7 days is asked again for any date",
      ("google_any_date", "won empty week cup final") in c9 or any(k == "google_any_date" for k, _ in c9), c9)

ctx6, _src6, _c6 = run("latest news about the IPL final and the under-19 asia cup 2026 winner")
check("at most 6 results in the context (the local model runs on the CPU)", 0 < len(items(ctx6)) <= 6, items(ctx6))

# QA 61: ordinary health remarks are not looked up ("won't" is not "won"; a bare "now" is not a cue)
remarks = ["The pain won't go away.", "This cough won't stop.", "Is it safe to take ibuprofen now?",
           "The pain is worse now.", "Is it normal to feel dizzy now?", "When is it safe to drive now after surgery?",
           "The fever won’t come down."]
check("QA 61: symptom remarks with 'won't' / 'now' trigger no lookup",
      not any(w.wants_lookup(t) for t in remarks), [t for t in remarks if w.wants_lookup(t)])

# review 61: a message about the person never goes to a news service; what leaves the PC has no personal words or numbers
private = ["I was diagnosed with diabetes in 2025, what should I eat?",
           "My HbA1c result came back at 8.2 in 2026, is that bad?",
           "I have HIV, what is the latest treatment?", "Is my sugar level of 300 the latest normal?"]
sent = {}
for t in private:
    _c, _s, cl = run(t)
    sent[t] = cl
news_calls = {t: [c for c in cl if c[0] in ("google", "google_any_date", "bing", "article")] for t, cl in sent.items()}
wiki_q = [q for cl in sent.values() for k, q in cl if k == "wiki_search"]
check("review 61: a personal health message is NEVER sent to Google News or Bing",
      not any(news_calls.values()), news_calls)
import re as _re  # noqa: E402
check("review 61: what does leave the PC (Wikipedia background) has no 'I / my' and no number (a reading, a year)",
      wiki_q and not any(_re.search(r"\b\d+([.,]\d+)?\b|\b(i|my|me)\b", q, _re.I) for q in wiki_q), wiki_q)

_c, _s, c_hiv = run("Which antibiotics treat TB best in 2026?")
check("a health question that is not about the person still gets no news - Wikipedia background only",
      not any(k in ("google", "bing") for k, _ in c_hiv) and any(k == "wiki_search" for k, _ in c_hiv), c_hiv)
_c, _s, c_flu = run("What is the latest news about the bird flu outbreak?")
check("... unless it asks for NEWS itself (and is not about the person)",
      any(k == "google" for k, _ in c_flu), c_flu)
_c, _s, c_ask = run("Search for my HbA1c 8.2 meaning")
asked_q = [q for k, q in c_ask if k in ("google", "bing", "wiki_search")]
check("the person asking for a search themselves: still no number or 'my' leaves the PC",
      not any(_re.search(r"\b\d+([.,]\d+)?\b|\bmy\b", q or "", _re.I) for q in asked_q), asked_q)
check("current affairs are still looked up ('who is the chief minister of Bihar now?' by its office title)",
      w.wants_lookup("Who is the chief minister of Bihar now?") and w.wants_lookup("Who won the match?"))

# QA 61 (Low): the top article's summary holds a news answer up at most ARTICLE_WAIT s in all
import time as _time  # noqa: E402
w.article_summary = lambda url, timeout=2, chars=400: (_time.sleep(4), "late")[1]
t0 = _time.time()
_ctx11, _s11, _c11 = run(q1)
took11 = _time.time() - t0
w.article_summary = fake_article
check("a slow article site holds the answer up at most ~2 s in all (not per network step)",
      took11 < getattr(w, "ARTICLE_WAIT", 2.0) + 1.0 and "late" not in _ctx11, round(took11, 2))

_c, _s, c_cm = run("Who is the chief minister of Bihar now?")
check("who holds an office now gets recent news (a new chief minister this month)",
      any(k == "google" for k, _ in c_cm) and any(k == "bing" for k, _ in c_cm), c_cm)
dates = ["What day of the week is it today?", "What about later today?", "What is the date today?",
         "What time is it now?"]
check("date / time questions are never looked up (Nancy knows them herself)",
      not any(w.wants_lookup(t) for t in dates), [t for t in dates if w.wants_lookup(t)])

# review 62: the same privacy in Hindi and Hinglish (Nancy's other languages)
hi_private = ["मुझे 2025 में डायबिटीज़ हुई, अब क्या खाऊं?", "मेरी माँ को 2026 में कैंसर हुआ, नया इलाज क्या है?",
              "mujhe 2025 mein diabetes hui, ab kya khaun?", "meri mummy ko 2026 mein cancer hua, latest ilaaj kya hai?"]
hi_sent = {t: run(t)[2] for t in hi_private}
hi_news = {t: [c for c in cl if c[0] in ("google", "google_any_date", "bing", "article")] for t, cl in hi_sent.items()}
hi_wiki = [q for cl in hi_sent.values() for k, q in cl if k == "wiki_search"]
PRON = (r"\b\d+([.,]\d+)?\b|[०-९]|\b(i|my|me|mujhe|meri|mera|mere|main|mai|hum|aap)\b|(?<![\u0900-\u097F])"
        r"(मुझे|मेरी|मेरा|मेरे|मैं|हम|हमें|आप)(?![\u0900-\u097F])|(?<![\u0900-\u097F])(में|को|हुई|हुआ|क्या|है)(?![\u0900-\u097F])"
        r"|\b(mein|ko|hui|hua|kya|hai)\b")
check("review 62: a personal health message in Hindi / Hinglish is NEVER sent to Google News or Bing",
      not any(hi_news.values()), hi_news)
check("review 62: what goes to Wikipedia has no Hindi / Hinglish pronoun, filler or number",
      hi_wiki and not any(_re.search(PRON, q, _re.I) for q in hi_wiki), hi_wiki)
_is_personal = getattr(w, "is_personal", lambda t: bool(w.PERSONAL.search(t)))     # (older code: English only)
check("Hinglish pronouns count only in a Hinglish message ('the main news' is English)",
      not _is_personal("What is the main news today?") and _is_personal("main thak gaya hoon, kya karun?"))

# QA 62: a competition is not a health question - sports / weather keep their news
sport = ["Who won the Test match today?", "India vs England Test series 2026 result",
         "Who won the cricket test yesterday?", "Is there a cold wave in Delhi today?",
         "Who won the Heart of Asia award 2026?"]
sport_calls = {t: run(t)[2] for t in sport}
check("QA 62: Test match / series, cricket test, cold wave, Heart of Asia award - all get the news search",
      all(any(k == "google" for k, _ in c) and any(k == "bing" for k, _ in c) for c in sport_calls.values()),
      {t: [k for k, _ in c] for t, c in sport_calls.items()})
check("'cold' is health only as an illness", w.is_health("I have a cold and cough") and
      w.is_health("Can a cold cause fever?") and not w.is_health("Is there a cold wave in Delhi today?"))

# QA 61 (Low): someone else's health - no name, no number to Wikipedia; any minister is an office
_c, _s, c_ram = run("Ramesh's HbA1c is 8.2 since 2025, is that bad?")
ram_q = [q for k, q in c_ram if k in ("wiki_search", "google", "bing")]
check("someone else's health: no news, and no name or number leaves the PC",
      ram_q and not any(_re.search(r"\b\d+([.,]\d+)?\b|ramesh", q, _re.I) for q in ram_q)
      and not any(k in ("google", "bing") for k, _ in c_ram), ram_q)
check("'Who is the new health minister?' is looked up (a minister of any portfolio is an office)",
      w.wants_lookup("Who is the new health minister?"))

# QA 63: a competition word overrules only the AMBIGUOUS health words - a medicine / symptom / condition stays health
meds = ["Paracetamol vs ibuprofen for fever in 2026?", "Which wins for a headache today, paracetamol or ibuprofen?",
        "Can diabetics run a race today?",
        "Metformin vs insulin 2026 guidelines", "Ibuprofen vs paracetamol, which is safer today?"]
med_c = {t: run(t)[2] for t in meds}
check("QA 63: medicine comparisons / health questions with 'vs', 'wins', 'series', 'race' get Wikipedia only, no news",
      all(not any(k in ("google", "bing", "google_any_date") for k, _ in c) for c in med_c.values()),
      {t: [k for k, _ in c] for t, c in med_c.items()})
_c, _s, c_main = run("What is the main news today?")
check("'the main news' gets the top headlines (no topic), not a search for 'main'",
      ("google", None) in c_main and not any(k == "bing" for k, _ in c_main), c_main)

# owner decision 2026-11-19 (after reviews 61-65): a message that mentions HEALTH never goes to a news service unless the
# person says "news" or asks for a search - a relative's or friend's illness with a name included (review 65 / QA 65)
private65 = ["Ramesh had surgery today, when can he walk?",
             "Sunita was diagnosed with cancer in 2025, is the latest treatment covered?",
             "Priya got her TB test result today, what does it mean?",
             "Anil's father had a kidney operation yesterday, what should he eat?",
             "Ramesh Kumar had surgery today at AIIMS Patna, how long is recovery?",
             "Priya Sharma was diagnosed with cancer this week, what treatment is best?",
             "Sunita has HIV since 2024, what is the latest treatment?",
             "Mom had an operation yesterday, what should she eat?"]
c65 = {t: run(t)[2] for t in private65}
check("review 65 / QA 65: someone else's illness (with a name) NEVER reaches Google News or Bing",
      not any(k in ("google", "google_any_date", "bing", "article") for c in c65.values() for k, _ in c),
      {t: [k for k, _ in c] for t, c in c65.items()})
q65 = [q for c in c65.values() for k, q in c if k == "wiki_search"]
check("... and the Wikipedia background gets no name, place, day word, he / she or number",
      q65 and not any(_re.search(r"ramesh|sunita|priya|anil|kumar|sharma|aiims|patna|\bmom\b|today|yesterday|"
                                 r"\b(he|she|his|her)\b|\b\d+\b", q, _re.I) for q in q65)
      and any("TB" in q for q in q65) and any("cancer" in q for q in q65), q65)
no_news = ["How many covid cases today in India?",                   # (Bumrah: sport since the owner's decision)
           "Is the new TB vaccine launched in 2026?", "What is the latest treatment for HIV?",
           "Hospital fire in Delhi today"]
cnn = {t: run(t)[2] for t in no_news}
check("owner decision: a health message without 'news' / a search gets no news, whatever its cues",
      not any(k in ("google", "bing") for c in cnn.values() for k, _ in c), {t: [k for k, _ in c] for t, c in cnn.items()})
_c, _s, c_bum = run("Latest news on Bumrah's injury")
bum_q = [q for k, q in c_bum if k in ("google", "bing")]
check("... with 'news' it does - and the name stays (it is the search they asked for)",
      bum_q and any("Bumrah" in q for q in bum_q), c_bum)
_c, _s, c_hiv_me = run("I have HIV, what is the latest treatment?")
check("a personal message never gets news (unless they ask for a search)",
      not any(k in ("google", "bing") for k, _ in c_hiv_me), c_hiv_me)
check("a named operation is not surgery: 'Latest on Operation Sindoor' gets news; 'a kidney operation' is health",
      any(k == "google" for k, _ in run("Latest on Operation Sindoor")[2])
      and w.is_health("Anil's father had a kidney operation yesterday"))
ctx_bg, src_bg, _c = run("Ramesh had surgery today, when can he walk?")
check("a background result has the soft header (use it only if it helps, answer as normally, no search talk); "
      "its real links stay (shown when used)", ctx_bg.startswith("Background from Wikipedia - use it only if it helps")
      and "FROM THEM" not in ctx_bg and src_bg, (ctx_bg[:160], src_bg))
check("sports and weather are not health messages: 'Who won the Test match today?' still gets news",
      any(k == "google" for k, _ in run("Who won the Test match today?")[2]))

# review 66: Hindi has no capitals and Hinglish is lower case - the KEEP-LIST sends only the matched health terms
hi66 = {"रमेश कुमार का 2026 में ऑपरेशन हुआ, कब चल पाएंगे?": {"ऑपरेशन"},
        "रमेश कुमार को 2026 में कैंसर हुआ, इलाज क्या है?": {"कैंसर", "इलाज"},
        "ramesh kumar ka 2026 mein operation hua, kab chal payenge?": {"operation"},
        "sunita ko 2025 se hiv hai, latest ilaaj kya hai?": {"hiv", "ilaaj"}}
c66 = {t: run(t)[2] for t in hi66}
check("review 66: a named person's illness in Hindi / Hinglish NEVER reaches Google News or Bing",
      not any(k in ("google", "google_any_date", "bing", "article") for c in c66.values() for k, _ in c),
      {t: [k for k, _ in c] for t, c in c66.items()})
sent66 = {t: [q for k, q in c if k == "wiki_search"] for t, c in c66.items()}
check("review 66: Wikipedia gets ONLY the health terms - no name in any script, no number, no filler",
      all(qs and all(set(q.lower().split()) <= {x.lower() for x in hi66[t]} for q in qs) for t, qs in sent66.items()),
      sent66)
check("Hindi health topics are health: ऑपरेशन, सर्जरी, चोट, टीका, वैक्सीन, एचआईवी, टीबी, किडनी, लिवर, कोविड",
      all(w.is_health(f"रमेश की {x} हुई") for x in ["ऑपरेशन", "सर्जरी", "चोट", "टीका", "वैक्सीन", "एचआईवी", "टीबी",
                                                   "किडनी", "लिवर", "कोविड"]))

# owner decision "middle way": someone's own health situation is not looked up at all; general questions keep Wikipedia
own = ["Ramesh had surgery today, when can he walk?", "Mom had an operation yesterday, what should she eat?",
       "I have HIV, what is the latest treatment?", "My father has diabetes since 2020, what should he eat?",
       "मेरी माँ को 2026 में कैंसर हुआ, इलाज क्या है?", "papa ko 2025 mein sugar hai, kya khana chahiye?"]
check("middle way: a health message about someone's own situation (I / my / he / she / family, any language) is "
      "not looked up at all", not any(w.wants_lookup(t) for t in own), [t for t in own if w.wants_lookup(t)])
general = {"What is a normal result for HbA1c?": "HbA1c", "Paracetamol vs ibuprofen for fever in 2026?": "Paracetamol"}
check("... general health questions keep the Wikipedia background, with health terms only",
      all(w.wants_lookup(t) and any(k == "wiki_search" and term in q for k, q in run(t)[2])
          for t, term in general.items()))
check("... and asking for news or a search still works ('Latest news on Bumrah's injury' keeps the name)",
      w.wants_lookup("Latest news on Bumrah's injury") and w.wants_lookup("Search for my father's surgery recovery"))

# QA 67: polite phrasing ("do you know", "can you tell me", "I want to know") and "you" (Nancy) are not "about the
# person" - most spoken current-affairs questions are asked like this
polite = {"Do you know who won the IPL final 2026?": "ipl", "Can you tell me who is the chief minister of Bihar now?":
          "bihar", "I want to know who won the Test match today.": "test match"}
pc = {t: run(t)[2] for t in polite}
check("QA 67: polite current-affairs questions get news (Google + Bing), the polite words left out of the search",
      all(any(k == "google" and q and term in q.lower() and "you" not in q.lower().split() and
              "know" not in q.lower().split() for k, q in pc[t]) and any(k == "bing" for k, _ in pc[t])
          for t, term in polite.items()), pc)
_c, _s, c_tell = run("Tell me the latest news.")
check("QA 67: 'Tell me the latest news.' gets the top headlines", ("google", None) in c_tell, c_tell)
_c, _s, c_son = run("My son Aarav got arrested in Patna in 2026, any news?")
check("... while a message about a person still reaches no news service ('My son Aarav got arrested ..., any news?')",
      not any(k in ("google", "google_any_date", "bing") for k, _ in c_son), c_son)
_c, _s, c_aiims = run("Any news on my father's surgery at AIIMS?")
check("QA 66 Low: 'Any news on my father's surgery at AIIMS?' - saying 'news' is not a search request: only the "
      "keep-list leaves ('surgery', no 'AIIMS')", [q for k, q in c_aiims if k == "wiki_search"] == ["surgery"], c_aiims)
check("a polite general health question is general (not someone's own situation)",
      not w.own_situation("Can you tell me what a normal HbA1c is?") and w.own_situation("I have HIV"))

# QA 68: he / she / his / her are the public figure in current affairs; "I heard" / "my brother says" is reporting
qa68 = {"Did Virat Kohli announce his retirement today?": "kohli",
        "Who is the new chief minister of Bihar and when was he sworn in?": "bihar",
        "Is Smriti Mandhana playing today? Did she score?": "mandhana",
        "Why did the Nvidia CEO resign, and what did he say?": "nvidia",
        "Who won the IPL final 2026? My brother says RCB.": "ipl",
        "I heard the Nvidia CEO resigned, why?": "nvidia"}
c68 = {t: run(t)[2] for t in qa68}
check("QA 68: current affairs with he / she / his / her or 'I heard' / 'my brother says' get news (Google + Bing)",
      all(w.wants_lookup(t) and any(k == "google" and q and term in q.lower() for k, q in c68[t])
          and any(k == "bing" for k, _ in c68[t]) for t, term in qa68.items()),
      {t: [(k, q) for k, q in c[:1]] for t, c in c68.items()})
check("... and the reporting words are left out of the search",
      not any(_re.search(r"\b(brother says|i heard)\b", q or "", _re.I) for c in c68.values() for k, q in c), c68)
check("I / my / a family word as the SUBJECT still make it about a person; he / she still count in a health message",
      w.about_person("My son Aarav got arrested in Patna in 2026, any news?") and
      w.about_person("I was in an accident today, what should I do?") and
      w.about_person("Ramesh had surgery today, when can he walk?") and
      not w.wants_lookup("How are you today?"))

# review 69 (Low): reporting that names a family member and goes on about them is about a person; a public claim is not
_c, _s, c_son69 = run("My son Aarav says he was arrested in Patna in 2026, any news?")
check("review 69: 'My son Aarav says he was arrested in Patna in 2026, any news?' reaches no news service",
      not any(k in ("google", "google_any_date", "bing") for k, _ in c_son69) and
      w.about_person("My son Aarav says he was arrested in Patna in 2026, any news?"), c_son69)
check("... while 'Who won the IPL final 2026? My brother says RCB.' stays a news question",
      any(k == "google" for k, _ in run("Who won the IPL final 2026? My brother says RCB.")[2]))
# review 69 (Low): Hindi / Hinglish time cues
_c, _s, c_hi69 = run("मैंने सुना कि Nvidia के CEO ने इस्तीफ़ा दिया, क्यों?")
hi69_q = [q for k, q in c_hi69 if k == "google"]
check("Hindi reporting question is looked up - news, without the Hindi filler / reporting words",
      w.wants_lookup("मैंने सुना कि Nvidia के CEO ने इस्तीफ़ा दिया, क्यों?") and hi69_q and "Nvidia" in hi69_q[0]
      and not _re.search(r"मैंने|सुना|क्यों|(?<![\u0900-\u097F])के(?![\u0900-\u097F])", hi69_q[0]), c_hi69)
check("Hindi / Hinglish time cues: 'आज IPL में कौन जीता?', 'aaj match kaun jeeta?' are looked up; small talk and "
      "own health are not", w.wants_lookup("आज IPL में कौन जीता?") and w.wants_lookup("aaj match kaun jeeta?")
      and not w.wants_lookup("आज आप कैसी हैं?") and not w.wants_lookup("आज मुझे बुखार है")
      and not w.wants_lookup("aaj main bahut thak gaya hoon"))

# owner decision 2026-11-19: a sports injury is sport; a medicine / symptom or someone's own situation stays health
_c, _s, c_bum70 = run("Is Bumrah playing today after his injury?")
check("owner: 'Is Bumrah playing today after his injury?' is sport - news (Google + Bing)",
      w.wants_lookup("Is Bumrah playing today after his injury?") and any(k == "google" for k, _ in c_bum70)
      and any(k == "bing" for k, _ in c_bum70), c_bum70)
check("... but not 'My son injured his knee in the match, what should he do?' (own situation) or 'Can a player take "
      "ibuprofen for an injury before the match?' (a medicine: health, no news)",
      not w.wants_lookup("My son injured his knee in the match, what should he do?")
      and w.is_health("Can a player take ibuprofen for an injury before the match?")
      and w.is_health("Ramesh had surgery today, when can he walk?"))

# review 71 / QA 71: only a PLAYER'S AVAILABILITY is sport - a private person's injury / recovery stays health
private71 = ["Ramesh Kumar injured his knee playing cricket today, when can he walk?",
             "Aarav Sharma had knee surgery after the school football match today, how long is recovery?",
             "Priya Verma from Patna fractured her wrist in the hockey match yesterday, will she need an operation?",
             "Ramesh had knee surgery today, when can he play football again?",
             "Sunita had a fracture yesterday, can she play tennis this season?",
             "Aarav got injured in the school cricket match today, when can he play?"]
c71 = {t: run(t)[2] for t in private71}
check("review 71 / QA 71: a private person's injury / recovery NEVER reaches Google News or Bing",
      not any(k in ("google", "google_any_date", "bing", "article") for c in c71.values() for k, _ in c),
      {t: [k for k, _ in c] for t, c in c71.items()})
check("... and is a health message (keep-list): no name, no place leaves the PC",
      all(w.is_health(t) for t in private71) and not any(
          _re.search(r"ramesh|aarav|priya|sunita|sharma|verma|kumar|patna", q or "", _re.I)
          for c in c71.values() for k, q in c), [q for c in c71.values() for k, q in c])
avail = ["Is Bumrah playing today after his injury?", "Will Rohit Sharma play in the final after his injury?",
         "Is Hardik Pandya in the squad after his injury?", "Is Shubman Gill ruled out of the series with an injury?"]
c_av = {t: run(t)[2] for t in avail}
check("... while a player's availability after an injury is sport: news",
      all(any(k == "google" for k, _ in c) and any(k == "bing" for k, _ in c) for c in c_av.values()),
      {t: [k for k, _ in c] for t, c in c_av.items()})

# QA 72 / review 72: availability needs a sport word - everyday remarks are not looked up (unrelated news)
everyday72 = ["Is Priya available tomorrow?", "Is Ramesh fit enough to travel?",
              "Rahul got selected for the job at Infosys.", "Sunita was selected, is that good?",
              "Are the Sharmas available for dinner?", "Is the pharmacy available on Sunday?",
              "Is Sunita Verma available today? She was injured yesterday."]
check("QA 72 / review 72: everyday 'available / fit / selected' remarks get no news search",
      not any(w.wants_lookup(t) and any(k in ("google", "bing") for k, _ in run(t)[2]) for t in everyday72),
      [t for t in everyday72 if w.wants_lookup(t) and any(k in ("google", "bing") for k, _ in run(t)[2])])
news72 = ["Is Bumrah playing today after his injury?", "Will Rohit Sharma play in the final after his injury?",
          "Did Virat Kohli announce his retirement today?", "Is Rishabh Pant ruled out of the series with an injury?",
          "Is Bumrah dropped from the squad after his injury?", "Was Shubman Gill selected for the squad today?"]
check("... while players' availability still gets news ('dropped from the squad': 'from the' is not a place)",
      all(w.wants_lookup(t) and any(k == "google" for k, _ in run(t)[2]) for t in news72),
      [t for t in news72 if not (w.wants_lookup(t) and any(k == "google" for k, _ in run(t)[2]))])

print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
