"""dalila_conversation match: typed text read for the governorate and zone buttons it names, exactly.

A name matches only by equality of normal forms, wherever it sits in the sentence (a run of consecutive words).
Tier 1 is the equality with an offered button label (any language); tier 2, consulted only for a slot tier 1 left
empty, is the equality with a published learned synonym of an offered button. Arabizi digits (3, 7, 9 inside a Latin
word) and the Arabic article and proclitics are folded; nothing else is re-spelled. No fuzzy matching and no model:
one match, none, or the candidates of an ambiguity. `read_slots` also reads the area of the sentence once the place
words are removed from it.
"""
import logging
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from modules.dalila_conversation import parse
from modules.dalila_conversation.contract import ChoiceOption, LANGUAGES
from modules.dalila_learning import contract as learning
from modules.dalila_learning.contract import ConceptRef

log = logging.getLogger("dalila_conversation")

ARABIZI_DIGITS = {"3": "a", "7": "h", "9": "k"}
ARABIC_PREFIXES = ("وال", "بال", "فال", "كال", "لل", "ال")
ARABIC_LETTER_PREFIXES = ("و", "ب", "ل", "ف")
ARTICLE = "ال"
MIN_ARABIC_LETTERS = 3
TATWEEL = "ـ"
SEPARATOR = " | "


@dataclass(frozen=True)
class Token:
    word: str                    # normal form
    start: int                   # span in the original text
    end: int


def _ascii_digits(text: str) -> str:
    return "".join(str(unicodedata.digit(c)) if unicodedata.category(c) == "Nd" else c for c in text)


def _is_word_char(char: str) -> bool:
    return char.isalnum() or unicodedata.category(char).startswith("M") or char == TATWEEL


def tokens_of(text: str) -> list[Token]:
    """The word tokens of a text with their spans; a token whose normal form is empty is dropped."""
    tokens: list[Token] = []
    start: int | None = None
    for index, char in enumerate(text + " "):
        if index < len(text) and _is_word_char(char):
            if start is None:
                start = index
            continue
        if start is not None:
            word = _ascii_digits(learning.normalize_term(text[start:index]))
            if word:
                tokens.append(Token(word=word, start=start, end=index))
            start = None
    return tokens


def _is_arabic(word: str) -> bool:
    return any("؀" <= char <= "ۿ" for char in word)


def _is_latin_with_letter(word: str) -> bool:
    return any(char.isalpha() for char in word) and not _is_arabic(word)


def _canonical(word: str) -> str:
    """A label word: a leading article is dropped when at least three letters remain."""
    if _is_arabic(word) and word.startswith(ARTICLE) and len(word) - len(ARTICLE) >= MIN_ARABIC_LETTERS:
        return word[len(ARTICLE):]
    return word


def _variants(word: str) -> frozenset[str]:
    """The forms a typed word may take when compared with a canonical label word."""
    forms = {word}
    if _is_latin_with_letter(word):
        forms.add("".join(ARABIZI_DIGITS.get(char, char) for char in word))
    if _is_arabic(word):
        for prefix in (*ARABIC_PREFIXES, *ARABIC_LETTER_PREFIXES):
            if word.startswith(prefix) and len(word) - len(prefix) >= MIN_ARABIC_LETTERS:
                forms.add(word[len(prefix):])
    return frozenset(forms)


@dataclass(frozen=True)
class PlaceMatch:
    option: ChoiceOption | None = None
    candidates: tuple[ChoiceOption, ...] = ()
    used: frozenset[int] = frozenset()       # token indexes of every run of `option` (or of all candidates)


def _learnable(offered: Sequence[ChoiceOption]) -> list[ChoiceOption]:
    """The offered buttons that name a governorate or a zone; lots, `zone:any` and restart are never matched."""
    return [option for option in offered if ConceptRef.from_choice_key(option.key) is not None]


def _published(synonyms: Callable[[], Mapping[str, ConceptRef]]) -> Mapping[str, ConceptRef]:
    try:
        return synonyms()
    except Exception as exc:
        log.warning("learned synonyms unavailable: %s", type(exc).__name__)
        return {}


def _label_runs(options: Sequence[ChoiceOption], tokens: Sequence[Token], variants: Sequence[frozenset[str]],
                used: frozenset[int]) -> dict[str, set[tuple[int, int]]]:
    """Tier 1: per option key, the runs (first index, length) equal to one of its labels."""
    hits: dict[str, set[tuple[int, int]]] = {}
    for option in options:
        for language in LANGUAGES:
            words = [_canonical(token.word) for token in tokens_of(option.labels[language])]
            size = len(words)
            if not size:
                continue
            for first in range(len(tokens) - size + 1):
                span = range(first, first + size)
                if any(index in used for index in span):
                    continue
                if all(words[k] in variants[first + k] for k in range(size)):
                    hits.setdefault(option.key, set()).add((first, size))
    return hits


