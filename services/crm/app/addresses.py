"""Address normalization, used to keep one property per address.

Two spellings of the same address get the same key, so "12 Birch Road, Apt 2" and
"12 birch rd. apt. 2" match. Only formatting is normalized (case, punctuation,
spacing, common USPS abbreviations, ZIP+4); the address is not checked against a
geocoder.

The migration that added properties.address_key keeps its own frozen copy of this
logic. If you change it, add a migration that recomputes the keys.
"""

import re

# Common street suffixes, directions and unit words (USPS Publication 28).
ABBREVIATIONS = {
    "street": "st",
    "road": "rd",
    "avenue": "ave",
    "av": "ave",
    "drive": "dr",
    "lane": "ln",
    "court": "ct",
    "circle": "cir",
    "boulevard": "blvd",
    "place": "pl",
    "terrace": "ter",
    "parkway": "pkwy",
    "highway": "hwy",
    "route": "rte",
    "square": "sq",
    "trail": "trl",
    "extension": "ext",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
    "northeast": "ne",
    "northwest": "nw",
    "southeast": "se",
    "southwest": "sw",
    "apartment": "apt",
    "suite": "ste",
    "building": "bldg",
    "floor": "fl",
}

_NON_WORD = re.compile(r"[^\w\s]")
_US_ZIP = re.compile(r"^(\d{5})(\d{4})?$")


def _words(value: str | None) -> str:
    text = (value or "").lower().replace("#", " unit ")
    words = _NON_WORD.sub(" ", text).split()
    return " ".join(ABBREVIATIONS.get(w, w) for w in words)


def _postal_code(value: str) -> str:
    code = re.sub(r"[\s-]", "", value.lower())
    match = _US_ZIP.match(code)
    return match.group(1) if match else code


def address_key(
    street: str, street2: str | None, city: str, state: str, postal_code: str
) -> str:
    """The value that must be unique across properties."""
    return "|".join(
        [
            _words(street),
            _words(street2),
            _words(city),
            _words(state),
            _postal_code(postal_code),
        ]
    )
