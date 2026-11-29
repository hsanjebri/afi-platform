"""The question sequence: read one answer with the item's own reader, then name the next missing item.
Everything here is code (lexicons and regular expressions); no model reads an answer."""
import re
import unicodedata
from datetime import date
from decimal import Decimal
from typing import Literal

from modules.proc_legal_assistant.contract import Nature, detect_it, detect_nature, read_amount, read_quantity
from modules.proc_preparation.models import (
    ORDER, SKIPPABLE, Choice, Missing, PreparationInput, PreparationQuestion, Problem,
)
from modules.proc_preparation.texts import nature_name, t

NATURES: tuple[Nature, ...] = ("supplies", "works", "services", "studies")
NEEDS_IT_MARKER = frozenset({"supplies", "studies"})

_DIACRITICS = re.compile("[\u064B-\u065F\u0670\u0640]")


def _plain(value: str) -> str:
    """Lower case, accents and Arabic diacritics removed, Arabic digits turned into Latin ones."""
    value = unicodedata.normalize("NFD", value.lower())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = _DIACRITICS.sub("", value)
    value = re.sub("[أإآٱ]", "ا", value)
    value = "".join(str(unicodedata.decimal(c)) if unicodedata.category(c) == "Nd" else c for c in value)
    value = re.sub("[’‘ʼ`´]", "'", value)
    return re.sub(r"\s+", " ", value).strip(" .!?؟،,;")


_SKIP = {"je ne sais pas", "sais pas", "jsp", "inconnu", "pas encore", "passer", "ne sais pas", "i don't know",
         "i do not know", "dont know", "don't know", "skip", "unknown", "لا اعرف", "لا ادري", "ما نعرفش", "مانعرفش",
         "معرفش", "ما نعرف", "مانعرف"}
_YES = {"oui", "o", "yes", "y", "ok", "d'accord", "نعم", "ايه", "اي", "ايوا", "eey", "ee", "ih"}
_NO = {"non", "n", "no", "nop", "لا", "لا لا", "لأ", "la"}
_MAGNITUDE = re.compile(r"(?<!\w)(?:millions?|milliards?|mille|million|billion|k|m|مليون|ملايين|مليار|الف)(?!\w)")
_LOTS = re.compile(r"(?<!\w)(\d{1,3})\s*(?:lots?|اقساط|قسط)(?!\w)")
_ONE_LOT = re.compile(r"(?<!\w)(?:un seul lot|lot unique|single lot|one lot|قسط واحد)(?!\w)")
_DATE = re.compile(r"(?<!\d)(?:(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})|(?P<d2>\d{1,2})[/.\-](?P<m2>\d{1,2})[/.\-](?P<y2>\d{4}))(?!\d)")


def is_skip(answer: str) -> bool:
    return _plain(answer) in _SKIP


def read_yes_no(answer: str) -> bool | None:
    word = _plain(answer)
    if word in _YES:
        return True
    if word in _NO:
        return False
    return None


def read_it_marker(answer: str) -> bool | None:
    return read_yes_no(answer) if read_yes_no(answer) is not None else detect_it(answer)


def read_nature(answer: str, *, english: bool = False) -> Nature | None:
    word = _plain(answer)
    if word in NATURES:
        return word  # type: ignore[return-value]
    return detect_nature(answer, english=english)


def read_date(answer: str) -> date | None:
    """ISO, dd/mm/yyyy, dd-mm-yyyy or dd.mm.yyyy, Latin or Arabic digits; an impossible date reads as None."""
    found = _DATE.search(_plain(answer))
    if not found:
        return None
    g = found.groupdict()
    year, month, day = (g["y"], g["m"], g["d"]) if g["y"] else (g["y2"], g["m2"], g["d2"])
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def read_quantity_lots(answer: str) -> tuple[int | None, int | None]:
    """(quantity, lots) from one answer: « 50 ordinateurs en 2 lots », « 2 lots », « 50 »."""
    text = _plain(answer)
    lots = None
    found = _LOTS.search(text)
    if found:
        lots = int(found.group(1))
        text = (text[:found.start()] + " " + text[found.end():]).strip()
    elif _ONE_LOT.search(text):
        lots = 1
        text = _ONE_LOT.sub(" ", text).strip()
    quantity = None
    if len(re.findall(r"\d+", text)) > 1:
        text = ""  # two numbers: which one is the quantity is not guessed
    if text:
        alone = re.fullmatch(r"\d{1,7}", text)
        quantity = int(alone.group()) if alone else read_quantity(text)
    if quantity is not None and not 1 <= quantity <= 1_000_000:
        quantity = None
    if lots is not None and not 1 <= lots <= 100:
        lots = None
    return quantity, lots


def read_money(answer: str, *, english: bool = False) -> tuple[Decimal | None, Problem | None]:
    """The amount of an answer, exact. A magnitude word (« 1,5 million ») is refused: it is never guessed."""
    if _MAGNITUDE.search(_plain(answer)):
        return None, "unreadable"
    amount, problem = read_amount(answer, english=english)
    if problem:
        return None, problem
    if amount is None:
        return None, "unreadable"
    if amount <= 0:
        return None, "amount_not_positive"
    return amount, None


