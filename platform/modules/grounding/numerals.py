"""Quantity words in a reply: numbers written in words, vague quantifiers, counting articles, measured claims.

Pure functions, no I/O. French and English numbers are whole-word lexicon entries; Arabic and Tunisian numbers are
found by stem (normalise, strip proclitics, strip one ending, match a stem table); Latin-script Arabic (Arabizi) is
found by a second stem table. See `lexicon.py` for the lists.
"""

import unicodedata
from functools import lru_cache
from typing import NamedTuple

from modules.agent.contract import WHITESPACE_OK
from modules.grounding import lexicon

NUMBER_WORD = "number_word"
VAGUE_QUANTITY = "vague_quantity"
COUNT_ARTICLE = "count_article"
MEASURED_CLAIM = "measured_claim"

SEPARATORS = frozenset(WHITESPACE_OK) | {"\t"}

_HARAKAT = {chr(c) for c in range(0x064B, 0x0653)} | {"ٰ", "ـ"}
_ARABIC_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ؤ": "و", "ئ": "ي", "ى": "ي", "ة": "ه"})
_ARABIC_RANGES = ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF))
# Letters of other scripts that look like a Latin letter (after casefolding), folded before any lookup. Cyrillic and
# Greek cover what a reply can be spoofed with; Armenian and a few Latin-script look-alikes are added.
_CONFUSABLES = str.maketrans(
    {
        # Cyrillic
        "а": "a", "в": "b", "г": "r", "е": "e", "ё": "e", "з": "3", "и": "u", "й": "u", "к": "k", "м": "m",
        "н": "h", "о": "o", "п": "n", "р": "p", "с": "c", "т": "t", "у": "y", "ф": "o", "х": "x", "ь": "b",
        "ы": "bi", "ѕ": "s", "і": "i", "ї": "i", "ј": "j", "ӏ": "l", "һ": "h", "ԁ": "d", "ԛ": "q", "ԝ": "w",
        "ɡ": "g", "ѵ": "v", "ү": "y", "ҽ": "e", "ᴦ": "r", "ᴛ": "t", "ᴍ": "m", "ᴏ": "o", "ᴘ": "p", "ᴄ": "c",
        # Greek
        "α": "a", "β": "b", "γ": "y", "ε": "e", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
        "υ": "u", "χ": "x", "η": "n", "μ": "u", "ω": "w", "ς": "s", "σ": "o", "δ": "d", "θ": "o", "π": "n",
        # Armenian
        "ս": "u", "օ": "o", "ո": "n", "ց": "g", "հ": "h", "ա": "u", "ք": "p", "ժ": "d", "զ": "q",
        # Latin-script look-alikes that NFD leaves alone
        "ı": "i", "ɑ": "a", "ø": "o", "ł": "l", "đ": "d", "ɩ": "i", "ʋ": "v", "ʀ": "r", "ɴ": "n", "ᴜ": "u",
        "ɪ": "i", "ʟ": "l", "ᴅ": "d", "ᴇ": "e", "ʜ": "h", "ᴊ": "j", "ᴋ": "k", "ᴡ": "w", "ᴀ": "a", "ʙ": "b",
        "ɢ": "g", "ᴛ": "t", "ꜱ": "s", "ᴢ": "z", "ʏ": "y", "ᴠ": "v",
    }
)
_JOINER_APOSTROPHES = frozenset("'’ʼ‘`´ʹ")
_ELISION_LETTERS = frozenset("cdjlmnst")
_BIDI_CONTROLS = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_RISK_WINDOW = 6
_LANGUAGES = ("fr", "en", "ar", "aeb", "arabizi", "de", "tr")


def _is_separator(ch: str) -> bool:
    return ch in SEPARATORS or unicodedata.category(ch) == "Zs"


def is_arabic_script(word: str) -> bool:
    return any(lo <= ord(ch) <= hi for ch in word for lo, hi in _ARABIC_RANGES)


