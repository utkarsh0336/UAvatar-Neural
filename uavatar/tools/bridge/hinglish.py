"""F21: Hindi typed in Latin letters ("Hinglish": "aap kaise ho?").

is_roman_hindi(text)  -> True when a Latin-script message is mostly Hindi (common Hindi words that are not English).
to_devanagari(text)   -> Devanagari spelling for the Hindi voice (captions keep the person's Latin style).
                         Frequent words come from a dictionary (correct spelling); other words use a phonetic
                         Hinglish reading (final -a = aa, final -i = ii, "n" before a consonant = nasal, ...).
Standard library only.
"""
import re
import unicodedata

# Correct Devanagari for frequent Hinglish words (several spellings each).
WORDS = {
    "aap": "आप", "ap": "आप", "aapka": "आपका", "aapki": "आपकी", "aapke": "आपके", "aapko": "आपको", "aapne": "आपने",
    "main": "मैं", "mai": "मैं", "mein": "में", "me": "में", "mujhe": "मुझे", "mujhko": "मुझको", "mera": "मेरा",
    "meri": "मेरी", "mere": "मेरे", "hum": "हम", "humein": "हमें", "hamara": "हमारा", "tum": "तुम", "tumhe": "तुम्हें",
    "tumhara": "तुम्हारा", "tumhari": "तुम्हारी", "yeh": "यह", "ye": "ये", "woh": "वह", "wo": "वो", "vo": "वो",
    "is": "इस", "us": "उस", "iska": "इसका", "uska": "उसका", "iski": "इसकी", "uski": "उसकी", "isse": "इससे",
    "usse": "उससे", "unhe": "उन्हें", "unka": "उनका", "apna": "अपना", "apni": "अपनी", "apne": "अपने",
    "hai": "है", "hain": "हैं", "hoon": "हूँ", "hun": "हूँ", "hu": "हूँ", "ho": "हो", "tha": "था", "thi": "थी",
    "the": "थे", "hota": "होता", "hoti": "होती", "hote": "होते", "hona": "होना", "raha": "रहा", "rahi": "रही",
    "rahe": "रहे", "gaya": "गया", "gayi": "गई", "gai": "गई", "gaye": "गए", "kya": "क्या", "kyun": "क्यों",
    "kyon": "क्यों", "kyu": "क्यों", "kyunki": "क्योंकि", "kyonki": "क्योंकि", "kaise": "कैसे", "kaisa": "कैसा",
    "kaisi": "कैसी", "kab": "कब", "kahan": "कहाँ", "kaha": "कहा", "kaun": "कौन", "kitna": "कितना",
    "kitni": "कितनी", "kitne": "कितने", "nahi": "नहीं", "nahin": "नहीं", "nhi": "नहीं", "na": "ना", "haan": "हाँ",
    "han": "हाँ", "ji": "जी", "aur": "और", "or": "और", "lekin": "लेकिन", "magar": "मगर", "par": "पर", "pe": "पे",
    "toh": "तो", "to": "तो", "phir": "फिर", "fir": "फिर", "agar": "अगर", "ki": "की", "ka": "का", "ke": "के",
    "ko": "को", "se": "से", "ne": "ने", "bhi": "भी", "hi": "ही", "sirf": "सिर्फ़", "abhi": "अभी", "aaj": "आज",
    "kal": "कल", "accha": "अच्छा", "acha": "अच्छा", "achha": "अच्छा", "achhi": "अच्छी", "acchi": "अच्छी",
    "achi": "अच्छी", "acche": "अच्छे", "achhe": "अच्छे", "theek": "ठीक", "thik": "ठीक", "kuch": "कुछ",
    "kuchh": "कुछ", "bahut": "बहुत", "bohot": "बहुत", "bahot": "बहुत", "sab": "सब", "sabhi": "सभी", "koi": "कोई",
    "kaafi": "काफ़ी", "kafi": "काफ़ी", "zyada": "ज़्यादा", "jyada": "ज़्यादा", "kam": "कम", "thoda": "थोड़ा",
    "thodi": "थोड़ी", "ek": "एक", "batao": "बताओ", "bataiye": "बताइए", "bataye": "बताएँ", "batati": "बताती",
    "bata": "बता", "karo": "करो", "karna": "करना", "karein": "करें", "karen": "करें", "karu": "करूँ",
    "karun": "करूँ", "karte": "करते", "karti": "करती", "karta": "करता", "kar": "कर", "sakta": "सकता",
    "sakti": "सकती", "sakte": "सकते", "chahiye": "चाहिए", "chahte": "चाहते", "chahti": "चाहती", "wala": "वाला",
    "wali": "वाली", "wale": "वाले", "liye": "लिए", "saath": "साथ", "sath": "साथ", "kaam": "काम", "pata": "पता",
    "samajh": "समझ", "samjha": "समझा", "samjhao": "समझाओ", "samjhaiye": "समझाइए", "dena": "देना", "lena": "लेना",
    "jana": "जाना", "jaana": "जाना", "aana": "आना", "khana": "खाना", "pani": "पानी", "paani": "पानी",
    "neend": "नींद", "sona": "सोना", "dost": "दोस्त", "ghar": "घर", "din": "दिन", "raat": "रात", "subah": "सुबह",
    "shaam": "शाम", "log": "लोग", "logon": "लोगों", "shukriya": "शुक्रिया", "dhanyavaad": "धन्यवाद",
    "dhanyawad": "धन्यवाद", "namaste": "नमस्ते", "namaskar": "नमस्कार", "yaar": "यार", "matlab": "मतलब",
    "zaroor": "ज़रूर", "jaroor": "ज़रूर", "zaroori": "ज़रूरी", "jaruri": "ज़रूरी", "hamesha": "हमेशा",
    "sehat": "सेहत", "sawal": "सवाल", "jawab": "जवाब", "baat": "बात", "baatein": "बातें", "dil": "दिल",
    "achchha": "अच्छा", "madad": "मदद", "dhyan": "ध्यान", "dhyaan": "ध्यान", "khush": "ख़ुश", "pyaar": "प्यार",
    "suniye": "सुनिए", "dekhiye": "देखिए", "dekho": "देखो", "socho": "सोचो", "sochiye": "सोचिए", "hogi": "होगी",
    "hoga": "होगा", "honge": "होंगे", "lagta": "लगता", "lagti": "लगती", "mil": "मिल", "milta": "मिलता",
    "milti": "मिलती", "nancy": "नैन्सी",
}
# English words that Hinglish uses all the time, spelled as Hindi speakers say them.
LOANWORDS = {
    "phone": "फ़ोन", "mobile": "मोबाइल", "stress": "स्ट्रेस", "walk": "वॉक", "doctor": "डॉक्टर", "coffee": "कॉफ़ी",
    "tea": "टी", "chai": "चाय", "screen": "स्क्रीन", "exercise": "एक्सरसाइज़", "problem": "प्रॉब्लम", "time": "टाइम",
    "sleep": "स्लीप", "water": "वॉटर", "health": "हेल्थ", "healthy": "हेल्दी", "office": "ऑफ़िस", "work": "वर्क",
    "ok": "ओके", "okay": "ओके", "please": "प्लीज़", "sorry": "सॉरी", "thanks": "थैंक्स", "thank": "थैंक",
    "you": "यू", "good": "गुड", "idea": "आइडिया", "tips": "टिप्स", "tip": "टिप", "diet": "डाइट", "sugar": "शुगर",
    "music": "म्यूज़िक", "book": "बुक", "laptop": "लैपटॉप", "computer": "कंप्यूटर", "internet": "इंटरनेट",
    "meeting": "मीटिंग", "exam": "एग्ज़ाम", "study": "स्टडी", "class": "क्लास", "school": "स्कूल",
    "college": "कॉलेज", "job": "जॉब", "gym": "जिम", "yoga": "योगा", "breakfast": "ब्रेकफ़ास्ट", "lunch": "लंच",
    "dinner": "डिनर", "routine": "रूटीन", "light": "लाइट", "room": "रूम", "bed": "बेड", "alarm": "अलार्म",
    "minute": "मिनट", "minutes": "मिनट", "hour": "आवर", "hours": "आवर्स", "weight": "वेट", "fitness": "फ़िटनेस",
    "body": "बॉडी", "mind": "माइंड", "relax": "रिलैक्स", "help": "हेल्प", "question": "क्वेश्चन", "answer": "आंसर",
    "simple": "सिंपल", "best": "बेस्ट", "normal": "नॉर्मल", "point": "पॉइंट", "plan": "प्लान", "app": "ऐप",
    "video": "वीडियो", "tv": "टीवी", "online": "ऑनलाइन", "news": "न्यूज़", "weather": "वेदर", "game": "गेम",
    "friend": "फ्रेंड", "family": "फ़ैमिली", "baby": "बेबी", "car": "कार", "bus": "बस", "train": "ट्रेन",
    "feel": "फ़ील", "really": "रियली", "actually": "एक्चुअली", "basically": "बेसिकली", "so": "सो", "but": "बट",
    "because": "बिकॉज़", "and": "एंड", "the": "द", "for": "फ़ॉर", "is": "इज़", "it": "इट", "this": "दिस",
    "that": "दैट", "very": "वेरी", "nice": "नाइस", "great": "ग्रेट", "sure": "श्योर", "yes": "यस", "no": "नो",
}
# Words that mark a Latin-script message as Hindi (excluding ones that are also common English words).
_ENGLISH_TOO = {"main", "me", "is", "us", "the", "to", "or", "hi", "par", "kam", "bata", "log", "din", "dil", "mil",
                "na", "pe", "ho", "ye", "han", "ne", "kar", "ap", "mai", "hu", "kal", "sab", "ek"}
