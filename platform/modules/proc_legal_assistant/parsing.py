"""Question parsing by code: target references, article references and the amount (exact Decimal, never float)."""
import re
import unicodedata
from decimal import Decimal
from typing import Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from modules.proc_conversation.contract import is_amount
from modules.proc_legal_assistant.texts import normalise

MAX_DECIMALS = 3  # a millime


class TargetRef(BaseModel):
    model_config = ConfigDict(frozen=True)
    tender: int | None = None
    lot: int | None = None


class Parsed(BaseModel):
    amount: Decimal | None = None
    amount_problem: Literal["amount_ambiguous", "amount_too_precise"] | None = None
    articles: list[str] = Field(default_factory=list)
    targets: list[TargetRef] = Field(default_factory=list)


def _alts(*terms: str) -> str:
    return "|".join(re.escape(normalise(t)) for t in terms)


_NUMBER_WORD = rf"(?:(?:{_alts('n°', 'no.', 'no', 'numéro', 'numero', 'number', 'عدد', 'رقم')})\s*:?\s*)?"
_SUFFIXES = _alts("bis", "ter", "quater", "quinquies", "sexies", "septies", "octies", "nonies", "decies", "مكرر")

_ARTICLE = re.compile(
    rf"(?<!\w)(?:{_alts('article', 'art.', 'art', 'el fasl', 'l fasl', 'lfasl', 'fasl', 'الفصل', 'فصل')})\s*{_NUMBER_WORD}"
    rf"(?P<num>\d{{1,4}}(?:\.\d{{1,3}})*)(?:\s*(?P<suf>{_SUFFIXES})(?!\w))?(?![\d])")
_TENDER = re.compile(
    rf"(?<!\w)(?:{_alts('ao', 'marché', 'el safka', 'safka', 'safqa', 'sa9a', 'sfa9a', 'طلب العروض', 'طلب عروض', 'الصفقة')}"
    rf"|appels? d'offres?|tenders?|calls? for tenders?)\s*{_NUMBER_WORD}"
    r"(?P<t>[1-9]\d{0,3})(?:[./](?P<l>[1-9]\d?)(?!\d))?(?!\d|[/\-]\d|[.,]\d| \d{3}(?!\d))")
_LOT = re.compile(
    rf"(?<!\w)(?:{_alts('lot', '9ist', 'qist', 'القسط', 'قسط')})\s*{_NUMBER_WORD}(?P<l>[1-9]\d{{0,2}})(?!\d)")

_NUMBER = re.compile(
    r"(?<![\d/\-.,])(?:(?<![a-z])|(?<=(?<![a-z])dt)|(?<=(?<![a-z])tnd))(?P<int>\d{1,3}(?: \d{3})+(?!\d)|\d+)(?P<tail>(?:[.,]\d+)*)(?![/\-]\d)")
# a digit beside a Latin letter is a letter of an arabizi word (mta3, 9adeh, 3la) or an ordinal (1er), not a number;
# only a unit glued to the number keeps it one (350k, 350dt, dt350: the lookbehind of `_NUMBER` lets dt and tnd through)
_GLUED_UNIT = re.compile(r"^(?:k|dt|tnd|ttc|dinars?|mille)(?![a-z])")
_MARK_AFTER = re.compile(r"^\s*(?:dt|tnd|dinars?|ttc|د\.ت|دينار|دنانير)(?!\w)")
_MARK_BEFORE = re.compile(r"(?:^|\s)(?:dt|tnd|dinars?|ttc|د\.ت|دينار|دنانير)\s*:?\s*$")
_YEAR = re.compile(r"(?:19|20)\d{2}")
# a number directly followed by a counted noun is a quantity ("50 ordinateurs"), never the amount
_COUNTED = "|".join(normalise(w) for w in (
    r"ordinateurs?(?: portables?)?", r"portables?", "pcs?", r"postes?(?: de travail)?", r"laptops?", r"computers?",
    r"imprimantes?", r"serveurs?", r"ecrans?", r"licences?", r"unites?", r"pieces?", r"exemplaires?", r"units?",
    r"items?", "وحدة", "وحدات", "قطعة", "قطع", "حاسوبا?", "حواسيب", "كمبيوترات?", "كمبيوتر"))
