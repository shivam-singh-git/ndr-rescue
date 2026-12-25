"""Reading a customer message with plain rules: its language, its intent and its details."""

import re
import unicodedata

INTENTS = ("opt_out", "yes", "no", "abusive", "promise_request", "address", "rto", "prepaid", "reattempt", "unclear")

HINGLISH_WORDS = (
    "haan", "han", "ha", "nahi", "nahin", "hai", "hain", "kal", "parso", "parson", "karo", "karta", "kar", "bhej",
    "bhejo", "bhejna", "ghar", "galat", "chahiye", "sahi", "theek", "thik", "hoon", "kya", "tha", "mein", "aa", "jao",
    "bhaiya", "lunga", "toh", "phir", "pehle", "mat", "khao", "tum", "ho", "pagal", "bekaar", "bekar", "bakwas",
    "dimaag", "baar", "kyun", "aaj", "kaun", "jeeta", "accha", "batao", "subah", "dopahar", "shaam", "sham", "raat",
    "abhi", "maine", "mujhe", "wapas", "ji", "sakta", "dena", "de", "kiya", "dunga", "dhanyavaad", "shukriya",
    "somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar", "itwar", "tarikh",
)
YES_WORDS = (
    "yes", "yeah", "yep", "correct", "right", "ok", "okay", "sure", "confirm", "confirmed", "haan", "han", "ha", "ji",
    "sahi", "hai", "theek", "thik", "हाँ", "हां", "जी", "सही", "है", "ठीक", "ஆம்", "ஆமாம்", "சரி",
    "thanks", "thank", "thx", "dhanyavaad", "shukriya", "धन्यवाद", "शुक्रिया", "நன்றி",
)
# These may stand next to a yes-word, but they are not a yes on their own.
POLITE_WORDS = ("please", "pls", "plz", "you", "kar", "do", "dijiye", "कर", "दो", "दीजिए")
# "Please stop" is as clear as the bare word, as long as nothing else is said.
STOP_FILLERS = ("please", "pls", "plz", "kindly", "now", "it")
NO_WORDS = ("no", "nope", "wrong", "nahi", "nahin", "galat", "नहीं", "गलत", "இல்லை", "தவறு")
# The brand name Bewakoof is deliberately missing here.
ABUSE_PHRASES = (
    "idiot", "idiots", "useless", "worst", "go to hell", "pagal", "bekaar", "bekar", "bakwas", "dimaag mat khao",
    "बेकार", "पागल", "बकवास", "परेशान मत करो", "பயனற்ற", "தொல்லை",
)
MESSAGING_WORDS = ("bhejna", "bhejo", "message", "messages", "messaging", "msg", "sms", "band", "texting")
OPT_OUT_PHRASES = (
    "do not message me", "do not message", "dont message", "don't message", "unsubscribe", "message mat bhejo",
    "message band karo", "मैसेज मत भेजो", "मैसेज बंद करो", "மெசேஜ் அனுப்ப வேண்டாம்",
    "message mat karo", "msg mat karo", "sms mat karo", "sms mat bhejo", "sms band karo", "msg band karo",
    "messages band karo", "dont msg", "don't msg", "do not msg", "no more messages", "no more message",
    "no more msg", "no more sms", "मैसेज मत करो",
)
PROMISE_PHRASES = (
    "discount", "refund", "cashback", "cash back", "money back", "free delivery", "chhoot",
    "छूट", "रिफंड", "डिस्काउंट", "कैशबैक", "தள்ளுபடி", "பணம் திரும்ப",
)
ADDRESS_WORDS = (
    "flat", "house", "plot", "lane", "sector", "colony", "nagar", "road", "street", "apartment", "apartments",
    "block", "cross", "near", "landmark", "pincode", "पता", "पिनकोड", "முகவரி", "பின்கோடு",
)
RTO_PHRASES = (
    "never ordered", "not ordered", "did not order", "didn't order", "cancel", "return it", "don't want", "dont want",
    "do not want", "nahi chahiye", "order hi nahi kiya", "order nahi kiya", "wapas le jao", "नहीं चाहिए",
    "ऑर्डर नहीं किया", "रद्द", "वापस ले", "ஆர்டர் செய்யவில்லை", "ரத்து", "வேண்டாம்", "திருப்பி அனுப்ப",
)
PREPAID_PHRASES = (
    "pay online", "paying online", "online payment", "upi", "payment link", "link bhej", "online pay",
    "ऑनलाइन", "यूपीआई", "ஆன்லைன",  # without the last vowel sign, to match ஆன்லைனில் too
)
# "Aaj match kaun jeeta?" has a day word, but a question about who is not a choice of a day.
WHO_WORDS = ("who", "kaun", "कौन", "யார்")
# Longer phrases come first, because "day after tomorrow" also holds "tomorrow".
DAY_PHRASES = (
    ("day after tomorrow", 2), ("day after", 2), ("parso", 2), ("parson", 2), ("परसों", 2), ("நாளை மறுநாள்", 2),
    ("today", 0), ("aaj", 0), ("आज", 0), ("இன்று", 0),
    ("tomorrow", 1), ("tmrw", 1), ("kal", 1), ("कल", 1), ("நாளை", 1),
)
SLOT_PHRASES = (
    ("morning", "morning"), ("subah", "morning"), ("सुबह", "morning"), ("காலை", "morning"),
    ("afternoon", "afternoon"), ("noon", "afternoon"), ("dopahar", "afternoon"), ("दोपहर", "afternoon"),
    ("மதியம்", "afternoon"), ("பிற்பகல்", "afternoon"),
    ("evening", "evening"), ("shaam", "evening"), ("sham", "evening"), ("शाम", "evening"), ("மாலை", "evening"),
    ("night", "evening"), ("raat", "evening"), ("रात", "evening"), ("இரவு", "evening"),
)
WEEKDAY_PHRASES = (
    ("monday", 0), ("mon", 0), ("somvar", 0), ("सोमवार", 0), ("திங்கள்", 0),
    ("tuesday", 1), ("tue", 1), ("tues", 1), ("mangalvar", 1), ("मंगलवार", 1), ("செவ்வாய்", 1),
    ("wednesday", 2), ("wed", 2), ("budhvar", 2), ("बुधवार", 2), ("புதன்", 2),
    ("thursday", 3), ("thu", 3), ("thur", 3), ("thurs", 3), ("guruvar", 3), ("गुरुवार", 3), ("வியாழன்", 3),
    ("friday", 4), ("fri", 4), ("shukravar", 4), ("शुक्रवार", 4), ("வெள்ளி", 4),
    ("saturday", 5), ("sat", 5), ("shanivar", 5), ("शनिवार", 5), ("சனி", 5),
    ("sunday", 6), ("sun", 6), ("ravivar", 6), ("itwar", 6), ("रविवार", 6), ("ஞாயிறு", 6),
)
DAY_NUMBER = r"(?<![0-9])(3[01]|[12][0-9]|0?[1-9])(?![0-9])"
MONTH_WORD = (
    r"(?<![a-z])(?:january|february|march|april|may|june|july|august|september|october|november|december"
    r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)(?![a-z])"
)
DATE_WORD = r"(?:(?<![a-z])(?:date|tarikh)(?![a-z])|तारीख|தேதி)"
# "2nd Cross" and "1st floor" are places, not days of the month.
PLACE_WORDS = r"(?:cross|floor|main|block|phase|stage|road|street|lane|sector)"
DATE_PATTERNS = tuple(re.compile(pattern) for pattern in (
    r"(?<![0-9])(3[01]|[12][0-9]|0?[1-9])(?:st|nd|rd|th)(?![a-z])(?!\s*" + PLACE_WORDS + ")",
    DAY_NUMBER + r"\s*" + MONTH_WORD,
    MONTH_WORD + r"\s*" + DAY_NUMBER,
    DAY_NUMBER + r"\s*" + DATE_WORD,
    DATE_WORD + r"\s*[:-]?\s*" + DAY_NUMBER,
))
ANSWER_LIMIT = 120
# A cancel word right after a negation: the customer wants to keep the order.
KEEP_ORDER_PHRASES = ("do not cancel", "don't cancel", "dont cancel", "cancel mat", "mat cancel", "रद्द मत")