HINDI_MARKERS = set(WORDS) - _ENGLISH_TOO
_WORD = re.compile(r"[A-Za-z]+")


def is_roman_hindi(text):
    if re.search(r"[ऀ-ॿ]", text):
        return False
    words = [w.lower() for w in _WORD.findall(text)]
    if not words:
        return False
    hits = [w for w in words if w in HINDI_MARKERS]
    return len(set(hits)) >= 2 and len(hits) >= 0.3 * len(words) or (len(words) <= 3 and len(hits) >= 1 and
                                                                       len(hits) == len(words))


# ---------------------------------------------------------------- phonetic fallback for other words
_CONS = [("chh", "छ"), ("ksh", "क्ष"), ("kh", "ख"), ("gh", "घ"), ("ch", "च"), ("jh", "झ"), ("th", "थ"),
         ("dh", "ध"), ("ph", "फ"), ("bh", "भ"), ("sh", "श"), ("k", "क"), ("g", "ग"), ("j", "ज"), ("t", "त"),
         ("d", "द"), ("n", "न"), ("p", "प"), ("b", "ब"), ("m", "म"), ("y", "य"), ("r", "र"), ("l", "ल"),
         ("v", "व"), ("w", "व"), ("s", "स"), ("h", "ह"), ("z", "ज़"), ("f", "फ़"), ("q", "क"), ("x", "क्स"),
         ("c", "क")]
