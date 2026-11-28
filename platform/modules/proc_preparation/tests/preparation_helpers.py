"""Helpers of the preparation tests: the jury sentences, a complete input, a walk through the questions and a
catalogue that a test confirms (invented thresholds, committees and corpus; never decree text).

Nothing here imports another module's tests or internals: only contracts."""
import copy
import shutil
import uuid
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from kernel.config import get_settings
from modules.proc_legal import contract as legal
from modules.proc_preparation.contract import Missing, PreparationAnswer, PreparationInput, prepare
from modules.proc_rules import contract as rules

AS_OF = date(2026, 11, 27)  # conftest pins AS_OF
JURY_FR = "L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché."
JURY_AR = "تريد الوكالة اقتناء 50 حاسوبا. ساعدني في إعداد هذه الصفقة"
ESTIMATE = Decimal("153456.789")
ESTIMATE_TEXT = "153 456,789"          # how a person types it
ESTIMATE_PLAIN = "153456.789"          # how a draft stores it
OPENING = date(2026, 12, 22)
DELIVERY = date(2027, 3, 15)


def full_input(**over) -> PreparationInput:
    """Every item given: only the nature and the amount decide the rules, the rest is for the plan and the checklist."""
    base = dict(question=JURY_FR, language="fr", nature="supplies", it=True, estimated_ttc=ESTIMATE, quantity=50, lots=1,
                delivery_by=DELIVERY, planned_opening=OPENING, budget_line="Ligne budgétaire de test", in_plan=False)
    base.update(over)
    return PreparationInput(**base)


def turn(state: PreparationInput, item: Missing, answer: str, *, as_of: date = AS_OF) -> PreparationAnswer:
    return prepare(state.model_copy(update={"answering": item, "answer": answer}), as_of=as_of)


def walk(question: str, answers: dict[str, str], *, language: str = "fr", as_of: date = AS_OF
         ) -> tuple[list[Missing], PreparationAnswer]:
    """Answer each question in the order they are asked (a missing key is skipped); returns the items asked."""
    answer = prepare(PreparationInput(question=question, language=language), as_of=as_of)
    asked: list[Missing] = []
    while answer.outcome == "needs_input":
        item = answer.question.missing
        asked.append(item)
        value = answers.get(item, "je ne sais pas")
        answer = turn(answer.state, item, value, as_of=as_of)
        assert len(asked) <= 20, "the walk does not end"
    return asked, answer


# ---- a catalogue a person has confirmed (tests only) ----------------------------------------------------------

CATEGORIES = ("works", "it_telecom_studies_and_supplies", "other_supplies_and_services", "other_studies")
BELOW, ABOVE = "below_proc", "above_proc"
COMMITTEES = {"below": "committee_below", "in": "committee_in", "above": "committee_above"}


def thresholds() -> dict[str, tuple[Decimal, Decimal]]:
    """(min, max) per category as the shipped catalogue holds them."""
    cats = rules.get_catalogue().thresholds["categories"]
    return {name: (Decimal(str(c["min"])), Decimal(str(c["max"]))) for name, c in cats.items()}


def _routes(lower_inclusive: bool, upper_inclusive: bool) -> list[dict]:
    """Three disjoint routes per category covering every amount, consistent with the bounds of article 50."""
    routes = []
    for category, (low, high) in thresholds().items():
        routes += [
            {"committee": COMMITTEES["below"], "categories": [category], "min_ttc": None, "max_ttc": int(low),
             "bounds_inclusive": {"lower": True, "upper": not lower_inclusive}},
            {"committee": COMMITTEES["in"], "categories": [category], "min_ttc": int(low), "max_ttc": int(high),
             "bounds_inclusive": {"lower": lower_inclusive, "upper": upper_inclusive}},
            {"committee": COMMITTEES["above"], "categories": [category], "min_ttc": int(high), "max_ttc": None,
             "bounds_inclusive": {"lower": not upper_inclusive, "upper": True}},
        ]
    return routes


@contextmanager
def confirmed_catalogue(tmp_path: Path, monkeypatch, *, lower_inclusive: bool, upper_inclusive: bool):
    """Point the rule loader at a copy of the shipped catalogue whose article 50 block and committee routing a person
    has filled and confirmed on an invented corpus text. Everything is undone on exit."""
    data = copy.deepcopy(rules.get_catalogue().data)
    block = data["simplified_procedure_thresholds"]
    block["bounds_inclusive"] = {"lower": lower_inclusive, "upper": upper_inclusive}
    block["procedure_below_min"], block["procedure_above_max"] = BELOW, ABOVE
    data["committee_routing"] = [{
        "id": "routing_test", "kind": "legal", "source": "Règle inventée pour un test",
        "citation": {"text": "decree", "article": "11"}, "status": "to_confirm", "stage": "opening",
        "routes": _routes(lower_inclusive, upper_inclusive)}]
    text_id = f"prep-test-{uuid.uuid4().hex[:8]}"
    data["citation_texts"] = {"decree": text_id}
    path = tmp_path / "rules.yaml"
    shutil.copy(get_settings().rules_path.parent / "holidays_tn.yaml", tmp_path / "holidays_tn.yaml")  # read beside the rules
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    monkeypatch.setenv("RASSED_RULES_FILE", str(path))
    get_settings.cache_clear()
    try:
        legal.import_source(legal.LegalSource(
            text_id=text_id, title="Texte inventé pour un test", rank="decree", label="legal", version="v1",
            effective_date="2020-01-01", language="fr", fictitious=False,
            articles=[legal.SourceArticle(key=k, heading=f"Article {k}", text="Phrase inventée pour un test.")
                      for k in ("50", "11", "51")]))
        for rule_id in ("article_50_thresholds", "routing_test"):
            rules.confirm_rule(rule_id, text_id, "v1", "Personne Inventee", attested=True)
        yield
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
