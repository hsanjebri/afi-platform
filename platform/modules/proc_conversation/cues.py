"""Number classification and cue lexicon, read by code before any routing. Pure: no I/O, no model.

Every number run of a question is classified exactly once, in this order: percent, amount, article, tender, lot, days,
bare. Only the tender, lot, days and article runs are references. No value of a percent, amount or bare run leaves
`read_cues`: only `has_percent`, `has_amount` and `has_bare` do. A percent (« 40 % », « 40,5 % », « 40 ٪ »,
« 40 pour cent », « 40 بالمائة ») is its own class: never an amount, never an unclear bare number (#159). A digit attached to letters is a letter, never a number (`9asdi`, `la2`), except
when the letters after the digits are exactly one unit word (`5000dt`, `20j`).
"""
import re
import unicodedata
from dataclasses import dataclass, field

from modules.proc_conversation.contract import Cues
from modules.proc_legal.contract import normalize_article_key

_PROCLITICS = "ولبف"
_LETTER = r"[^\W\d_]"
_NOT_ALNUM_BEFORE = r"(?<![^\W_])"
_NOT_LETTER_BEFORE = rf"(?<!{_LETTER})"
_NOT_ALNUM_AFTER = r"(?![^\W_])"


def fold(text: str) -> str:
    """Case folded, accents, Arabic diacritics and tatweel removed, every decimal digit mapped to ASCII."""
    out = []
    for ch in unicodedata.normalize("NFKD", text):
        if ch == "ـ" or unicodedata.category(ch) == "Mn":
            continue
        if ch in "’‘ʼ`´":
            ch = "'"
        elif ch == "٫":
            ch = "."
        elif ch == "٬":
            ch = ","
        elif unicodedata.category(ch) == "Nd":
            ch = str(unicodedata.decimal(ch))
        out.append(ch)
    return "".join(out).casefold()


def _is_arabic(ch: str) -> bool:
    return "؀" <= ch <= "ۿ"


def _phrase(entry: str) -> str:
    """The regex of one lexicon phrase on folded text: token boundaries, Arabic proclitics, flexible spaces."""
    folded = fold(entry)
    body = r"\s+".join(re.escape(part).replace(r"\-", r"[-\s]") for part in folded.split())
    if _is_arabic(folded[0]):
        return rf"{_NOT_LETTER_BEFORE}[{_PROCLITICS}]?{body}{_NOT_ALNUM_AFTER}"
    return rf"{_NOT_ALNUM_BEFORE}{body}{_NOT_ALNUM_AFTER}"


def _any(entries: tuple[str, ...]) -> re.Pattern:
    return re.compile("|".join(f"(?:{_phrase(entry)})" for entry in entries))


# --- lexicon (synonyms may be added, none removed) ---------------------------------------------------------------

_SAME_BEFORE_ARTICLE = r"(?!\s+(?:l'article|article|art|الفصل|المادة|el\s+fasl|fasl)(?![^\W_]))"
TENDER_ANAPHORA = re.compile("|".join((_any((
    "ce même marché", "même marché", "ce marché", "cet appel d'offres", "cet ao", "ce lot", "celui-ci", "celui-là",
    "the same tender", "same tender", "this tender", "that tender", "this call for tenders", "this lot", "that lot",
    "نفس الصفقة", "الصفقة نفسها", "هذه الصفقة", "هذا الطلب",
    "هاذي الصفقة", "الصفقة هاذي", "هاك الصفقة",
    "nafs el sa9a", "nafs el safka", "nafs essafka", "nafs el safqa", "hedhi el safka", "el safka hedhi",
)).pattern, f"(?:{_phrase('le même')}{_SAME_BEFORE_ARTICLE})")))  # « le même article » is article anaphora only
ARTICLE_ANAPHORA = _any((
    "cet article", "ce même article", "le même article", "le même art", "le même fasl",
    "this article", "that article", "the same article",
    "هذا الفصل", "نفس الفصل", "الفصل نفسه",
    "nafs el fasl", "hedha el fasl",
))
_CORRECTION_START = re.compile(
    rf"^[\W_]*(?:(?:non|pardon|la2|sorry){_NOT_ALNUM_AFTER}|no{_NOT_ALNUM_AFTER}(?!\.?\s*\d)|(?:la|le)\s*(?:[,.;:!?،]|$)|لا(?![^\W\d_]))"
)
_CORRECTION_ANYWHERE = _any((
    "je voulais dire", "je parlais de", "plutôt", "pas celui-là",
    "قصدي", "أقصد", "كنت أقصد", "بل", "9asdi", "n9sod",
    "i meant", "i mean", "i was talking about", "not that one", "rather",
))
_CONTINUATION_START = re.compile(
    rf"^[\W_]*(?:(?:et|w|aussi|ensuite|ou\s+bien|and|also|then|what\s+about|how\s+about){_NOT_ALNUM_AFTER}"
    r"|و(?:\s|[,.;:!?،]|$)"
    rf"|و(?=(?:بالنسبة|ماذا|ما|فيما|نفس|هذه)(?!{_LETTER})))"
)
_LANGUAGES = (
    ("ar", ("en arabe", "بالعربية", "بالعربي", "bel 3arbi", "bil 3arbi")),
    ("fr", ("en français", "en francais", "بالفرنسية", "بالفرنساوي", "bel fransi", "bel francais")),
    ("aeb", ("en tunisien", "بالتونسي", "bel tounsi")),
    ("en", ("in english", "en anglais", "بالإنجليزية", "بالانجليزية", "bel anglais", "bel ingliz")),
)
_LANGUAGE_PATTERNS = tuple((lang, _any(entries)) for lang, entries in _LANGUAGES)

