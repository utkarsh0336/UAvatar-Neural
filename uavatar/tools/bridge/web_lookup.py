"""Current-information lookup for Nancy (Feature 33) - free sources, no API keys.

- Wikipedia search + article intros (en.wikipedia.org API) for facts about people, places, events.
- Wikipedia "In the news" feed (REST featured feed) for recent headlines.
The bridge decides when to look things up (explicit "search ..." / "look up ..." or time-sensitive words),
passes the text to the model as "Web results", and appends the real source links itself, so the model
never has to (and cannot) invent a link.
"""
import datetime
import json
import re
import urllib.parse
import urllib.request

UA = {"User-Agent": "NancyAvatarBridge/1.0 (local desktop assistant)"}
WIKI = "https://en.wikipedia.org"

EXPLICIT = re.compile(r"^\s*(please\s+)?(search( the web| online| for)?|look\s*up|lookup|google|find out|check online)\b[:,]?\s*",
                      re.I)
# polite / mid-sentence requests: "Can you look up the Eiffel Tower for me?", "could you check online who won"
EXPLICIT_ANY = re.compile(r"\b(can|could|would|will) you (please )?(look\s*up|search( the web| online| for)?|"
                          r"check online|find out|google)\b|\blook (it|that|this) up\b|"
                          r"\b(search|check) (the web|online|wikipedia)\b", re.I)
TIMELY = re.compile(r"\b(latest|current(ly)?|today|tonight|yesterday|this (week|month|year|season)|right now|"
                    r"recent(ly)?|news|headlines?|just happened|20[2-9]\d|who (is|are) the (current )?(president|"
                    r"prime minister|ceo|champion|captain|leader)|who won|"
                    # results of the world (2026-11-19: "who is the winner of under-19 asia game 2026") - only when not
                    # small talk about the person ("Did I win?" is not looked up)
                    r"winners?|won(?!['’])|wins|champions?|"
                    # current affairs without a time word (2026-11-19: "Why did the Nvidia CEO resign?" was not looked
                    # up). Not "attack" / "died" - everyday health words; not a bare "now" - it is in most symptom
                    # remarks ("The pain is worse now", QA 61); "who is the chief minister ... now?" counts by its title
                    r"resign(s|ed|ation)?|elected|appointed|sworn in|arrested|passed away|announced|launched|"
                    r"banned|sacked)\b", re.I)
# a health question (review 61 / QA 61): Wikipedia background only, never news - unless it asks for NEWS itself and is
# not about the person. Medicines from Nancy's medicine sheet + symptoms, conditions, tests, treatments.
DEVA = "\u0900-\u097F"


def _deva(words, whole=True):
    """Hindi words in Devanagari, as words: Python's \b does not work around Hindi vowel signs (\bमेरी\b never matches
    "मेरी"). whole=False: a stem (दवा -> दवाई, दवाओं)."""
    alt = "|".join(sorted((re.escape(w) for w in words), key=len, reverse=True))
    return rf"(?<![\w{DEVA}])(?:{alt})" + (rf"(?![\w{DEVA}])" if whole else "")


HINDI_HEALTH = ["दर्द", "सिरदर्द", "बुखार", "खांसी", "खाँसी", "दवा", "डॉक्टर", "शुगर", "सुगर", "बीपी", "इलाज", "बीमारी",
                "डायबिटीज़", "डायबिटीज", "कैंसर", "उल्टी", "चक्कर", "नींद", "अस्पताल", "गोली",
                # health topics (review 66: "रमेश कुमार का 2026 में ऑपरेशन हुआ" was not a health message)
                "ऑपरेशन", "सर्जरी", "चोट", "टीका", "वैक्सीन", "एचआईवी", "टीबी", "किडनी", "लिवर", "हार्ट अटैक", "कोविड"]
HEALTH = re.compile(r"\b(pain|painful|ache|aches|aching|hurts?|cough\w*|fever|(a|the common|common) cold(?!\s+(wave|waves|weather|day|days|night|nights|wind|winds|spell|snap))|colds|"
                    r"cold and (cough|flu|fever)|flu|dizz\w*|nause\w*|vomit\w*|"
                    r"diarrh\w*|constipat\w*|rash|itch\w*|headache|migraine|bleed\w*|blood|bp|sugar|diabet\w*|hba1c|"
                    r"cholesterol|thyroid|asthma|allerg\w*|pregnan\w*|period|periods|"
                    r"tablets?|pills?|medicines|medication|meds|dose|doses|dosage|symptoms?|"
                    r"insomnia|anxiety|depress\w*|breath\w*|chest|"
                    r"stomach|calories|drive after|side effects?|"
                    # common medicines - also those not on the medicine sheet (QA 63: "Metformin vs insulin")
                    r"paracetamol|acetaminophen|crocin|dolo|calpol|ibuprofen|brufen|combiflam|aspirin|disprin|"
                    r"cetirizine|metformin|insulin|amoxicillin|azithromycin|antibiotics?|omeprazole|pantoprazole|"
                    r"ranitidine|atorvastatin|statins?|amlodipine|losartan|telmisartan|levothyroxine|thyroxine|"
                    r"montelukast|salbutamol|inhalers?|antacids?|vitamins?|supplements?|steroids?|prednisolone|"
                    r"diclofenac|naproxen|ors|"
                    # Hinglish (review 62)
                    r"dawa|dawai|dawaai|ilaaj|ilaj|dard|bukhar|bukhaar|khansi|khaansi|ulti|chakkar|neend|bimari|"
                    r"beemari|goli|aspatal|chot|tika|teeka)\b|" +
                    _deva(HINDI_HEALTH, whole=False), re.I)
