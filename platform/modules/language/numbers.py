"""Number words to digits (#220): speech engines often write a spoken number as words ("deux mille", "ألفين").

Code only, never a model. A run of number words (French, written Arabic, derja), with the connectors "et" and "و"
between them, is replaced by its digits; everything else is left as it was. Whole numbers only, up to the millions.
A lone "un", "une", "واحد", "واحدة" or "وحدة" is an article or an adjective far more often than a figure ("un
terrain"), so it is left as a word.

The value is built the usual way: units, teens and tens add up; "cent" / "مية" multiplies what precedes it by 100;
"mille" / "ألف" / "آلاف" closes a group of thousands, "million" / "مليون" a group of millions. Arabic duals carry
their own count ("ألفين" is 2000, "ميتين" 200), and the hundreds have compound forms ("خمسمية" is 500).
"""
import re
import unicodedata

_FR_SMALL = {
    "zero": 0, "zéro": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
    "huit": 8, "neuf": 9, "dix": 10, "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15,
    "seize": 16, "vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60,
}
_FR_HUNDRED = {"cent", "cents"}
_FR_THOUSAND = {"mille", "milles", "mil"}
_FR_MILLION = {"million", "millions"}

# Arabic, after folding (alef forms to ا, taa marbuta to ه, alef maqsura to ي, no harakat)
_AR_SMALL = {
    "صفر": 0, "واحد": 1, "واحده": 1, "وحده": 1, "اثنين": 2, "اثنان": 2, "اثنتين": 2, "زوز": 2, "زوج": 2,
    "ثلاثه": 3, "ثلاث": 3, "تلاته": 3, "تلاث": 3, "اربعه": 4, "اربع": 4, "خمسه": 5, "خمس": 5, "سته": 6, "ست": 6,
    "سبعه": 7, "سبع": 7, "ثمانيه": 8, "ثماني": 8, "ثمان": 8, "ثمنيه": 8, "تمنيه": 8, "تسعه": 9, "تسع": 9,
    "عشره": 10, "عشر": 10, "عشرين": 20, "عشرون": 20, "ثلاثين": 30, "ثلاثون": 30, "تلاثين": 30, "اربعين": 40,
    "اربعون": 40, "خمسين": 50, "خمسون": 50, "ستين": 60, "ستون": 60, "سبعين": 70, "سبعون": 70, "ثمانين": 80,
    "ثمانون": 80, "تمنين": 80, "تسعين": 90, "تسعون": 90,
    "احدعش": 11, "حداش": 11, "اطناش": 12, "اثنعش": 12, "ثلطاش": 13, "تلطاش": 13, "اربعطاش": 14, "خمسطاش": 15,
    "سطاش": 16, "سبعطاش": 17, "ثمنطاش": 18, "تمنطاش": 18, "تسعطاش": 19,
}
_AR_HUNDRED = {"ميه", "مائه", "مئه", "مايه", "مية"}
_AR_HUNDRED_COUNTED = {"ميتين": 200, "مائتين": 200, "مئتين": 200, "مائتان": 200, "مئتان": 200}
_AR_HUNDREDS = {f"{stem}{h}": n * 100 for stem, n in (
    ("ثلاث", 3), ("تلاث", 3), ("اربع", 4), ("خمس", 5), ("ست", 6), ("سبع", 7), ("ثمان", 8), ("ثمن", 8), ("تمن", 8),
    ("تسع", 9)) for h in ("ميه", "مائه", "مئه", "مايه")}
_AR_THOUSAND = {"الف", "الاف", "آلاف"}
_AR_THOUSAND_COUNTED = {"الفين": 2000, "الفان": 2000}
_AR_MILLION = {"مليون", "ملايين"}
_AR_MILLION_COUNTED = {"مليونين": 2_000_000}

_CONNECTORS = {"et", "و"}
_LONE_ARTICLES = {"un", "une", "واحد", "واحده", "وحده"}
_TOKEN = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)


def _fold(word: str) -> str:
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", word) if not unicodedata.combining(ch)) \
        if not re.search(r"[؀-ۿ]", word) else re.sub(r"[ً-ٰٟـ]", "", word)
    plain = plain.lower()
    return re.sub("[أإآٱ]", "ا", plain).replace("ة", "ه").replace("ى", "ي")


