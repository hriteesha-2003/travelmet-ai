"""The licence allowlist for photos (DATA-11, §8.9): one rule, used where a photo is
read from Commons and again where one is stored, so no other licence can reach a page."""

import re

_ALLOWED = (
    re.compile(r"^public domain$"),
    re.compile(r"^pd(-.*)?$"),
    re.compile(r"^cc0( 1\.0)?$"),
    re.compile(r"^cc[ -]by( \d(\.\d)?)?$"),
    re.compile(r"^cc[ -]by-sa( \d(\.\d)?)?$"),
)


def allowed_licence(short_name: str | None) -> str | None:
    """The licence as Commons names it, if it is on the allowlist (§8.9); else None.

    Public domain, CC0, CC BY and CC BY-SA, any version. Not NC, ND, GFDL-only, fair
    use, "all rights reserved", or anything blank or unrecognised.
    """
    if not short_name:
        return None
    name = " ".join(short_name.split())
    lowered = name.lower()
    if any(word in lowered for word in ("-nc", " nc", "-nd", " nd", "fair use", "non-free")):
        return None
    return name if any(p.match(lowered) for p in _ALLOWED) else None