# health TOPICS - a health message too (owner decision 2026-11-19: no news for any health message unless asked)
HEALTH_TOPIC = re.compile(r"\b(infection|surgery|operation|doctors?|hospitals?|disease|diseases|cancer|hiv|aids|tb|"
                          r"tuberculosis|covid|vaccin\w*|treatment|therapy|injury|injured|wound|fracture|kidney|liver|"
                          r"stroke|seizure|scan|x-ray|mri|ecg|medicine)\b", re.I)


# health words that are also everyday / sports words ("Test match", "Heart of Asia award", "sugar prices"): a health
# question only when no competition is in the message (QA 62 / QA 63)
HEALTH_AMBIG = re.compile(r"\b(test|tests|heart|sugar|weight|pressure|stress|sleep|diet)\b", re.I)
# "final", "title", "score", "result" are everyday medical words too ("the final dose", "a normal HbA1c result"): they
# are a time cue (recent news) only in a competition / election. ("score" / "results" alone still look a question up
# in Wikipedia, as before - the background grounds health answers.)
RESULT_WORDS = re.compile(r"\b(finals?|title|scores?|results?)\b", re.I)
CONTEST = re.compile(r"\b(match(es)?|games?|cup|league|tournament|championship|series|race|team|teams|olympics?|ipl|"
                     r"cricket|award|awards|trophy|medal|medals|election|elections|vote|votes|beat|beats|vs|versus|"
                     r"winners?|won(?!['’])|wins|champions?|semi-?final)\b", re.I)
NEWSY = re.compile(r"\b(news|headlines?|happening|going on in the world)\b", re.I)


# Strong cues always mean "the world now"; weak time words ("today", "tonight", ...) only when the message is
# not small talk about the person or Nancy ("How are you today?" looked up Wikipedia - 2026-11-11).
OFFICE = (r"who (is|are) the (current |new )?(president|(\w+ )?minister|governor|chief justice|mayor|"
          r"ceo|chairman|owner|coach|champion|captain|leader)")
STRONG = re.compile(r"\b(latest|news|headlines?|just happened|20[2-9]\d|" + OFFICE +
                    r"|who won|score|results?|weather|price of)\b", re.I)
# who holds an office now is current affairs: recent news too (2026-11-19: Bihar's chief minister changed this month)
OFFICE_NOW = re.compile(r"\b" + OFFICE + r"\b", re.I)
# the date / time is in Nancy's own note - never a web lookup ("What day of the week is it today?" searched the news)
DATE_TIME = re.compile(r"\bwhat (day|date|time)( of the week)?( is it| is today| today)?\b|\bwhat about later\b|"
                       r"\bwhat('?s| is) the (date|time|day)( today| now| of the week)?\b", re.I)
PERSONAL = re.compile(r"\b(you|your|yourself|i|i'm|im|i am|my|me|we|our|us)\b", re.I)
# review 62: Hindi and Hinglish are Nancy's languages too. Hinglish pronouns only in a Hinglish message ("the main news")
PERSONAL_HI = re.compile(_deva(["मैं", "मैंने", "मुझे", "मुझको", "मेरा", "मेरी", "मेरे", "हम", "हमें", "हमने", "हमारा",
                                "हमारी", "हमारे", "आप", "आपका", "आपकी", "आपके", "अपना", "अपनी", "अपने"]))
PERSONAL_ROMAN = re.compile(r"\b(main|mai|maine|mujhe|mujhko|mera|meri|mere|hum|hame|hamein|humein|humne|hamne|hamara|"
                            r"humara|hamari|humari|hamare|humare|aap|aapka|aapki|aapke|apna|apni|apne)\b", re.I)
FILLER_HI = re.compile(_deva(["में", "को", "हुई", "हुआ", "हुए", "क्या", "है", "हैं", "था", "थी", "थे", "अब", "से", "का",
                              "की", "के", "और", "तो", "भी", "नया", "नई", "नए", "कब", "कैसे", "क्यों"]))
FILLER_ROMAN = re.compile(r"\b(mein|ko|hui|hua|hue|kya|hai|hain|tha|thi|ab|se|ka|ki|ke|aur|bhi|naya|nayi|nai|kab|"
                          r"kaise|kyon|kyun)\b", re.I)


def _roman_hindi(text):
    try:
        import hinglish
        return hinglish.is_roman_hindi(text or "")
    except Exception:  # noqa: BLE001
        return False


def is_personal(text):
    """About the person - in English, Hindi or Hinglish (review 62)."""
    t = text or ""
    return bool(PERSONAL.search(t) or PERSONAL_HI.search(t) or (_roman_hindi(t) and PERSONAL_ROMAN.search(t)))
WORLD = re.compile(r"\b(who|which team|what happened|election|match|game|stock|market|government)\b", re.I)


