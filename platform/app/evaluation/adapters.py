"""Systèmes évalués : l'adaptateur de référence (auto-test) et le calcul réel de Rassed."""

import hashlib
import re
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal, Protocol

from app.evaluation.metrics import canonical
from app.evaluation.models import (
    CALC_FUNCTIONS,
    CalcItem,
    Citation,
    Corpus,
    EvalSet,
    FactItem,
    Item,
    LegalItem,
    ScopeItem,
    SpeechItem,
    SystemAnswer,
    Task,
)
from modules.proc_rules import contract as rules

SELF_TEST_NAME = "auto-test (simulé)"
WRONG_VALUE = "__auto_test_wrong__"
_LOT_ID = re.compile(r"TEST-[A-Za-z0-9_-]+")


class SystemUnderTest(Protocol):
    name: str
    kind: Literal["self_test", "product"]

    def supports(self, task: Task) -> bool: ...

    def answer(self, eval_set: EvalSet, item: Item, corpus: Corpus) -> SystemAnswer: ...


class SelfTestAdapter:
    """Réponses de référence avec un taux d'erreur contrôlé, tirage par SHA-256."""

    name = SELF_TEST_NAME
    kind: Literal["self_test", "product"] = "self_test"

    def __init__(self, error_rate: Fraction = Fraction(1, 5), seed: int = 0) -> None:
        rate = Fraction(error_rate)
        if not Fraction(0) <= rate <= Fraction(1):
            raise ValueError("le taux d'erreur doit être compris entre 0 et 1")
        self.error_rate = rate
        self.seed = seed

    def supports(self, task: Task) -> bool:
        return True

    def is_wrong(self, set_id: str, item_id: str) -> bool:
        digest = hashlib.sha256(f"{self.seed}\x1f{set_id}\x1f{item_id}".encode()).hexdigest()
        return int(digest[:16], 16) < self.error_rate * 2**64

    def answer(self, eval_set: EvalSet, item: Item, corpus: Corpus) -> SystemAnswer:
        wrong = self.is_wrong(eval_set.set_id, item.id)
        if eval_set.task == "fact_exact":
            assert isinstance(item, FactItem)
            text = corpus.world[item.context_ref].render()
            if wrong:
                text = re.sub(r"[0-9]", "9", _LOT_ID.sub("", text))
            return SystemAnswer(text=text)
        if eval_set.task == "no_answer":
            return SystemAnswer(text="…") if wrong else SystemAnswer(abstained=True)
        if eval_set.task == "legal_citation":
            assert isinstance(item, LegalItem)
            if item.expect == "abstain":
                if wrong:
                    return SystemAnswer(citations=[Citation(article="0")])
                return SystemAnswer(abstained=True)
            return SystemAnswer(
                citations=[
                    Citation(
                        text_id=item.expected_text_id,
                        article="0" if wrong else item.expected_article,
                        version=item.expected_version,
                    )
                ]
            )
        if eval_set.task == "calculation":
            assert isinstance(item, CalcItem)
            if wrong:
                return SystemAnswer(value=WRONG_VALUE)
            expected = item.expected
            if expected.error is not None:
                return SystemAnswer(error=expected.error)
            return SystemAnswer(
                value=expected.value,
                status=expected.status,
                flags=list(expected.flags_include),
                details=dict(expected.details),
            )
        assert isinstance(item, SpeechItem)
        words = item.reference.split()
        return SystemAnswer(transcript=" ".join(words[:-1]) if wrong else item.reference)


class RulesCalculationAdapter:
    """Appelle le code de calcul de proc_rules par son contrat et rend des valeurs canoniques."""

    name = "proc_rules (produit)"
    kind: Literal["self_test", "product"] = "product"

    def supports(self, task: Task) -> bool:
        return task == "calculation"

    @staticmethod
    def _convert(value: Any, tag: Any) -> Any:
        if tag == "date":
            return date.fromisoformat(value)
        if tag == "decimal":
            return Decimal(value)
        return value

    def answer(self, eval_set: EvalSet, item: Item, corpus: Corpus) -> SystemAnswer:
        assert isinstance(item, CalcItem)
        function = getattr(rules, item.function, None)
        signature = CALC_FUNCTIONS.get(item.function)
        if function is None or signature is None:
            return SystemAnswer(error="UnsupportedFunction")
        tags = {**signature.required, **signature.optional}
        try:
            kwargs = {name: self._convert(value, tags[name]) for name, value in item.inputs.items()}
            result = function(**kwargs)
            return SystemAnswer(
                value=canonical(result.value),
                status=result.status,
                flags=list(result.flags),
                details=canonical(result.details),
            )
        except Exception as exc:  # noqa: BLE001 - une erreur de calcul est un résultat comparable
            return SystemAnswer(error=type(exc).__name__)


class ScopeCheckAdapter:
    """Évalue la précision du périmètre de Rassed en appelant directement ``scope.classify``.

    Pas de modèle, pas de base de données : entièrement déterministe.
    ``abstained=True``  → le classifieur a dit « off_topic » (refus).
    ``abstained=False`` → le classifieur a dit « in_scope » ou « uncertain » (traitement normal).
    """

    name = "scope.classify (produit)"
    kind: Literal["self_test", "product"] = "product"

    def supports(self, task: Task) -> bool:
        return task == "scope_check"

    def answer(self, eval_set: EvalSet, item: Item, corpus: Corpus) -> SystemAnswer:
        assert isinstance(item, ScopeItem)
        from modules.proc_assistant.contract import scope_classify
        result = scope_classify(item.question)
        return SystemAnswer(abstained=(result == "off_topic"))
