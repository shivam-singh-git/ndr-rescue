"""Reading a customer message with plain rules: its language, its intent and its details."""

import re
import unicodedata

INTENTS = ("opt_out", "stop_maybe", "yes", "no", "abusive", "promise_request", "address", "rto", "prepaid",
           "reattempt", "unclear")

HINGLISH_WORDS = (
    "haan", "han", "ha", "nahi", "nahin", "hai", "hain", "kal", "parso", "parson", "karo", "karta", "kar", "bhej",
    "bhejo", "bhejna", "ghar", "galat", "chahiye", "sahi", "theek", "thik", "hoon", "kya", "tha", "mein", "aa", "jao",
    "bhaiya", "lunga", "toh", "phir", "pehle", "mat", "khao", "tum", "ho", "pagal", "bekaar", "bekar", "bakwas",
    "dimaag", "baar", "kyun", "aaj", "kaun", "jeeta", "accha", "batao", "subah", "dopahar", "shaam", "sham", "raat",
    "abhi", "maine", "mujhe", "wapas", "ji", "sakta", "dena", "de", "kiya", "dunga", "dhanyavaad", "shukriya", "somvar",
    "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar", "itwar", "tarikh",
)
YES_WORDS = (
    "yes", "yeah", "yep", "yup", "ya", "correct", "right", "ok", "okay", "sure", "confirm", "confirmed", "fine", "done",
    "haan", "haanji", "han", "ha", "ji", "sahi", "hai", "theek", "thik", "bilkul",
    "हाँ", "हां", "जी", "सही", "है", "ठीक", "ओके", "बिल्कुल", "ஆம்", "ஆமாம்", "ஆமா", "சரி", "ஓகே",
    "thanks", "thank", "thx", "dhanyavaad", "shukriya", "धन्यवाद", "शुक्रिया", "நன்றி",
)
NO_WORDS = ("no", "nope", "not", "wrong", "incorrect", "nahi", "nahin", "galat",
            "नहीं", "नही", "गलत", "இல்லை", "தவறு", "சரியில்லை")
# These may stand next to a yes-word or a no-word, but they are neither on their own.
FILLER_WORDS = ("please", "pls", "plz", "kar", "do", "dijiye", "कर", "दो", "दीजिए", "go", "ahead", "bhai", "bhaiya",
                "sir", "madam", "mam")
# Whole messages, with the fillers set aside. "is", "it" or "that" inside any other message makes it unclear.
YES_SENTENCES = (
    "yes that is correct", "yes that is right", "yes that's correct", "yes that's right", "that is correct", "that is right",
    "that's correct", "that's right", "thats correct", "thats right", "yes it is", "it is correct", "it is right",
    "this is correct", "yes this is correct", "all good", "all ok",
)
NO_SENTENCES = ("that is wrong", "that's wrong", "thats wrong", "this is wrong", "it is wrong", "that is not right",
                "that is not correct", "that's not right", "that's not correct")
# STOP is what the client and the law name. The rules act alone only when a message cannot mean anything else.
STOP_ONLY_WORDS = ("stop", "स्टॉप", "ஸ்டாப்")
STOP_FILLERS = ("please", "pls", "plz", "kindly", "now", "it", "ok", "okay", "just", "this", "bas", "karo", "kar", "do",
                "bhai", "sir", "yes", "haan")