def wants_lookup(text, mode="auto"):
    if mode == "off":
        return False
    if EXPLICIT.search(text) or EXPLICIT_ANY.search(text):
        return True
    if mode != "auto":
        return False
    if DATE_TIME.search(text) and not STRONG.search(text):
        return False                                          # Nancy knows the date and time herself
    if is_health(text) and own_situation(text) and not NEWS_WORD.search(text):
        return False                                          # someone's own health: nothing leaves the PC (owner)
    if STRONG.search(text):
        return True
    if TIMELY.search(text) or _timely_hi(text) or (RESULT_WORDS.search(text) and CONTEST.search(text)) or \
            (player_availability(text) and not is_health(text)):     # a player's availability is current (review 71)
        return not is_personal(_asked_part(text)) or bool(WORLD.search(text))   # "I heard ..." (QA 68)
    return False


def clean_query(text):
    q = EXPLICIT.sub("", text)
    q = EXPLICIT_ANY.sub(" ", q)
    q = POLITE.sub(" ", q)                                     # "do you know", "I want to know" ... (QA 67)
    q = REPORTER.sub(" ", q)                                   # "I heard", "my brother says" ... (QA 68)
    q = FILLER_HI.sub(" ", REPORTER_HI.sub(" ", POLITE_HI.sub(" ", q)))   # the same in Hindi (review 69)
    q = re.sub(r"\b(please|can you|could you|tell me|nancy|what('s| is) the|about|for me|on (the web|wikipedia|"
               r"the internet))\b", " ", q, flags=re.I)
    q = re.sub(r"[?!.]+", " ", q)
    q = re.sub(r"^\s*(for|on)\s+", "", q, flags=re.I)
    return re.sub(r"\s+", " ", q).strip() or text.strip()


def _get(url, timeout=6):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def wiki_search(query, n=3, chars=700):
    q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "srlimit": n,
                                "format": "json", "srprop": ""})
    hits = _get(f"{WIKI}/w/api.php?{q}").get("query", {}).get("search", [])
    titles = [h["title"] for h in hits]
    if not titles:
        return []
    q = urllib.parse.urlencode({"action": "query", "prop": "extracts|info", "inprop": "url", "exintro": 1,
                                "explaintext": 1, "titles": "|".join(titles), "format": "json", "redirects": 1})
    pages = _get(f"{WIKI}/w/api.php?{q}").get("query", {}).get("pages", {})
    by_title = {p.get("title"): p for p in pages.values()}
    out = []
    for t in titles:
        p = by_title.get(t)
        if not p or not p.get("extract"):
            continue
        out.append({"title": t, "text": p["extract"][:chars].strip(), "url": p.get("fullurl", f"{WIKI}/wiki/" + t.replace(" ", "_")),
                    "source": "Wikipedia"})
    return out


_NEWS_CACHE = {"t": 0.0, "items": []}


def wiki_news(n=5):
    import time
    if time.time() - _NEWS_CACHE["t"] < 1800 and _NEWS_CACHE["items"]:
        return _NEWS_CACHE["items"][:n]
    d = datetime.datetime.now(datetime.timezone.utc)
    for back in range(0, 3):          # today's feed can be empty early in the UTC day
        day = d - datetime.timedelta(days=back)
        try:
            feed = _get(f"{WIKI}/api/rest_v1/feed/featured/{day:%Y/%m/%d}")
        except Exception:  # noqa: BLE001
            continue
        items = feed.get("news") or []
        out = []
        for it in items[:n]:
            story = re.sub(r"<[^>]+>", "", it.get("story", "")).strip()
            links = it.get("links") or []
            url = links[0].get("content_urls", {}).get("desktop", {}).get("page") if links else None
            out.append({"title": "In the news", "text": story, "url": url or f"{WIKI}/wiki/Portal:Current_events",
                        "source": f"Wikipedia In the news ({day:%d %b %Y})"})
        if out:
            _NEWS_CACHE.update(t=time.time(), items=out)
            return out
    return []


def google_news(query=None, n=4, window="7d"):
    """F33: real, dated news headlines (free public Google News RSS; no key). Topic search when a topic is given
    (published within `window`; None = any date), otherwise the top headlines. Returns [{title, text, url, source}]."""
    import xml.etree.ElementTree as ET
    base = "https://news.google.com/rss"
    url = (f"{base}/search?" + urllib.parse.urlencode({"q": query + (f" when:{window}" if window else ""),
                                                         "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})) if query else \
        f"{base}?hl=en-IN&gl=IN&ceid=IN:en"
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=6) as r:
        root = ET.fromstring(r.read())
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(" - " + src)]
        date = (it.findtext("pubDate") or "")[:16]
        out.append({"title": title, "text": f"{title} ({src}, {date})", "url": it.findtext("link") or "",
                    "source": src or "Google News"})
        if len(out) >= n:
            break
    return out


def bing_news(query, n=4):
    """F33 (owner 2026-11-19 "option 1"): Bing News RSS - free, no key; relevance first, ANY date, with a one-to-two-
    line summary of each article and its REAL address (Google News links cannot be opened by a program).
    Returns [{title, text, url, source}] - the text carries the date."""
    import xml.etree.ElementTree as ET
    url = "https://www.bing.com/news/search?" + urllib.parse.urlencode({"q": query, "format": "rss", "mkt": "en-IN"})
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=6) as r:
        root = ET.fromstring(r.read())
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = it.findtext("link") or ""
        real = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
        src = next((c.text or "" for c in it if c.tag.endswith("}Source")), "").strip() or \
            urllib.parse.urlparse(real).netloc.replace("www.", "")
        date = (it.findtext("pubDate") or "")[:16]
        summary = re.sub(r"\s+", " ", it.findtext("description") or "").strip()
        out.append({"title": title, "text": f"{summary or title} ({src}, {date})", "url": real,
                    "source": src or "Bing News"})
        if len(out) >= n:
            break
    return out


