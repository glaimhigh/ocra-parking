"""Text canonicalization for facility names and addresses."""

from __future__ import annotations

import re
import unicodedata

ABBREVIATIONS: dict[str, str] = {
    "intl": "international",
    "int": "international",
    "blvd": "boulevard",
    "ave": "avenue",
    "av": "avenue",
    "st": "street",
    "rd": "road",
    "dr": "drive",
    "ln": "lane",
    "hwy": "highway",
    "pkwy": "parkway",
    "ctr": "center",
    "ct": "court",
    "pkg": "parking",
    "pk": "parking",
    "pl": "place",
    "cir": "circle",
    "sq": "square",
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
    "ne": "northeast",
    "nw": "northwest",
    "se": "southeast",
    "sw": "southwest",
}

NOISE_TOKENS: frozenset[str] = frozenset(
    {
        "parking",
        "lot",
        "garage",
        "self",
        "valet",
        "covered",
        "uncovered",
        "airport",
        "park",
        "indoor",
        "outdoor",
        "shuttle",
        "the",
        "and",
        "at",
        "of",
        "a",
        "an",
        "for",
        "to",
        "in",
        "on",
        "by",
        "structure",
        "facility",
        "economy",
        "premium",
        "express",
        "daily",
        "overnight",
        "long",
        "term",
        "short",
        "term",
    }
)

HOUSE_NUMBER_RE = re.compile(r"\b(\d{1,6}[A-Za-z]?)\b")
PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
WS_RE = re.compile(r"\s+")

# Known brand aliases collapsed to a canonical token.
BRAND_ALIASES: dict[str, str] = {
    "wallypark": "wallypark",
    "wally park": "wallypark",
    "quikpark": "quikpark",
    "quik park": "quikpark",
    "quickpark": "quikpark",
    "the parking spot": "theparkingspot",
    "parkingspot": "theparkingspot",
    "preflight": "preflight",
    "pre flight": "preflight",
    "fox auto parks": "fox",
    "fox parking": "fox",
    "fox": "fox",
    "joes park": "joespark",
    "joe's park": "joespark",
    "joespark": "joespark",
    "park n fly": "parknfly",
    "park 'n fly": "parknfly",
    "parknfly": "parknfly",
    "hilton": "hilton",
    "marriott": "marriott",
    "hyatt": "hyatt",
    "sheraton": "sheraton",
    "westin": "westin",
    "loews": "loews",
    "holiday inn": "holidayinn",
    "doubletree": "doubletree",
    "courtyard": "courtyard",
    "renaissance": "renaissance",
    "radisson": "radisson",
    "embassy suites": "embassy",
}


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(c for c in normalized if not unicodedata.combining(c))


def tokenize(text: str) -> list[str]:
    """Lowercase, strip accents/punctuation, expand abbreviations."""
    if not text:
        return []
    cleaned = _strip_accents(text.lower())
    cleaned = PUNCT_RE.sub(" ", cleaned)
    cleaned = WS_RE.sub(" ", cleaned).strip()
    tokens: list[str] = []
    for tok in cleaned.split(" "):
        if not tok:
            continue
        tokens.append(ABBREVIATIONS.get(tok, tok))
    return tokens


def canonicalize_name(name: str, airport_iata: str | None = None) -> str:
    """Canonical name string for fuzzy matching (noise tokens removed)."""
    tokens = tokenize(name)
    noise = set(NOISE_TOKENS)
    if airport_iata:
        noise.add(airport_iata.lower())
    kept = [t for t in tokens if t not in noise]
    return " ".join(kept)


def canonicalize_street(street: str | None) -> str:
    """Canonical street name without house number."""
    if not street:
        return ""
    tokens = tokenize(street)
    # Drop leading house number if present.
    if tokens and HOUSE_NUMBER_RE.fullmatch(tokens[0]):
        tokens = tokens[1:]
    return " ".join(tokens)


def extract_house_number(*texts: str | None) -> str | None:
    """Extract the first plausible house number from name/address fields."""
    for text in texts:
        if not text:
            continue
        # Prefer a leading number in the string.
        match = re.match(r"^\s*(\d{1,6}[A-Za-z]?)\b", text)
        if match:
            return match.group(1).upper()
        # Fall back to any number that looks like a street address (4+ digits common near airports).
        for m in HOUSE_NUMBER_RE.finditer(text):
            num = m.group(1)
            if len(re.sub(r"\D", "", num)) >= 3:
                return num.upper()
    return None


def extract_brand(name: str) -> str | None:
    """Return canonical brand token if a known brand appears in the name."""
    lowered = _strip_accents(name.lower())
    # Longer aliases first so "the parking spot" wins over "parking".
    for alias, canonical in sorted(BRAND_ALIASES.items(), key=lambda x: -len(x[0])):
        if alias in lowered:
            return canonical
    return None


def street_tokens_similar(a: str, b: str) -> float:
    """Simple token Jaccard over canonical street tokens (0..1)."""
    ta = set(canonicalize_street(a).split())
    tb = set(canonicalize_street(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)
