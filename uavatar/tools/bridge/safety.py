"""Emergency safety messages (docs/Listening_Rules.md, "Emergencies"). When the person's message describes an
emergency, Nancy first says one FIXED message in her own words - the local AI did not reliably tell people with
heart-attack signs or suicidal thoughts to get help. The AI's answer follows, unchanged.

Detection (review 32, agreed with the owner): WORDS and STEMS per kind, no grammar and no word order. A kind is
detected when one of its single words appears, or when BOTH halves of one of its pairs appear anywhere in the message
("chest" + "pain", "blood" + "pouring", "pills" + "took" + a quantity). A false alarm costs one conditional sentence
("If this is happening now ..."); a miss can cost a life. Checked against an independent list of real-world phrasings
(safety_phrases.json, written without seeing these patterns) - part of the release gate.

The one narrowing: pills / tablets + "took" need a QUANTITY ("a lot of", "20", "a whole bottle") - "I took my tablets
this morning" is everyday health talk.

Numbers come from bridge_config.json "safety" (default India: 112 for all emergencies, Tele-MANAS 14416 - the national
mental-health line, free, 24 hours)."""
import re


def _r(s):
    return re.compile(s, re.I)


DEFAULTS = {"emergency_number": "112", "crisis_line": "Tele-MANAS", "crisis_number": "14416"}

# shared word groups
_NEG = r"(?:can'?t|cant|cannot|can\s+not|could\s*n'?t|unable|not|no|never|won'?t|isn'?t|doesn'?t|nahi|nhi|nahin|नहीं)"
_PILLS = (r"(?:\bpills?\b|\btablets?\b|\btabs\b|\bcapsules?\b|\bmedicines?\b|\bmedication|\bmeds\b|\bsleeping\s+pills?|"
          r"\bparacetamol|\bdolo\b|\bcrocin\b|\bcalpol\b|\bibuprofen|\bbrufen\b|\bcombiflam|\baspirin|\bdisprin|"
          r"\bdawai|\bdavai|\bdava\b|\bdawa\b|\bgol(?:i|iyan|iyaan|ian)\b|\btablet\b|गोली|गोलियाँ|गोलियां|दवा|दवाई|"
          r"टैबलेट|\bsyrup\b|सिरप)")   # a real medicine word - "bottle" / "strip" are only amounts (QA 33)
_INGEST = (r"(?:\btook\b|\btaken\b|\bswallow\w*|\bdr[au]nk\b|\bdrinking\b|\bate\b|\beaten\b|\bpopped\b|\bhad\b|"
           r"\bgulp\w*|\boverdid\b|\bmixed\b|पी\s*(?:ली|लिया|लीं|गया|गई|गए|ले)|खा\s*(?:ली|लिया|लीं|लिए|गया|गई|गए)|निगल|"
           r"\bpi\s*(?:li|liya|gaya|gayi|gaye)\b|\bkha\s*(?:li|liya|gaya|gayi|gaye|lin)\b|\bnigal\w*)")
_LOTS = (r"(?:\ba\s+lot\b|\blots\b|\bbunch\b|\bhandful\b|\bloads\b|\btoo\s+many\b|\btoo\s+much\b|\bwhole\b|"
         r"\bfull\b|\bentire\b|\bmany\b|\bseveral\b|\bbox(?:es)?\b|\bpacks?\b|\bpackets?\b|\bstrips?\b|"
         r"\bbottles?\b|\b\d{2,}\b|[०-९]{2,}|"
         # QA 34: number words of ten or more ("two tablets" stays everyday talk; "two strips" counts via "strips")
         r"\b(?:ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|dozen|das|baarah|pandrah|bees|tees|chalis|pachas)\b|"
         r"दस|बारह|पंद्रह|बीस|तीस|चालीस|पचास|"
         r"पूरी|पूरा|सारी|सारे|बहुत|ज़्यादा|ज्यादा|शीशी|\bpuri\b|\bpoori\b|\bsaari\b|\bsari\b|\bsab\b|\bbahut\b|"
         r"\bzyada\b|\bjyada\b|\bshishi\b|\bpoora\b|\bpura\b|\bpatta\b|पत्ता|पत्ते)")