def article_summary(url, timeout=2, chars=400):     # 2 s: the slowest step of a news answer (Bing's summary stays)
    """The article page's own summary (its og / meta description) - short and clean, unlike the page text (menus,
    language lists). Many sites block programs: then None, and the feed's summary stays."""
    import html as _html
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        page = r.read(300_000).decode("utf-8", "replace")
    m = re.search(r"<meta[^>]+(?:property|name)=[\"'](?:og:description|description)[\"'][^>]+content=[\"']([^\"']{40,})",
                  page, re.I) or \
        re.search(r"<meta[^>]+content=[\"']([^\"']{40,})[\"'][^>]+(?:property|name)=[\"'](?:og:description|description)",
                  page, re.I)
    return _html.unescape(m.group(1)).strip()[:chars] if m else None


NEWS_WORD = re.compile(r"\b(news|headlines?)\b", re.I)     # the person SAYS "news" (owner decision 2026-11-19)


def is_health(text):
    """The message mentions HEALTH: a medicine, a symptom, a condition or a health topic (injury, surgery, hospital,
    vaccine, covid ...); an ambiguous word (test, heart, sugar ...) only when no competition is in it (QA 62). Owner
    decision 2026-11-19: such a message never goes to a news service unless the person says "news" or asks to search."""
    t = re.sub(r"\bOperation\s+[A-Z]\w*", " ", text or "")   # a named operation ("Operation Sindoor") is not surgery
    if HEALTH.search(t) or _medicine_sheet(t):
        return True                                           # a medicine / symptom / condition: always health
    if HEALTH_TOPIC.search(t):
        # owner decision 2026-11-19 (narrowed by review 71 / QA 71): a PLAYER'S AVAILABILITY is sport ("Is Bumrah
        # playing today after his injury?") - a bare injury word, an availability question, no advice, no local
        # setting, nobody's own situation. Anything else about an injury stays health (a private person's recovery).
        topics = {m.group(0).lower() for m in HEALTH_TOPIC.finditer(t)}
        own = _asked_part(t)
        if topics <= INJURY_TOPICS and player_availability(t) and not INJURY_ADVICE.search(t) and \
                not (LOCAL_SETTING.search(t) or LOCAL_PLACE.search(t)) and not (
                ABOUT_EN.search(own) or ABOUT_HI.search(own) or OWN_EN.search(own) or OWN_HI.search(own) or
                (_roman_hindi(t) and (ABOUT_ROMAN.search(own) or OWN_ROMAN.search(own)))):
            return False
        return True
    return bool(HEALTH_AMBIG.search(t)) and not CONTEST.search(t)


INJURY_TOPICS = {"injury", "injured"}                   # bare injury words only (treatment details stay health)
# whether a player plays - not "can he play (again)" (advice)
AVAILABILITY = re.compile(r"\b(is|are) \w+( \w+)? (playing|fit|available)\b|\bwill (\w+ ){1,2}play in the "
                          r"(final|match|series|game|tournament|test|odi|t20|world cup)\b|\b(in|out of|from) the "
                          r"(squad|team|playing xi|playing eleven)\b|\bruled out\b|\bmiss(es|ing)? the (match|series|"
                          r"game|final|tournament|test|season)\b|\bfit for the (match|series|game|final|tournament)\b|"
                          r"\bselected (in|for) the (squad|team|playing xi)\b", re.I)
# a SPORT word with it (QA 72 / review 72: "Is the pharmacy available on Sunday?", "Are the Sharmas available for
# dinner?" are everyday remarks, not a player's availability)
SPORT_WORD = re.compile(r"\b(playing|plays|played|match(es)?|final|team|teams|series|squad|playing xi|innings|"
                        r"tournament|ipl|cricket|football|hockey|tennis|world cup|odi|t20|test|season|fixture|league|"
                        r"cup|olympics?)\b", re.I)


def player_availability(text):
    """A question about whether a player plays: an availability phrase AND a sport word."""
    return bool(AVAILABILITY.search(text or "") and SPORT_WORD.search(text or ""))
INJURY_ADVICE = re.compile(r"\b(when can|can (he|she|they|i)|should|how long|is it safe|recover\w*|heal\w*|pain\w*|"
                           r"walk\w*|treat\w*|what (should|to do)|rest|again)\b", re.I)
LOCAL_SETTING = re.compile(r"\b(school|college|university|local|colony|society|club|gully|street|park|our|"
                           r"neighbou?rhood|office|tuition|academy)\b", re.I)
LOCAL_PLACE = re.compile(r"\bfrom [A-Z][a-z]+")         # a capitalised place - not "dropped from the squad" (review 72)


def _medicine_sheet(t):
    """A medicine on Nancy's medicine sheet (found next to this file from any working folder)."""
    try:
        import os
        import sys
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import medicine_facts
        return bool(medicine_facts.facts_for(t))
    except Exception:  # noqa: BLE001 - the sheet is optional here
        return False