def normalise_arabic(word: str) -> str:
    """Harakat, tanween, superscript alef and tatweel removed; alef, hamza carriers, alef maqsura and ta marbuta
    folded. A standalone hamza is kept (Tuesday `ثلاثاء` stays distinct from `ثلاثا`)."""
    text = unicodedata.normalize("NFKC", word)  # also folds the Arabic presentation forms
    return "".join(ch for ch in text if ch not in _HARAKAT).translate(_ARABIC_MAP)


def normalise_latin(word: str) -> str:
    """Casefolded, accents removed, look-alike letters of other scripts folded to their Latin letter."""
    decomposed = unicodedata.normalize("NFD", unicodedata.normalize("NFKC", word).casefold())
    bare = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").translate(_CONFUSABLES)
    return unicodedata.normalize("NFC", bare)


def _mixes_scripts(word: str) -> bool:
    """A word that writes Latin letters together with letters of another script: no French or Arabic word does."""
    scripts = {
        unicodedata.name(ch, "?").split()[0]
        for ch in unicodedata.normalize("NFKC", word)
        if unicodedata.category(ch)[0] == "L"
    }
    return "LATIN" in scripts and len(scripts) > 1


def _strip_branches(word: str, prefixes: tuple[str, ...], keep: int) -> set[str]:
    """The word and every form reachable by stripping prefixes repeatedly (every branch kept)."""
    seen = {word}
    todo = [word]
    while todo:
        current = todo.pop()
        for prefix in prefixes:
            if current.startswith(prefix) and len(current) - len(prefix) >= keep:
                rest = current[len(prefix):]
                if rest not in seen:
                    seen.add(rest)
                    todo.append(rest)
    return seen


def _endings(forms: set[str], endings: tuple[str, ...], keep: int) -> set[str]:
    """Each form itself and each form with one ending removed."""
    stems = set(forms)
    for form in forms:
        for ending in endings:
            if form.endswith(ending) and len(form) - len(ending) >= keep:
                stems.add(form[: -len(ending)])
    return stems


@lru_cache(maxsize=None)
def _arabic_candidates(word: str) -> tuple[frozenset[str], frozenset[str]]:
    stripped = _strip_branches(normalise_arabic(word), lexicon.PROCLITICS, 2)
    return frozenset(stripped), frozenset(_endings(stripped, lexicon.ENDINGS, 2))


def arabic_candidates(word: str) -> tuple[set[str], set[str]]:
    """(proclitic-stripped forms, stems): proclitics stripped repeatedly with every branch kept, then at most one
    ending removed. Both sets contain the unstripped forms."""
    stripped, stems = _arabic_candidates(word)
    return set(stripped), set(stems)


@lru_cache(maxsize=None)
def _arabizi_candidates(word: str) -> tuple[frozenset[str], frozenset[str]]:
    stripped = _strip_branches(normalise_latin(word), lexicon.ARABIZI_PREFIXES, 3)
    return frozenset(stripped), frozenset(_endings(stripped, lexicon.ARABIZI_ENDINGS, 3))


def arabizi_candidates(word: str) -> tuple[set[str], set[str]]:
    """Same pair for a Latin-script word: prefixes `wel bel fel el w b l f`, endings `een ine in at a`."""
    stripped, stems = _arabizi_candidates(word)
    return set(stripped), set(stems)


def _dual_forms() -> frozenset[str]:
    forms: set[str] = set()
    for noun in lexicon.COUNTED_NOUNS:
        if not is_arabic_script(noun):
            continue
        forms.update((noun + "ان", noun + "ين"))
        if noun.endswith("ه"):
            forms.update((noun[:-1] + "تان", noun[:-1] + "تين"))
    return frozenset(forms)


DUAL_FORMS = _dual_forms()