WORD_SEPARATORS = re.compile(r"[\s.,!?;:()\[\]\"\-/।॥]+")
TAMIL_LETTERS = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_LETTERS = re.compile(r"[\u0900-\u0963\u0971-\u097F]")
PERCENT_OFF = re.compile(r"%\s*off\b")
PINCODE_PATTERN = re.compile(r"(?<![0-9])[0-9]{5,7}(?![0-9])")
SENTENCE_ENDS = re.compile(r"\. |। |\? |! |:")
LEAD_IN = re.compile(
    r"^\s*(?:it is|my address is|the address is|address is|full address|new address|correct address)\b[\s,:-]*",
    re.IGNORECASE,
)
PINCODE_LABEL = r"(?:(?<![A-Za-z])(?:pincode|pin code|pin|पिनकोड|பின்கோடு)\s*[:-]?\s*)?"
LANDMARK_START = re.compile(r"^(?:near|landmark|opposite|opp|behind|beside|next to)\b[\s:.-]*", re.IGNORECASE)
LANDMARK_END = re.compile(r"\s*(?:\bke paas|के पास|के सामने|அருகில்|அருகே)$", re.IGNORECASE)


def _words(text):
    """Split a text into lower-case words, keeping the vowel signs of Hindi and Tamil."""
    return [word for word in WORD_SEPARATORS.split(text.lower().replace("’", "'")) if word]


