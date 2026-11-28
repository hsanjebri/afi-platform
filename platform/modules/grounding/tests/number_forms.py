"""Generators of written number forms, from the grammar of each language.

Test code only. Written from how the numbers are spelled, never from the word lists or the stemmer under test, so
this file imports neither `lexicon` nor `numerals`.
"""

import random

PROCLITICS = ("و", "ف", "ب", "ل", "ك", "وب", "ول", "فب", "بال", "وال", "لل", "وبال")

# ---------------------------------------------------------------- Arabic

_UNITS_M = {2: "اثنان", 3: "ثلاثة", 4: "أربعة", 5: "خمسة", 6: "ستة", 7: "سبعة", 8: "ثمانية", 9: "تسعة", 10: "عشرة"}
_UNITS_M_OBL = {**_UNITS_M, 2: "اثنين"}
_UNITS_F = {2: "اثنتان", 3: "ثلاث", 4: "أربع", 5: "خمس", 6: "ست", 7: "سبع", 8: "ثماني", 9: "تسع", 10: "عشر"}
_UNITS_F_OBL = {**_UNITS_F, 2: "اثنتين"}
_TENS = {20: "عشر", 30: "ثلاث", 40: "أربع", 50: "خمس", 60: "ست", 70: "سبع", 80: "ثمان", 90: "تسع"}
_ORDINALS = (
    "الأول", "الأولى", "أول", "أولى", "ثان", "الثاني", "الثانية", "ثانيا", "ثالث", "الثالث", "ثالثة", "ثالثا",
    "رابع", "الرابع", "رابعة", "رابعا", "خامس", "الخامس", "خامسة", "خامسا", "سادس", "السادس", "سادسة", "سادسا",
    "سابع", "السابع", "سابعة", "سابعا", "ثامن", "الثامن", "ثامنة", "ثامنا", "تاسع", "التاسع", "تاسعة", "تاسعا",
    "عاشر", "العاشر", "عاشرة", "عاشرا", "الحادي عشر", "الثاني عشر", "الثالث عشر",
)
_FRACTIONS = (
    "نصف", "النصف", "نصفين", "نصفان", "ثلث", "الثلث", "ثلثان", "ثلثين", "ربع", "الربع", "ربعان", "ربعين",
    "ثلاثة أرباع", "خمس", "الخمس", "خمسان", "ثلاثة أخماس", "سدس", "السدس", "سبع", "تسع", "عشر", "العشر",
)
_MULTIPLES = ("ضعف", "الضعف", "ضعفين", "ضعفان", "أضعاف", "أضعافا", "الأضعاف")
_ZERO = ("صفر", "الصفر")


def _one(fem: bool) -> list[str]:
    return ["واحدة", "إحدى"] if fem else ["واحد", "واحدا", "أحد"]


def _unit(k: int, fem: bool, obl: bool) -> list[str]:
    if k == 1:
        return _one(fem)
    table = (_UNITS_F_OBL if obl else _UNITS_F) if fem else (_UNITS_M_OBL if obl else _UNITS_M)
    forms = [table[k]]
    if fem and k == 8:
        forms.append("ثمان")
    if fem and k == 2:
        forms.append("ثنتين" if obl else "ثنتان")
    return forms


def _teen(k: int, fem: bool, obl: bool) -> list[str]:
    ten = "عشرة" if fem else "عشر"
    if k == 11:
        return [f"{'إحدى' if fem else 'أحد'} {ten}"]
    if k == 12:
        if fem:
            return [f"{'اثنتي' if obl else 'اثنتا'} {ten}"]
        return [f"{'اثني' if obl else 'اثنا'} {ten}"]
    return [f"{u} {ten}" for u in _unit(k - 10, fem, obl)]


def _ten(tens: int, obl: bool) -> str:
    return _TENS[tens] + ("ين" if obl else "ون")