_VOW = [("aa", "आ", "ा"), ("ai", "ऐ", "ै"), ("au", "औ", "ौ"), ("ee", "ई", "ी"), ("ii", "ई", "ी"),
        ("oo", "ऊ", "ू"), ("uu", "ऊ", "ू"), ("ei", "ऐ", "ै"), ("a", "अ", ""), ("i", "इ", "ि"), ("u", "उ", "ु"),
        ("e", "ए", "े"), ("o", "ओ", "ो")]
_LONG = {"aa", "ee", "ii", "oo", "uu", "ai", "ei", "au"}


def _tokens(w):
    out, i = [], 0
    while i < len(w):
        for k, v in _CONS:
            if w.startswith(k, i):
                out.append(("c", k, v))
                i += len(k)
                break
        else:
            for k, full, matra in _VOW:
                if w.startswith(k, i):
                    out.append(("v", k, (full, matra)))
                    i += len(k)
                    break
            else:
                i += 1                                   # anything else is dropped
    return out


def _phonetic(w):
    t = _tokens(w.lower())
    s, n = [], len(t)
    for i, (kind, key, val) in enumerate(t):
        nxt = t[i + 1] if i + 1 < n else None
        prev = t[i - 1] if i > 0 else None
        if kind == "v":
            if prev and prev[0] == "c":
                full, matra = val
                if nxt is None and key == "a":
                    matra = "ा"                          # Hinglish final -a is long: "raha", "kaisa"
                elif nxt is None and key == "i":
                    matra = "ी"                          # final -i is long: "pani", "thi"
                s.append(matra)
            else:
                s.append(val[0])
            continue
        if key == "n" and prev and prev[0] == "v" and (nxt is None and prev[1] in _LONG or nxt and nxt[0] == "c"):
            s.append("ं")                                # nasal: "neend", "hain"
            continue
        s.append(val)
        if nxt and nxt[0] == "c":
            s.append("्")                                # consonant cluster
    return "".join(s)