YES_SYMBOLS = "👍👌✅✔"
NO_SYMBOLS = "👎❌✖"
# The zero width joiner and the variation selectors only change how an emoji looks.
INVISIBLE = "\u200d" + "".join(chr(number) for number in range(0xFE00, 0xFE10))
SKIN_TONES = "".join(chr(number) for number in range(0x1F3FB, 0x1F400))
# The brand name Bewakoof is deliberately missing here.
ABUSE_PHRASES = (
    "idiot", "idiots", "useless", "worst", "go to hell", "pagal", "bekaar", "bekar", "bakwas", "dimaag mat khao",
    "बेकार", "पागल", "बकवास", "परेशान मत करो", "பயனற்ற", "தொல்லை",
)
# A certain request to stop: these words, in this order, with no other word between them.
STOP_PHRASES = (
    "stop messaging", "stop texting", "stop sending", "stop contacting", "stop calling", "stop messages",
    "stop message", "stop msg", "stop sms", "do not message", "don't message", "dont message", "do not text",
    "don't text", "dont text", "do not contact", "don't contact", "dont contact", "do not msg", "don't msg", "dont msg",
    "no more messages", "no more message", "no more msg", "no more sms", "remove my number", "message mat",
    "messages mat", "msg mat", "sms mat", "mat message", "message band karo", "messages band karo", "msg band karo",
    "sms band karo", "bhejna band karo", "मैसेज मत", "मेसेज मत", "संदेश मत", "एसएमएस मत", "मैसेज बंद करो",
    "मैसेज बंद कर", "संदेश बंद करो", "மெசேஜ் அனுப்ப வேண்டாம்", "செய்தி அனுப்ப வேண்டாம்", "மெசேஜ் அனுப்பாத",
    "செய்தி அனுப்பாத", "மெசேஜ் வேண்டாம்", "செய்தி வேண்டாம்",
)
# A message with a word of both lists only sounds like a request to stop, so it gets a second opinion or a question.
MAYBE_STOP_WORDS = (
    "stop", "band", "बंद", "mat", "मत", "enough", "bas", "no more", "too many", "nahi chahiye", "नहीं चाहिए",
    "don't want", "dont want", "do not want", "do not send", "don't send", "dont send", "நிறுத்த", "வேண்டாம்",
    "அனுப்பாத",
)
MAYBE_MESSAGING_WORDS = (
    "message", "messages", "messaging", "msg", "msgs", "sms", "whatsapp", "text", "texts", "texting", "मैसेज",
    "मेसेज", "संदेश", "एसएमएस", "மெசேஜ்", "செய்தி", "எஸ்எம்எஸ்",
)
PROMISE_PHRASES = ("discount", "refund", "cashback", "cash back", "money back", "free delivery", "chhoot", "छूट",
                   "रिफंड", "डिस्काउंट", "कैशबैक", "தள்ளுபடி", "பணம் திரும்ப")
ADDRESS_WORDS = ("flat", "house", "plot", "lane", "sector", "colony", "nagar", "road", "street", "apartment",
                 "apartments", "block", "cross", "near", "landmark", "pincode", "पता", "पिनकोड", "முகவரி", "பின்கோடு")
RTO_PHRASES = (
    "never ordered", "not ordered", "did not order", "didn't order", "cancel", "return it", "don't want", "dont want",
    "do not want", "nahi chahiye", "order hi nahi kiya", "order nahi kiya", "wapas le jao", "नहीं चाहिए",
    "ऑर्डर नहीं किया", "रद्द", "वापस ले", "ஆர்டர் செய்யவில்லை", "ரத்து", "வேண்டாம்", "திருப்பி அனுப்ப",
)
# The last Tamil phrase has no final vowel sign, to match ஆன்லைனில் too.
PREPAID_PHRASES = ("pay online", "paying online", "online payment", "upi", "payment link", "link bhej", "online pay",
                   "ऑनलाइन", "यूपीआई", "ஆன்லைன")