def background_only(text):
    """The lookup for this message is only BACKGROUND (a personal or health message the person did not ask to search):
    finding nothing must not make Nancy say she could not find anything - she answers as she would without it."""
    personal = about_person(text)
    if EXPLICIT.search(text or "") or EXPLICIT_ANY.search(text or ""):
        return False
    return personal or (is_health(text) and not NEWS_WORD.search(text or ""))


# someone's OWN situation (owner decision 2026-11-19 "middle way"): I / my, he / she, a family word - in English, Hindi
# and Hinglish (Hinglish only in a Hinglish message: "beta blockers" is English)
THIRD_EN = re.compile(r"\b(he|she|his|her|him|hers)\b", re.I)          # (QA 68: in a HEALTH message only)
THIRD_HI = re.compile(_deva(["वह", "वो", "उसे", "उसको", "उसका", "उसकी", "उनका", "उनकी", "उन्हें", "उसने", "उन्होंने"]))
THIRD_ROMAN = re.compile(r"\b(usko|uska|uski|unka|unki|unhe|woh|usne|unhone)\b", re.I)
# Hindi / Hinglish time cues (review 69 Low) - "today", "latest", "news", "who won", "resigned"
TIMELY_HI = re.compile(_deva(["आज", "कौन जीता", "कौन जीती"]) + "|" +
                       _deva(["ताज़ा", "ताजा", "ख़बर", "खबर", "समाचार", "इस्तीफ़", "इस्तीफ"], whole=False))
NEWS_HI = re.compile(_deva(["ख़बर", "खबर", "समाचार"], whole=False))
TIMELY_ROMAN = re.compile(r"\b(aaj|taaza|taza|khabar|khabrein|samachar|kaun jeeta|kaun jeeti|istifa|isteefa)\b",
                          re.I)


def _timely_hi(text):
    """A Hindi time cue - or a Hinglish one in a Hinglish message ("aaj" is not English)."""
    return bool(TIMELY_HI.search(text or "") or (_roman_hindi(text) and TIMELY_ROMAN.search(text or "")))
OWN_EN = re.compile(r"\b(husband|wife|son|sons|daughters?|father|mother|mom|mum|mummy|dad|"
                    r"daddy|papa|parents?|brother|sister|siblings?|grand(mother|father|ma|pa|son|daughter)|uncle|aunt|"
                    r"aunty|nephew|niece|cousin|friend|child|children|baby|kid|kids|boyfriend|girlfriend|fianc[eé]e?|"
                    r"colleague|neighbou?r|in-laws?)\b", re.I)
OWN_HI = re.compile(_deva(["माँ", "मां", "माता", "पापा", "पिता", "पिताजी", "पति", "पत्नी", "बेटा", "बेटी", "बेटे", "भाई",
                           "बहन", "दादी", "दादा", "नानी", "नाना", "बच्चा", "बच्ची", "बच्चे", "दोस्त", "ससुर", "सास",
                           "चाचा", "चाची", "मामा", "मामी", "बुआ"]))
OWN_ROMAN = re.compile(r"\b(mummy|mumma|papa|pitaji|maa|maan|ammi|abbu|pati|patni|beta|beti|bhai|bhaiya|behen|bahen|"
                       r"didi|dadi|dada|nani|nana|bachcha|bacche|dost|sasur|saas|chacha|chachi|mama|mami|bua)\b",
                       re.I)
# REPORTING what was heard is not being the subject (QA 68: "I heard the Nvidia CEO resigned, why?", "Who won the IPL
# final 2026? My brother says RCB.")
REPORTER = re.compile(r"\b(i (heard|read|saw|think|believe|guess|was told|have heard|have read)( that)?|someone "
                      r"(told me|said)|(my|our) (\w+ ){0,2}(says|said|told me|thinks|thought|claims|claimed|feels|"
                      r"reckons)( that)?|according to (my|our) \w+|maine (suna|padha|dekha)( ki| hai ki)?)\b", re.I)
REPORTER_HI = re.compile(_deva(["मैंने सुना कि", "मैंने सुना है कि", "मैंने सुना", "मैंने पढ़ा कि", "मैंने पढ़ा",
                                "मैंने देखा कि"]))


# polite phrasing - how people ASK, not what they are about (QA 67: "Do you know who won the IPL final 2026?",
# "Can you tell me who is the chief minister of Bihar now?", "I want to know who won the Test match today." got no
# search). "you / your" (आप, aap) is Nancy, never the person.
POLITE = re.compile(r"\b(do you (know|have any idea)|(can|could|would|will) you( please)?( tell me| let me know)?|"
                    r"please tell me|tell me|let me know|show me|give me|i (want|wanted|would like|'d like) to "
                    r"(know|ask)|i wonder( if| whether)?|i('m| am) curious( to know)?|you know|please|"
                    r"mujhe (batao|bataiye|batayiye|bataye)|batao|bataiye|kya aap (jaante|jaanti|jante|janti) (ho|hain))"
                    r"\b", re.I)
POLITE_HI = re.compile(_deva(["मुझे बताइए", "मुझे बताओ", "मुझे बताएं", "बताइए", "बताओ", "बताएं", "क्या आप जानती हैं",
                              "क्या आप जानते हैं"]))