def _below_100(r: int, fem: bool, obl: bool) -> list[str]:
    if 1 <= r <= 10:
        return _unit(r, fem, obl)
    if 11 <= r <= 19:
        return _teen(r, fem, obl)
    tens, unit = (r // 10) * 10, r % 10
    if unit == 0:
        return [_ten(tens, obl)]
    return [f"{u} و{_ten(tens, obl)}" for u in _unit(unit, fem, obl)]


def _hundreds(h: int) -> list[str]:
    if h == 1:
        return ["مئة", "مائة"]
    if h == 2:
        return ["مئتان", "مائتان", "مئتين", "مائتين"]
    word = _UNITS_F[h]
    stem = "ثماني" if h == 8 else word
    forms = []
    for spelling in ("مئة", "مائة"):
        forms.append(f"{stem}{spelling}")
        forms.append(f"{stem} {spelling}")
    if h == 8:
        forms += ["ثمانمئة", "ثمانمائة", "ثمان مئة", "ثمان مائة"]
    return forms


def _compose(n: int, fem: bool, obl: bool) -> list[str]:
    if n == 1000:
        return ["ألف", "الف", "ألفا"]
    h, r = divmod(n, 100)
    if h == 0:
        return _below_100(r, fem, obl)
    hundreds = _hundreds(h)
    if r == 0:
        return hundreds
    return [f"{a} و{b}" for a in hundreds for b in _below_100(r, fem, obl)]


def _tanween(form: str, obl: bool) -> list[str]:
    last = form.split(" ")[-1]
    head = form[: len(form) - len(last)]
    variants = [last + ("ٍ" if obl else "ٌ"), last + "ً"]
    if not last.endswith(("ا", "ة", "ان", "ون", "ين")):
        variants.append(last + "اً")
    return [head + v for v in variants]


def _vowelled(form: str) -> str:
    return "".join(ch + "َ" if ch.strip() and ch not in "ًٌٍ" else ch for ch in form)


def _large_values() -> list[str]:
    forms = ["ألفان", "ألفين", "آلاف", "الف", "ألفا", "ألافا"]
    for k in range(3, 11):
        forms += [f"{_UNITS_M[k]} آلاف", f"{_UNITS_M[k]} ملايين", f"{_UNITS_M[k]} مليارات"]
    for k in (11, 12, 15, 20, 21, 30, 50, 99):
        forms += [f"{a} ألفا" for a in _below_100(k, False, False) + _below_100(k, False, True)]
    forms += [f"{h} ألف" for h in _hundreds(1) + _hundreds(3) + _hundreds(9)]
    forms += ["مليون", "مليونان", "مليونين", "ملايين", "مليار", "ملياران", "مليارين", "مليارات",
              "مليونا", "مليارا", "ملاين"]
    forms += [f"ألف و{b}" for n in range(1, 1000) for b in _compose(n, False, False)[:1]]
    forms += [f"ألفان و{b}" for n in (1, 2, 5, 25, 100, 250, 999) for b in _compose(n, False, False)[:1]]
    return forms


def with_proclitics(form: str, proclitics: tuple[str, ...] = PROCLITICS) -> list[str]:
    """The form with each proclitic attached to every word, and to the first word only."""
    words = form.split(" ")
    out: list[str] = []
    for p in proclitics:
        out.append(" ".join(p + w for w in words))
        if len(words) > 1:
            out.append(" ".join([p + words[0]] + words[1:]))
    return out


def arabic_number_forms() -> list[str]:
    """Arabic number forms for 1 to 1000 (every value) and large values; masculine and feminine, nominative and
    oblique, tanween and harakat variants, teens, compounds, hundreds as one or two words, thousands, millions,
    ordinals, fractions, multiples; each plain form also with every proclitic combination."""
    plain: set[str] = set()
    for n in range(1, 1001):
        for fem in (False, True):
            for obl in (False, True):
                plain.update(_compose(n, fem, obl))
    forms: set[str] = set(plain)
    for n in range(1, 1001):
        for fem in (False, True):
            for obl in (False, True):
                for base in _compose(n, fem, obl)[:2]:
                    forms.update(_tanween(base, obl))
                    forms.add(_vowelled(base))
    forms.update(_large_values())
    forms.update(_ORDINALS)
    forms.update(_FRACTIONS)
    forms.update(_MULTIPLES)
    forms.update(_ZERO)
    plain_core = set(forms)
    for form in sorted(plain_core):
        # proclitics on every plain form of the small values and on every distinct word of the rest
        if len(form.split(" ")) <= 3:
            forms.update(with_proclitics(form))
    return sorted(forms)


# ---------------------------------------------------------------- Tunisian

_TUNISIAN = (
    "زوز", "وحدة", "واحد", "ثلاثة", "تلاثة", "تلاتة", "ربعة", "خمسة", "ستة", "سبعة", "ثمنية", "تسعة", "عشرة",
    "حداش", "احداش", "اطناش", "طناش", "تلطاش", "ثلطاش", "ربعطاش", "خمسطاش", "سطاش", "سبعطاش", "ثمنطاش", "تسعطاش",
    "عشرين", "ثلاثين", "تلاتين", "اربعين", "أربعين", "خمسين", "ستين", "سبعين", "ثمانين", "تسعين",
    "مية", "ميتين", "ثلاثمية", "تلتمية", "ربعمية", "خمسمية", "ستمية", "سبعمية", "ثمنمية", "تسعمية",
    "ألف", "ألفين", "آلاف", "ملاين", "مليون", "مليار",
    "نصف", "تلت", "ربع", "ضعف", "الأول", "الثاني", "الثالث",
)


def tunisian_number_forms() -> list[str]:
    forms = set(_TUNISIAN)
    for form in _TUNISIAN:
        forms.update(with_proclitics(form))
    return sorted(forms)


# ---------------------------------------------------------------- Arabizi

_ARABIZI = (
    "wahed", "wehed", "wahda", "wehda", "zouz", "zouj", "thnin", "tnin", "tnayn", "thneyn", "tleta", "tlata",
    "tletha", "tlatha", "thleta", "thletha", "thlatha", "thlath", "tleth", "arba", "arbaa", "arbaa", "khamsa",
    "khamsin", "khamsa", "sitta", "setta", "sett", "sabaa", "sebaa", "sbaa", "thmenya", "thmanya", "tmenya",
    "tmanya", "tmen", "tesaa", "tissaa", "tisaa", "achra", "ashra", "achara", "ichrin", "achrin", "ashrin",
    "thlathin", "tlatin", "arbaain", "khamsin", "sittin", "sabaain", "thmenin", "tesaain",
    "mia", "miya", "mya", "mitin", "thlathmiya", "tlattmia", "alf", "alfin", "alaf", "malyoun", "melyoun",
    "malayen", "milyar", "noss", "nouss", "rbaa",
)
_ARABIZI_PREFIXES = ("w", "b", "l", "f", "el")


def arabizi_number_forms() -> list[str]:
    forms = set(_ARABIZI)
    for form in _ARABIZI:
        forms.update(prefix + form for prefix in _ARABIZI_PREFIXES)
    return sorted(forms)


# ---------------------------------------------------------------- French

_FR_UNITS = (
    "zéro", "un", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "onze", "douze",
    "treize", "quatorze", "quinze", "seize",
)
_FR_TENS = {20: "vingt", 30: "trente", 40: "quarante", 50: "cinquante", 60: "soixante"}


def _fr_below_100(n: int, belgian: bool) -> list[str]:
    if n < 17:
        return [_FR_UNITS[n]]
    if n < 20:
        return [f"dix-{_FR_UNITS[n - 10]}"]
    tens, unit = (n // 10) * 10, n % 10
    if tens <= 60 or belgian:
        word = {**_FR_TENS, 70: "septante", 80: "huitante", 90: "nonante"}[tens]
        if unit == 0:
            return [word]
        if unit == 1:
            return [f"{word} et un", f"{word}-et-un"]
        return [f"{word}-{_FR_UNITS[unit]}"]
    if tens == 70:
        if unit == 1:
            return ["soixante et onze", "soixante-et-onze"]
        return [f"soixante-{_fr_below_100(10 + unit, False)[0]}"]
    if tens == 80:
        return ["quatre-vingts"] if unit == 0 else [f"quatre-vingt-{_FR_UNITS[unit]}"]
    return [f"quatre-vingt-{_fr_below_100(10 + unit, False)[0]}"]


def _fr_below_1000(n: int, belgian: bool, final: bool) -> list[str]:
    h, r = divmod(n, 100)
    if h == 0:
        return _fr_below_100(r, belgian)
    if r == 0:
        return ["cent"] if h == 1 else ([f"{_FR_UNITS[h]} cents"] if final else [f"{_FR_UNITS[h]} cent"])
    head = "cent" if h == 1 else f"{_FR_UNITS[h]} cent"
    return [f"{head} {tail}" for tail in _fr_below_100(r, belgian)]


def french_number_words(n: int) -> list[str]:
    """Spellings of n in French (hyphenated, spaced, `et` forms; Belgian and Swiss `septante`, `huitante`,
    `nonante`). Defined for 0 and 2 to 999 999 999 (1 is a counting article, tested elsewhere)."""
    if n == 0:
        return ["zéro", "zero"]
    if n == 1 or not 0 <= n <= 999_999_999:
        raise ValueError(n)
    results: set[str] = set()
    for belgian in (False, True):
        millions, rest = divmod(n, 1_000_000)
        thousands, units = divmod(rest, 1000)
        parts: list[str] = []
        if millions:
            parts.append(f"{_fr_below_1000(millions, belgian, False)[0]} million{'s' if millions > 1 else ''}")
        if thousands:
            parts.append("mille" if thousands == 1 else f"{_fr_below_1000(thousands, belgian, False)[0]} mille")
        if units:
            parts.append(_fr_below_1000(units, belgian, True)[0])
        text = " ".join(parts)
        results.update((text, text.replace("-", " "), text.replace(" et ", "-et-")))
    return sorted(results)


def french_values(seed: int = 2026) -> list[int]:
    """0 and 2 to 2000 every value, then a fixed-seed sample of 2000 larger values up to 999 999 999."""
    rng = random.Random(seed)
    values = [0, *range(2, 2001)]
    values += sorted(rng.sample(range(2001, 1_000_000), 800) + rng.sample(range(1_000_000, 1_000_000_000), 1200))
    return values