def _kind(word: str) -> tuple[str, int] | None:
    """What a word is in a number: ("add", n), ("hundred", 0|n), ("thousand", 0|n), ("million", 0|n), None."""
    if word.isdigit() and word.isascii():
        return "add", int(word)
    w = _fold(word)
    if w in _FR_SMALL:
        return "add", _FR_SMALL[w]
    if w in _AR_SMALL:
        return "add", _AR_SMALL[w]
    if w in _FR_HUNDRED or w in _AR_HUNDRED:
        return "hundred", 0
    if w in _AR_HUNDRED_COUNTED:
        return "add", _AR_HUNDRED_COUNTED[w]
    if w in _AR_HUNDREDS:
        return "add", _AR_HUNDREDS[w]
    if w in _FR_THOUSAND or w in _AR_THOUSAND:
        return "thousand", 0
    if w in _AR_THOUSAND_COUNTED:
        return "thousand", _AR_THOUSAND_COUNTED[w]
    if w in _FR_MILLION or w in _AR_MILLION:
        return "million", 0
    if w in _AR_MILLION_COUNTED:
        return "million", _AR_MILLION_COUNTED[w]
    return None


def _value(words: list[str]) -> int:
    total = millions = 0
    current = 0
    for word in words:
        kind, n = _kind(word)  # type: ignore[misc]
        if kind == "add":
            # « quatre-vingt » is 4 × 20
            current = current - 4 + 80 if n == 20 and current % 100 == 4 and _fold(word).startswith("vingt") else current + n
        elif kind == "hundred":
            current = (current or 1) * 100
        elif kind == "thousand":
            total += n if n else (current or 1) * 1000
            current = 0
        elif kind == "million":
            millions += n if n else (current or 1) * 1_000_000
            current = 0
    return millions + total + current


def _split_proclitic(word: str) -> list[str]:
    """« وخمسمية » is « و » then « خمسمية »: the conjunction glued to a number word."""
    if word.startswith("و") and len(word) > 2 and _kind(word[1:]) is not None and _kind(word) is None:
        return ["و", " ", word[1:]]
    return [word]


def number_words_to_digits(text: str) -> str:
    """The text with each run of number words written in digits; the rest unchanged."""
    pieces: list[tuple[str, bool]] = []  # (text, is_number_word_or_connector)
    position = 0
    for match in _TOKEN.finditer(text):
        if match.start() > position:
            pieces.append((text[position:match.start()], False))
        for part in _split_proclitic(match.group(0)):
            is_number = _kind(part) is not None or _fold(part) in _CONNECTORS
            pieces.append((part, is_number))
        position = match.end()
    if position < len(text):
        pieces.append((text[position:], False))

    out: list[str] = []
    i = 0
    while i < len(pieces):
        piece, is_number = pieces[i]
        if not is_number or _fold(piece) in _CONNECTORS:
            out.append(piece)
            i += 1
            continue
        # a run: number words, joined by spaces, hyphens or a connector between two number words
        run = [piece]
        j = i + 1
        while j < len(pieces):
            gap, gap_is_number = pieces[j]
            if gap_is_number and _fold(gap) not in _CONNECTORS:
                run.append(gap)
                j += 1
                continue
            if not gap_is_number and gap.strip(" - ") == "" and j + 1 < len(pieces) and pieces[j + 1][1]:
                j += 1  # a space or hyphen between two number words
                continue
            if gap_is_number and j + 1 < len(pieces):  # a connector: only when a number word follows it
                k = j + 1
                if not pieces[k][1] and pieces[k][0].strip() == "" and k + 1 < len(pieces):
                    k += 1
                if pieces[k][1] and _fold(pieces[k][0]) not in _CONNECTORS:
                    j = k
                    continue
            break
        if len(run) == 1 and _fold(run[0]) in _LONE_ARTICLES:
            out.append(piece)
            i += 1
            continue
        if all(word.isdigit() for word in run):
            out.append("".join(text for text, _ in pieces[i:j]))  # digits only (« 5 000 »): kept as written
        else:
            out.append(str(_value(run)))
        i = j
    return "".join(out)