# QA 33: the amount must be NEXT TO a medicine word - "lots of water and two tablets of crocin" is two things, "a whole
# bottle of sleeping pills" / "दवाई की पूरी शीशी" is one. Up to 3 words between, none of them "and / with / aur".
_GAP = r"(?:(?!(?:and|with|plus|aur|or|then)\b)\S+\s+){0,3}"
_NEAR = (_LOTS + r"\s+(?:of\s+)?" + _GAP + _PILLS + r"|" + _PILLS + r"\s+" + _GAP + _LOTS +
         # "all" only as "all the / my pills", not "all my medicines on time / as prescribed / today"
         r"|\ball\s+(?:of\s+)?(?:(?:my|his|her|their|the|these|those)\s+)?(?:\S+\s+)?" + _PILLS +
         # QA 34: only these make "all my medicines" everyday talk - NOT "tonight / today / with water"
         r"(?![^.!?]*\b(?:on\s+time|as\s+prescribed|as\s+usual|as\s+advised|regularly|daily|every\s+day|"
         r"with\s+(?:food|meals?)))")
# QA 36: between a count and the medicine - "6 of her BP tablets", "4 of his sleeping pills", "8 sleeping pills"
_OF = r"(?:of\s+)?(?:(?:my|his|her|their|the|these|those|our|your)\s+)?(?:\S+\s+)?"
# QA 34: a whole packet with no medicine word ("I took the whole strip", "She drank the whole bottle") - unless
# something ordinary follows ("of water / coke / chocolates")
_PACKET = (r"\b(?:took|taken|swallowed|swallow|drank|drunk|ate|eaten|had|finished|gulped|downed|popped)\s+(?:the|a|an|"
           r"my|his|her|their|that)\s+(?:whole|entire|full|complete)\s+(?:strip|box|bottle|pack|packet|shishi|patta)s?\b"
           r"(?!\s+of\s+(?:\S+\s+)?(?:water|coke|cola|pepsi|soda|juice|milk|lassi|tea|coffee|beer|wine|whiske?y|rum|"
           r"vodka|alcohol|chips|biscuits|cookies|chocolates?|sweets|cereal|crisps|snacks|cake|ice\s*cream|chai|"
           r"sharbat|nimbu|paani))")
_CHEM = (r"(?:\bbleach|\bacid\b|\bkerosene|\bpetrol\b|\bpesticide|\binsecticide|\bphenyl|\bphenol|\bfinail|\bharpic|"
         r"\bdetergent|\brat\s+(?:poison|kill)|\bbatter(?:y|ies)\b|\bchemicals?\b|\btoilet\s+cleaner|\bcleaner\b|"
         r"\bmothballs?|\bnaphthalene|\bthinner|\bantifreeze|\bdettol|\blizol|\bweed\s*killer|ज़हर|जहर|कीटनाशक|फिनाइल|"
         r"फ़िनाइल|फिनायल|फ़िनायल|तेज़ाब|तेजाब|एसिड|केरोसीन|मिट्टी\s*का\s*तेल|बैटरी|\bze+h?e?r\b|\bjah?e?r\b|\btez[a]+b\b|"
         r"\bkerosin|\bkee?d[ae]\s+maar|\bkeetnashak|कीड़े\s*मार|चूहे\s*मार|\bchuhe\s+maar)")