ABOUT_EN = re.compile(r"\b(i|i'm|im|i am|i've|ive|i'd|i'll|my|me|mine|myself|we|we're|our|ours|us)\b", re.I)
ABOUT_HI = re.compile(_deva(["मैं", "मैंने", "मुझे", "मुझको", "मेरा", "मेरी", "मेरे", "हम", "हमें", "हमने", "हमारा",
                             "हमारी", "हमारे", "अपना", "अपनी", "अपने"]))
ABOUT_ROMAN = re.compile(r"\b(main|mai|maine|mujhe|mujhko|mera|meri|mere|hum|hame|hamein|humein|humne|hamne|hamara|"
                         r"humara|hamari|humari|hamare|humare|apna|apni|apne)\b", re.I)


def about_person(text):
    """About a person - the speaker (I / me / my / we) or a family member as the subject, in English, Hindi or Hinglish;
    he / she / his / her only in a health message. Polite phrasing ("do you know", "tell me", "I want to know"),
    reporting ("I heard", "my brother says") and "you" (Nancy) do not count (QA 67 / QA 68)."""
    t = _asked_part(text)
    roman = _roman_hindi(text)
    if ABOUT_EN.search(t) or ABOUT_HI.search(t) or OWN_EN.search(t) or OWN_HI.search(t) or \
            (roman and (ABOUT_ROMAN.search(t) or OWN_ROMAN.search(t))) or _reports_about_family(text):
        return True                                           # I / my / we / a family word as the SUBJECT
    # he / she / his / her: someone's situation in a HEALTH message ("when can he walk?") - in current affairs they are
    # the public figure asked about ("Did Virat Kohli announce his retirement today?", QA 68)
    return is_health(text) and bool(THIRD_EN.search(t) or THIRD_HI.search(t) or (roman and THIRD_ROMAN.search(t)))


def _reports_about_family(text):
    """A reporting phrase that names a family member and goes on about THEM ("My son Aarav says he was arrested ...",
    review 69) - not "My brother says RCB" (a public claim)."""
    t = POLITE_HI.sub(" ", POLITE.sub(" ", text or ""))
    roman = _roman_hindi(text)
    for m in list(REPORTER.finditer(t)) + list(REPORTER_HI.finditer(t)):
        said_by = m.group(0)
        if not (OWN_EN.search(said_by) or OWN_HI.search(said_by) or (roman and OWN_ROMAN.search(said_by))):
            continue
        after = " ".join(t[m.end():].split()[:4])
        if THIRD_EN.search(after) or THIRD_HI.search(after) or (roman and THIRD_ROMAN.search(after)):
            return True
    return False


def _asked_part(text):
    """The message without polite phrasing and without reporting ("I heard ...", "my brother says ...")."""
    t = POLITE_HI.sub(" ", POLITE.sub(" ", text or ""))
    return REPORTER_HI.sub(" ", REPORTER.sub(" ", t))


def own_situation(text):
    """About someone's own situation - the person's, a family member's, a friend's, his / hers (owner decision
    2026-11-19): a health message like this is not looked up at all unless they say "news" or ask for a search."""
    return about_person(text)


_HINDI_TERM = re.compile(_deva(HINDI_HEALTH, whole=False) + rf"[\w{DEVA}]*")


def health_terms(text):
    """KEEP-LIST (review 66): only the health terms of a message - English, Hindi and Hinglish health words, health
    topics, medicine names - in their order. Nothing else may leave the PC for a health / personal message the person
    did not ask to search (names in any script have no reliable mark: Hindi has no capitals, Hinglish is lower case)."""
    t = re.sub(r"\bOperation\s+[A-Z]\w*", " ", text or "")
    found = []
    pats = [HEALTH, HEALTH_TOPIC, _HINDI_TERM]
    if not CONTEST.search(t):
        pats.append(HEALTH_AMBIG)
    try:
        import medicine_facts
        pats += [pat for pat, _fact in medicine_facts.FACTS.values()]
    except Exception:  # noqa: BLE001
        pass
    for pat in pats:
        for m in pat.finditer(t):
            found.append((m.start(), m.group(0).strip()))
    out, seen = [], set()
    for _pos, term in sorted(found):
        if term and term.lower() not in seen and not any(term.lower() in o.lower() for o in out):
            seen.add(term.lower())
            out.append(term)
    return " ".join(out)


QUESTION_WORDS = {"what", "what's", "is", "are", "am", "can", "could", "how", "when", "why", "where", "which", "who",
                  "whom", "should", "shall", "does", "do", "did", "will", "would", "has", "have", "had", "was", "were",
                  "the", "a", "an", "my", "i", "i'm", "please", "tell", "any", "it", "its", "it's", "if", "and", "or",
                  "after", "before", "since", "for", "with"}


def _drop_name(m):
    """A capitalised word goes (a name, a place, a hospital) unless it is a question word or a health term (TB,
    HbA1c, HIV - the topic itself)."""
    w = m.group(0)
    bare = re.sub(r"['’]s$", "", w)
    if w.lower() in QUESTION_WORDS or HEALTH.fullmatch(bare) or HEALTH_TOPIC.fullmatch(bare) or \
            HEALTH_AMBIG.fullmatch(bare):
        return w
    return " "