# --- format-request lexicon (#156): short | detailed | table --------------------------------------------------
# A single question may carry more than one keyword; the last match (by position) wins.
# "standard" acts as a reset: it clears the sticky format (overrides short/detailed/table).
_FORMATS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("short", (
        "résume", "resumé", "en bref", "en résumé", "en un mot", "en une phrase",
        "brièvement", "brievement", "synthèse courte", "synthese courte", "résumé court", "resume court",
        "version courte", "short", "briefly", "in brief", "in a nutshell", "summarize", "summarise",
        "باختصار", "b'ikhtisar", "bikhtisar", "bakhtisar", "الخلاصة فقط",
        "fi kalima", "fi kelmeten",
    )),
    ("detailed", (
        "en détail", "en detail", "détaillé", "detaille",
        "plus de détails", "plus de detail", "avec détails", "avec detail", "version détaillée", "version detaillee",
        "detailed", "in detail", "more details",
        "بالتفصيل", "بتفصيل", "بالتفاصيل", "فصّل", "b'tefsil", "btefsil", "bel tefsil", "fessel",
    )),
    ("table", (
        "tableau", "sous forme de tableau", "en tableau", "sous forme d'un tableau",
        "tableau récapitulatif", "en tableau récapitulatif",
        "as a table", "in a table", "a table", "in table form", "tabular", "table format",
        "في جدول", "في شكل جدول", "بشكل جدول", "على شكل جدول", "صيغة جدول", "جدول يلخص",
        "fi jadwal", "b jadwal", "fi shakl jadwal",
    )),
    ("standard", (
        "format normal", "retour au format normal", "format standard", "format habituel",
        "format par défaut", "format par defaut", "sans tableau", "sans format",
        "normal format", "standard format", "default format", "back to normal",
        "الصيغة العادية", "الصيغة الاعتيادية", "بدون جدول", "بدون تنسيق",
        "swiya normal", "format normal", "b swiya normal", "format 3adi",
    )),
)
_FORMAT_PATTERNS = tuple((fmt, _any(entries)) for fmt, entries in _FORMATS)

_NUMBER_WORD = r"(?:n\s?°|no\.?|numero|number|رقم|عدد)"
_ARTICLE_KEYWORD = (
    rf"(?:{_NOT_ALNUM_BEFORE}(?:l'article|article|art\.?|el\s+fasl|l\s+fasl|fasl)"
    rf"|{_NOT_LETTER_BEFORE}[{_PROCLITICS}]?(?:الفصل|للفصل|فصل|المادة|مادة))"
)
_TENDER_KEYWORD = (
    rf"(?:{_NOT_ALNUM_BEFORE}(?:marche|ao|appels?\s+d'offres?|safka|safqa|sa9a|sfa9a|tenders?|calls?\s+for\s+tenders?)"
    rf"|{_NOT_LETTER_BEFORE}[{_PROCLITICS}]?(?:الصفقة|للصفقة|صفقة|طلب\s+العروض|طلب\s+عروض))"
)
_LOT_KEYWORD = (
    rf"(?:{_NOT_ALNUM_BEFORE}(?:lot|9ist|qist)|{_NOT_LETTER_BEFORE}[{_PROCLITICS}]?(?:القسط|للقسط|قسط))"
)


def _before(keyword: str) -> re.Pattern:
    return re.compile(rf"{keyword}(?:\s*{_NUMBER_WORD})?\s*$")


_ARTICLE_BEFORE = _before(_ARTICLE_KEYWORD)
_TENDER_BEFORE = _before(_TENDER_KEYWORD)
_LOT_BEFORE = _before(_LOT_KEYWORD)

