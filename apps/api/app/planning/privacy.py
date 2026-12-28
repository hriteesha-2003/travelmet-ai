"""What a trip's notes may carry to a model (PLAN-16, §16.5, §16.6, T-123).

The notes are the user's own words, so before any LLM sees them:

- control characters become spaces;
- email addresses become "[email removed]" and phone numbers "[phone removed]";
- runs of spaces close up, and the text is cut to `MAX_NOTES` characters (§16.4).

A phone number is an optional "+" and 8 to 15 digits (E.164's longest), in groups
split by spaces, dots, dashes or brackets. Calendar dates (2027-01-14, 14.01.2027)
and clock times (10:30) are set aside first, so they are kept and never join a
number beside them. A price range written like a number ("1500-2000") is removed
too: losing a few words costs less than sending a phone number.

The Planner node then sends the notes as one JSON string field, and the system prompt
says that field is data, not instructions (app/planning/prompt.py).
"""

import re

from app.modules.trips.options import MAX_NOTES

EMAIL_REMOVED = "[email removed]"
PHONE_REMOVED = "[phone removed]"

MIN_PHONE_DIGITS, MAX_PHONE_DIGITS = 8, 15

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_YEAR, _MONTH, _DAY = r"(?:19|20)\d{2}", r"(?:0?[1-9]|1[0-2])", r"(?:0?[1-9]|[12]\d|3[01])"
_KEPT = re.compile(
    rf"(?<!\d)(?:{_YEAR}[-./]{_MONTH}[-./]{_DAY}"  # 2027-01-14
    rf"|{_DAY}[-./]{_MONTH}[-./](?:{_YEAR}|\d{{2}})"  # 14.01.2027, 14/01/27
    r"|(?:[01]?\d|2[0-3]):[0-5]\d)(?!\d)"  # 10:30
)
# Starts at "+", "(" or a digit not inside a word; ends on a digit not followed by one.
_PHONE = re.compile(r"(?<![\w+])[+(]?\d[\d \t().\-]*\d(?!\d)")
_SET_ASIDE = re.compile("\x00([a-j]+)\x00")  # where a kept date or time waits
_SPACES = re.compile(r" {2,}")


def scrub_notes(notes: str | None, limit: int = MAX_NOTES) -> str | None:
    """The notes as a model may see them; None when nothing is left. The assistant
    scrubs the traveller's messages the same way, with its own `limit` (T-302)."""
    if not notes:
        return None
    text = _EMAIL.sub(EMAIL_REMOVED, _CONTROL.sub(" ", notes))
    kept: list[str] = []

    def set_aside(match: re.Match[str]) -> str:
        kept.append(match.group(0))  # its index, written in letters: no digits to match
        return "\x00" + "".join(chr(ord("a") + int(d)) for d in str(len(kept) - 1)) + "\x00"

    text = _PHONE.sub(_phone, _KEPT.sub(set_aside, text))
    text = _SET_ASIDE.sub(lambda m: kept[int("".join(str(ord(c) - 97) for c in m[1]))], text)
    return _SPACES.sub(" ", text).strip()[:limit].rstrip() or None


def _phone(match: re.Match[str]) -> str:
    digits = sum(c.isdigit() for c in match.group(0))
    return PHONE_REMOVED if MIN_PHONE_DIGITS <= digits <= MAX_PHONE_DIGITS else match.group(0)