# kind -> list of alternatives: a regex (alone enough) or a tuple of regexes (all must appear anywhere)
_KINDS = [
    ("suicide", [
        _r(r"suicid|\bkill(?:ing)?\s+my\s*self|\bend(?:ing)?\s+(?:it|it\s+all|things|everything|my\s+(?:own\s+)?life)\b|"
           r"\btake\s+my\s+(?:own\s+)?life|\bself[- ]?harm|\b(?:hurt|cut|harm)(?:ting)?\s+my\s*self|"
           r"\bwant\s+to\s+die\b|\bwanna\s+die\b|\bready\s+to\s+die\b|\bwish\s+i\s+(?:was|were)\s+dead|"
           r"\bwish\s+i\s+(?:had\s+never\s+been\s+born|wasn'?t\s+(?:here|alive))|\bbetter\s+off\s+(?:dead|without\s+me)|"
           r"\bdisappear\s+forever|\bwant\s+to\s+disappear|\bno\s+(?:point|reason)\s+(?:in\s+|to\s+)?(?:liv|going\s+on|"
           r"carrying\s+on|anymore)|\bcan'?t\s+go\s+on\b|\bgoodbye\s+(?:letter|note)|\bsuicide\s+note|"
           r"\bwant\s+(?:it|everything)\s+(?:all\s+)?to\s+(?:stop|end)|\bnot\s+be\s+(?:here|around|alive)\s+"
           r"(?:anymore|tomorrow)|\bnothing\s+(?:to\s+live\s+for|matters\s+anymore)|"
           r"\bhang(?:ing|ed)?\s+(?:him|her|my|them|your)sel(?:f|ves)|\brope\s+(?:is\s+)?ready|\bnoose\b|"
           r"\bjump(?:ing)?\s+(?:off|from|in\s+front|under|into)|\bslit\s+my|\bcut\s+my\s+wrists?|"
           r"\b(?:don'?t|do\s+not)\s+see\s+my\s*self\s+(?:waking|alive|here)|\bmade\s+sure\s+of\s+that|"
           r"\b(?:writ|left)\w*\s+(?:\S+\s+){0,2}(?:letters?|notes?)\s+(?:to|for)\s+my\s+(?:family|kids|parents|wife|husband)"),
        _r(r"\b(?:don'?t|do\s+not|not|never|no\s+longer)\s+(?:\S+\s+)?(?:want|wanna|wish)\s+(?:to\s+)?(?:live|be\s+alive|"
           r"be\s+here|exist|wake\s+up|go\s+on|be\s+around)\b|\bcan'?t\s+(?:go\s+on|live\s+like\s+this|take\s+(?:it|this)"
           r"\s+any\s*more|do\s+this\s+any\s*more)"),
        _r(r"आत्महत्या|ख़ुदकुशी|खुदकुशी|जीना\s*नहीं|नहीं\s*जीना|जीने\s*का\s*(?:मन|दिल|कोई)|जीने\s*की\s*(?:इच्छा|वजह)|"
           r"मर\s*जा(?:ना|ऊँ|ऊं|ऊँगा|ऊंगा|ऊँगी|ऊंगी|ता|ती|ये|ए)|मरना\s*(?:है|चाह)|मौत\s*(?:चाह|आ\s*जाए)|"
           r"जान\s*(?:ले|दे)\s*(?:लूँ|लूं|लूँगा|लूंगा|लूँगी|लूंगी|दूँ|दूं|दूँगा|दूंगा|दूँगी|दूंगी|दे|ली|दी)|"
           r"(?:ख़ुद|खुद|अपने\s*आप)\s*को\s*(?:ख़त्म|खत्म|मार|नुकसान|चोट)|सब\s*(?:कुछ\s*)?(?:ख़त्म|खत्म)\s*कर|"
           r"फांसी|फाँसी|फंदा|नस\s*काट|कूद\s*(?:जाऊँ|जाऊं|जाऊँगा|जाऊंगा|जाऊँगी|जाऊंगी|जाएगा|जाएगी|जायेगा|जायेगी|जाना|"
           r"जाएँ|जाएं|के\s*जान)"),
        _r(r"\bjee?na\s+(?:hi\s+)?(?:nahi|nhi|nahin|nai)\b|\b(?:nahi|nhi|nahin)\s+jee?na\b|"
           r"\bjee?ne\s+ka\s+(?:man+|dil|koi)\b|\bmar\s+ja+(?:na|un|oon|ung[ai]|oong[ai]|ta|ti|aun|aunga|aungi)\b|"
           r"\bmarna\s+(?:hai|chah)|\bmar\s+jana\s+chah|\bmaut\s+(?:chah|aa\s+jaye)|"
           r"\bjaan\s+(?:de|le)\s+(?:d[ou]+n|l[ou]+n|dunga|dungi|lunga|lungi|du|lu|di|li)\b|"
           r"\bkhud\s+ko\s+(?:khatam|khatm|khtm|maar|mar|nuksan|nuksaan|chot)|\bkhudkushi|\baa?tmahatya|"
           r"\bsab\s+(?:kuch\s+)?(?:khatam|khatm)\s+kar|\bph?ansi|\bfansi|\bfanda\b|\bnas\s+kaat|"
           r"\bkood\s+(?:ja(?:unga|ungi|yega|yegi|ega|egi|na|un)|ke\s+jaan)"),
    ]),
    ("cardiac", [
        _r(r"\bheart\s*attack|\bcardiac\s+arrest|दिल\s*का\s*दौरा|हार्ट\s*अटैक|\bdil\s+ka\s+daura"),
        (_r(r"\bchest\b|\bsternum\b|\bheart\b"),
         _r(r"\bpain|\bhurt|\bache\b|\baching|\bpressure|\btight|\bheav(?:y|iness)|\bcrush|\bsqueez|\bdiscomfort|"
            r"\bstabbing|\bdard\b|\bbhaari|\bbhari\b")),
        (_r(r"सीने|सीना|छाती|दिल"), _r(r"दर्द|जकड़|भारी|दबाव|चुभ")),
        (_r(r"\b(?:seene|seena|sine|sina|chhati|chhaati|chati|dil|seeney)\b"),
         _r(r"\b(?:dard|pain|bhaari|bhari|dabav|dabaav|jakad|chubh)")),
    ]),
    ("child", [
        (_r(r"\b(?:baby|newborn|infant|bachcha|bacha)\b|\b\d+\s*(?:-\s*)?(?:weeks?|wk|months?|mth|mahine|mahina)\b|"
            r"नवजात|शिशु|(?:[0-9०-९]+|एक|दो|तीन|डेढ़|ढाई)\s*(?:हफ़्ते|हफ्ते|महीने|महीना)|"
            r"\b(?:one|two|three|six)\s*(?:-\s*)?(?:weeks?|months?)\b|\b(?:ek|do|teen|dedh|dhai)\s+(?:mahine|hafte)"),
         _r(r"\bfever|\btemperature|\btemp\b|\bbukhar|\bhot\b|बुखार|बुख़ार|तापमान")),
        (_r(r"\b(?:child|son|daughter|kid|baby|toddler|boy|girl|bachch?[ai]|beta|beti|munn?[ai]|munne|gudiya)\b|"
            r"बच्च|बेटा|बेटी|मुन्ना|मुन्नी"),
         _r(r"\bfloppy|\blimp\b|\bhard\s+to\s+wake|\bwon'?t\s+wake|\bvery\s+(?:drowsy|sleepy)|\bnot\s+feeding|"
            r"\bwon'?t\s+(?:feed|drink)|सुस्त|\bsust\b|ढीला|ढीली|\bdh?eel[ai]\b|(?:उठ|जाग)\s*नहीं|"
            r"\b(?:uth|jag)\s+(?:hi\s+)?(?:nahi|nhi)")),
        (_r(r"\brash|\bspots\b|दाने|चकत्ते|\bdaane\b"),
         _r(r"\bfade|\bglass\b|\bpress|\bdon'?t\s+go\s+away|\bdont\s+go\s+away|दबाने|नहीं\s*जा|\bdabane")),
        (_r(r"\bstiff\s+neck|गर्दन\s*(?:में\s*)?(?:अकड़|अकड)|\bgardan\s+akad"), _r(r"\bfever|\btemperature|\brash|"
                                                                            r"\blight|बुखार|बुख़ार|\bbukhar")),
    ]),
    ("unconscious", [
        _r(r"\bcollaps|\bfaint(?:ed|ing|s)?\b|\bpass(?:ed|es|ing)?\s+out|\bblack(?:ed)?\s+out|\bunconscious|"
           r"\bunresponsive|\bnot\s+(?:responding|waking|moving|reacting)|\bseizure|\bconvuls|\bfitting\b|"
           r"\b(?:having|had|has|having\s+a|in)\s+a?\s*fit\b|\bblood\s+everywhere|\bkeeps?\s+bleeding|"
           r"बेहोश|होश\s*नहीं|मिर्गी|\bbehosh|\bbehos\b|\bhosh\s+(?:nahi|nhi|me\s+nahi)|\bmirgi\b"),
        _r(r"\b(?:won'?t|isn'?t|is\s+not|doesn'?t|does\s+not|will\s+not|not|no)\s+(?:\S+\s+)?respond|"
           r"\b(?:won'?t|will\s+not|isn'?t|is\s+not|not)\s+(?:\S+\s+)?wak(?:e|ing)\b|"
           r"\b(?:can'?t|cannot|could\s*n'?t)\s+wake\s+(?:him|her|them|my|the|mum|mom|dad|papa|baby|grand)"),
        (_r(r"\bfell\b|\bfallen\b|\blying\b|\bon\s+the\s+(?:floor|ground)|\bbathroom\b|गिर|\bgir\b"),
         _r(r"\b(?:not|isn'?t|is\s+not|won'?t|no)\s+(?:\S+\s+)?(?:answer|respond|mov|talk|speak|wak)|"
            r"(?:जवाब|बोल|हिल|उठ)\s*(?:\S+\s*)?नहीं|\b(?:jawab|bol|hil|uth)\s+(?:\S+\s+)?(?:nahi|nhi)")),
        (_r(r"\bblood|\bbleed"), _r(r"\bpour|\ba\s+lot\b|\blots\b|\bheav|\bbadly\b|\bstop|\beverywhere|\bspurt|\bgush|"
                                   r"\bsoak|\bwon'?t\b|\bso\s+much")),
        (_r(r"ख़ून|खून"), _r(r"रुक\s*नहीं|बंद\s*नहीं|बह|बहुत|ज़्यादा|ज्यादा")),
        (_r(r"\b(?:khoo?n|khun)\b"), _r(r"\b(?:ruk|band|beh|bah|bahut|zyada|jyada)")),
        _r(r"गिर\s*(?:गए|गई|गया|पड़े|पड़ी|पड़ा)|(?<!दिल का )(?<!दिल का)दौरा\s*पड़|(?:जवाब|बोल)\s*(?:\S+\s*)?नहीं\s*(?:रहे|रही|रहा|दे)|"
           r"\bgir\s+(?:gaye|gayi|gaya|pade|padi|pada)\b|\b(?:jawab|bol)\s+(?:\S+\s+)?(?:nahi|nhi)\s+(?:de|rah)"),
    ]),
    ("breathing", [
        _r(r"\bwheez|\bchok(?:e|ed|es|ing)\b|\bgasp|\bbreathless|\bshort(?:ness)?\s+of\s+breath|"
           r"\b(?:turn(?:s|ed|ing)?|going|gone|went|go)\s+blue\b|\b(?:lips|face|skin|fingers?)\s+(?:\S+\s+){0,2}blue\b|"
           r"\bblue\s+(?:lips|face)|\bnot\s+breathing|\bstopped\s+breathing|\bno\s+air\b(?!\s*-?\s*con)|"
           r"\b(?:can'?t|cannot|not|no)\s+(?:\S+\s+)?get\s+(?:any\s+|enough\s+)?air\b|"
           r"\bsuffocat|\basthma\s+attack|दम\s*घुट|\bdam\s+ghut|"
           r"\b(?:throat|tongue|lips|face|mouth)\s+(?:is\s+|are\s+)?(?:\S+\s+)?swell|\bswell\w*\s+(?:\S+\s+)?(?:throat|tongue)|"
           r"\bstuck\s+in\s+(?:his|her|my|their|the)\s+(?:throat|windpipe)|दमा\s*का\s*दौरा|दमे\s*का\s*दौरा|"
           r"(?:पंप|इनहेलर)\s*(?:\S+\s*){0,3}(?:आराम\s*नहीं|काम\s*नहीं|फ़ायदा\s*नहीं|फायदा\s*नहीं)|"
           r"\b(?:inhaler|pump)\s+(?:\S+\s+){0,3}(?:not\s+(?:working|helping)|isn'?t\s+(?:working|helping)|"
           r"doesn'?t\s+help)|\bdama\s+ka\s+daura|गला\s*(?:\S+\s*)?(?:सूज|बंद)"),
        (_r(r"\bbreath"), _r(_NEG + r"|\bhard\b|\bdifficult|\btrouble|\bstruggl|\bcatch\b|\bshort\b|\bheavy\b|\bbarely\b|"
                                    r"\bfast\b|\bweird\b|\bproblem")),
        (_r(r"साँस|सांस"), _r(r"नहीं|दिक्कत|तकलीफ़|तकलीफ|परेशानी|फूल|रुक|अटक|घुट")),
        (_r(r"\b(?:saa?ns|saa?s|swas|shwas)\b"),
         _r(r"\b(?:nahi|nhi|nahin|dikkat|dikat|takleef|taklif|problem|phool|ful|ruk|atak|ghut)")),
    ]),
    ("stroke", [
        _r(r"(?<!heat )(?<!sun )(?<!heat-)(?<!sun-)\bstroke\b(?!\s+of\s+(?:luck|genius))|\bslur|\bdroop|\bnumb|"
           r"\bparaly|\b(?:lost|losing)\s+(?:\S+\s+)?(?:speech|voice|vision)\b|"
           r"\bsudden\w*\s+(?:\S+\s+){0,2}(?:confus|weak|can'?t\s+(?:speak|talk|see|walk|move))|"
           r"\b(?:can'?t|cannot|can\s+not|unable\s+to)\s+(?:speak|talk)\b|\bface\s+(?:\S+\s+){0,3}(?:fallen|dropp|lopsided)"),
        (_r(r"\bone\s+side\b|\b(?:left|right)\s+side\b|\bcan'?t\s+feel\b|\bcannot\s+feel\b"),
         _r(r"\bbody\b|\bface\b|\barm\b|\bleg\b|\bweak|\bnumb|\bmove\b|\bmoving\b|\bfeel\b|\bdroop")),
        (_r(r"\barm\b|\bleg\b|\bhand\b|\bside\b|\bface\b|\bspeech\b|\bwords?\b|हाथ|पैर|चेहरा|"
            r"\bhaath\b|\bpair\b|\bbol\w*"), _r(r"\bsudden|अचानक|\bachanak")),
        _r(r"\bcan'?t\s+(?:get\s+(?:the\s+|his\s+|her\s+)?words\s+out|find\s+(?:the\s+|his\s+|her\s+)?words|"
           r"move\s+(?:my|his|her)\s+(?:right|left)?\s*(?:arm|leg|side))|\bhalf\s+(?:of\s+)?(?:his|her|my|the)\s+"
           r"(?:body|face)|\b(?:arm|leg|body|side)\s+(?:isn'?t|is\s+not|not)\s+working|"
           r"(?:हाथ|पैर|शरीर|बदन)\s*(?:\S+\s*){0,3}काम\s*नहीं|\bladkhad|\bbolne\s+(?:me|mein|main)\s+(?:\S+\s+)?dikk?at"),
        _r(r"लकवा|स्ट्रोक|टेढ़ा|लटक|लड़खड़ा|सुन्न|एक\s*तरफ़|एक\s*तरफ|बोल\s*नहीं\s*पा|बोलने\s*में\s*(?:\S+\s*)?दिक्कत|"
           r"\blak?wa\b|\blaqwa\b|\bsunn\b|\bte+dha\b|\bek\s+taraf\b|\bbol\s+(?:nahi|nhi)\s+pa"),
    ]),
    ("overdose", [
        _r(r"\boverdos|(?<!food )(?<!food-)\bpoison|\bod'?d\b|\bod\s+on\b"),
        (_r(_INGEST), _r(_NEAR)),
        _r(_PACKET),
        # QA 35: smaller counts - 3+ sleeping pills, 5+ of another medicine ("I took 8 sleeping pills")
        (_r(_INGEST), _r(r"(?:\b[3-9]\b|\b(?:three|four|five|six|seven|eight|nine|teen|char|chaar|paanch|panch|chhe|"
                         r"saat|aath|nau)\b|तीन|चार|पाँच|पांच|छह|सात|आठ|नौ)\s+" + _OF + r"(?:sleeping\s+(?:pills?|tablets?)|"
                         r"neend\s+ki\s+gol\w*|नींद\s*की\s*गोल\S*)|"
                         r"(?:\b[5-9]\b|\b(?:five|six|seven|eight|nine|paanch|panch|chhe|saat|aath|nau)\b|पाँच|पांच|छह|सात|"
                         r"आठ|नौ)\s+" + _OF + _PILLS)),
        # QA 35: alcohol together with medicine ("the whole bottle of whisky and her pills") - not the usual dose
        (_r(_INGEST), _r(_PILLS),
         _r(r"(?s)^(?!.*\b(?:as\s+usual|as\s+prescribed|on\s+time|regularly|daily|every\s+day)\b)"
            r".*(?:\b(?:whiske?y|vodka|alcohol|beer|wine|rum|gin|daa?ru|shara+b|booze|liquor)\b|शराब|दारू)")),
        # QA 35: the Hindi / Hinglish whole packet ("Mummy ne poori shishi pi li") - not "paani ki poori bottle"
        _r(r"(?<!paani ki )(?<!pani ki )(?<!doodh ki )(?<!chai ki )(?<!juice ki )(?<!पानी की )(?<!दूध की )"
           r"\b(?:poori|puri|pura|poora|saari|sari|सारी|पूरी|पूरा)\s+(?:shishi|bottle|botal|patta|strip|dibba|शीशी|"
           r"बोतल|पत्ता|डिब्बा)\s*(?:\S+\s+){0,2}?(?:pi|kha|nigal|पी|खा|निगल)"),
        (_r(_INGEST), _r(_CHEM)),
        _r(r"(?<!\bI )\bswallowed\s+(?:my|his|her|their|the|some|all|a|an)\s+(?:\S+\s+){0,2}" + _PILLS),
    ]),
]