# "Aaj match kaun jeeta?" has a day word, but asking who or what something is does not choose a day.
OFF_TOPIC_QUESTION_WORDS = ("who", "what is", "what's", "kaun", "कौन", "யார்")
# Longer phrases come first, because "day after tomorrow" also holds "tomorrow".
DAY_PHRASES = (
    ("day after tomorrow", 2), ("day after", 2), ("parso", 2), ("parson", 2), ("परसों", 2), ("நாளை மறுநாள்", 2),
    ("today", 0), ("aaj", 0), ("आज", 0), ("இன்று", 0),
    ("tomorrow", 1), ("tmrw", 1), ("kal", 1), ("कल", 1), ("நாளை", 1),
)
SLOT_PHRASES = (
    ("morning", "morning"), ("subah", "morning"), ("सुबह", "morning"), ("காலை", "morning"), ("afternoon", "afternoon"),
    ("noon", "afternoon"), ("dopahar", "afternoon"), ("दोपहर", "afternoon"), ("மதியம்", "afternoon"),
    ("பிற்பகல்", "afternoon"), ("evening", "evening"), ("shaam", "evening"), ("sham", "evening"), ("शाम", "evening"),
    ("மாலை", "evening"), ("night", "evening"), ("raat", "evening"), ("रात", "evening"), ("இரவு", "evening"),
)
WEEKDAY_PHRASES = (
    ("monday", 0), ("mon", 0), ("सोमवार", 0), ("திங்கள்", 0), ("திங்கட்", 0),
    ("tuesday", 1), ("tue", 1), ("tues", 1), ("मंगलवार", 1), ("செவ்வாய்", 1),
    ("wednesday", 2), ("wed", 2), ("बुधवार", 2), ("புதன்", 2),
    ("thursday", 3), ("thu", 3), ("thur", 3), ("thurs", 3), ("गुरुवार", 3), ("வியாழன்", 3), ("வியாழக்", 3),
    ("friday", 4), ("fri", 4), ("शुक्रवार", 4), ("வெள்ளி", 4),
    ("saturday", 5), ("sat", 5), ("शनिवार", 5), ("சனி", 5),
    ("sunday", 6), ("sun", 6), ("रविवार", 6), ("ஞாயிறு", 6), ("ஞாயிற்று", 6),
)
# Hindi weekdays in Roman letters are spelled in many ways: a stem and then var, vaar, war or waar.
ROMAN_WEEKDAY_STEMS = {"som": 0, "mangal": 1, "budh": 2, "guru": 3, "veer": 3, "shukra": 4, "shani": 5, "ravi": 6, "it": 6}
ROMAN_WEEKDAY = re.compile(r"(" + "|".join(ROMAN_WEEKDAY_STEMS) + r")(?:var|vaar|war|waar)")
DAY_NUMBER = r"(?<![0-9])(3[01]|[12][0-9]|0?[1-9])(?![0-9])"
MONTH_WORD = (r"(?<![a-z])(?:january|february|march|april|may|june|july|august|september|october|november|december"
              r"|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)(?![a-z])")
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
# 28/12, 28-12 or 28.12, perhaps with a year. "4-6 pm" and "2-3 days" are ranges, not dates.
DIGIT_DATE = re.compile(
    r"(?<![0-9])(?<![0-9][./-])(3[01]|[12][0-9]|0?[1-9])([./-])(1[0-2]|0?[1-9])(?:\2(?:20)?[0-9]{2})?"
    r"(?![0-9]|[./-][0-9])(?!\s*(?:am|pm|a\.m|p\.m|baje|बजे|o'clock|days?|din|hours?|ghante))"
)
HALF_DAY_TIME = re.compile(r"(?<![0-9:.])(1[0-2]|0?[1-9])(?:[:.][0-5][0-9])?\s*([ap])\.?m(?![a-z])")
FULL_DAY_TIME = re.compile(r"(?<![0-9:.])([01]?[0-9]|2[0-3]):[0-5][0-9](?![0-9])")
ANSWER_LIMIT = 120
CANCEL_WORDS = ("cancel", "रद्द", "कैंसिल", "कैंसल")
# Every Hindi word that starts with नह counts as well, so "नहीं" and its spellings are not listed.
CANCEL_NO_WORDS = (
    "no", "not", "never", "dont", "don't", "didnt", "didn't", "wont", "won't", "cant", "can't", "cannot",
    "nahi", "nahin", "nahee", "naheen", "nhi", "nai", "na", "naa", "mat", "matt", "nako", "मत", "नको", "न", "ना", "नाही",
)
# These say "I do not want the order", so their "no" does not count.
REFUSAL_PHRASES = (
    "never ordered", "not ordered", "did not order", "didn't order", "didnt order", "order hi nahi kiya",
    "order nahi kiya", "order nhi kiya", "nahi chahiye", "nahi chahie", "nahi chaiye", "nhi chahiye", "nahin chahiye",
    "nahi lena", "nahi leni", "nahi lene", "nhi lena", "don't want it", "dont want it", "do not want it",
    "don't want this", "dont want this", "do not want this", "not interested", "नहीं चाहिए", "नहीं चाहिये",
    "नही चाहिए", "नहीं लेना", "नहीं लेनी", "नहीं लेने", "ऑर्डर नहीं किया", "आर्डर नहीं किया",
)
# These keep the order as they stand. A refusal phrase would hide the "no" of the English ones.
KEEP_PHRASES = ("ரத்து செய்ய வேண்டாம்", "ரத்து செய்யாத", "ரத்து வேண்டாம்", "ரத்து பண்ண வேண்டாம்", "ரத்து பண்ணாத") + tuple(
    no + " want " + rest for no in ("don't", "dont", "do not")
    for rest in ("it cancelled", "this cancelled", "it canceled", "this canceled", "it to be cancelled"))