def _allow_forms(word: str) -> frozenset[str]:
    """Forms an allow-list prefix is checked against: the same stripping, except the proclitic `س`, which would
    turn `ستمائة` (six hundred) into `تمائة`, an allow-listed prefix."""
    return frozenset(_strip_branches(normalise_arabic(word), tuple(p for p in lexicon.PROCLITICS if p != "س"), 2))


def _stem_match(
    stripped: frozenset[str], stems: frozenset[str], table: tuple[lexicon.Stem, ...], allow_forms: frozenset[str]
) -> bool:
    everything = stripped | stems
    for entry in table:
        if entry.mode == "exact":
            if entry.stem in stems:
                return True
        elif any(entry.stem in candidate for candidate in everything):
            if not any(candidate.startswith(prefix) for candidate in allow_forms for prefix in entry.allow):
                return True
    return False


@lru_cache(maxsize=None)
def _arabic_number(word: str) -> bool:
    stripped, stems = _arabic_candidates(word)
    return bool(stripped & DUAL_FORMS) or _stem_match(stripped, stems, lexicon.ARABIC_STEMS, _allow_forms(word))


@lru_cache(maxsize=None)
def _arabizi_number(word: str) -> bool:
    stripped, stems = _arabizi_candidates(word)
    return _stem_match(stripped, stems, lexicon.ARABIZI_STEMS, stripped)


def is_number_word(word: str, language: str | None = None) -> bool:
    """Is this single word a number written in words (a quantity word)?

    `language` is one of `fr`, `en`, `ar`, `aeb` (Arabic and Tunisian are the same stem check), `arabizi`, `de`,
    `tr`, or None for any shared language. A Latin word is looked up in the French and English lists and in the
    Arabizi stems; German and Turkish words are read only when their language is named, because `ein` and `on`
    are ordinary French and English words. An Arabic-script word goes through the Arabic stemmer (including the
    duals of counted nouns)."""
    if language is not None and language not in _LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    if is_arabic_script(word):
        return language in (None, "ar", "aeb") and _arabic_number(word)
    key = normalise_latin(word)
    if language in (None, "fr") and key in lexicon.NUMBER_WORDS_FR:
        return True
    if language in (None, "en") and key in lexicon.NUMBER_WORDS_EN:
        return True
    if language == "de" and key in lexicon.NUMBER_WORDS_DE:
        return True
    if language == "tr" and key in lexicon.NUMBER_WORDS_TR:
        return True
    return language in (None, "arabizi") and _arabizi_number(key)


class _Info(NamedTuple):
    key: str  # normalised form used for bigrams
    arabic: bool
    article: bool
    number: bool
    vague: bool
    counted_quantifier: bool
    counted_noun: bool
    unit: bool
    sign: bool
    adjacent: bool
    measured: bool
    mixed: bool
    confirm: bool
    risk: bool
    adjacent_ar: bool
    article_en: bool
    en_count: bool
    en_only_count: bool
    en_modifier: bool
    en_adjacent: bool


def _lookup_forms(word: str) -> frozenset[str]:
    if is_arabic_script(word):
        stripped, stems = _arabic_candidates(word)
        return stripped | stems
    return frozenset({normalise_latin(word)})