_QUANTITY_NOUN = re.compile(rf"^\s*(?:{_COUNTED})(?!\w)")

# a word right after a number that scales it; Arabic forms are written as `normalise` leaves them
_THOUSANDS = ("mille", "milliers?", "k", "thousands?", "alf", "alef", "alaf", "laf", "الف", "الاف")
_MILLIONS = ("millions?", "malyoun", "malioun", "mlayen", "مليون", "ملايين")
# thousands or millions of dinars depending on who writes: a person decides, never a guess
_UNCLEAR_SCALE = ("mdt", "md", "milliards?", "mil", "مليار", "bn")
_MULTIPLIER_AFTER = re.compile(
    rf"^\s*(?:(?P<thousand>{'|'.join(_THOUSANDS)})|(?P<million>{'|'.join(_MILLIONS)})"
    rf"|(?P<unclear>{'|'.join(_UNCLEAR_SCALE)}))(?!\w)")

_ARABIC_SEPARATORS = str.maketrans({"٫": ",", "٬": " "})


def _ascii_digits(value: str) -> str:
    value = value.translate(_ARABIC_SEPARATORS)
    return "".join(str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c for c in value)


def _to_decimal(integer: str, tail: str, english_amounts: bool = False, unsure: bool = False) -> Decimal | str:
    """The exact value of a number token, or the name of the problem that stops us reading it."""
    whole = integer.replace(" ", "")
    seps = re.findall(r"([.,])(\d+)", tail)
    if not seps:
        return Decimal(whole)
    last_char, last_digits = seps[-1]
    if len(seps) == 1:
        if english_amounts and last_char == ",":
            if len(last_digits) == 3 and " " not in integer and len(whole) <= 3:
                return Decimal(whole + last_digits)
            return "amount_ambiguous"
        if unsure and last_char == "," and len(last_digits) == 3:
            return "amount_ambiguous"  # thousands or millimes: the language does not say
        if len(last_digits) > MAX_DECIMALS:
            return "amount_too_precise"
        if last_char == "." and len(last_digits) == 3:
            return "amount_ambiguous"
        return Decimal(f"{whole}.{last_digits}")
    if (len({c for c, _ in seps}) == 1 and all(len(d) == 3 for _, d in seps)
            and " " not in integer and len(whole) <= 3):
        return Decimal(whole + "".join(d for _, d in seps))  # repeated groups of three digits: thousands
    groups = seps[:-1]
    grouped = (len({c for c, _ in groups}) == 1 and groups[0][0] != last_char
               and all(len(d) == 3 for _, d in groups) and " " not in integer and len(whole) <= 3)
    if not grouped:
        return "amount_ambiguous"
    if len(last_digits) > MAX_DECIMALS:
        return "amount_too_precise"
    return Decimal(whole + "".join(d for _, d in groups) + "." + last_digits)


def _is_number(text: str, m: re.Match[str]) -> bool:
    """False when the digits run into a Latin word (1er, 3la); a Latin letter before them is refused by `_NUMBER`."""
    after = text[m.end():]
    return not ("a" <= after[:1] <= "z" and not _GLUED_UNIT.match(after))


def _scaled(value: Decimal, factor: int) -> Decimal | str:
    """The exact product of a number token and its multiplier word, whole when it comes out whole."""
    product = value * factor
    if product.as_tuple().exponent < -MAX_DECIMALS:  # type: ignore[operator]
        return "amount_too_precise"
    return product.quantize(Decimal(1)) if product == product.to_integral_value() else product.normalize()


def _value(m: re.Match[str], scale: re.Match[str] | None, english_amounts: bool, unsure: bool) -> Decimal | str:
    """The value of a number token, scaled by the word that follows it; an unclear scale is a problem, never x1."""
    value = _to_decimal(m.group("int"), m.group("tail"), english_amounts, unsure)
    if scale is None or isinstance(value, str):
        return value
    if scale.group("unclear") or " " in m.group("int"):  # "350 000 mille": the grouping and the word disagree
        return "amount_ambiguous"
    return _scaled(value, 1_000 if scale.group("thousand") else 1_000_000)