def _synonym_runs(options: Sequence[ChoiceOption], tokens: Sequence[Token], synonyms: Mapping[str, ConceptRef],
                  used: frozenset[int]) -> dict[str, set[tuple[int, int]]]:
    """Tier 2: per offered option key, the runs whose words joined by one space are a published synonym."""
    keys = {option.key for option in options}
    hits: dict[str, set[tuple[int, int]]] = {}
    for first in range(len(tokens)):
        for size in range(1, learning.MAX_TERM_WORDS + 1):
            if first + size > len(tokens):
                break
            if any(index in used for index in range(first, first + size)):
                break
            concept = synonyms.get(" ".join(token.word for token in tokens[first:first + size]))
            if concept is not None and concept.key in keys:
                hits.setdefault(concept.key, set()).add((first, size))
    return hits


def _inside(run: tuple[int, int], other: tuple[int, int]) -> bool:
    """`run` lies strictly inside `other` (a shorter run within it)."""
    return other[0] <= run[0] and run[0] + run[1] <= other[0] + other[1] and run[1] < other[1]


def match_place(tokens: Sequence[Token], offered: Sequence[ChoiceOption],
                synonyms: Mapping[str, ConceptRef], *, used: frozenset[int] = frozenset()) -> PlaceMatch:
    """The offered button the tokens name, none, or the candidates when several answer (never a guess)."""
    options = _learnable(offered)
    if not options or not tokens:
        return PlaceMatch()
    variants = [_variants(token.word) for token in tokens]
    hits = _label_runs(options, tokens, variants, used) or _synonym_runs(options, tokens, synonyms, used)
    if not hits:
        return PlaceMatch()
    kept = [key for key, runs in hits.items()
            if not all(any(_inside(run, other) for okey, oruns in hits.items() if okey != key for other in oruns)
                       for run in runs)]
    chosen = tuple(option for option in options if option.key in kept)
    indexes = frozenset(index for option in chosen for first, size in hits[option.key]
                        for index in range(first, first + size))
    if len(chosen) == 1:
        return PlaceMatch(option=chosen[0], used=indexes)
    return PlaceMatch(candidates=chosen, used=indexes)


@dataclass(frozen=True)
class SlotReading:
    governorate: ChoiceOption | None = None
    zone: ChoiceOption | None = None
    area: int | None = None
    area_unclear: bool = False
    ambiguous: tuple[ChoiceOption, ...] = ()

    @property
    def found(self) -> bool:
        return (self.governorate is not None or self.zone is not None or self.area is not None
                or bool(self.ambiguous))


def read_slots(text: str, *, step: Literal["governorate", "zone"], offered: Sequence[ChoiceOption],
               zones_of: Callable[[int], Sequence[ChoiceOption]],
               synonyms: Callable[[], Mapping[str, ConceptRef]]) -> SlotReading:
    """The governorate, zone and area a typed sentence names at the governorate or zone step."""
    tokens = tokens_of(text)
    published = _published(synonyms)
    governorate: ChoiceOption | None = None
    zone: ChoiceOption | None = None
    ambiguous: tuple[ChoiceOption, ...] = ()
    used: frozenset[int] = frozenset()
    first = match_place(tokens, offered, published)
    used |= first.used
    if step == "governorate":
        governorate, ambiguous = first.option, first.candidates
        if governorate is not None and governorate.value is not None:
            try:
                zones = list(zones_of(governorate.value))
            except Exception as exc:
                log.warning("zones unavailable: %s", type(exc).__name__)
                zones = []
            second = match_place(tokens, zones, published, used=used)
            zone, used = second.option, used | second.used
            ambiguous = second.candidates
    else:
        zone, ambiguous = first.option, first.candidates
    area_text = text
    for index in sorted(used, reverse=True):
        token = tokens[index]
        area_text = area_text[:token.start] + SEPARATOR + area_text[token.end:]
    place = governorate is not None or zone is not None or bool(ambiguous)
    area = parse.find_area(area_text, allow_uncued=place)
    return SlotReading(governorate=governorate, zone=zone, area=area if isinstance(area, int) else None,
                       area_unclear=area == parse.UNCLEAR, ambiguous=ambiguous)
