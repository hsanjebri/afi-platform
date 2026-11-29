"""The 24 governorates in French and Arabic, and how lot text and question words resolve to one. Pure, no model."""
from modules.insights.ask_text import term
from modules.insights.contract import GovernorateRef

# Public geography. The names are copied from modules/dalila_tools/config/governorates.yaml, which stays the
# evidence (status to_confirm); insights cannot import the dalila module.
GOVERNORATES: tuple[GovernorateRef, ...] = (
    GovernorateRef(code=1, fr="Tunis", ar="تونس"),
    GovernorateRef(code=2, fr="Ariana", ar="أريانة"),
    GovernorateRef(code=3, fr="Ben Arous", ar="بن عروس"),
    GovernorateRef(code=4, fr="Manouba", ar="منوبة"),
    GovernorateRef(code=5, fr="Béja", ar="باجة"),
    GovernorateRef(code=6, fr="Bizerte", ar="بنزرت"),
    GovernorateRef(code=7, fr="Gabès", ar="قابس"),
    GovernorateRef(code=8, fr="Gafsa", ar="قفصة"),
    GovernorateRef(code=9, fr="Jendouba", ar="جندوبة"),
    GovernorateRef(code=10, fr="Kairouan", ar="القيروان"),
    GovernorateRef(code=11, fr="Kasserine", ar="القصرين"),
    GovernorateRef(code=12, fr="Kébili", ar="قبلي"),
    GovernorateRef(code=13, fr="Le Kef", ar="الكاف"),
    GovernorateRef(code=14, fr="Mahdia", ar="المهدية"),
    GovernorateRef(code=15, fr="Médenine", ar="مدنين"),
    GovernorateRef(code=16, fr="Monastir", ar="المنستير"),
    GovernorateRef(code=17, fr="Nabeul", ar="نابل"),
    GovernorateRef(code=18, fr="Sidi Bouzid", ar="سيدي بوزيد"),
    GovernorateRef(code=19, fr="Siliana", ar="سليانة"),
    GovernorateRef(code=20, fr="Sfax", ar="صفاقس"),
    GovernorateRef(code=21, fr="Sousse", ar="سوسة"),
    GovernorateRef(code=22, fr="Tataouine", ar="تطاوين"),
    GovernorateRef(code=23, fr="Tozeur", ar="توزر"),
    GovernorateRef(code=24, fr="Zaghouan", ar="زغوان"),
)

# Spelling variants; the official names above are always terms too. Accents and ال are folded by `term`.
ALIASES: dict[int, tuple[str, ...]] = {
    3: ("Benarous", "بنعروس"),
    4: ("La Manouba", "منوبه", "المنوبة"),
    5: ("Beja", "باجه", "الباجة"),
    7: ("Gabes", "القابس"),
    12: ("Kebili", "Kébili", "القبلي"),
    13: ("Kef", "El Kef", "Le Kef", "كاف"),
    15: ("Medenine", "المدنين"),
    18: ("Sidi Bou Zid", "سيدي بوزيد"),
    20: ("الصفاقس",),
    21: ("السوسة",),
    23: ("التوزر",),
}

# (French zone name, Arabic zone value). Empty until AFI confirms its zone names (to_confirm).
ZONE_ALIASES: tuple[tuple[str, str], ...] = ()

_LEADING_WORDS: tuple[tuple[str, ...], ...] = (("ولايه",), ("gouvernorat", "de"))
_BY_CODE = {g.code: g for g in GOVERNORATES}


def by_code(code: int) -> GovernorateRef:
    return _BY_CODE[code]


def _entries() -> list[tuple[tuple[str, ...], int]]:
    seen: dict[tuple[str, ...], int] = {}
    for g in GOVERNORATES:
        for name in (g.fr, g.ar, *ALIASES.get(g.code, ())):
            seen.setdefault(term(name), g.code)
    return sorted(seen.items(), key=lambda e: (-len(e[0]), -sum(map(len, e[0])), e[0]))


_TERMS = _entries()
_LOOKUP = dict(_TERMS)


def governorate_terms() -> list[tuple[tuple[str, ...], int]]:
    """(folded tokens, code) of every name and alias, longest first."""
    return list(_TERMS)


def resolve_governorate(value: str | None) -> int | None:
    """The code of a lot's governorate text: exact match after folding and dropping a leading `ولاية` / `gouvernorat de`."""
    if not value:
        return None
    words = term(value)
    for lead in _LEADING_WORDS:
        if words[: len(lead)] == lead:
            words = words[len(lead):]
            break
    return _LOOKUP.get(words) if words else None