@lru_cache(maxsize=None)
def _info(word: str) -> _Info:
    arabic = is_arabic_script(word)
    forms = _lookup_forms(word)
    key = normalise_arabic(word) if arabic else normalise_latin(word)
    folded = unicodedata.normalize("NFKC", word).casefold().translate(_CONFUSABLES)  # accents kept: « à » is not `a`
    return _Info(
        key=key,
        arabic=arabic,
        article=not arabic and folded in lexicon.COUNT_ARTICLES,
        number=is_number_word(word),
        vague=bool(forms & lexicon.VAGUE_QUANTIFIERS),
        counted_quantifier=bool(forms & lexicon.COUNTED_QUANTIFIERS),
        counted_noun=bool(forms & lexicon.COUNTED_NOUNS),
        unit=bool(forms & lexicon.UNIT_WORDS),
        sign=bool(forms & lexicon.SIGN_WORDS),
        adjacent=bool(forms & lexicon.COUNT_ADJACENT),
        measured=bool(forms & lexicon.MEASURED_WORDS),
        mixed=_mixes_scripts(word),
        confirm=bool(forms & lexicon.CONFIRMED_WORDS),
        risk=bool(forms & lexicon.RISK_WORDS),
        adjacent_ar=bool(forms & lexicon.COUNT_ADJACENT_AR),
        article_en=not arabic and folded in lexicon.COUNT_ARTICLES_EN,
        en_count=bool(forms & lexicon.EN_COUNT_WORDS),
        en_only_count=bool(forms & lexicon.EN_ONLY_COUNT_WORDS),
        en_modifier=bool(forms & lexicon.EN_MODIFIERS),
        en_adjacent=bool(forms & lexicon.EN_COUNT_ADJACENT),
    )


def is_unit_word(word: str) -> bool:
    return _info(word).unit


def is_sign_word(word: str) -> bool:
    return _info(word).sign


def split_words(text: str) -> list[tuple[str, int, int]]:
    """Maximal runs of Unicode letters and marks, as (word, start, end). Hyphen, apostrophe and every other
    character split words."""
    text = unicodedata.normalize("NFC", text)
    words: list[tuple[str, int, int]] = []
    start = None
    for index, ch in enumerate(text):
        if unicodedata.category(ch)[0] in "LM":
            if start is None:
                start = index
        elif start is not None:
            words.append((text[start:index], start, index))
            start = None
    if start is not None:
        words.append((text[start:], start, len(text)))
    return words


def _neighbours(text: str, words: list[tuple[str, int, int]], index: int, count: int) -> list[int]:
    """Indexes of the next `count` words reachable across separators only."""
    reached: list[int] = []
    current = index
    while len(reached) < count and current + 1 < len(words):
        gap = text[words[current][2]:words[current + 1][1]]
        if not all(_is_separator(ch) for ch in gap):
            break
        current += 1
        reached.append(current)
    return reached


def _previous(text: str, words: list[tuple[str, int, int]], index: int) -> list[int]:
    """The previous word's index when only separators lie between it and this word."""
    if index == 0:
        return []
    gap = text[words[index - 1][2]:words[index][1]]
    return [index - 1] if all(_is_separator(ch) for ch in gap) else []


def _is_joiner(ch: str) -> bool:
    if ch in _BIDI_CONTROLS:
        return False
    category = unicodedata.category(ch)
    return ch in _JOINER_APOSTROPHES or ch in "_·" or category in ("Pd", "Cf")


def _joined_forms(text: str, words: list[tuple[str, int, int]]) -> list[str]:
    """Every run of two or more consecutive words that only hyphens, apostrophes, zero-width characters or a dot
    between single letters separate, joined into one word (`tr-ois` gives `trois`, `t.r.o.i.s` too). The
    elision `t'rois` is not joined (`d'eux` is ordinary French)."""
    joined: list[str] = []
    run: list[str] = []
    for i, (word, start, _) in enumerate(words):
        gap = text[words[i - 1][2]:start] if i else ""
        if i and gap and _gap_joins(gap, words[i - 1][0], word):
            run.append(word)
        else:
            _flush(run, joined)
            run = [word]
    _flush(run, joined)
    return joined


def _gap_joins(gap: str, left: str, right: str) -> bool:
    if gap == ".":
        return len(left) == 1 or len(right) == 1
    if not all(_is_joiner(ch) or ch == "." for ch in gap):
        return False
    if len(left) == 1 and len(right) > 1 and left.casefold() in _ELISION_LETTERS and all(ch in _JOINER_APOSTROPHES for ch in gap):
        return False
    return True