WORD_SEPARATORS = re.compile(r"[\s.,!?？…“”;:()\[\]\"\-/।॥]+")
TAMIL_LETTERS = re.compile(r"[\u0B80-\u0BFF]")
DEVANAGARI_LETTERS = re.compile(r"[\u0900-\u0963\u0971-\u097F]")
PERCENT_OFF = re.compile(r"%\s*off\b")
PINCODE_PATTERN = re.compile(r"(?<![0-9])[0-9]{5,7}(?![0-9])")
PINCODE_WORD = re.compile(r"(?<![a-z])pin(?:\s?code)?(?![a-z])|पिनकोड|பின்கோடு")
SENTENCE_ENDS = re.compile(r"\. |। |\? |! |:")
LEAD_IN = re.compile(r"^\s*(?:it is|my address is|the address is|address is|full address|new address|correct address)"
                     r"\b[\s,:-]*", re.IGNORECASE)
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


def _holds(joined, phrase):
    """Tell whether a phrase is in words that are joined by spaces, with a space at both ends."""
    # Tamil words take endings, so a substring counts there. Hindi needs whole words: निकल holds कल.
    return (phrase if TAMIL_LETTERS.search(phrase) else " %s " % phrase) in joined


def _first_value(text, pairs):
    """Return the value of the first day, slot or weekday phrase that is in the text, or None."""
    joined = " %s " % " ".join(_words(text))
    for phrase, value in pairs:
        if _holds(joined, phrase):
            return value
    return None


def _without_symbols(text):
    """Drop emoji and pictographs, so that "please stop 🙏" reads like "please stop"."""
    # A phone may type the apostrophe of "don't" as a symbol, so it is made plain first.
    text = re.sub(r"(?<=[A-Za-z])[`´‘’′ʼ](?=[A-Za-z])", "'", text)
    kept = []
    for character in text:
        if character in INVISIBLE:
            continue
        kept.append(" " if unicodedata.category(character) in ("So", "Sk") else character)
    return "".join(kept)


def _symbol_yes(text):
    """Return "yes" for a message of only thumbs up or ticks, else None."""
    symbols = [character for character in text if not character.isspace() and character not in INVISIBLE + SKIN_TONES]
    return "yes" if symbols and all(character in YES_SYMBOLS for character in symbols) else None


def _may_stand_in_a_yes(character):
    """Tell whether one character is on the closed list of what a yes may hold."""
    # The eight emoji with their parts (U+200D joiner, U+FE0F selector), and plain punctuation.
    if character.isascii() or character in YES_SYMBOLS + "🙏🙂😊👏\u200d\ufe0f।॥’‘“”…" + SKIN_TONES:
        return True
    category = unicodedata.category(character)
    if category in ("Mn", "Mc"):
        # Marks for symbols and the other variation selectors are not marks of a script.
        return not ("\u20d0" <= character <= "\u20ff" or "\ufe00" <= character <= "\ufe0f")
    return category.startswith("L") or category == "Nd" or character.isspace()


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
    numbers = PINCODE_PATTERN.findall(text)
    if any(len(number) == 6 for number in numbers):
        return True
    if not re.search(r"[0-9]", text):
        return False
    matched = [word for word in ADDRESS_WORDS if _contains(text, word)]
    # 5 or 7 digits may be an order number, so they need a word that says address.
    if numbers and (matched or PINCODE_WORD.search(text.lower())):
        return True
    return len(matched) >= 2


