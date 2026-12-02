"""Modèles du format de jeu d'évaluation `afi-eval/1`.

Les modèles ne lisent aucun fichier : existence des chemins, registre des langues,
monde fictif et données personnelles relèvent du chargeur.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

FORMAT = "afi-eval/1"

Task = Literal[
    "fact_exact", "no_answer", "speech_transcription", "legal_citation", "calculation", "decide"
]
Product = Literal["dalila", "rassed"]
Mode = Literal["auto", "self-test"]

TASKS_BY_PRODUCT: dict[str, tuple[str, ...]] = {
    "dalila": ("fact_exact", "no_answer", "speech_transcription", "decide"),
    "rassed": ("legal_citation", "calculation", "decide"),
}

SET_ID_PATTERN = re.compile(r"^[a-z0-9]+(\.[a-z0-9_-]+)+$")
ITEM_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DECIMAL_PATTERN = re.compile(r"^-?\d+(\.\d+)?$")
DECIMAL3_PATTERN = re.compile(r"^-?\d+\.\d{3}$")
ABSENT_TOPIC_PATTERN = re.compile(r"^[a-z0-9]+(_[a-z0-9]+)*$")
RATE_PATTERN = re.compile(r"^\d+(/\d+)?$")

_STRICT = ConfigDict(extra="forbid", frozen=True)


class Target(BaseModel):
    model_config = _STRICT

    metric: Literal["accuracy", "wer"]
    value: StrictStr
    status: Literal["agreed", "to_confirm"]

    @model_validator(mode="after")
    def _check_value(self) -> Target:
        if not DECIMAL_PATTERN.match(self.value):
            raise ValueError("la valeur de la cible doit être une décimale entre guillemets")
        try:
            number = Decimal(self.value)
        except InvalidOperation:  # pragma: no cover - le motif l'exclut déjà
            raise ValueError("la valeur de la cible n'est pas une décimale") from None
        if not Decimal(0) <= number <= Decimal(1):
            raise ValueError("la valeur de la cible doit être comprise entre 0 et 1")
        return self


class LanguageEntry(BaseModel):
    model_config = _STRICT

    code: StrictStr
    name_fr: StrictStr
    script: StrictStr
    direction: Literal["ltr", "rtl"]
    kind: Literal["language", "script_variant"]
    variant_of: StrictStr | None = None


def check_language_registry(languages: tuple[LanguageEntry, ...] | list[LanguageEntry]) -> None:
    """Règles du registre : 8 langues exactement, variantes rattachées à une langue."""
    codes = [entry.code for entry in languages]
    if len(set(codes)) != len(codes):
        raise ValueError("le registre des langues contient un code en double")
    real = [entry for entry in languages if entry.kind == "language"]
    if len(real) != 8:
        raise ValueError(
            f"le registre doit contenir exactement 8 langues (kind: language), {len(real)} trouvées"
        )
    for entry in real:
        if entry.variant_of is not None:
            raise ValueError(f"la langue {entry.code} ne doit pas avoir de variant_of")
    real_codes = {entry.code for entry in real}
    for entry in languages:
        if entry.kind == "script_variant" and entry.variant_of not in real_codes:
            raise ValueError(
                f"la variante {entry.code} doit désigner une langue du registre dans variant_of"
            )


class Context(BaseModel):
    model_config = _STRICT

    label: StrictStr
    facts: dict[StrictStr, StrictStr | StrictInt]

    def render(self) -> str:
        """Une ligne `nom: valeur` par fait, dans l'ordre du fichier."""
        return "\n".join(f"{name}: {value}" for name, value in self.facts.items())


class Citation(BaseModel):
    model_config = _STRICT

    text_id: str | None = None
    article: str | None = None
    version: str | None = None


class SystemAnswer(BaseModel):
    model_config = _STRICT

    text: str | None = None
    abstained: bool = False
    citations: list[Citation] = Field(default_factory=list)
    value: Any = None
    status: str | None = None
    flags: list[str] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    transcript: str | None = None


