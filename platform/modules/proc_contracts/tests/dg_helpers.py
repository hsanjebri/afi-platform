"""Validate the Director General authorisation rule through the public contracts, on a fictitious note."""
from datetime import date

from modules.proc_legal import contract as legal
from modules.proc_rules import contract as rules

DG_RULE = "dg_authorization_if_late_evaluation"
NOTE = "afi-dg-evaluation-note"


def validate_dg_rule(by: str = "Amel Ben Salah") -> rules.RuleDecision:
    """A person receives the fictitious note and validates the DG rule: the flag has a threshold from then on."""
    if legal.get_internal_note(NOTE) is None:
        legal.add_internal_note(NOTE, "Note fictive de la DG (invente)", "legal.admin")
    legal.receive_internal_note(NOTE, date(2020, 1, 1), legal.hash_note_text("Texte fictif (invente)."), "legal.admin")
    fp = rules.citation_state(DG_RULE).fingerprint
    return rules.validate_internal_rule(DG_RULE, by, "legal_admin", fp, NOTE, "Note fictive relue (invente)")
