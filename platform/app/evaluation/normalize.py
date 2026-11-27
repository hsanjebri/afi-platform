"""Normalisation de texte et comparaison de faits attendus.

`normalize_text` sert à comparer des mots. Les nombres ne passent jamais par elle :
ils sont lus par `numeric_tokens` avant toute suppression de ponctuation.
"""

import re
import unicodedata

_INVISIBLE = re.compile("[؜​-‏‪-‮⁦-⁩﻿]")
_TATWEEL = "ـ"
_MARKS = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭ]")
_FOLD = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ة": "ه",
    }
)
_DIGITS = str.maketrans(
    {chr(0x0660 + i): str(i) for i in range(10)} | {chr(0x06F0 + i): str(i) for i in range(10)}
)
_SEPARATORS = "    ٬,.'"
_GROUP_JOIN = re.compile(rf"(?<=\d)[{re.escape(_SEPARATORS)}](?=\d{{3}}(?!\d))")
_EXTRA_PUNCTUATION = {"،", "؛", "؟"}

_SPACES = " \u00a0\u202f\u2009"
# A run is a maximal stretch of digits linked by separators; a space-like separator links only a group of
# exactly three digits. A run is read whole or not at all, never as a fragment.
_RUN = re.compile(
    rf"(?P<sign>[+\-\u2212])?"
    rf"(?P<run>\d+(?:[.,'\u066b\u066c]\d+|[{_SPACES}]\d{{3}}(?!\d))*)"
)
_RUN_NUMBER = re.compile(
    rf"(?P<int>\d+)(?P<groups>(?:[{re.escape(_SEPARATORS)}]\d{{3}}(?!\d))*)"
    rf"(?:[.,\u066b](?P<dec>\d+))?"
)
_WORD_CHAR = re.compile(r"[A-Za-z0-9_]")


def _fold_basic(s: str) -> str:
    """Steps 1 to 6: NFKC, invisible marks, tatweel, Arabic marks, letter folding, digits."""
    s = unicodedata.normalize("NFKC", s)
    s = _INVISIBLE.sub("", s)
    s = s.replace(_TATWEEL, "")
    s = _MARKS.sub("", s)
    s = s.translate(_FOLD)
    return s.translate(_DIGITS)


def normalize_text(s: str) -> str:
    """Normalise un texte pour comparer des mots (jamais des nombres)."""
    s = _fold_basic(s)
    s = _GROUP_JOIN.sub("", s)
    s = s.casefold()
    s = "".join(
        " " if (unicodedata.category(c)[0] in "PS" or c in _EXTRA_PUNCTUATION) else c for c in s
    )
    return " ".join(s.split())


def _scan_numbers(s: str) -> list[tuple[int, int, str]]:
    """Numbers as (start, end, canonical token).

    A run glued to an ASCII letter or `_` before it gives nothing (`m2`, `x1.5`, `v2.10.3`). A run followed
    by a letter still gives its whole number (`1.5x`, `120dt`). A run that is not one well-formed number
    (`2.10.3`) gives nothing. A hyphen between digits is a separator, never a minus sign.
    """
    found = []
    for m in _RUN.finditer(s):
        start = m.start("run")
        sign = m.group("sign")
        if sign is not None and m.start() > 0 and _WORD_CHAR.match(s[m.start() - 1]):
            sign = None
        if sign is None and start > 0 and _WORD_CHAR.match(s[start - 1]):
            continue
        parsed = _RUN_NUMBER.fullmatch(m.group("run"))
        if parsed is None:
            continue
        token = "-" if sign in ("-", "\u2212") else ""
        token += parsed.group("int") + re.sub(rf"[{re.escape(_SEPARATORS)}]", "", parsed.group("groups"))
        if parsed.group("dec") is not None:
            token += "." + parsed.group("dec")
        found.append((m.start() if sign is not None else start, m.end(), token))
    return found


def numeric_tokens(s: str) -> list[str]:
    """Nombres décimaux signés entiers trouvés dans `s`, sous forme canonique."""
    return [token for _, _, token in _scan_numbers(_fold_basic(s))]


def is_numeric_fact(fact: str) -> bool:
    """Vrai si le fait est exactement un nombre."""
    s = _fold_basic(fact).strip()
    found = _scan_numbers(s)
    return len(found) == 1 and found[0][0] == 0 and found[0][1] == len(s)


def _contains_word_bounded(needle: str, haystack: str) -> bool:
    start = haystack.find(needle)
    while start != -1:
        end = start + len(needle)
        before = haystack[start - 1] if start > 0 else ""
        after = haystack[end] if end < len(haystack) else ""
        if not _is_ascii_alnum(before) and not _is_ascii_alnum(after):
            return True
        start = haystack.find(needle, start + 1)
    return False


def _is_ascii_alnum(c: str) -> bool:
    return c != "" and c.isascii() and c.isalnum()


def fact_present(fact: str, text: str) -> bool:
    """Le fait attendu figure-t-il dans `text` ? Lève ValueError si le fait est vide."""
    if normalize_text(fact) == "":
        raise ValueError("fait attendu vide")
    if is_numeric_fact(fact):
        return numeric_tokens(fact)[0] in numeric_tokens(text)
    return _contains_word_bounded(normalize_text(fact), normalize_text(text))


def facts_exact(required: list[str], answer: str | None) -> bool:
    """Tous les faits requis figurent dans la réponse. Lève ValueError si `required` est vide."""
    if not required:
        raise ValueError("aucun fait requis")
    if answer is None:
        return False
    return all(fact_present(fact, answer) for fact in required)