# ---------------------------------------------------------------- Devanagari -> casual Latin (captions)
_R_CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
           "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh",
           "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v",
           "श": "sh", "ष": "sh", "स": "s", "ह": "h", "ळ": "l"}
_R_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh"}
_R_VOW = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o",
          "औ": "au", "ऑ": "o", "ॲ": "e"}
_R_MATRA = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
            "ॉ": "o", "ॅ": "e"}
_R_FIX = {"है": "hai", "हैं": "hain", "मैं": "main", "में": "mein", "नहीं": "nahi", "हूँ": "hoon", "हूं": "hoon",
          "क्या": "kya", "क्यों": "kyon", "यह": "yeh", "वह": "woh", "कहाँ": "kahan", "हाँ": "haan", "ज़्यादा": "zyada",
          "ज्यादा": "zyada", "अच्छा": "accha", "अच्छी": "acchi", "अच्छे": "acche", "मुझे": "mujhe", "कुछ": "kuch",
          "आप": "aap", "आपको": "aapko", "आपका": "aapka", "आपकी": "aapki", "आपके": "aapke", "और": "aur"}


def _roman_word(w):
    w = unicodedata.normalize("NFD", w)                  # precomposed nukta letters (U+0958..095F) -> base + nukta
    if w in _R_FIX:
        return _R_FIX[w]
    # syllables: [consonant(s), vowel] with the inherent "a" marked so schwa deletion can drop it
    units = []                                           # (cons or "", vowel, inherent?)
    i = 0
    while i < len(w):
        ch = w[i]
        if ch in _R_CONS:
            c = _R_CONS[ch]
            if i + 1 < len(w) and w[i + 1] == "़":
                c = _R_NUKTA.get(ch, c)
                i += 1
            nxt = w[i + 1] if i + 1 < len(w) else ""
            if nxt == "्":
                units.append((c, "", False))
                i += 2
                continue
            if nxt in _R_MATRA:
                units.append((c, _R_MATRA[nxt], False))
                i += 2
                continue
            units.append((c, "a", True))
            i += 1
            continue
        if ch in _R_VOW:
            units.append(("", _R_VOW[ch], False))
        elif ch in "ंँ":
            if units:
                c, v, inh = units[-1]
                units[-1] = (c, v + "n", False)
        elif ch == "ः":
            units.append(("", "h", False))
        i += 1
    n = len(units)
    # schwa deletion: first the word-final inherent a, then V C(a) C V in the middle (karana -> karna)
    if n > 1 and units[-1][2]:
        units[-1] = (units[-1][0], "", False)
    out = []
    for k, (c, v, inh) in enumerate(units):
        if inh and 0 < k < n - 1 and units[k - 1][1] and units[k + 1][1] and units[k + 1][0] and \
                not (out and out[-1][2]):
            out.append((c, "", True))
            continue
        out.append((c, v, False))
    s = "".join(c + v for c, v, _ in out)
    s = re.sub(r"ie\b|ie(?=n\b)", "iye", s)                                  # लिए "lie" -> "liye"
    s = re.sub(r"ae\b", "aye", s)                                             # गए "gae" -> "gaye"
    if s.endswith("aa") and len(s) > 2:
        s = s[:-1]                                        # "karnaa" -> "karna", "kaa" -> "ka"
    elif s.endswith("ee") and len(s) > 3:
        s = s[:-2] + "i"                                  # "paanee" -> "paani"
    elif s.endswith("aaee"):
        s = s[:-2] + "i"
    return s


_R_FIX = {unicodedata.normalize("NFD", k): v for k, v in _R_FIX.items()}


def to_roman(text):
    """Devanagari Hindi -> everyday Latin spelling ("आप कैसे हैं?" -> "aap kaise hain?"). Other text is kept."""
    out = re.sub(r"[ऀ-ॣ०-ॿ]+", lambda m: _roman_word(m.group(0)), text)
    out = out.replace("।", ".").replace("॥", ".")
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), out)


def to_devanagari(text):
    def word(m):
        w = m.group(0)
        lw = w.lower()
        return WORDS.get(lw) or LOANWORDS.get(lw) or _phonetic(w)
    out = _WORD.sub(word, text)
    return re.sub(r"\.(\s|$)", r"।\1", out)