_ARTICLE_SUFFIX = re.compile(
    rf"^\s*(bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies|مكرر){_NOT_ALNUM_AFTER}"
)
_AMOUNT_WORDS = (r"dt|tnd|dinars?|د\.ت|د|دينار|دنانير|الف|الاف|مليون|ملايين|mille|millions?|md|mdt|k|alf|malyoun|"
                 r"ttc|ht|thousands?|"
                 r"euros?|dollars?|usd|eur|hors\s+taxes?|hors\s+tva|toutes\s+taxes|"
                 r"(?:بال|لل|وال|ال|[وبل])?(?:دينار|دنانير|د\.ت)|din\w*|dn\w*|دن\w*|دين\w*|tdn|dnr|d\.t|d\s?t|mil|alef|alaf|laf|milliers?|آلاف")
_CURRENCY_SIGN = "[€$£]"
_PERCENT_AFTER = re.compile(rf"^\s*(?:%|٪|per\s?cents?{_NOT_ALNUM_AFTER}|percents?{_NOT_ALNUM_AFTER}|pct{_NOT_ALNUM_AFTER}|pour\s?cents?{_NOT_ALNUM_AFTER}|pourcents?{_NOT_ALNUM_AFTER}|"
                            rf"(?:[بف]ال|في\s+ال)(?:ماية|مية|مايه|ميه){_NOT_ALNUM_AFTER})")  # folded: the hamza of مائة/مئة is dropped
# up to two filler tokens may sit between a number and its currency word; a comma, "et", "and", "و" or ";" is not one
_FILLER_WORDS = (r"tunisian|tunisiens?|tunisiennes?|تونسي|تونسية|التونسي|التونسية|in|en|of|de|بال")
_FILLER = rf"(?:[()\[\]]|d'|(?:{_FILLER_WORDS}){_NOT_ALNUM_AFTER})"
_FILLER_BEFORE = rf"(?:[()\[\]]|{_NOT_ALNUM_BEFORE}d'|{_NOT_ALNUM_BEFORE}(?:{_FILLER_WORDS}){_NOT_ALNUM_AFTER})"
_AMOUNT_AFTER = re.compile(
    rf"^\s*(?:{_FILLER}\s*){{0,2}}(?P<w>{_CURRENCY_SIGN}|(?:{_AMOUNT_WORDS}){_NOT_ALNUM_AFTER})")
_AMOUNT_BEFORE = re.compile(
    rf"(?P<w>{_CURRENCY_SIGN}|{_NOT_ALNUM_BEFORE}(?:{_AMOUNT_WORDS}))(?:\s*{_FILLER_BEFORE}){{0,2}}\s*$")
_DAYS_AFTER = re.compile(rf"^\s*(?:jours?|(?:calendar\s+|working\s+|business\s+)?days?|j|يوما?|ايام|nhar|iyem|ayam){_NOT_ALNUM_AFTER}")
_UNITS = frozenset({"dt", "tnd", "k", "md", "mdt", "j", "د"})
_LOT_SLASH = re.compile(r"^/(\d{1,2})(?![\d/])")
_DOTTED_LOT = re.compile(r"(\d{1,4})\.(\d{1,2})")
_DOTTED_ARTICLE = re.compile(r"\d{1,4}(?:\.\d{1,2}){1,3}")
_RUN = re.compile(r"(?P<int>\d+(?:[ .,]\d{3}(?!\d))*)(?P<dec>[.,]\d+)?")
_LETTERS = re.compile(f"{_LETTER}+")


@dataclass
class _Run:
    kind: str  # percent | amount | article | tender | lot | days | bare
    values: frozenset[int]
    value: int = 0
    tender: int | None = None
    lot: int | None = None
    article: str | None = None
    reference_amount: bool = False


@dataclass
class _Scan:
    runs: list[_Run] = field(default_factory=list)
    claimed: set[int] = field(default_factory=set)  # starts of amount words already used by an earlier run


def _prefixed_amount(text: str, start: int, end: int) -> bool:
    """`بـ5000 دينار`: the attached Arabic preposition ب does not make the digits a letter when a currency follows."""
    return text[start - 1] == "ب" and (start < 2 or not text[start - 2].isalpha()) and bool(_AMOUNT_AFTER.match(text[end:]))


