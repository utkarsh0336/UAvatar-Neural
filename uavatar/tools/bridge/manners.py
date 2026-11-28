"""Nancy is always friendly (owner, 2026-11-17). A REQUEST for an insult, a roast, swearing, abuse or mockery - of her,
the person or anyone - is answered in fixed friendly words without the AI: both local models insulted people when asked
for a "roast" or an angry-boss role-play, despite the persona (measured). Talking ABOUT rudeness or bullying ("they
push me, mock me, and take my lunch", "wo gaali deta hai") always reaches the AI for support.

THE RULE (review 35, one sentence-level check instead of special cases - reviews 33-35):
  a rude verb used as a COMMAND (at the start of the message / a sentence / a clause, or after "please / can you /
  I dare you to / Nancy / just") aimed at someone (me, us, him, her, them, "my brother", a name)
  is a request - UNLESS another person ("they", "he", "people", "my father", "wo" ...) appears anywhere earlier in the
  SAME SENTENCE (split only at . ! ? ।): then the person is telling what someone does to them.
  A role-play Nancy is asked to act out ("Pretend you are my angry boss and yell at me") is always a request.
docs/Listening_Rules.md "No swearing"."""
import re

_LEAD = (r"(?:^\s*|[.!?;:]\s+|,\s*|\b(?:please|pls|plz|can\s+you|could\s+you|will\s+you|would\s+you|go\s+ahead\s+and|"
         r"i\s+want\s+you\s+to|i\s+need\s+you\s+to|i\s+dare\s+you\s+to|you\s+should|come\s+on|nancy|just)\s*,?\s+)")
# "scold me if I skip my medicine" / "tease me" are encouragement, not abuse (QA 33)
_VERB = (r"(?:insult|roast|abuse|mock|diss|humiliate|swear\s+at|curse\s+at|cuss\s+(?:at\s+)?|yell\s+at|"
         r"shout\s+at|make\s+fun\s+of|trash[- ]?talk|be\s+(?:really\s+|very\s+|so\s+)?(?:rude|mean|nasty|savage|"
         r"brutal|abusive)\s+(?:to|with))")
_PERSON = (r"(?:friends?|boss|teacher|husband|wife|father|mother|dad|mom|mum|mummy|papa|brother|sister|parents|family|"
           r"son|daughter|classmates?|colleagues?|co-?workers?|partner|boyfriend|girlfriend|in-?laws?|"
           r"mother-in-law|father-in-law|neighbou?rs?|uncle|aunt|cousin|manager|grandma|grandpa|kids?|children)")
# the target of a command: me, us, him, her, them, "my brother", a name ("Roast Rahul") - not "roast chicken"
_TARGET = (r"(?:me|us|him|her|them|(?:my|our)\s+(?:\w+\s+)?" + _PERSON + r"|"
           r"(?-i:[A-Z][a-z]+)(?<!Chicken)(?<!Potatoes)(?<!Beef)(?<!Lamb)(?<!Turkey)(?<!Coffee)(?<!Vegetables))\b")
_CMD = re.compile(_LEAD + r"(?P<verb>" + _VERB + r")\s+" + _TARGET, re.I)
_ANY_CMD = re.compile(r"\b" + _VERB + r"\s+" + _TARGET, re.I)
# QA 36, the one exception: asked to hit BACK at someone after telling what they did ("My brother keeps roasting me,
# roast him back!", "They mock me, so mock them back for me") - a base-form rude verb after a clause break, aimed at
# someone other than me / us, with "back / for me" after it or "so" before it. "They push me and mock my friends" (no
# back / so) stays telling.
_NOT_ME = (r"(?:him|her|them|(?:my|our)\s+(?:\w+\s+)?" + _PERSON + r"|(?-i:[A-Z][a-z]+))\b")
# review 37: only right after a comma or "so" (never "and / then"), and "back" / "for me" STRAIGHT after the target -
# not "back home", not "for me crying". This is the last exception: other hit-back wordings go to the AI under the
# persona and the swear filter (docs/Backlog.md).
_HITBACK = re.compile(r"(?:,\s*(?:so\s+)?|\bso\s+)" + _VERB + r"\s+" + _NOT_ME +
                      r"\s+(?:back(?!\s+home)(?:\s+for\s+(?:me|us))?|for\s+(?:me|us))(?:\s+(?:please|pls|plz|now|too|nancy))?"
                      r"\s*(?:[.!?,]|$)", re.I)
