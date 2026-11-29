"""Place names typed by a visitor, matched by code against the names `dalila_tools` holds.

The names are read once per process through the tools' own contract: the governorates that hold a lot, their names
(French, Arabic) and the zones of each (French, Arabic). A name the publication filter withholds is not matched.
Matching is whole-word after NFKC, Arabic letter folding, accent removal and casefold, on the text and on its
Arabic-letter form when the caller has one (Arabizi converted); an Arabic clitic prefix is ignored (« بالقصرين »).
The longest name wins, a zone before a governorate on a tie.

A second, looser pass runs only for Arabizi (an Arabic-letter form exists, or a letter carries a 3/7/9-style
digit): a Latin word and a single-word French name are compared by their consonant skeleton, with the digits read
as the Arabic letters they stand for (« 9asrine », « kasrin » and « Kasserine » share the skeleton « ksrn »).

No model is called and no database id is ever shown: a zone is named, its code travels only in a button key.
"""
import logging
import re
import unicodedata
from functools import cache
from typing import Literal

from pydantic import BaseModel, ConfigDict

from modules.dalila_assistant.routes import place_fields as pf
from modules.dalila_conversation.contract import Lang
from modules.dalila_tools import contract as tools
from modules.language import contract as language

log = logging.getLogger("dalila_assistant")

_ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل")
WORD = re.compile(r"\w+", re.UNICODE)
_ARABIZI_WORD = re.compile(r"(?=.*[a-z])[a-z0-9]*[235679][a-z0-9]*")
_DIGIT_LETTERS = str.maketrans({"9": "q", "7": "h", "5": "k", "6": "t", "8": "g", "3": "", "2": ""})
MIN_SKELETON = 3

# A zone button: its key carries the zone code; it comes back as the question « which lots are in <zone> ? ».
ZONE_CHOICE_PREFIX = "zoneq:"
ZONE_LOTS_QUESTION: dict[Lang, str] = {
    "fr": "Quels lots dans la zone {zone} ?",
    "ar": "ما هي القطع في المنطقة {zone}؟",
    "en": "Which lots are in the zone {zone}?",
    "de": "Welche Grundstücke gibt es im Gebiet {zone}?",
    "tr": "Hangi arsalar var? Bölge: {zone}",
}


def normalize(text: str) -> str:
    """NFKC, Arabic letter folding, no accents, casefold, apostrophes as spaces."""
    folded = language.normalize_arabic(text)
    stripped = "".join(c for c in unicodedata.normalize("NFKD", folded) if unicodedata.category(c) != "Mn")
    return unicodedata.normalize("NFC", stripped).casefold().replace("'", " ").replace("’", " ")


def variants(token: str) -> frozenset[str]:
    """A token and its forms without one Arabic clitic prefix, or without a Latin plural « s »."""
    forms = {token}
    if any("؀" <= c <= "ۿ" for c in token):
        forms.update(token[len(p):] for p in _ARABIC_PREFIXES if token.startswith(p) and len(token) - len(p) >= 2)
    elif len(token) > 3 and token.endswith("s"):
        forms.add(token[:-1])
    return frozenset(forms)


def skeleton(token: str) -> str:
    """The consonant skeleton of a Latin word, Arabizi digits read as letters: « 9asrine » and « Kasserine » match."""
    word = token.translate(_DIGIT_LETTERS)
    if word[:2] in ("el", "al") and len(word) > 4:
        word = word[2:]
    word = word.replace("kh", "k").replace("ch", "c").replace("ph", "f").replace("c", "k").replace("q", "k")
    word = word.replace("x", "ks").replace("ou", "u")
    out = ""
    for c in word:
        if c.isalpha() and c not in "aeiouy" and not out.endswith(c):
            out += c
    return out


class ZoneName(BaseModel):
    """A zone as a person may read it: published names only (None when withheld), and its code for the button key."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    name_masked: bool = False


class PlaceMatch(BaseModel):
    """What the visitor named: one zone, or a governorate with its zones (possibly none)."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["zone", "governorate"]
    code: int
    name_fr: str | None = None
    name_ar: str | None = None
    zones: tuple[ZoneName, ...] = ()