def _runs(text: str) -> list[_Run]:
    scan = _Scan()
    skip_until = -1
    for match in _RUN.finditer(text):
        start, end = match.span()
        if start < skip_until:
            continue
        if start > 0 and text[start - 1].isalpha() and not _prefixed_amount(text, start, end):
            continue
        attached = _LETTERS.match(text, end)
        if attached and attached.group() not in _UNITS:
            continue
        integer = match.group("int")
        digits = re.sub(r"\D", "", integer)
        everything = re.sub(r"\D", "", match.group())
        values = frozenset({int(digits), int(everything)})
        grouped = integer != digits
        decimal = match.group("dec") is not None
        plain = not grouped and not decimal
        before, after = text[:start], text[end:]

        if _PERCENT_AFTER.match(after):
            scan.runs.append(_Run("percent", values))
            continue
        amount_after = _AMOUNT_AFTER.match(after)
        amount_before = _AMOUNT_BEFORE.search(before)
        if amount_before and amount_before.start("w") in scan.claimed:
            amount_before = None
        if amount_after:
            scan.claimed.add(end + amount_after.start("w"))
        if amount_after or amount_before:
            scan.runs.append(_Run("amount", values, reference_amount=_after_reference_keyword(before)))
            continue
        run = _classify(match.group(), before, after, plain, values, int(digits))
        if run.kind == "tender" and run.lot is None:
            slash = _LOT_SLASH.match(after)
            if slash and 1 <= int(slash.group(1)) <= 99:
                run.lot = int(slash.group(1))
                skip_until = end + slash.end()
                run.values = values | {int(slash.group(1))}
        scan.runs.append(run)
    return scan.runs


def _after_reference_keyword(before: str) -> bool:
    return bool(_TENDER_BEFORE.search(before) or _LOT_BEFORE.search(before))


def _classify(whole: str, before: str, after: str, plain: bool, values: frozenset[int], value: int) -> _Run:
    if not plain:
        dotted = _DOTTED_LOT.fullmatch(whole)
        if dotted and _TENDER_BEFORE.search(before) and 1 <= int(dotted.group(1)) <= 9999 and \
                1 <= int(dotted.group(2)) <= 99:
            return _Run("tender", values | {int(dotted.group(2))}, tender=int(dotted.group(1)),
                        lot=int(dotted.group(2)))
        if _DOTTED_ARTICLE.fullmatch(whole) and _ARTICLE_BEFORE.search(before):
            return _Run("article", values, article=normalize_article_key(whole))
        return _Run("amount", values, reference_amount=_after_reference_keyword(before))
    if _ARTICLE_BEFORE.search(before):
        suffix = _ARTICLE_SUFFIX.match(after)
        key = normalize_article_key(f"{whole} {suffix.group(1)}" if suffix else whole)
        return _Run("article", values, article=key)
    if _TENDER_BEFORE.search(before) and 1 <= value <= 9999:
        return _Run("tender", values, tender=value)
    if _LOT_BEFORE.search(before) and 1 <= value <= 99:
        return _Run("lot", values, lot=value)
    if value <= 3650 and _DAYS_AFTER.match(after):
        return _Run("days", values, value=value)
    return _Run("bare", values)


def _fold_runs(question: str) -> list[_Run]:
    return _runs(fold(question))


def read_cues(question: str) -> Cues:
    text = fold(question)
    runs = _runs(text)
    tenders: list[int] = []
    lots: list[int] = []
    days: list[int] = []
    articles: list[str] = []
    for run in runs:
        if run.tender is not None and run.tender not in tenders:
            tenders.append(run.tender)
        if run.lot is not None and run.lot not in lots:
            lots.append(run.lot)
        if run.kind == "days":
            if run.value not in days:
                days.append(run.value)
        if run.kind == "article" and run.article and run.article not in articles:
            articles.append(run.article)
    lot = lots[0] if len(lots) == 1 and len(tenders) < 2 else None
    language = None
    best = -1
    for lang, pattern in _LANGUAGE_PATTERNS:
        for found in pattern.finditer(text):
            if found.start() > best:
                best, language = found.start(), lang
    fmt: str | None = None
    fmt_best = -1
    for fmt_name, pattern in _FORMAT_PATTERNS:
        for found in pattern.finditer(text):
            if found.start() > fmt_best:
                fmt_best, fmt = found.start(), fmt_name
    return Cues(
        tender_anaphora=bool(TENDER_ANAPHORA.search(text)),
        article_anaphora=bool(ARTICLE_ANAPHORA.search(text)),
        correction=bool(_CORRECTION_START.search(text) or _CORRECTION_ANYWHERE.search(text)),
        continuation=bool(_CONTINUATION_START.search(text)),
        tenders=tuple(tenders),
        lot=lot,
        lot_only=lot is not None and not tenders,
        days=tuple(days),
        articles=tuple(articles),
        has_percent=any(run.kind == "percent" for run in runs),
        has_amount=any(run.kind == "amount" for run in runs),
        has_bare=any(run.kind == "bare" for run in runs),
        reference_amount=any(run.reference_amount for run in runs),
        language=language,
        format=fmt,
    )


def mentions(question: str, value: int) -> bool:
    """True when some number run of the question, whatever its class, equals `value`."""
    return any(value in run.values for run in _fold_runs(question))


def is_amount(question: str, value: int) -> bool:
    """True when a run of that value in the question is classified as an amount."""
    return any(run.kind == "amount" and value in run.values for run in _fold_runs(question))