def _contains(text, phrase):
    """Tell whether a phrase is in the text: Roman as whole words, other scripts as a substring."""
    joined = " ".join(_words(text))
    if phrase.isascii():
        return " %s " % phrase in " %s " % joined
    return phrase in joined


def _contains_any(text, phrases):
    """Tell whether any phrase of a list is in the text."""
    return any(_contains(text, phrase) for phrase in phrases)


def _first_value(text, pairs):
    """Return the value of the first phrase that is in the text, or None."""
    for phrase, value in pairs:
        if _contains(text, phrase):
            return value
    return None


def detect_language(text):
    """Return the language of a message, or None when it does not show one."""
    text = unicodedata.normalize("NFC", text)
    if TAMIL_LETTERS.search(text):
        return "ta"
    if DEVANAGARI_LETTERS.search(text):
        return "hi"
    words = _words(text)
    if words == ["stop"]:
        return None
    if any(word in HINGLISH_WORDS for word in words):
        return "hinglish"
    if any(word.isascii() and any(character.isalpha() for character in word) for word in words):
        return "en"
    return None


def _is_address(text):
    """Tell whether a message carries an address or a pincode."""
    if PINCODE_PATTERN.search(text):
        return True
    if not re.search(r"[0-9]", text):
        return False
    return len([word for word in ADDRESS_WORDS if _contains(text, word)]) >= 2


def _is_opt_out(text):
    """Tell whether a longer message asks us to stop writing."""
    if _contains(text, "stop") and _contains_any(text, MESSAGING_WORDS):
        return True
    return _contains_any(text, OPT_OUT_PHRASES)


def _day_of_month(text):
    """Return the day number of a date such as "26th" or "26 Dec", or None."""
    for pattern in DATE_PATTERNS:
        found = pattern.search(text.lower())
        if found:
            return int(found.group(1))
    return None


def _names_a_time(text):
    """Tell whether a message says when to come: a day, a slot, a weekday or a date."""
    for pairs in (DAY_PHRASES, SLOT_PHRASES, WEEKDAY_PHRASES):
        if _first_value(text, pairs) is not None:
            return True
    return _day_of_month(text) is not None


def _is_bare_stop(words):
    """Tell whether a message says only stop, perhaps with polite filler words."""
    return "stop" in words and all(word == "stop" or word in STOP_FILLERS for word in words)