def _is_opt_out(text):
    """Tell whether a message is certainly a request to stop writing."""
    words = _words(text)
    only_stop = (any(word in STOP_ONLY_WORDS for word in words)
                 and all(word in STOP_ONLY_WORDS + STOP_FILLERS for word in words))
    joined = " %s " % " ".join(words)
    return only_stop or "unsubscribe" in words or any(_holds(joined, phrase) for phrase in STOP_PHRASES)


def _is_stop_maybe(text):
    """Tell whether a word for stopping and a word for messaging are both there, anywhere in the message."""
    joined = " %s " % " ".join(_words(text))
    return (any(_holds(joined, word) for word in MAYBE_STOP_WORDS)
            and any(_holds(joined, word) for word in MAYBE_MESSAGING_WORDS))


def _holds_laugh(words):
    """Tell whether a laugh is in the words: "haha", "hehe", "lol" or "ha" more than once."""
    return words.count("ha") > 1 or any(re.fullmatch(r"(?:ha){2,}|(?:he){2,}|lol", word) for word in words)


def may_confirm(text):
    """Tell whether a message can be a yes at all. A question, a laugh and most emoji never are."""
    words = _words(_without_symbols(text))
    barred = any(mark in text for mark in "?？" + NO_SYMBOLS) or not all(map(_may_stand_in_a_yes, text))
    return not (barred or _holds_laugh(words))


def _yes_or_no(text, thumbs_down):
    """Return "yes" or "no" when a message says that and nothing else, or None."""
    if "?" in text or "？" in text:
        return None
    words = _words(text)
    # "you" is a filler only in "thank you", so that "do you confirm" is not a yes.
    words = [word for index, word in enumerate(words) if not (word == "you" and index and words[index - 1] == "thank")]
    sentence = " ".join(word for word in words if word not in FILLER_WORDS)
    if sentence in NO_SENTENCES:
        return "no"
    if thumbs_down:
        words.append("no")
    if any(word in NO_WORDS for word in words) and all(word in NO_WORDS + YES_WORDS + FILLER_WORDS for word in words):
        return "no"
    if thumbs_down or _holds_laugh(words):
        return None
    only_yes = all(word in YES_WORDS + FILLER_WORDS for word in words)
    if sentence in YES_SENTENCES or (only_yes and any(word in YES_WORDS for word in words)):
        return "yes"
    return None


def _day_of_month(text):
    """Return the day number of a date such as "26th", "26 Dec" or 28/12, or None."""
    for pattern in DATE_PATTERNS:
        found = pattern.search(text.lower())
        if found:
            return int(found.group(1))
    # An address is full of numbers such as 4/12, so digits alone count only outside one.
    found = DIGIT_DATE.search(text.lower())
    if found and not _is_address(text):
        return int(found.group(1))
    return None


def _clock_slot(text):
    """Return the slot of a clock time such as "6 pm" or "18:00", or None."""
    lowered = text.lower()
    found = HALF_DAY_TIME.search(lowered)
    if found:
        hour = int(found.group(1)) % 12 + (12 if found.group(2) == "p" else 0)
    else:
        found = FULL_DAY_TIME.search(lowered)
        if not found:
            return None
        hour = int(found.group(1))
    if hour < 12:
        return "morning"
    return "afternoon" if hour < 17 else "evening"


def _weekday(text):
    """Return the weekday that a message names, where 0 is Monday, or None."""
    value = _first_value(text, WEEKDAY_PHRASES)
    if value is not None:
        return value
    for word in _words(text):
        found = ROMAN_WEEKDAY.fullmatch(word)
        if found:
            return ROMAN_WEEKDAY_STEMS[found.group(1)]
    return None