# --- Items ---------------------------------------------------------------------------------


def _reject_floats(value: Any, where: str) -> None:
    if isinstance(value, float):
        raise ValueError(f"nombre à virgule interdit dans {where} : écrire une chaîne entre guillemets")
    if isinstance(value, Mapping):
        for key, inner in value.items():
            _reject_floats(inner, f"{where}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, inner in enumerate(value):
            _reject_floats(inner, f"{where}[{index}]")


class _Item(BaseModel):
    model_config = _STRICT

    id: StrictStr

    @model_validator(mode="after")
    def _check_id(self) -> _Item:
        if not ITEM_ID_PATTERN.match(self.id):
            raise ValueError(f"identifiant d'élément invalide : {self.id!r}")
        return self


class FactItem(_Item):
    language: StrictStr
    question: StrictStr
    context_ref: StrictStr
    required_facts: list[StrictStr]

    @model_validator(mode="after")
    def _check_facts(self) -> FactItem:
        if not self.required_facts:
            raise ValueError("required_facts ne doit pas être vide")
        for fact in self.required_facts:
            if not fact.strip():
                raise ValueError("un fait attendu est vide ou ne contient que des espaces")
        return self


class NoAnswerItem(_Item):
    language: StrictStr
    question: StrictStr
    context_ref: StrictStr
    reason: StrictStr
    absent_topic: StrictStr  # short key of what is asked for and absent from the context

    @model_validator(mode="after")
    def _check_topic(self) -> NoAnswerItem:
        if not ABSENT_TOPIC_PATTERN.match(self.absent_topic):
            raise ValueError(
                "absent_topic doit être une clé courte (minuscules, chiffres, « _ ») : "
                f"{self.absent_topic!r}"
            )
        return self


class LegalItem(_Item):
    language: Literal["fr", "ar", "en"]
    question: StrictStr
    expect: Literal["citation", "abstain"]
    expected_text_id: StrictStr | None = None
    expected_article: StrictStr | None = None
    expected_version: StrictStr | None = None
    expectation_status: Literal["verified", "to_confirm"]
    source_path: StrictStr
    source_ref: StrictStr

    @model_validator(mode="after")
    def _check_expectation(self) -> LegalItem:
        if self.expect == "citation" and (
            not self.expected_text_id or not self.expected_article
        ):
            raise ValueError("une attente « citation » exige expected_text_id et expected_article")
        if self.expectation_status == "verified" and self.expected_version is None:
            raise ValueError("une attente « verified » exige une expected_version non nulle")
        return self


class SpeechItem(_Item):
    language: StrictStr
    reference: StrictStr
    audio_path: StrictStr | None = None

    @model_validator(mode="after")
    def _check_reference(self) -> SpeechItem:
        if not self.reference.strip():
            raise ValueError("la référence de transcription est vide")
        return self


# --- Calculation functions -----------------------------------------------------------------

# A type tag is "date", "decimal", "rate", "int", "bool", "str" or a tuple of allowed strings.
TypeTag = str | tuple[str, ...]


@dataclass(frozen=True)
class CalcSignature:
    required: dict[str, TypeTag]
    optional: dict[str, TypeTag]
    expected: TypeTag  # "j120_map" and "decimal3" are extra tags for expected values only
    expected_nullable: bool = False


J120_KEYS = ("j60", "j120_minus_45", "j90", "j120")

CALC_FUNCTIONS: dict[str, CalcSignature] = {
    "j120_milestones": CalcSignature({"opening": "date"}, {}, "j120_map"),
    "legal_offer_validity": CalcSignature({"opening": "date"}, {}, "date", True),
    "days_left": CalcSignature(
        {"deadline": "date", "as_of": "date"}, {"rule_id": "str"}, "int"
    ),
    "late_penalty": CalcSignature(
        {"amount_excl_vat": "decimal", "daily_rate": "rate", "days_late": "int"},
        {"final_amount_excl_vat": "decimal"},
        "decimal3",
    ),
    "article_50_check": CalcSignature(
        {"category": "str", "estimated_ttc": "decimal"},
        {},
        ("below_min", "simplified_range", "above_max", "on_bound_to_confirm"),
    ),
    "add_days": CalcSignature(
        {"start": "date", "days": "int"}, {"day_type": ("calendar", "working")}, "date"
    ),
    "deadline_for": CalcSignature(
        {"rule_id": "str", "trigger": "date"}, {"special_case": "bool"}, "date", True
    ),
    "evaluation_target": CalcSignature(
        {"sent_for_evaluation": "date", "as_of": "date"}, {"evaluation_report": "date"}, "date", True
    ),
    "alert_level": CalcSignature(
        {"due": "date", "as_of": "date"},
        {"done": "bool", "deadline_type": ("deadline", "checkpoint")},
        ("reminder", "due", "overdue", "escalation"),
        True,
    ),
}


def _is_real_date(value: Any) -> bool:
    if not isinstance(value, str) or not DATE_PATTERN.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _matches_tag(value: Any, tag: TypeTag) -> bool:
    if isinstance(tag, tuple):
        return isinstance(value, str) and value in tag
    if tag == "date":
        return _is_real_date(value)
    if tag == "decimal":
        return isinstance(value, str) and bool(DECIMAL_PATTERN.match(value))
    if tag == "decimal3":
        return isinstance(value, str) and bool(DECIMAL3_PATTERN.match(value))
    if tag == "rate":
        return isinstance(value, str) and bool(RATE_PATTERN.match(value))
    if tag == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if tag == "bool":
        return isinstance(value, bool)
    if tag == "str":
        return isinstance(value, str)
    if tag == "j120_map":
        return (
            isinstance(value, dict)
            and set(value) == set(J120_KEYS)
            and all(_is_real_date(inner) for inner in value.values())
        )
    raise ValueError(f"étiquette de type inconnue : {tag}")  # pragma: no cover


def _describe(tag: TypeTag) -> str:
    if isinstance(tag, tuple):
        return "l'une de " + ", ".join(tag)
    return {
        "date": "une date ISO entre guillemets (AAAA-MM-JJ)",
        "decimal": "une décimale entre guillemets",
        "decimal3": "une décimale entre guillemets avec exactement 3 décimales",
        "rate": "un taux entre guillemets (ex. « 1/3000 »)",
        "int": "un entier (pas un booléen)",
        "bool": "un booléen",
        "str": "une chaîne",
        "j120_map": "un dictionnaire avec exactement les clés " + ", ".join(J120_KEYS),
    }[tag]


class CalcExpected(BaseModel):
    model_config = _STRICT

    value: Any = None
    error: Literal["ValueError", "KeyError"] | None = None
    status: Any = None
    flags_include: list[StrictStr] = Field(default_factory=list)
    details: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check_expected(self) -> CalcExpected:
        has_value = "value" in self.model_fields_set
        has_error = self.error is not None
        if has_value == has_error:
            raise ValueError("expected doit contenir exactement l'un de « value » ou « error »")
        _reject_floats(self.value, "expected.value")
        _reject_floats(self.status, "expected.status")
        _reject_floats(self.details, "expected.details")
        return self


class CalcItem(_Item):
    function: StrictStr
    inputs: dict[StrictStr, Any]
    note: StrictStr
    expected: CalcExpected
    expectation_status: Literal["verified", "to_confirm"] = "verified"

    @model_validator(mode="after")
    def _check_calculation(self) -> CalcItem:
        signature = CALC_FUNCTIONS.get(self.function)
        if signature is None:
            raise ValueError(f"fonction de calcul inconnue : {self.function!r}")
        _reject_floats(self.inputs, "inputs")
        allowed = {**signature.required, **signature.optional}
        for name in self.inputs:
            if name not in allowed:
                raise ValueError(f"{self.function} : entrée inconnue {name!r}")
        for name in signature.required:
            if name not in self.inputs:
                raise ValueError(f"{self.function} : entrée obligatoire manquante {name!r}")
        for name, value in self.inputs.items():
            if not _matches_tag(value, allowed[name]):
                raise ValueError(
                    f"{self.function} : l'entrée {name!r} doit être {_describe(allowed[name])}"
                )
        if "value" in self.expected.model_fields_set:
            value = self.expected.value
            if value is None:
                if not signature.expected_nullable:
                    raise ValueError(f"{self.function} : expected.value ne peut pas être nul")
            elif not _matches_tag(value, signature.expected):
                raise ValueError(
                    f"{self.function} : expected.value doit être {_describe(signature.expected)}"
                )
        return self


class DecideItem(_Item):
    """One closed choice for the decision-model benchmark: the text a person would write, the options code
    would offer and the one that is right. Only public or internal text: a confidential item never leaves."""

    text: StrictStr
    level: Literal["public", "internal"]
    options: list[StrictStr] = Field(min_length=2, max_length=26)
    expected: StrictStr

    @model_validator(mode="after")
    def _check_choice(self) -> DecideItem:
        if not self.text.strip():
            raise ValueError("text ne doit pas être vide")
        if len(set(self.options)) != len(self.options):
            raise ValueError("options en double")
        if self.expected not in self.options:
            raise ValueError("expected doit être l'une des options")
        return self


Item = FactItem | NoAnswerItem | LegalItem | CalcItem | SpeechItem | DecideItem

ITEM_MODELS: dict[str, type[_Item]] = {
    "fact_exact": FactItem,
    "no_answer": NoAnswerItem,
    "legal_citation": LegalItem,
    "calculation": CalcItem,
    "speech_transcription": SpeechItem,
    "decide": DecideItem,
}


class EvalSet(BaseModel):
    model_config = _STRICT

    format: StrictStr
    set_id: StrictStr
    version: StrictStr
    product: Product
    task: Task
    status: Literal["active", "pending"]
    synthetic: StrictBool
    description: StrictStr
    target: Target | None = None
    items: tuple[Any, ...] = ()

    @model_validator(mode="after")
    def _check_set(self) -> EvalSet:
        if self.format != FORMAT:
            raise ValueError(f"format inconnu : {self.format!r} (attendu : {FORMAT})")
        if not SET_ID_PATTERN.match(self.set_id):
            raise ValueError(f"set_id invalide : {self.set_id!r}")
        if not VERSION_PATTERN.match(self.version):
            raise ValueError(f"version invalide : {self.version!r} (attendu : MAJEUR.MINEUR.CORRECTIF)")
        if self.synthetic is not True:
            raise ValueError("synthetic doit valoir true : tout jeu est inventé")
        if self.task not in TASKS_BY_PRODUCT[self.product]:
            raise ValueError(f"la tâche {self.task} n'existe pas pour le produit {self.product}")
        if self.target is not None and self.target.metric == "wer" and (
            self.task != "speech_transcription"
        ):
            raise ValueError("la métrique wer est réservée à speech_transcription")
        model = ITEM_MODELS[self.task]
        parsed = tuple(
            item if isinstance(item, model) else model.model_validate(item) for item in self.items
        )
        if self.status == "active" and not parsed:
            raise ValueError("un jeu actif doit contenir au moins un élément")
        ids = [item.id for item in parsed]
        for item_id in ids:
            if ids.count(item_id) > 1:
                raise ValueError(f"identifiant d'élément en double : {item_id!r}")
        object.__setattr__(self, "items", parsed)
        return self


@dataclass(frozen=True)
class Corpus:
    """Tout ce dont le lanceur a besoin : racine, registre, monde fictif et jeux."""

    root: Path
    languages: tuple[LanguageEntry, ...]
    world: Mapping[str, Context]
    sets: tuple[EvalSet, ...]