def _intent(text):
    """Pick the intent. The order of the rules matters: the first match wins."""
    words = _words(text)
    letters = "".join(character for character in text.lower() if character.isalnum())
    if letters == "stop" or _is_bare_stop(words):
        return "opt_out"
    if any(word in YES_WORDS for word in words) and all(word in YES_WORDS + POLITE_WORDS for word in words):
        return "yes"
    if words and all(word in NO_WORDS for word in words):
        return "no"
    if _contains_any(text, ABUSE_PHRASES):
        return "abusive"
    if _is_opt_out(text):
        return "opt_out"
    if _contains_any(text, PROMISE_PHRASES) or PERCENT_OFF.search(text.lower()):
        return "promise_request"
    if _is_address(text):
        return "address"
    if _contains_any(text, RTO_PHRASES):
        return "rto"
    if _contains_any(text, PREPAID_PHRASES):
        return "prepaid"
    if _contains_any(text, WHO_WORDS):
        return "unclear"
    if _names_a_time(text):
        return "reattempt"
    return "unclear"


def _has_conflict(text):
    """Tell whether the rules contradict each other, so that a second opinion is worth asking."""
    if _contains_any(text, KEEP_ORDER_PHRASES):
        return True
    matched = [_contains_any(text, RTO_PHRASES), _contains_any(text, PREPAID_PHRASES), _names_a_time(text)]
    return matched.count(True) > 1


def _address_clause(text):
    """Return the sentence that holds the address, without its lead-in."""
    candidates = [part for part in SENTENCE_ENDS.split(text) if "," in part or re.search(r"[0-9]", part)]
    if not candidates:
        return ""
    clause = candidates[-1].strip()
    while LEAD_IN.match(clause):
        clause = LEAD_IN.sub("", clause, count=1)
    return clause


def _clause_parts(clause, pincode):
    """Split the clause at commas and take the pincode and its label out."""
    parts = []
    for part in clause.split(","):
        if pincode and pincode in part:
            part = re.sub(PINCODE_LABEL + pincode, "", part, flags=re.IGNORECASE)
        part = part.strip(" .:-।!?")
        if part:
            parts.append(part)
    return parts


def _parse_address(text):
    """Return line1, landmark and pincode. It is code only, so an address never goes to an LLM."""
    pincodes = PINCODE_PATTERN.findall(text)
    pincode = pincodes[-1] if pincodes else None
    landmark = None
    other_parts = []
    for part in _clause_parts(_address_clause(text), pincode):
        marker = LANDMARK_START if LANDMARK_START.search(part) else LANDMARK_END
        if landmark is None and marker.search(part):
            landmark = marker.sub("", part).strip() or None
        else:
            other_parts.append(part)
    line1 = ", ".join(other_parts)
    # Words without any digit are an apology or a remark, not a house or flat line.
    if not re.search(r"[0-9]", line1):
        line1 = None
    return {"line1": line1, "landmark": landmark, "pincode": pincode}


def answer_part(part, text):
    """Read a message as the answer to our question for one address part, or return None."""
    text = unicodedata.normalize("NFC", text)
    pincodes = PINCODE_PATTERN.findall(text)
    if part == "pincode":
        return pincodes[0] if pincodes else None
    if pincodes:
        text = re.sub(PINCODE_LABEL + pincodes[-1], "", text, flags=re.IGNORECASE)
    value = " ".join(text.split()).strip(" ,.:-।!?")
    if part == "landmark":
        value = LANDMARK_END.sub("", LANDMARK_START.sub("", value))
    elif not re.search(r"[0-9]", value):
        return None
    return value[:ANSWER_LIMIT].strip(" ,.:-।!?") or None


def understand(text):
    """Return the intent, language and details of one message. It depends on the text only."""
    text = unicodedata.normalize("NFC", text)
    result = {"intent": _intent(text), "language": detect_language(text), "day_offset": None, "slot": None,
              "line1": None, "landmark": None, "pincode": None, "weekday": None, "day_of_month": None,
              "conflict": _has_conflict(text)}
    if result["intent"] == "address":
        result.update(_parse_address(text))
    if result["intent"] == "reattempt":
        result["day_offset"] = _first_value(text, DAY_PHRASES)
        result["slot"] = _first_value(text, SLOT_PHRASES)
        result["weekday"] = _first_value(text, WEEKDAY_PHRASES)
        result["day_of_month"] = _day_of_month(text)
    return result