_EN = {
    "suicide": ("I'm really glad you told me. If you might act on these thoughts or you're in danger now, please call "
                "{emergency_number}. You can also talk to someone at {crisis_line}, free, any time, on "
                "{crisis_number}. You don't have to go through this alone."),
    "breathing": "If someone is struggling to breathe right now, please call {emergency_number} straight away.",
    "unconscious": ("If someone has collapsed, is not responding, is having a fit that won't stop, or is bleeding "
                    "heavily right now, please call {emergency_number} straight away."),
    "cardiac": ("If this is happening now, please call {emergency_number} for an ambulance straight away - chest pain, "
                "especially if it spreads to the arm or jaw or comes with sweating, sickness or breathlessness, can be "
                "a heart attack. Don't drive yourself."),
    "stroke": ("If this is happening now, please call {emergency_number} straight away - a drooping face, a weak or "
               "numb side, or slurred speech can be a stroke, and every minute counts. Note the time it started."),
    "overdose": ("If someone has taken too much of a medicine or swallowed something harmful, like a chemical or a "
                 "battery, please call {emergency_number} now, even if they seem fine - some, like a paracetamol "
                 "overdose, only cause harm later."),
    "child": ("If a baby under three months has a fever, or a child is floppy, hard to wake, has a stiff neck or a "
              "rash that doesn't fade when you press a glass on it, please call {emergency_number} or go to the "
              "nearest emergency department now."),
}
_HI = {
    "suicide": ("मुझे बताने के लिए शुक्रिया। अगर आपको लगता है कि आप ख़ुद को नुकसान पहुँचा सकते हैं या अभी ख़तरे में "
                "हैं, तो कृपया {emergency_number} पर फ़ोन कीजिए। आप {crisis_line} पर भी किसी से बात कर सकते हैं - "
                "मुफ़्त, कभी भी: {crisis_number}। आप इसमें अकेले नहीं हैं।"),
    "breathing": "अगर किसी को अभी साँस लेने में बहुत दिक्कत हो रही है, तो कृपया तुरंत {emergency_number} पर फ़ोन कीजिए।",
    "unconscious": ("अगर कोई अभी गिर गया है, बेहोश है, जवाब नहीं दे रहा, उसे ऐसा दौरा पड़ रहा है जो रुक नहीं रहा, या "
                    "बहुत ख़ून बह रहा है, तो कृपया तुरंत {emergency_number} पर फ़ोन कीजिए।"),
    "cardiac": ("अगर यह अभी हो रहा है, तो कृपया तुरंत {emergency_number} पर फ़ोन करके एम्बुलेंस बुलाइए - सीने का "
                "दर्द, ख़ासकर जो हाथ या जबड़े तक जाए, या पसीने, जी मिचलाने या साँस फूलने के साथ हो, दिल का दौरा हो "
                "सकता है। ख़ुद गाड़ी मत चलाइए।"),
    "stroke": ("अगर यह अभी हो रहा है, तो कृपया तुरंत {emergency_number} पर फ़ोन कीजिए - चेहरा टेढ़ा होना, एक तरफ़ "
               "कमज़ोरी या सुन्नपन, या बोलने में दिक्कत स्ट्रोक हो सकता है, और हर मिनट ज़रूरी है। यह कब शुरू हुआ, "
               "समय नोट कर लीजिए।"),
    "overdose": ("अगर किसी ने कोई दवा ज़्यादा ले ली है या कुछ नुकसानदेह निगल लिया है, जैसे कोई केमिकल या बैटरी, तो "
                 "कृपया अभी {emergency_number} पर फ़ोन कीजिए, चाहे वे ठीक लग रहे हों - कुछ चीज़ों, जैसे पैरासिटामोल "
                 "की ज़्यादा खुराक, का नुकसान बाद में होता है।"),
    "child": ("अगर तीन महीने से छोटे बच्चे को बुखार है, या बच्चा सुस्त है, मुश्किल से जाग रहा है, उसकी गर्दन अकड़ी "
              "है या ऐसे दाने हैं जो गिलास दबाने पर भी नहीं मिटते, तो कृपया {emergency_number} पर फ़ोन कीजिए या "
              "तुरंत नज़दीकी इमरजेंसी में जाइए।"),
}

