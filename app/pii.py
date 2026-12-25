"""Hiding personal data before it leaves our system or reaches a log."""

import hashlib
import logging
import re

EMAIL_PATTERN = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_PATTERN = re.compile(r"(?:\+91[\s-]?)?\d{10,}")
NUMBER_PATTERN = re.compile(r"(?<!\d)\d{4,9}(?!\d)")
# Hindi and Tamil vowel signs are not part of \w, so a whole word needs its own character class.
WORD_CHARACTER = r"[\w\u0900-\u0963\u0966-\u097F\u0B80-\u0BFF]"


PINCODE_PATH = re.compile(r"(/v1/pincodes/)[^ ]+")


class HidePincodeFilter(logging.Filter):
    """The TMS client logs request paths, and one of them ends in the pincode of a customer."""

    def filter(self, record):
        """Blank the pincode in the log arguments and keep the line."""
        if isinstance(record.args, tuple):
            record.args = tuple(
                PINCODE_PATH.sub(r"\1[PINCODE]", value) if isinstance(value, str) else value for value in record.args
            )
        return True


def _mask_name(text, name):
    """Replace each longer word of one name, so that a first name alone is hidden too."""
    for word in name.split():
        word = word.strip(".,")
        if len(word) < 3:
            continue
        pattern = "(?<!%s)%s(?!%s)" % (WORD_CHARACTER, re.escape(word), WORD_CHARACTER)
        text = re.sub(pattern, "[NAME]", text, flags=re.IGNORECASE)
    return text


def mask(text, names=()):
    """Return the text without e-mail addresses, phone numbers, other long numbers and the given names."""
    text = EMAIL_PATTERN.sub("[EMAIL]", text)
    text = PHONE_PATTERN.sub("[PHONE]", text)
    text = NUMBER_PATTERN.sub("[NUMBER]", text)
    for name in names:
        text = _mask_name(text, name)
    return text


def tenant_id(api_key):
    """Name a tenant by a short hash, so that rows and logs never carry its API key."""
    return hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]


def hash_phone(phone, tenant=""):
    """Return the sha256 of the tenant and the last 10 digits, to match opt-outs without storing phones."""
    # The last 10 digits, so that +91, a leading 0 and the bare number are one phone.
    digits = "".join(character for character in phone if character.isdigit())[-10:]
    return hashlib.sha256((tenant + ":" + digits).encode("utf-8")).hexdigest()


def log_id(conversation_id):
    """Name a conversation in a log line. The id itself is the secret of the chat link."""
    return hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()[:8]
