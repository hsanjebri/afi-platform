"""Helpers for the internal rule tests: a fictitious note (invented wording, labelled as such), the real catalogue's
internal rules, and one-line decisions."""
import uuid
from datetime import date

from modules.proc_legal import contract as legal
from modules.proc_rules import decisions, internal
from modules.proc_rules.adapters.yaml_catalogue import Catalogue
from modules.proc_rules.citations import CitationState, citation_state
from modules.proc_rules.decisions import RuleDecision
from modules.proc_rules.tests.helpers import real_catalogue

RULE = "evaluation_target"
DG_RULE = "dg_authorization_if_late_evaluation"
NOTE = "afi-dg-evaluation-note"
PERSON = "Amel Ben Salah"
OTHER = "Karim Trabelsi"
NOTE_TEXT = "Texte fictif de la note interne (invente, etiquete comme tel)."


def note_received(text: str = NOTE_TEXT, on: date = date(2020, 1, 1)) -> None:
    """Record the fictitious note as awaiting, then received by a person."""
    if legal.get_internal_note(NOTE) is None:
        legal.add_internal_note(NOTE, "Note fictive de la DG (invente)", "legal.admin")
    legal.receive_internal_note(NOTE, on, legal.hash_note_text(text), "legal.admin")


def note_awaiting() -> None:
    legal.add_internal_note(NOTE, "Note fictive de la DG (invente)", "legal.admin")


def state(cat: Catalogue | None = None, rule_id: str = RULE, at=None) -> CitationState:
    return citation_state(rule_id, cat or real_catalogue(), at)


def validate(cat: Catalogue | None = None, rule_id: str = RULE, by: str = PERSON, role: str = "legal_admin",
             fingerprint: str | None = None, reason: str = "Note fictive relue (invente)", **kw) -> RuleDecision:
    cat = cat or real_catalogue()
    fp = fingerprint if fingerprint is not None else state(cat, rule_id).fingerprint
    return internal.validate_internal_rule(rule_id, by, role, fp, NOTE, reason, cat=cat, **kw)


def deactivate(cat: Catalogue | None = None, rule_id: str = RULE, by: str = PERSON, role: str = "legal_admin",
               reason: str = "Retrait fictif (invente)", **kw) -> RuleDecision:
    return internal.deactivate_internal_rule(rule_id, by, role, reason, cat=cat or real_catalogue(), **kw)


def undo(cat: Catalogue | None = None, rule_id: str = RULE, by: str = PERSON, role: str = "legal_admin",
         reason: str = "Annulation fictive (invente)", **kw) -> RuleDecision:
    return internal.undo_internal_decision(rule_id, by, role, reason, cat=cat or real_catalogue(), **kw)


def log(rule_id: str = RULE) -> list[RuleDecision]:
    return decisions.store().list(rule_id)


def invented_text(versions=(("v1", "2020-01-01"), ("v2", "2021-06-01"))) -> str:
    """Import an invented text with a few versions into the memory corpus; returns its unique text id."""
    text_id = f"interne-test-{uuid.uuid4().hex[:8]}"
    for name, day in versions:
        legal.import_source(legal.LegalSource(
            text_id=text_id, title="Texte inventé pour un test", rank="decree", label="legal", version=name,
            effective_date=day, language="fr", fictitious=True,
            articles=[legal.SourceArticle(key="1", heading="Article 1", text=f"Phrase inventée {name}.")]))
    return text_id