def time_parts(text):
    """Return the day and slot that the rules find in a text, whatever its intent."""
    text = _without_symbols(unicodedata.normalize("NFC", text))
    slot = _first_value(text, SLOT_PHRASES) or _clock_slot(text)
    return {"day_offset": _first_value(text, DAY_PHRASES), "weekday": _weekday(text),
            "day_of_month": _day_of_month(text), "slot": slot}


def _names_a_time(text):
    """Tell whether a message says when to come: a day, a slot, a weekday, a date or a clock time."""
    return any(value is not None for value in time_parts(text).values())


def keeps_order(text):
    """Tell whether a message may say "do not cancel": it names cancelling, and a "no" is left over."""
    text = _without_symbols(unicodedata.normalize("NFC", text)).replace("\u200c", "").lower()
    text = "".join(c if c == "'" or unicodedata.category(c)[0] in "LMN" else " " for c in text)
    words = [word.strip("'") for word in text.split() if word.strip("'")]
    joined = " %s " % " ".join(words)
    if any(phrase in joined for phrase in KEEP_PHRASES):
        return True
    for phrase in REFUSAL_PHRASES:
        while " %s " % phrase in joined:
            joined = joined.replace(" %s " % phrase, " | ")
    no_left = any(word in CANCEL_NO_WORDS or word.startswith("नह") for word in joined.split())
    return no_left and any(word.startswith(CANCEL_WORDS) for word in words)


def _intent(text, thumbs_down):
    """Pick the intent. The order of the rules matters: the first match wins."""
    if _is_opt_out(text):
        return "opt_out"
    if _is_stop_maybe(text):
        return "stop_maybe"
    answer = _yes_or_no(text, thumbs_down)
    if answer:
        return answer
    if _contains_any(text, ABUSE_PHRASES):
        return "abusive"
    if _contains_any(text, PROMISE_PHRASES) or PERCENT_OFF.search(text.lower()):
        return "promise_request"
    if _is_address(text):
        return "address"
    # "Do not cancel" is never a return.
    if keeps_order(text):
        return "reattempt" if _names_a_time(text) else "unclear"
    if _contains_any(text, RTO_PHRASES):
        return "rto"
    if _contains_any(text, PREPAID_PHRASES):
        return "prepaid"
    if _contains_any(text, OFF_TOPIC_QUESTION_WORDS):
        return "unclear"
    if _names_a_time(text):
        return "reattempt"
    return "unclear"


def _has_conflict(text):
    """Tell whether the rules contradict each other, so that a second opinion is worth asking."""
    if keeps_order(text) or (_is_stop_maybe(text) and not _is_opt_out(text)):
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


def _parse_address(text):
    """Return line1, landmark and pincode. It is code only, so an address never goes to an LLM."""
    pincodes = PINCODE_PATTERN.findall(text)
    pincode = pincodes[-1] if pincodes else None
    landmark = None
    other_parts = []
    for part in _address_clause(text).split(","):
        if pincode and pincode in part:
            part = re.sub(PINCODE_LABEL + pincode, "", part, flags=re.IGNORECASE)
        part = part.strip(" .:-।!?")
        if not part:
            continue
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
    text = _without_symbols(unicodedata.normalize("NFC", text))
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
    symbol_yes, barred = _symbol_yes(text), not all(map(_may_stand_in_a_yes, text))
    thumbs_down = any(symbol in text for symbol in NO_SYMBOLS)
    text = _without_symbols(text)
    result = {"intent": symbol_yes or _intent(text, thumbs_down), "language": detect_language(text), "day_offset": None,
              "slot": None, "line1": None, "landmark": None, "pincode": None, "weekday": None, "day_of_month": None,
              "conflict": _has_conflict(text)}
    if result["intent"] == "yes" and barred:
        result["intent"] = "unclear"
    if result["intent"] == "address":
        result.update(_parse_address(text))
    if result["intent"] in ("reattempt", "stop_maybe"):
        result.update(time_parts(text))
    return result
