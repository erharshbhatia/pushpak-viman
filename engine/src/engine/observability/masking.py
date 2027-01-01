"""Identifier masking for trace payloads (`RE_TRACING__MASK_IDENTIFIERS`).

Pure helpers: email addresses, phone numbers and long digit runs (account-like identifiers)
become fixed placeholders; `user_id` becomes a keyed hash so one customer stays one user
without the number. The hash is only as strong as `RE_TRACING__USER_HASH_SALT`: with an empty
salt a phone number can be recovered by trying every number, so `bootstrap` warns at startup.
"""

import hashlib
import hmac
import re

_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d(?![\w])")
_DIGIT_RUN = re.compile(r"\d{8,}")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")

PHONE_MASK = "[PHONE]"
NUMBER_MASK = "[NUMBER]"
EMAIL_MASK = "[EMAIL]"


def mask_text(text: str) -> str:
    """Replace email addresses, phone numbers and digit runs of 8 or more with placeholders."""
    if "@" in text:
        text = _EMAIL.sub(EMAIL_MASK, text)
    return _DIGIT_RUN.sub(NUMBER_MASK, _PHONE.sub(PHONE_MASK, text))


def mask_value[T](value: T) -> T | str:
    """A metadata value with identifiers masked: only strings change, and every UUID in one
    (our own turn, traversal, timer and task ids, alone or inside a key such as
    `timer:<uuid>`) is left whole so traces still join to logs and signal rows. A number
    that is not part of a UUID is still masked: an id made of digits cannot be told from a
    phone or account number."""
    if not isinstance(value, str):
        return value
    masked: list[str] = []
    end = 0
    for found in _UUID.finditer(value):
        masked += [mask_text(value[end : found.start()]), found.group()]
        end = found.end()
    return "".join([*masked, mask_text(value[end:])])


def user_id_for(user_key: str, *, salt: str, mask: bool) -> str:
    """The Langfuse user id: the key itself, or (masking on) a salted HMAC-SHA256 prefix."""
    if not mask:
        return user_key
    return hmac.new(salt.encode(), user_key.encode(), hashlib.sha256).hexdigest()[:24]
