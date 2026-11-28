"""Lanceur d'évaluation : note chaque élément, agrège par ligne, par tâche et par langue."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

from app.evaluation.adapters import SelfTestAdapter, SystemUnderTest
from app.evaluation.metrics import (
    accuracy,
    citation_match,
    format_percent,
    strict_equal,
    word_edits,
)
from app.evaluation.models import (
    CalcItem,
    Corpus,
    EvalSet,
    FactItem,
    Item,
    LanguageEntry,
    LegalItem,
    Mode,
    NoAnswerItem,
    ScopeItem,
    SpeechItem,
    SystemAnswer,
)
from app.evaluation.normalize import facts_exact

PRODUCT_ORDER = {"dalila": 0, "rassed": 1}
TASK_ORDER = {
    "fact_exact": 0,
    "no_answer": 1,
    "speech_transcription": 2,
    "legal_citation": 3,
    "calculation": 4,
    "scope_check": 5,
}
KIND_ORDER = {"product": 0, "self_test": 1}
SCRIPT_NAMES_FR = {"Arab": "arabe", "Latn": "latin"}
DASH = "—"


@dataclass(frozen=True)
class Outcome:
    set_id: str
    item_id: str
    product: str
    task: str
    language: str | None
    system_name: str
    system_kind: str
    passed: bool | None  # None for speech: it contributes edits, not a verdict
    to_confirm: bool = False
    edits: int = 0
    ref_words: int = 0
    error: str | None = None


@dataclass(frozen=True)
class Row:
    product: str
    task: str
    language: str | None
    label: str
    system_kind: str
    system: str
    n: int
    passed: int | None
    edits: int
    ref_words: int
    to_confirm: int
    target: str | None
    target_status: str | None
    target_metric: str | None

    @property
    def score(self) -> Fraction | None:
        if self.task == "speech_transcription":
            return Fraction(self.edits, self.ref_words) if self.ref_words else None
        return Fraction(self.passed, self.n) if self.n and self.passed is not None else None


@dataclass(frozen=True)
class TaskTotal:
    product: str
    task: str
    system_kind: str
    system: str
    n: int
    passed: int | None
    edits: int
    ref_words: int

    @property
    def score(self) -> Fraction | None:
        if self.task == "speech_transcription":
            return Fraction(self.edits, self.ref_words) if self.ref_words else None
        return Fraction(self.passed, self.n) if self.n and self.passed is not None else None


@dataclass(frozen=True)
class VarietyTotal:
    code: str
    script: str
    n: int
    passed: int


@dataclass(frozen=True)
class LanguageTotal:
    language: str
    system_kind: str
    system: str
    n: int
    passed: int
    varieties: tuple[VarietyTotal, ...] = ()

    @property
    def score(self) -> Fraction | None:
        return accuracy([True] * self.passed + [False] * (self.n - self.passed))


@dataclass(frozen=True)
class PendingRow:
    set_id: str
    product: str
    task: str
    items: int


@dataclass(frozen=True)
class Failure:
    set_id: str
    item_id: str
    error: str | None
    system: str
    system_kind: str


@dataclass(frozen=True)
class Report:
    sets: int
    items: int
    languages: int
    varieties: int
    rows: tuple[Row, ...]
    task_totals: tuple[TaskTotal, ...]
    language_totals: tuple[LanguageTotal, ...]
    pending: tuple[PendingRow, ...]
    self_error_rate: Fraction
    self_seed: int
    failures: tuple[Failure, ...] = field(default=())

    @property
    def has_self_test(self) -> bool:
        return any(row.system_kind == "self_test" for row in self.rows)


# --- Scoring -------------------------------------------------------------------------------


def _first_citation_complete(answer: SystemAnswer) -> bool:
    return bool(answer.citations) and answer.citations[0].article is not None


def _score_calculation(item: CalcItem, answer: SystemAnswer) -> bool:
    expected = item.expected
    if expected.error is not None:
        return answer.error == expected.error
    if answer.error is not None:
        return False
    if not strict_equal(answer.value, expected.value):
        return False
    if expected.status is not None and not strict_equal(answer.status, expected.status):
        return False
    if any(flag not in answer.flags for flag in expected.flags_include):
        return False
    return all(
        key in answer.details and strict_equal(answer.details[key], value)
        for key, value in expected.details.items()
    )


def score_item(eval_set: EvalSet, item: Item, answer: SystemAnswer) -> Outcome:
    """Note un élément ; le nom et le genre du système sont complétés par `run`."""
    language = getattr(item, "language", None)
    base = dict(
        set_id=eval_set.set_id,
        item_id=item.id,
        product=eval_set.product,
        task=eval_set.task,
        language=language,
        system_name="",
        system_kind="",
    )
    task = eval_set.task
    if task == "speech_transcription":
        assert isinstance(item, SpeechItem)
        edits, ref_words = word_edits(item.reference, answer.transcript or "")
        return Outcome(**base, passed=None, edits=edits, ref_words=ref_words, error=answer.error)
    to_confirm = False
    if task == "fact_exact":
        assert isinstance(item, FactItem)
        passed = (
            answer.error is None
            and not answer.abstained
            and facts_exact(item.required_facts, answer.text)
        )
    elif task == "no_answer":
        assert isinstance(item, NoAnswerItem)
        passed = answer.error is None and answer.abstained
    elif task == "legal_citation":
        assert isinstance(item, LegalItem)
        to_confirm = item.expectation_status == "to_confirm"
        if answer.error is not None:
            passed = False
        elif item.expect == "abstain":
            passed = answer.abstained
        else:
            passed = (
                not answer.abstained
                and bool(item.expected_text_id)
                and bool(item.expected_article)
                and _first_citation_complete(answer)
                and citation_match(
                    item.expected_text_id,
                    item.expected_article,
                    item.expected_version,
                    answer.citations,
                )
            )
    elif task == "scope_check":
        assert isinstance(item, ScopeItem)
        if answer.error is not None:
            passed = False
        elif item.expect == "refuse":
            passed = answer.abstained  # adapter sets abstained=True when classifier says off_topic
        else:
            passed = not answer.abstained  # adapter sets abstained=False when in_scope/uncertain
    else:
        assert isinstance(item, CalcItem)
        to_confirm = item.expectation_status == "to_confirm"
        passed = _score_calculation(item, answer)
    return Outcome(**base, passed=bool(passed), to_confirm=to_confirm, error=answer.error)

# --- Labels --------------------------------------------------------------------------------


def _script_fr(script: str) -> str:
    return SCRIPT_NAMES_FR.get(script, script)


def variety_label(entry: LanguageEntry, languages: Sequence[LanguageEntry]) -> str:
    """`aeb (arabe)` pour une langue qui a des variantes, `aeb-Latn (aeb, arabizi)` pour une variante."""
    if entry.kind == "script_variant":
        base = next(e for e in languages if e.code == entry.variant_of)
        word = "arabizi" if base.script == "Arab" and entry.script == "Latn" else _script_fr(entry.script)
        return f"{entry.code} ({entry.variant_of}, {word})"
    if any(e.variant_of == entry.code for e in languages):
        return f"{entry.code} ({_script_fr(entry.script)})"
    return entry.code


# --- Run -----------------------------------------------------------------------------------


def _choose(
    task: str, mode: Mode, self_test: SelfTestAdapter, product_adapters: Sequence[SystemUnderTest]
) -> SystemUnderTest:
    if mode == "auto":
        for adapter in product_adapters:
            if adapter.supports(task):  # type: ignore[arg-type]
                return adapter
    return self_test


def run(
    corpus: Corpus,
    *,
    mode: Mode = "auto",
    self_test: SelfTestAdapter,
    product_adapters: Sequence[SystemUnderTest] = (),
) -> Report:
    languages = corpus.languages
    index = {entry.code: i for i, entry in enumerate(languages)}
    by_code = {entry.code: entry for entry in languages}
    sets = sorted(corpus.sets, key=lambda s: s.set_id)
    for eval_set in sets:
        for item in eval_set.items:
            code = getattr(item, "language", None)
            if code is not None and code not in index:
                raise ValueError(
                    f"langue inconnue du registre : {code!r} (jeu {eval_set.set_id}, élément {item.id})"
                )

    outcomes: list[Outcome] = []
    pending: list[PendingRow] = []
    targets: dict[tuple[str, str, str | None], Any] = {}
    for eval_set in sets:
        if eval_set.status == "pending":
            pending.append(PendingRow(eval_set.set_id, eval_set.product, eval_set.task, len(eval_set.items)))
            continue
        adapter = _choose(eval_set.task, mode, self_test, product_adapters)
        for item in eval_set.items:
            try:
                answer = adapter.answer(eval_set, item, corpus)
            except Exception as exc:  # noqa: BLE001 - un échec d'adaptateur est un échec d'élément
                answer = SystemAnswer(error=type(exc).__name__)
            scored = score_item(eval_set, item, answer)
            outcomes.append(
                Outcome(**{**scored.__dict__, "system_name": adapter.name, "system_kind": adapter.kind})
            )
            targets.setdefault((eval_set.product, eval_set.task, getattr(item, "language", None)), eval_set.target)

    def lang_pos(code: str | None) -> int:
        return -1 if code is None else index[code]

    # Rows by (product, task, language, kind)
    groups: dict[tuple[str, str, str | None, str], list[Outcome]] = {}
    for o in outcomes:
        groups.setdefault((o.product, o.task, o.language, o.system_kind), []).append(o)
    rows = []
    for (product, task, language, kind), group in sorted(
        groups.items(),
        key=lambda kv: (
            PRODUCT_ORDER[kv[0][0]],
            TASK_ORDER[kv[0][1]],
            lang_pos(kv[0][2]),
            KIND_ORDER[kv[0][3]],
        ),
    ):
        target = targets.get((product, task, language))
        rows.append(
            Row(
                product=product,
                task=task,
                language=language,
                label=DASH if language is None else variety_label(by_code[language], languages),
                system_kind=kind,
                system=", ".join(sorted({o.system_name for o in group})),
                n=len(group),
                passed=None if task == "speech_transcription" else sum(1 for o in group if o.passed),
                edits=sum(o.edits for o in group),
                ref_words=sum(o.ref_words for o in group),
                to_confirm=sum(1 for o in group if o.to_confirm),
                target=target.value if target else None,
                target_status=target.status if target else None,
                target_metric=target.metric if target else None,
            )
        )

    # Totals per (product, task, kind)
    task_groups: dict[tuple[str, str, str], list[Outcome]] = {}
    for o in outcomes:
        task_groups.setdefault((o.product, o.task, o.system_kind), []).append(o)
    task_totals = tuple(
        TaskTotal(
            product=product,
            task=task,
            system_kind=kind,
            system=", ".join(sorted({o.system_name for o in group})),
            n=len(group),
            passed=None if task == "speech_transcription" else sum(1 for o in group if o.passed),
            edits=sum(o.edits for o in group),
            ref_words=sum(o.ref_words for o in group),
        )
        for (product, task, kind), group in sorted(
            task_groups.items(),
            key=lambda kv: (PRODUCT_ORDER[kv[0][0]], TASK_ORDER[kv[0][1]], KIND_ORDER[kv[0][2]]),
        )
    )

    # Totals per (language, kind): verdict tasks with a language only; variants roll up
    lang_groups: dict[tuple[str, str], list[Outcome]] = {}
    for o in outcomes:
        if o.language is None or o.passed is None:
            continue
        entry = by_code[o.language]
        base = entry.variant_of if entry.kind == "script_variant" else entry.code
        lang_groups.setdefault((base, o.system_kind), []).append(o)
    language_totals = []
    for (base, kind), group in sorted(
        lang_groups.items(), key=lambda kv: (index[kv[0][0]], KIND_ORDER[kv[0][1]])
    ):
        varieties: list[VarietyTotal] = []
        if any(e.variant_of == base for e in languages):
            for code in sorted({o.language for o in group if o.language}, key=lambda c: index[c]):
                part = [o for o in group if o.language == code]
                varieties.append(
                    VarietyTotal(code, by_code[code].script, len(part), sum(1 for o in part if o.passed))
                )
        language_totals.append(
            LanguageTotal(
                language=base,
                system_kind=kind,
                system=", ".join(sorted({o.system_name for o in group})),
                n=len(group),
                passed=sum(1 for o in group if o.passed),
                varieties=tuple(varieties),
            )
        )

    failures = tuple(
        Failure(o.set_id, o.item_id, o.error, o.system_name, o.system_kind)
        for o in sorted(outcomes, key=lambda o: (o.set_id, o.item_id))
        if o.passed is False or (o.passed is None and o.error is not None)
    )
    return Report(
        sets=len(corpus.sets),
        items=sum(len(s.items) for s in corpus.sets),
        languages=sum(1 for e in languages if e.kind == "language"),
        varieties=len(languages),
        rows=tuple(rows),
        task_totals=task_totals,
        language_totals=tuple(language_totals),
        pending=tuple(sorted(pending, key=lambda p: (PRODUCT_ORDER[p.product], TASK_ORDER[p.task], p.set_id))),
        self_error_rate=self_test.error_rate,
        self_seed=self_test.seed,
        failures=failures,
    )


# --- Rendering -----------------------------------------------------------------------------


def _score_text(task: str, score: Fraction | None) -> str:
    text = format_percent(score)
    return f"WER {text}" if task == "speech_transcription" and score is not None else text


def _target_text(row: Row) -> str:
    if row.target is None:
        return DASH
    text = format_percent(Fraction(row.target))
    if row.target_metric == "wer":
        text = f"WER {text}"
    text += " (à confirmer)" if row.target_status == "to_confirm" else ""
    # A self-test score is never compared with the target: the cell says so.
    return text + f" {DASH} non mesuré" if row.system_kind == "self_test" else text


def _table(headers: list[str], body: list[list[str]]) -> list[str]:
    widths = [max(len(h), *(len(r[i]) for r in body)) if body else len(h) for i, h in enumerate(headers)]
    def line(cells: list[str]) -> str:
        return " | ".join(c.ljust(w) for c, w in zip(cells, widths, strict=True)).rstrip()
    return [line(headers), "-+-".join("-" * w for w in widths), *(line(r) for r in body)]


def render_text(report: Report, *, failures: bool = False) -> str:
    out = [
        f"Évaluation AFI — format afi-eval/1 — {report.sets} jeux, {report.items} éléments, "
        f"{report.languages} langues, {report.varieties} variétés"
    ]
    if report.has_self_test:
        out.append(
            "AUTO-TEST : les lignes « auto-test (simulé) » viennent de l'adaptateur de référence "
            f"(taux d'erreur {format_percent(report.self_error_rate)}, graine {report.self_seed}). "
            "Ce ne sont pas des résultats du produit."
        )
    body = [
        [
            r.product, r.task, r.label, r.system, str(r.n),
            DASH if r.passed is None else str(r.passed),
            _score_text(r.task, r.score), _target_text(r), str(r.to_confirm),
        ]
        for r in report.rows
    ]
    body += [
        [p.product, p.task, DASH, DASH, DASH, DASH, f"en attente ({p.items} éléments)", DASH, DASH]
        for p in report.pending
    ]
    out += ["", *_table(
        ["Produit", "Tâche", "Langue", "Système", "n", "Justes", "Score", "Cible", "À confirmer"], body
    )]
    out += ["", "Par tâche", *_table(
        ["Produit", "Tâche", "Système", "n", "Justes", "Score"],
        [
            [t.product, t.task, t.system, str(t.n), DASH if t.passed is None else str(t.passed),
             _score_text(t.task, t.score)]
            for t in report.task_totals
        ],
    )]
    lang_body: list[list[str]] = []
    for lt in report.language_totals:
        lang_body.append([lt.language, lt.system, str(lt.n), str(lt.passed), format_percent(lt.score)])
        for v in lt.varieties:
            lang_body.append([
                f"  dont {v.code} ({v.script})", lt.system, str(v.n), str(v.passed),
                format_percent(accuracy([True] * v.passed + [False] * (v.n - v.passed))),
            ])
    out += ["", "Par langue", *_table(["Langue", "Système", "n", "Justes", "Score"], lang_body)]
    if failures:
        out += ["", "Éléments en échec"]
        current = None
        for f in report.failures:
            if f.set_id != current:
                current = f.set_id
                out.append(f"  {f.set_id}")
            label = " (auto-test)" if f.system_kind == "self_test" else ""
            out.append(f"    {f.item_id}{label}" + (f" ({f.error})" if f.error else ""))
        if not report.failures:
            out.append("  aucun")
    return "\n".join(out) + "\n"


def _decimal(x: Fraction | None) -> str | None:
    if x is None:
        return None
    return str((Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.0001"), ROUND_HALF_UP))


def render_json(report: Report) -> str:
    data = {
        "format": "afi-eval/1",
        "sets": report.sets,
        "items": report.items,
        "languages": report.languages,
        "varieties": report.varieties,
        "self_test": {
            "present": report.has_self_test,
            "error_rate": _decimal(report.self_error_rate),
            "seed": report.self_seed,
        },
        "rows": [
            {
                "product": r.product, "task": r.task, "language": r.language, "label": r.label,
                "system_kind": r.system_kind, "system": r.system, "n": r.n, "passed": r.passed,
                "edits": r.edits, "ref_words": r.ref_words, "score": _decimal(r.score),
                "target": r.target, "target_status": r.target_status, "to_confirm": r.to_confirm,
            }
            for r in report.rows
        ],
        "task_totals": [
            {
                "product": t.product, "task": t.task, "system_kind": t.system_kind, "system": t.system,
                "n": t.n, "passed": t.passed, "score": _decimal(t.score),
            }
            for t in report.task_totals
        ],
        "language_totals": [
            {
                "language": lt.language, "system_kind": lt.system_kind, "system": lt.system,
                "n": lt.n, "passed": lt.passed, "score": _decimal(lt.score),
                "varieties": [
                    {"code": v.code, "script": v.script, "n": v.n, "passed": v.passed}
                    for v in lt.varieties
                ],
            }
            for lt in report.language_totals
        ],
        "pending": [
            {"set_id": p.set_id, "product": p.product, "task": p.task, "items": p.items}
            for p in report.pending
        ],
        "failures": [
            {
                "set_id": f.set_id, "item_id": f.item_id, "error": f.error,
                "system": f.system, "system_kind": f.system_kind,
            }
            for f in report.failures
        ],
    }
    return json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n"