class _Entry(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["zone", "governorate"]
    code: int
    tokens: tuple[str, ...]
    skeleton: str | None
    match: PlaceMatch


def _zone_name(code: int, fr: str | None, ar: str | None) -> ZoneName:
    names = pf._publish_names(fr, ar)   # same publication filter as every zone name a person reads
    return ZoneName(code=code, name_fr=names[0], name_ar=names[1], name_masked=names[2])


def _entries_for(name_fr: str | None, name_ar: str | None, kind: Literal["zone", "governorate"], code: int,
                 match: PlaceMatch) -> list[_Entry]:
    found: list[_Entry] = []
    for name in dict.fromkeys(n for n in (name_fr, name_ar) if n):
        tokens = tuple(WORD.findall(normalize(name)))
        if not tokens:
            continue
        if tokens[0] in ("le", "la", "les", "l") and len(tokens) > 1:   # « Le Kef » is also « Kef »
            found.append(_Entry(kind=kind, code=code, tokens=tokens[1:], skeleton=None, match=match))
        latin = name is name_fr and not any("؀" <= c <= "ۿ" for c in name)
        skel = skeleton(tokens[0]) if latin and len(tokens) == 1 and len(skeleton(tokens[0])) >= MIN_SKELETON else None
        found.append(_Entry(kind=kind, code=code, tokens=tokens, skeleton=skel, match=match))
    return found


class _Index(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    entries: tuple[_Entry, ...] = ()
    zones: tuple[ZoneName, ...] = ()


# the words that introduce a zone: « zone A », « zone 12 », « منطقة C », « mante9a A »
ZONE_WORDS = ("zone", "gebiet", "منطقة", "mante9a", "manti9a", "mantqa")


def _aliases(zones: dict[int, PlaceMatch]) -> list[_Entry]:
    """Shorter ways to name a zone, kept only when they name exactly one zone: the name without its trailing words
    (at least two words stay: « Zone synthétique A » for « Zone synthétique A SYNTH-SENTINEL »), a zone word and
    one single letter of the name (« zone A »), and a zone word and the zone's code (« zone 12 », the code a
    withheld name is labelled with)."""
    words = tuple(normalize(w) for w in ZONE_WORDS)
    found: dict[tuple[str, ...], dict[int, PlaceMatch]] = {}
    for code, match in zones.items():
        keys: set[tuple[str, ...]] = {(word, str(code)) for word in words}
        for name in dict.fromkeys(n for n in (match.name_fr, match.name_ar) if n):
            tokens = tuple(WORD.findall(normalize(name)))
            keys.update(tokens[:k] for k in range(2, len(tokens)))
            keys.update((word, t) for t in tokens[1:] if len(t) == 1 and t.isalpha() for word in words)
        for key in keys:
            found.setdefault(key, {})[code] = match
    return [_Entry(kind="zone", code=next(iter(owners)), tokens=key, skeleton=None,
                   match=next(iter(owners.values())))
            for key, owners in found.items() if len(owners) == 1]


def _build() -> _Index | None:
    """The index from the tools' read-only functions; None when the data cannot be read (not cached)."""
    try:
        governorates = tools.group_lots(by="governorate").groups
        names = tools.governorate_names()
        entries: list[_Entry] = []
        every_zone: dict[int, ZoneName] = {}
        zone_matches: dict[int, PlaceMatch] = {}
        for group in governorates:
            if group.key is None or group.lot_count == 0:
                continue
            zones = tuple(_zone_name(z.key, z.zone_name_fr, z.zone_name_ar)
                          for z in tools.group_lots(by="zone", governorate_id=group.key).groups
                          if z.key is not None and z.lot_count > 0)
            name = names.get(group.key)
            fr, ar = (name.name_fr, name.name_ar) if name else (None, None)
            gov = PlaceMatch(kind="governorate", code=group.key, name_fr=fr, name_ar=ar, zones=zones)
            entries += _entries_for(fr, ar, "governorate", group.key, gov)
            for zone in zones:
                every_zone[zone.code] = zone
                own = PlaceMatch(kind="zone", code=zone.code, name_fr=zone.name_fr, name_ar=zone.name_ar,
                                 zones=(zone,))
                zone_matches[zone.code] = own
                if not zone.name_masked:
                    entries += _entries_for(zone.name_fr, zone.name_ar, "zone", zone.code, own)
        entries += _aliases(zone_matches)
        return _Index(entries=tuple(entries), zones=tuple(every_zone.values()))
    except Exception as exc:  # noqa: BLE001 - no data, no place names: the router asks as before
        log.info("place names unavailable: %s", type(exc).__name__)
        return None


_cached: _Index | None = None


def _index() -> _Index:
    global _cached
    if _cached is None:
        built = _build()
        if built is None or not built.entries:   # nothing readable yet: ask again next time
            return built or _Index()
        _cached = built
    return _cached


def reset() -> None:
    """Forget the cached names (tests, or after a data import)."""
    global _cached
    _cached = None


def zone_by_code(code: int) -> ZoneName | None:
    return next((zone for zone in _index().zones if zone.code == code), None)


def _exact(tokens: list[frozenset[str]], phrase: tuple[str, ...]) -> bool:
    width = len(phrase)
    return any(all(phrase[i] in tokens[s + i] for i in range(width)) for s in range(len(tokens) - width + 1))


def find(text: str, arabic_text: str | None = None) -> PlaceMatch | None:
    """The longest zone or governorate named in the text (or in its Arabic-letter form), or None."""
    index = _index()
    if not index.entries:
        return None
    sources = [normalize(s) for s in (text, arabic_text) if s]
    token_lists = [[variants(t) for t in WORD.findall(s)] for s in sources]
    hits = [e for e in index.entries if any(_exact(tokens, e.tokens) for tokens in token_lists)]
    if not hits and (arabic_text or any(_ARABIZI_WORD.fullmatch(t) for s in sources for t in WORD.findall(s))):
        keys = {skeleton(t) for s in sources for t in WORD.findall(s) if t.isascii() and t.isalnum()}
        hits = [e for e in index.entries if e.skeleton is not None and e.skeleton in keys]
    if not hits:
        return None
    best = max(hits, key=lambda e: (len(e.tokens), sum(map(len, e.tokens)), e.kind == "zone"))
    return best.match


def zone_label(zone: ZoneName, lang: Lang) -> str:
    """The zone's name in this language as `zone_display` writes it (the code stands in when withheld)."""
    return pf.zone_display(pf.PlaceZone(code=zone.code, name_fr=zone.name_fr, name_ar=zone.name_ar,
                                        name_masked=zone.name_masked, sanitized=False, lot_count=0), lang)


def governorate_label(place: PlaceMatch, lang: Lang) -> str:
    """The governorate's name in this language; the Arabic one for Arabic, the French one otherwise."""
    first, second = (place.name_ar, place.name_fr) if lang == "ar" else (place.name_fr, place.name_ar)
    return first or second or ""


def zone_question(label: str, lang: Lang) -> str:
    """The question a zone button stands for, with the zone's name as `zone_label` wrote it."""
    return ZONE_LOTS_QUESTION[lang].format(zone=label)