def _amount(text: str, english_amounts: bool = False, unsure: bool = False) -> tuple[Decimal | None, str | None]:
    marked: list[Decimal | str] = []
    plain: list[Decimal | str] = []
    for m in _NUMBER.finditer(text):
        if not _is_number(text, m):
            continue
        scale = _MULTIPLIER_AFTER.match(text[m.end():])
        is_marked = bool(scale or _MARK_AFTER.match(text[m.end():]) or _MARK_BEFORE.search(text[:m.start()]))
        if not is_marked and not m.group("tail") and _YEAR.fullmatch(m.group("int")):
            continue
        if not is_marked and not m.group("tail") and _QUANTITY_NOUN.match(text[m.end():]):
            continue  # a currency mark always wins; an unmarked count of things is a quantity
        (marked if is_marked else plain).append(_value(m, scale, english_amounts, unsure))
    candidates = marked or plain
    if not candidates:
        return None, None
    if len(candidates) > 1:
        return None, "amount_ambiguous"
    only = candidates[0]
    return (None, only) if isinstance(only, str) else (only, None)


def read_amount(text: str, *, english: bool = False) -> tuple[Decimal | None, str | None]:
    """The exact amount a free text states and the problem that stops us reading it, if any.

    Reference digits (tender, lot, article) and counted quantities ("50 ordinateurs") are never amounts."""
    parsed = parse(text, lambda _key: None, english_amounts=english, amounts_unsure=False)
    return parsed.amount, parsed.amount_problem


def read_quantity(text: str) -> int | None:
    """The single counted number of a text ("50 ordinateurs", "٥٠ حاسوب"); None for none or several."""
    plain = _ascii_digits(normalise(text))
    counts = {int(m.group("int").replace(" ", "")) for m in _NUMBER.finditer(plain)
              if not m.group("tail") and _QUANTITY_NOUN.match(plain[m.end():])}
    return counts.pop() if len(counts) == 1 else None


def _targets(tenders: list[TargetRef], lots: list[int]) -> list[TargetRef]:
    refs = list(dict.fromkeys(tenders))
    distinct_tenders = {r.tender for r in refs}
    for lot in dict.fromkeys(lots):
        if len(distinct_tenders) == 1 and len(refs) == 1 and refs[0].lot is None:
            refs[0] = TargetRef(tender=refs[0].tender, lot=lot)
        elif lot not in {r.lot for r in refs}:
            refs.append(TargetRef(lot=lot))
    return list(dict.fromkeys(refs))


def _blank(text: str, matches: list[re.Match[str]]) -> str:
    for m in matches:
        text = text[:m.start()] + " " * (m.end() - m.start()) + text[m.end():]
    return text


def parse(question: str, normalize_article_key: Callable[[str], str | None], *,
          english_amounts: bool = False, amounts_unsure: bool = False) -> Parsed:
    """Target references, article keys and the amount of a question; reference digits are never amounts.

    A tender or lot number that reads as an amount is not a reference: its text stays for the amount reader.
    `english_amounts` (a confidently English question) reads a single ",ddd" as thousands;
    `amounts_unsure` (language not confidently detected) asks about it instead of reading millimes."""
    text = _ascii_digits(normalise(question))
    articles: list[str] = []
    for m in _ARTICLE.finditer(text):
        key = normalize_article_key(" ".join(p for p in ("article", m.group("num"), m.group("suf")) if p))
        if key and key not in articles:
            articles.append(key)
    text = _ARTICLE.sub(lambda m: " " * len(m.group(0)), text)

    tender_matches = [m for m in _TENDER.finditer(text) if not is_amount(question, int(m.group("t")))]
    tenders = [TargetRef(tender=int(m.group("t")), lot=int(m.group("l")) if m.group("l") else None)
               for m in tender_matches]
    text = _blank(text, tender_matches)
    lot_matches = [m for m in _LOT.finditer(text) if not is_amount(question, int(m.group("l")))]
    lots = [int(m.group("l")) for m in lot_matches]
    text = _blank(text, lot_matches)

    amount, problem = _amount(text, english_amounts, amounts_unsure)
    return Parsed(amount=amount, amount_problem=problem,  # type: ignore[arg-type]
                  articles=articles, targets=_targets(tenders, lots))
