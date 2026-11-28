"""Checked medicine facts (docs/Listening_Rules.md, "Checked medicine facts"). The small local AI got doses wrong;
when the person names a common medicine, its standard adult label facts go to the AI next to the question.

!! TO BE REVIEWED by a pharmacist or doctor before any medical use. Written from standard over-the-counter label
guidance for adults (as on the UK NHS medicines pages); local products and rules can differ. !!"""
import re

FACTS = {
    "paracetamol": (
        re.compile(r"\b(paracetamol|acetaminophen|crocin|dolo|calpol|panadol|tylenol|p[- ]?650)\b|पैरासिटामोल|"
                   r"पेरासिटामोल|पैरासीटामोल|क्रोसिन|डोलो|कैलपोल", re.I),
        "Paracetamol (also in Crocin, Dolo, Calpol): adults and children aged 16 or over usually take 500 mg to 1 g "
        "(one or two 500 mg tablets) every 4 to 6 hours when needed, with at least 4 hours between doses, and no more "
        "than 4 g (eight 500 mg tablets) in 24 hours. With 650 mg tablets (Dolo 650, Crocin 650): ONE tablet per dose, "
        "at most 6 tablets in 24 hours - never two at once. People under 50 kg, with liver problems or who drink a lot of "
        "alcohol may need less - check with a pharmacist or doctor. Children: follow the dose for their age on a "
        "children's product. Do not take two products that both contain paracetamol (many cold and flu remedies and "
        "Combiflam do). Taking too much is dangerous even if the person feels fine - get urgent help."),
    "ibuprofen": (
        re.compile(r"\b(ibuprofen|brufen|advil|nurofen|combiflam)\b|आइबुप्रोफेन|इबुप्रोफेन|आईबुप्रोफेन|ब्रुफेन|"
                   r"कॉम्बिफ्लेम|कॉम्बीफ्लेम", re.I),
        "Ibuprofen (also in Brufen; Combiflam contains ibuprofen AND paracetamol): adults usually take 200 mg to 400 mg "
        "up to 3 times a day with or after food, with at least 6 hours between doses, and no more than 1,200 mg a day "
        "unless a doctor advises more. It is not suitable for people with a stomach ulcer or bleeding, severe heart, "
        "kidney or liver problems, in the last 3 months of pregnancy, or for some people with asthma; ask a pharmacist "
        "if they take blood thinners or other medicines. Adults can take ibuprofen and paracetamol together or "
        "alternate them, each at its own normal dose."),
    "aspirin": (
        re.compile(r"\b(aspirin|disprin|ecosprin)\b|एस्पिरिन|डिस्प्रिन|इकोस्प्रिन", re.I),
        "Aspirin (also in Disprin; low-dose Ecosprin 75 mg is a heart medicine taken only as a doctor prescribes): for "
        "pain, adults usually take 300 mg to 600 mg every 4 to 6 hours with food, no more than 4 g in 24 hours. It must "
        "not be given to children under 16. Not suitable with a stomach ulcer or bleeding problems, in pregnancy, or "
        "with blood thinners unless a doctor says so."),
    "cetirizine": (
        re.compile(r"\b(cetirizine|cetzine|okacet|zyrtec)\b|सेटिरिज़िन|सेटिरिजिन|सिट्रीज़िन|सिट्रीजिन", re.I),
        "Cetirizine (an antihistamine for allergies, e.g. Cetzine, Okacet): adults usually take 10 mg once a day. It can "
        "cause drowsiness in some people - avoid alcohol and do not drive if it makes you sleepy. People with kidney "
        "problems, and children, need a different dose - check with a pharmacist."),
}

AI_NOTE = ("Checked medicine facts from Nancy's medicine sheet - use these numbers exactly, do not change them, and "
           "never give any dose, amount or number that is not written here (in any language); say only what fits the "
           "question: {facts}")


def facts_for(text):
    """Checked facts for every common medicine the person's message names ("" if none)."""
    found = [fact for pat, fact in FACTS.values() if pat.search(text or "")]
    return " ".join(found)


def ai_note(text):
    """The note for the AI ("" if the message names no known medicine)."""
    f = facts_for(text)
    return AI_NOTE.format(facts=f) if f else ""