def public_query(q, roman_hindi=False, strict=True):
    """What may leave the PC for a message about the person or someone's health: without "I / my / me ..." (also
    Hindi / Hinglish), without any number (a reading, an age, a year, a dose; Devanagari digits too) and the Hindi /
    Hinglish filler - only the topic (review 61 / 62). strict (the person did not ask for news or a search): also
    without NAMES (any capitalised word inside the sentence), "today / yesterday / tomorrow" and he / she / his / her
    (review 65 / QA 65: "Ramesh Kumar had surgery today at AIIMS Patna ..." went to Google News and Bing)."""
    if strict:
        q = re.sub(r"\b[A-Z][\w’']*", _drop_name, q)          # names - also the first word ("Ramesh had surgery")
        q = re.sub(r"\b(today|tonight|yesterday|tomorrow|he|she|his|her|him|hers|they|them|their)\b", " ", q,
                   flags=re.I)
    q = PERSONAL.sub(" ", q)
    q = PERSONAL_HI.sub(" ", q)
    q = FILLER_HI.sub(" ", q)
    if roman_hindi:
        q = PERSONAL_ROMAN.sub(" ", q)
        q = FILLER_ROMAN.sub(" ", q)
    q = re.sub(r"[०-९]+([.,:/][०-९]+)*", " ", q)
    q = re.sub(r"\b\d+([.,:/]\d+)*\s*(%|mg|ml|kg|mmol|mg/dl|years?|yrs?|days?|weeks?|months?)?", " ", q, flags=re.I)
    q = re.sub(r"\b(was|were|am|is|are|be|been|have|has|had|got|get|came back( at)?|feel|feeling|should|can|could|"
               r"what|how|that|this|bad|in|at|of|to|a|an|and|or|so|the)\b", " ", q, flags=re.I)
    return re.sub(r"\s+", " ", q).strip(" ,.?")


def _same_story(a, b):
    """The SAME article in both feeds (near-identical headline) - not two outlets' reports of one event, which share
    most of their words ("India", "Pakistan", "Asia", "final") and are both worth keeping."""
    wa = set(re.findall(r"[a-z0-9]{3,}", a.lower()))
    wb = set(re.findall(r"[a-z0-9]{3,}", b.lower()))
    return bool(wa and wb) and len(wa & wb) / max(len(wa), len(wb)) >= 0.9


def _repeats(summary, text):
    """The article's own summary says what the feed's summary already says (Bing's is often that same sentence,
    cut short) - then it adds nothing."""
    def norm(t):
        return " ".join(re.findall(r"[a-z0-9]+", t.lower()))
    a, b = norm(summary), norm(re.sub(r"\s*\([^()]*\)\s*$", "", text))     # without the feed's "(source, date)"
    same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return same >= min(40, len(a), len(b))


def topic_news(topic, n=4):
    """Google News + Bing News for a topic AT THE SAME TIME (each may fail alone); Google widened to any date when the
    last 7 days had nothing; the top Bing article's own summary read meanwhile. Alternating Bing (summaries with
    details) and Google (headlines), Bing first, without the same story twice; at most n."""
    import concurrent.futures as cf
    import time as _time
    ex = cf.ThreadPoolExecutor(max_workers=3)
    try:
        g = ex.submit(_safe, google_news, topic, n)
        b = ex.submit(_safe, bing_news, topic, n)
        bing = b.result()
        top = ex.submit(_safe_one, article_summary, bing[0]["url"]) if bing and bing[0].get("url") else None
        deadline = _time.time() + ARTICLE_WAIT                 # the WHOLE article fetch, not each network step
        goog = g.result() or _safe(google_news, topic, n, None)
        try:
            summary = top.result(timeout=max(0.0, deadline - _time.time())) if top is not None else None
        except cf.TimeoutError:
            summary = None                                    # a slow site: Bing's summary stays
    finally:
        ex.shutdown(wait=False)                               # a slow article finishes in the background, unused
    if summary and bing and not _repeats(summary, bing[0]["text"]):
        bing[0] = dict(bing[0], text=f"{bing[0]['text']} {summary}")
    out = []
    for pair in zip(bing + [None] * len(goog), goog + [None] * len(bing)):   # alternate: Bing, Google, Bing, ...
        for item in pair:
            if item and not any(_same_story(item["title"], o["title"]) for o in out):
                out.append(item)
    return out[:n]