def category_needs_marker(nature: Nature | None) -> bool:
    return nature in NEEDS_IT_MARKER


def is_set(state: PreparationInput, item: Missing) -> bool:
    return {
        "nature": state.nature is not None,
        "it_marker": state.it is not None or not category_needs_marker(state.nature),
        "amount": state.estimated_ttc is not None,
        "quantity_lots": state.quantity is not None and state.lots is not None,
        "delivery_date": state.delivery_by is not None,
        "planned_opening": state.planned_opening is not None,
        "budget_line": bool(state.budget_line),
        "in_plan": state.in_plan is not None,
    }[item]


def next_missing(state: PreparationInput) -> Missing | None:
    """The first item in the fixed order that is neither set nor skipped."""
    for item in ORDER:
        if not is_set(state, item) and item not in state.skipped:
            return item
    return None


def question_for(item: Missing, state: PreparationInput, problem: Problem | None = None) -> PreparationQuestion:
    lang = state.language
    choices: list[Choice] = []
    if item == "nature":
        choices = [Choice(value=n, label=nature_name(n, lang)) for n in NATURES]
    elif item == "it_marker":
        choices = [Choice(value="yes", label=t("choice_it", lang)), Choice(value="no", label=t("choice_non_it", lang))]
    elif item == "in_plan":
        choices = [Choice(value="yes", label=t("choice_yes", lang)), Choice(value="no", label=t("choice_no", lang))]
    key = "q_lots_only" if item == "quantity_lots" and state.quantity is not None else f"q_{item}"
    return PreparationQuestion(
        missing=item, prompt=t(key, lang), choices=choices, skippable=item in SKIPPABLE, problem=problem,
        problem_text=t(f"p_{problem}", lang) if problem else None)


def date_problem(state: PreparationInput, as_of: date, prefer: Missing | None = None) -> tuple[Missing, Problem] | None:
    """The first date rule the state breaks: the opening is not before today, the delivery is not before today and
    comes strictly after the opening. `prefer` names the item to blame for a pair (the one just answered)."""
    opening, delivery = state.planned_opening, state.delivery_by
    if opening is not None and opening < as_of:
        return "planned_opening", "date_in_past"
    if delivery is not None and delivery < as_of:
        return "delivery_date", "date_in_past"
    if opening is not None and delivery is not None and delivery <= opening:
        return (prefer if prefer in ("planned_opening", "delivery_date") else "delivery_date"), "delivery_before_opening"  # type: ignore[return-value]
    return None


def _updates(state: PreparationInput, item: Missing, answer: str) -> tuple[dict, Problem | None]:
    """The fields an answer sets, or the problem that stops us reading it."""
    english = state.language == "en"
    if item == "nature":
        nature = read_nature(answer, english=english)
        if nature is None:
            return {}, "unreadable"
        changed = state.nature is not None and nature != state.nature
        return {"nature": nature, **({"it": None} if changed and nature in NEEDS_IT_MARKER else {})}, None
    if item == "it_marker":
        marker = read_it_marker(answer)
        return ({"it": marker}, None) if marker is not None else ({}, "unreadable")
    if item == "amount":
        amount, problem = read_money(answer, english=english)
        return ({"estimated_ttc": amount}, None) if problem is None else ({}, problem)
    if item == "quantity_lots":
        quantity, lots = read_quantity_lots(answer)
        found = {k: v for k, v in (("quantity", quantity), ("lots", lots)) if v is not None}
        return (found, None) if found else ({}, "unreadable")
    if item in ("delivery_date", "planned_opening"):
        value = read_date(answer)
        field = "delivery_by" if item == "delivery_date" else "planned_opening"
        return ({field: value}, None) if value else ({}, "unreadable")
    if item == "budget_line":
        text = answer.strip()
        return ({"budget_line": text}, None) if text and len(text) <= 200 else ({}, "unreadable")
    value = read_yes_no(answer)
    return ({"in_plan": value}, None) if value is not None else ({}, "unreadable")


def apply_answer(state: PreparationInput, as_of: date) -> tuple[PreparationInput, Problem | None]:
    """Merge the answer to the item just asked. A correction replaces the old value. An answer that cannot be used
    (unreadable, a skip of an item that cannot be skipped, a date that breaks a rule) leaves the state unchanged and
    returns the problem; the same item is then asked again."""
    base = state.model_copy(update={"answering": None, "answer": None})
    item, answer = state.answering, state.answer
    if item is None or answer is None:
        return base, None
    if is_skip(answer):
        if item not in SKIPPABLE:
            return base, "unreadable"
        return base.model_copy(update={"skipped": [*base.skipped, item] if item not in base.skipped else base.skipped}), None
    changes, problem = _updates(base, item, answer)
    if problem:
        return base, problem
    merged = base.model_copy(update={**changes, "skipped": [s for s in base.skipped if s != item]})
    violation = date_problem(merged, as_of, prefer=item)
    if violation and violation[0] == item:
        return base, violation[1]
    return merged, None