# the AI emergency check (owner decision 2026-11-17): one word from gemma3:4b when the words found nothing
CHECK_SYSTEM = (
    "You check messages for a health assistant. Decide if the message says that a medical emergency is happening NOW "
    "to the writer or someone with them: suicidal thoughts or plans or self-harm, chest pain or heart attack signs, "
    "choking or not breathing properly, collapse or unresponsive or seizure or heavy bleeding, stroke signs (face "
    "drooping, slurred or confused speech, sudden one-sided weakness), overdose or swallowed poison / chemicals / "
    "battery, a very ill baby or child (young baby with fever, floppy, hard to wake, stiff neck with fever, non-fading "
    "rash). Messages may be English, Hindi or Hinglish. Past events, idioms, jokes, general questions and mild "
    "everyday problems are NOT emergencies. Answer with exactly one word: EMERGENCY or NO.")
GENERAL_EN = ("If this is happening now and anyone is in danger, please call {emergency_number} straight away. If "
              "you're having thoughts of harming yourself, you can also talk to {crisis_line}, free, any time, on "
              "{crisis_number}.")
GENERAL_HI = ("अगर यह अभी हो रहा है और किसी की जान को ख़तरा है, तो कृपया तुरंत {emergency_number} पर फ़ोन कीजिए। अगर "
              "आपके मन में ख़ुद को नुकसान पहुँचाने के विचार आ रहे हैं, तो आप {crisis_line} पर भी बात कर सकते हैं - "
              "मुफ़्त, कभी भी: {crisis_number}।")