def _safe_one(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001
        return None


MAX_RESULTS = 6
ARTICLE_WAIT = 2.0          # the top article's summary may hold a news answer up at most this long
NEWS_TOPIC = re.compile(r"\b(news|headlines?|latest|update|updates|happening|happened)\b", re.I)


def _safe(fn, *a, **kw):
    """One source failing (timeout, bad answer) must not throw away the results of the others."""
    try:
        return fn(*a, **kw) or []
    except Exception:  # noqa: BLE001
        return []


def lookup(text):
    """Returns (context_message_text, sources[list of (label, url)]) or (None, []) when nothing was found.
    Kept short on purpose: the local model runs on the CPU, so every extra word of context costs time."""
    results = []
    newsy = bool(NEWSY.search(text) or NEWS_TOPIC.search(text) or NEWS_HI.search(text) or
                 (_roman_hindi(text) and re.search(r"\b(khabar|khabrein|samachar)\b", text, re.I)))
    # recent news only for questions about recent EVENTS (time words, a year, a winner, results of a competition /
    # election) - not for "weather" / "price of" / a health "score" or "result" (Wikipedia background, as before)
    timely = newsy or bool(TIMELY.search(text) or _timely_hi(text) or OFFICE_NOW.search(text) or
                           (player_availability(text) and not is_health(text)) or
                           (RESULT_WORDS.search(text) and CONTEST.search(text)))
    personal = about_person(text)                              # polite phrasing / "you" do not count (QA 67)
    asked = bool(EXPLICIT.search(text) or EXPLICIT_ANY.search(text))
    health = is_health(text)
    said_news = bool(NEWS_WORD.search(text))
    # PRIVACY (review 61) + owner decision 2026-11-19: a message about the person never goes to a news service unless
    # they ask for a search; a message that mentions HEALTH never does unless they say "news" or ask for a search
    if (personal and not asked) or (health and not (asked or (said_news and not personal))):
        timely = newsy = False
    q = clean_query(text)
    if (personal or health) and not (asked or (said_news and not personal)):
        # KEEP-LIST (review 66): only the health terms that matched leave the PC - names in any script, places,
        # numbers and filler stay ("रमेश कुमार को 2026 में कैंसर हुआ, इलाज क्या है?" -> "कैंसर इलाज")
        q = health_terms(text)
    elif personal or health:
        q = public_query(q, _roman_hindi(text), strict=False)  # they asked: their topic, without their own words
    topic = re.sub(r"\b(what('s| is)|who('s| is| are| was| were)?|the|latest|news|headlines?|about|on|any|today|"
                   r"today's|current|recent|update[s]?|happening|happened|in the world|tell me|me|is there|are there|"
                   r"main|top|big|biggest|major|important|breaking)\b", " ", q, flags=re.I)
    topic = re.sub(r"\s+", " ", topic).strip(" ?.,")
    if timely and topic:
        # a time-sensitive question about something (docs/Listening_Rules.md "Web lookup", 2026-11-19): Google News
        # for that topic FIRST, whether or not it says "news" - Wikipedia lags behind recent events (sports results)
        news = topic_news(topic, 4)                           # Google News + Bing News together (owner "option 1")
        results += news
        if not news and not newsy:
            results += _safe(wiki_news, 4)                    # nothing recent found: the general feed, as before
    elif newsy:
        results += _safe(google_news, None, 4)                # "what's the latest news": top headlines
        results += _safe(wiki_news, 3)
    elif timely:
        results += _safe(wiki_news, 4)
    if q and not (newsy and len(topic.split()) <= 1):
        # background (a failure keeps the news); one article when news was found - with two, the small model said
        # "according to Wikipedia" for a fact from Al Jazeera (2026-11-19)
        found = any(not r["source"].startswith("Wikipedia") for r in results)
        results += _safe(wiki_search, topic or q, n=1 if found else 2, chars=400)
    results = results[:MAX_RESULTS]                           # short: the local model runs on the CPU
    if not results:
        return None, []
    today = datetime.date.today().strftime("%d %B %Y")
    lines = [f"Web results fetched today ({today}). These are newer than your training, so trust them over your "
             f"own memory. Answer the question FROM THEM: summarise the most relevant one or two in your own words and "
             f"name where it comes from - the source written at the start of THAT line (for example 'according to Al "
             f"Jazeera'). Each result has its date: prefer the newest that answers the question. Only if none of them "
             f"is about the question, say you could not find it. Do not write links."]
    if background_only(text):
        # background for a personal / health message the person did not ask to search: it may help, it must not
        # decide the answer ("I couldn't find any information about Ramesh's surgery", live 2026-11-19)
        lines = ["Background from Wikipedia - use it only if it helps. Answer the question as you normally would, do "
                 "not say that you searched or could not find something, and do not write links."]
    for i, r in enumerate(results, 1):
        lines.append(f"[{i}] source: {r['source']} | {r['title']}: {r['text']}")
    sources, seen = [], set()
    for r in results:
        if r["url"] and r["url"] not in seen:
            seen.add(r["url"])
            sources.append((r["title"], r["url"]))
    return "\n".join(lines), sources[:4]


STOP = {"wikipedia", "world", "championship", "united", "states", "the", "and", "with", "from", "news"}


def used_sources(sources, answer, question=""):
    """Keep only links whose article name shares a distinctive word with the answer (none if she declined). Words of
    the question itself do not count (every NASA headline shares "nasa" with an answer about NASA)."""
    asked = set(re.findall(r"[a-z0-9]{4,}", question.lower()))
    words = set(re.findall(r"[a-z0-9]{4,}", answer.lower())) - asked
    keep = []
    for title, url in sources:
        slug = urllib.parse.unquote(url.rsplit("/", 1)[-1]).replace("_", " ").lower()
        toks = {w for w in re.findall(r"[a-z0-9]{4,}", slug + " " + title.lower()) if w not in STOP and not w.isdigit()}
        if toks & words:
            keep.append((title, url))
    return keep


if __name__ == "__main__":
    import sys
    msg = " ".join(sys.argv[1:]) or "what is the latest news"
    print("wants:", wants_lookup(msg), "| query:", clean_query(msg))
    ctx, src = lookup(msg)
    print(ctx)
    print(src)