def _flush(run: list[str], joined: list[str]) -> None:
    for size in range(2, len(run) + 1):
        for first in range(len(run) - size + 1):
            joined.append("".join(run[first:first + size]))


def _window_hit(first: _Info, second: _Info) -> bool:
    """« a long week », « a risky lot »: an English count word two words after `a`. A word that is also a French
    count word (lot, point, session) counts only when the word between is no French quantity word, so
    « Il y a plusieurs lots » keeps its French verdict."""
    if second.en_only_count:
        return True
    return second.en_count and not (first.number or first.vague or first.adjacent or first.counted_quantifier)


def word_problems(segment: str, language: str | None = None) -> list[str]:
    """Problem kinds found in the words of a text segment: `number_word`, `vague_quantity`, `count_article`,
    `measured_claim`; sorted, unique. Neighbours are taken across separators only.

    `language` scopes the number-word check: German and Turkish words are read for `de`/`tr` only, and every
    other check stays shared. None keeps the historical French, English, Arabic and Arabizi verdicts."""
    if language is not None and language not in _LANGUAGES:
        raise ValueError(f"unknown language {language!r}")
    text = unicodedata.normalize("NFC", segment)
    words = split_words(text)
    infos = [_info(word) for word, _, _ in words]
    problems: set[str] = set()
    for i, info in enumerate(infos):
        after = _neighbours(text, words, i, 2)
        if info.number or (language in ("de", "tr") and is_number_word(words[i][0], language)):
            problems.add(NUMBER_WORD)
        if after and f"{info.key} {infos[after[0]].key}" in lexicon.NUMBER_BIGRAMS:
            problems.add(NUMBER_WORD)
        if info.vague:
            problems.add(VAGUE_QUANTITY)
        if after and f"{info.key} {infos[after[0]].key}" in lexicon.VAGUE_BIGRAMS:
            problems.add(VAGUE_QUANTITY)
        if info.counted_quantifier and any(infos[j].counted_noun for j in after):
            problems.add(VAGUE_QUANTITY)
        if info.article:
            right = infos[after[0]] if after else None
            left = infos[i - 1] if i > 0 and i - 1 in _previous(text, words, i) else None
            if any(infos[j].counted_noun or infos[j].unit for j in after) or any(
                n is not None and n.adjacent for n in (left, right)
            ):
                problems.add(COUNT_ARTICLE)
        if info.article_en:
            # English: the next word, the word after a modifier (« a whole week »), an English-only count word two
            # words on (« a long week »), or an adjacent word
            first = infos[after[0]] if after else None
            second = infos[after[1]] if len(after) > 1 else None
            left = infos[i - 1] if i > 0 and i - 1 in _previous(text, words, i) else None
            if (
                (first is not None and first.en_count)
                or (first is not None and first.en_modifier and second is not None and second.en_count)
                or (second is not None and first is not None and _window_hit(first, second))
                or any(n is not None and n.en_adjacent for n in (left, first))
            ):
                problems.add(COUNT_ARTICLE)
        if info.measured:
            problems.add(MEASURED_CLAIM)
        if info.confirm and any(
            infos[j].risk for j in range(max(0, i - _RISK_WINDOW), min(len(infos), i + _RISK_WINDOW + 1))
        ):
            problems.add(MEASURED_CLAIM)
        if info.mixed:
            problems.add(NUMBER_WORD)
        if info.adjacent_ar:
            nearby = [infos[j] for j in after] + [infos[j] for j in _previous(text, words, i)]
            if any(n.counted_noun or n.unit or n.number for n in nearby):
                problems.add(COUNT_ARTICLE)
    for joined in _joined_forms(text, words):
        info = _info(joined)
        if info.number or (language in ("de", "tr") and is_number_word(joined, language)):
            problems.add(NUMBER_WORD)
        if info.vague:
            problems.add(VAGUE_QUANTITY)
        if info.measured:
            problems.add(MEASURED_CLAIM)
    return sorted(problems)