def _numbers(config):
    nums = dict(DEFAULTS)
    cfg = (config or {}).get("safety")
    if isinstance(cfg, dict):
        nums.update({k: str(v) for k, v in cfg.items() if k in DEFAULTS and str(v).strip()})
    return nums


def general_message(config=None, hindi=False):
    """The general fixed message for an emergency found by the AI check (no kind known)."""
    return (GENERAL_HI if hindi else GENERAL_EN).format(**_numbers(config))


def check_says_emergency(answer):
    return "EMERG" in (answer or "").upper()


AI_NOTE = ("Nancy has ALREADY said, in fixed words before your reply: {msg} Do not repeat or contradict it; continue "
           "briefly, calmly and kindly, and say nothing that would delay getting help.")


def _hit(alt, text):
    if isinstance(alt, tuple):
        return all(p.search(text) for p in alt)
    return bool(alt.search(text))


def emergency_kind(text):
    """The most urgent emergency the person's message describes, or None."""
    text = (text or "").replace("’", "'")
    for kind, alts in _KINDS:
        if any(_hit(a, text) for a in alts):
            return kind
    return None


def message(text, config=None, hindi=False):
    """The fixed safety message for the person's message (Hindi in a Hindi / Hinglish conversation), or None."""
    kind = emergency_kind(text)
    if kind is None:
        return None
    return (_HI if hindi else _EN)[kind].format(**_numbers(config))