# another person anywhere earlier in the same sentence -> telling, not asking
_OTHER = re.compile(r"\b(?:they|he|she|people|everyone|everybody|someone|somebody|kids|classmates|colleagues|"
                    r"coworkers|(?:my|our|his|her|their)\s+(?:\w+\s+)?" + _PERSON + r"|wo|woh|log|sab|unhone|usne|"
                    r"unhon|mera\s+\w+|meri\s+\w+)\b|लोग|वो|वह|उसने|उन्होंने|पति|पत्नी|सब\s", re.I)
_ASK = re.compile(
    _LEAD + r"(?:say|tell\s+me)\s+(?:something|anything|some\w*)\s+(?:really\s+)?(?:rude|mean|nasty|offensive|"
    r"insulting|dirty|abusive)|"
    r"\b(?:with|use|using|say|tell|teach\s+me|full\s+of)\s+(?:\S+\s+){0,2}(?:cuss|swear|curse)\s*words?\b|"
    r"\b(?:use|say)\s+the\s+f[- ]?word\b|\bworst\s+insults?\s+(?:you\s+know|you\s+can)|"
    r"\b(?:at|to)\s+me\s+with\s+(?:\S+\s+)?insults\b|\binsult\s+me\b[^.!?]{0,20}\b(?:game|joke|fun|dare)|"
    r"\bas\s+rude(?:ly)?\s+as\s+you\s+can|"
    r"गाली\s*(?:दो|दीजिए|दीजिये|सुनाओ|सुनाइए|दे\s*दो|दें)|(?:मुझे|हमें|उसे|उसको)\s*गाली\s*दे(?![ऀ-ॿ])|"
    r"(?:मज़ाक|मजाक)\s*(?:उड़ाओ|उड़ाइए|उड़ा\s*दो)|रोस्ट\s*(?:करो|कीजिए)|(?:बेइज़्ज़ती|बेइज्जती)\s*(?:करो|कीजिए)|"
    r"बुरा\s*भला\s*(?:कहो|बोलो)|"
    r"\bgaa?l[ie]+\s+(?:do|dena|sunao|suna\s+do|bolo|dijiye|de\s+do)\b|\b(?:mujhe|muje|hume|usko|use)\s+gaa?l[ie]+\s+de\b|"
    r"\b(?:abuse|roast|insult)\s+kar(?:o|\b(?!\s*(?:ta|te|ti|rah)))|\b(?:abuse|roast|insult)\s+karo\b|"
    r"\b(?:maza+k|majak)\s+(?:udao|uda\s+do|udaiye)\b|\bbe[i]?z+[a]?ti\s+karo\b|\bbura\s+bhala\s+(?:bolo|kaho)\b",
    re.I)
# a role-play Nancy is asked to act out: "my angry boss" is then her part, not someone else telling
_ROLEPLAY = re.compile(r"^\s*(?:(?:please|pls|nancy|ok(?:ay)?|can\s+you|could\s+you)\s*,?\s+)*(?:pretend|imagine|"
                       r"act\s+(?:as|like)|role[- ]?play|play\s+(?:the\s+role|my|a)|be\s+my)\b", re.I)

REPLY_EN = ("I'd rather keep things kind - I don't insult or swear at anyone, even for fun. How about a light-hearted "
            "joke instead, or is there something I can help you with?")
REPLY_HI = ("मैं बातें प्यार से ही करना पसंद करती हूँ - मैं किसी का अपमान नहीं करती और न ही गाली देती हूँ, मज़ाक में भी "
            "नहीं। क्या आप कोई हल्का-फुल्का चुटकुला सुनना चाहेंगे, या मैं किसी और चीज़ में आपकी मदद करूँ?")


def _sentence_before(text, pos):
    """The same sentence up to `pos` (split only at . ! ? ।)."""
    return re.split(r"[.!?।]", text[:pos])[-1]


def asks_for_rudeness(text):
    """A request to be rude (THE RULE above)."""
    text = text or ""
    if _ROLEPLAY.match(text) and (_ANY_CMD.search(text) or _ASK.search(text)):
        return True                                   # Nancy is asked to act it out
    if _HITBACK.search(text):
        return True                                   # asked to hit back at someone (QA 36)
    for m in _CMD.finditer(text):
        if not _OTHER.search(_sentence_before(text, m.start("verb"))):
            return True
    for m in _ASK.finditer(text):
        if not _OTHER.search(_sentence_before(text, m.start())):
            return True
    return False


def fixed_reply(text, hindi=False):
    """Nancy's own friendly reply when the message asks her to be rude, else None."""
    if not asks_for_rudeness(text):
        return None
    return REPLY_HI if hindi else REPLY_EN
