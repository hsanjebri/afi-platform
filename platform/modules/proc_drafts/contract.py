"""proc_drafts: the trust gate (#50). Every action with an outside effect waits here as a draft marked
« projet à valider » until a qualified person validates, edits or discards it (BF18).

Rules kept by this module:
- Several kinds of draft exist (see DRAFT_KINDS): reminder_letter, penalty_letter, opening_checklist (the list the commission checks at the
  offer-opening session), opening_minutes (the minutes of that session), dg_synthesis (the one-page synthesis for
  the Director General), preparation_checklist (the checklist of a tender being prepared, #161), weekly_brief
  (the Monday brief, prepared every Monday by a scheduled job), dalila_weekly_brief (the Dalila Monday brief, #40) and formal_notice (the « mise en demeure » drawn
  from the execution analysis) and commission_minutes (the minutes of a commission session drawn from a transcript, #89). Blanks are shown, never guessed.
- A draft is filled by code from facts computed elsewhere (alerts, penalties, tenders). No model call is made here, so a
  confidential document is produced without any data leaving AFI.
- A person may change only the wording fields of a draft (recipient, subject, an extra paragraph). Computed values
  (dates, days, amounts, rates) are never editable: they come from code.
- Validating marks a draft as ready for a person to sign and send. Nothing in Rassed sends, signs, notifies, awards,
  eliminates or pays: there is no such tool, and none may be added here.
- Every creation, edit and decision is kept in the draft's history and written to the audit trail.
"""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from kernel.health import ModuleHealth

SCHEMA = "proc_drafts"  # PostgreSQL schema owned by this module

DRAFT_LABEL = "projet à valider"
MAX_LIMIT = 500
MAX_TEXT_LENGTH = 2000  # an editable wording field, in characters

DraftKind = Literal["reminder_letter", "penalty_letter", "opening_checklist", "opening_minutes", "dg_synthesis",
                    "preparation_checklist", "weekly_brief", "formal_notice", "dalila_weekly_brief", "commission_minutes"]
DraftStatus = Literal["pending", "validated", "discarded"]
DraftAction = Literal["created", "edited", "validated", "discarded"]

DRAFT_KINDS: tuple[DraftKind, ...] = ("reminder_letter", "penalty_letter", "opening_checklist", "opening_minutes",
                                      "dg_synthesis", "preparation_checklist", "weekly_brief", "formal_notice",
                                      "dalila_weekly_brief", "commission_minutes")

# identity role names (strings, as proc_contracts does for alert audiences)
EDITOR_ROLES = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
VALIDATOR_ROLES = frozenset({"procurement_officer", "director_general"})
# A synthesis holds risk scores and a preparation checklist the confidential estimate: only these roles read one
# (a copy of the dashboard's risk readers, pinned by a test).
SYNTHESIS_READER_ROLES = frozenset({"procurement_officer", "committee_secretariat", "director_general"})
# The Dalila Monday brief (#40) holds what visitors asked for: only the Dalila insight readers read it (a copy of
# `app.access.DALILA_INSIGHT_READERS`, pinned by a test).
DALILA_BRIEF_READER_ROLES = frozenset({"dalila_admin", "afi_agent"})

# The wording a person may change, per kind; every other field is computed by code and refused on edit.
EDITABLE_FIELDS: dict[DraftKind, frozenset[str]] = {
    "reminder_letter": frozenset({"recipient", "subject", "extra_paragraph"}),
    "penalty_letter": frozenset({"recipient", "supplier", "subject", "extra_paragraph"}),
    "opening_checklist": frozenset({"observations"}),
    "opening_minutes": frozenset({"observations"}),
    "dg_synthesis": frozenset({"observations"}),
    "preparation_checklist": frozenset({"observations"}),
    "weekly_brief": frozenset({"observations"}),
    "formal_notice": frozenset({"recipient", "supplier", "subject", "extra_paragraph"}),
    "dalila_weekly_brief": frozenset({"observations"}),
    "commission_minutes": frozenset({"observations"}),
}
# The facts both opening documents hold; a None value means "not held" and is shown as a blank.
_OPENING_FACTS = frozenset({"tender_n", "tender_label", "reference", "object", "nature", "opening", "opening_time",
                            "opening_varies", "lots", "missing_documents"})
# The fields code must provide when it creates a draft, per kind.
REQUIRED_FIELDS: dict[DraftKind, frozenset[str]] = {
    "reminder_letter": frozenset({"tender_label", "milestone_label", "due", "days_left", "level_label",
                                  "rule_kind", "source"}),
    "penalty_letter": frozenset({"contract_ref", "tender_label", "due", "delivered", "days_late",
                                 "amount_excl_vat", "daily_rate", "penalty", "cap", "capped", "formula",
                                 "source", "sample"}),
    "opening_checklist": _OPENING_FACTS | {"checks"},
    "opening_minutes": _OPENING_FACTS,
    "dg_synthesis": frozenset({"as_of", "open_lots", "critical_total", "critical", "not_listed", "uncomputed_total",
                               "uncomputed", "alerts_total", "alerts_urgent", "alerts", "recommendations",
                               "recommendations_note"}),
    # the estimate is confidential and the steps are computed: nothing but the observations is wording
    "preparation_checklist": frozenset({"object", "nature", "category", "estimated_ttc", "quantity", "lots",
                                        "delivery_by", "planned_opening", "budget_line", "in_plan_declared",
                                        "plan_check", "procedure", "committee", "steps", "documents", "citations",
                                        "skipped", "as_of"}),
    # The Monday brief: the week is Monday..Sunday; every figure is copied from the dashboard's phase 2 charts and
    # from the synthesis, never recomputed here. Sample and simulated sections carry the « simulé » label.
    "weekly_brief": frozenset({
        "as_of", "week_start", "week_end", "iso_week",
        "expiring_this_week", "expiring_total",
        "expired_last_week", "expired_last_week_total",
        "critical_total", "critical", "uncomputed_total", "uncomputed",
        "alerts_total", "alerts_urgent",
        "sessions_this_week", "committee_load_status",
        "penalty_contracts", "penalty_late_contracts", "penalty_capped_contracts", "penalty_not_computable",
        "committed_total", "paid_total", "budget_undated",
        "sample_label", "simulated_label",
    }),
    # exposure: dict (days, penalty, cap, capped, formula, missing, message; amounts as strings);
    # recommendations: list of {code, text}; recommended: the analysis itself lists a formal notice
    "formal_notice": frozenset({"contract_ref", "tender_label", "as_of", "time_consumed", "physical_progress",
                                "gap_points", "status", "status_label", "status_rule", "threshold_kind",
                                "threshold_note", "projected_delay_days", "projected_end", "contractual_end",
                                "contractual_late", "days_past_end", "exposure", "recommendations", "recommended",
                                "source", "sample"}),
    # The Dalila Monday brief: every figure is copied from insights.dalila_dashboard and insights.dalila_phase_two over
    # the previous Monday..Sunday; a cell held back below the session threshold is absent, never 0. Only the
    # observations are wording.
    "dalila_weekly_brief": frozenset({
        "as_of", "week_start", "window_from", "window_to", "iso_week", "min_sessions", "no_data",
        "journey", "language", "channel_status", "channel", "incentives_status",
        "unmet_daily", "unanswered_days", "demand_zones",
    }),
    # The minutes of a commission session (#89): the statements are quoted from the transcript, never reworded; the
    # proposed steps are dates found by code, each waiting for a person (status proposed / confirmed / rejected).
    "commission_minutes": frozenset({"session_body", "held_on", "lot_ids", "statements", "proposed_steps"}),
}
# Kinds only some roles may read; a kind absent here keeps the roles of the route.
KIND_READERS: dict[DraftKind, frozenset[str]] = {"dg_synthesis": SYNTHESIS_READER_ROLES,
                                                 "preparation_checklist": SYNTHESIS_READER_ROLES,
                                                 "weekly_brief": SYNTHESIS_READER_ROLES,  # it holds risk scores
                                                 "dalila_weekly_brief": DALILA_BRIEF_READER_ROLES,
                                                 "commission_minutes": SYNTHESIS_READER_ROLES}  # a recording: confidential


def may_read(kind: DraftKind, roles) -> bool:
    """Whether a user holding these roles may read a draft of this kind (the route decides for the other kinds,
    except that a user who only holds Dalila reader roles reads the Dalila brief and nothing else: the routes let them in)."""
    allowed = KIND_READERS.get(kind)
    if allowed is not None:
        return bool(allowed & set(roles))
    return not set(roles) <= DALILA_BRIEF_READER_ROLES or not roles



class Actor(BaseModel):
    """Who acts: an identity user id and the name shown in the history."""
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)


class DraftCalculation(BaseModel):
    """The computation a draft rests on, as the audit trail records it."""
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    inputs: dict[str, Any] = Field(default_factory=dict)
    output: Any = None


class Draft(BaseModel):
    id: int | None = None
    kind: DraftKind
    target: str = Field(min_length=1, max_length=200)  # what it is about, e.g. "alert:12", "contract:S-01"
    title: str = Field(min_length=1, max_length=300)   # French, for the list
    fields: dict[str, Any]
    calculation: DraftCalculation | None = None
    status: DraftStatus = "pending"
    label: str = DRAFT_LABEL
    version: int = 1                                   # +1 on every change
    created_by: str                                    # "system" or a user id
    created_at: datetime
    decided_by: str | None = None                      # name of the person who validated or discarded
    decided_at: datetime | None = None
    decision_note: str | None = None


class DraftEvent(BaseModel):
    id: int | None = None
    draft_id: int | None = None
    at: datetime
    action: DraftAction
    actor: str | None = None                           # name; None for the system
    note: str | None = None
    version: int


class DraftWithHistory(BaseModel):
    draft: Draft
    history: list[DraftEvent]


class DraftError(Exception):
    """Base error of the trust gate; messages are French and hold no field value."""


class DraftNotFound(DraftError):
    pass


class DraftRejected(DraftError):
    """The change is not allowed: wrong status, a computed field, a missing field or a concurrent change."""


class DraftStoreResetRefused(DraftError):
    """The tests-only reset runs on the memory store only; the database store is never emptied."""


def create_draft(kind: DraftKind, target: str, title: str, fields: dict[str, Any], *,
                 created_by: str = "system", calculation: DraftCalculation | None = None,
                 now: datetime | None = None) -> Draft:
    """Store a pending draft filled by code. One pending draft per (kind, target): the existing one is returned."""
    from modules.proc_drafts import service
    return service.create_draft(kind, target, title, fields, created_by=created_by, calculation=calculation,
                                now=now)


def get_draft(draft_id: int) -> DraftWithHistory | None:
    from modules.proc_drafts import service
    return service.get_draft(draft_id)


def list_drafts(status: DraftStatus | None = None, kind: DraftKind | None = None, target: str | None = None,
                limit: int = 100) -> list[Draft]:
    """Newest first."""
    from modules.proc_drafts import service
    return service.list_drafts(status, kind, target, limit)


def edit_draft(draft_id: int, changes: dict[str, str], actor: Actor, *, note: str | None = None,
               now: datetime | None = None) -> Draft:
    """Change wording fields of a pending draft; computed fields are refused."""
    from modules.proc_drafts import service
    return service.edit_draft(draft_id, changes, actor, note=note, now=now)


def validate_draft(draft_id: int, actor: Actor, *, note: str | None = None, now: datetime | None = None) -> Draft:
    """A qualified person validates: the draft is ready for a person to sign and send. Nothing is sent."""
    from modules.proc_drafts import service
    return service.decide(draft_id, "validated", actor, note=note, now=now)


def discard_draft(draft_id: int, actor: Actor, *, note: str | None = None, now: datetime | None = None) -> Draft:
    from modules.proc_drafts import service
    return service.decide(draft_id, "discarded", actor, note=note, now=now)


def render_document(draft_id: int) -> tuple[str, bytes]:
    """(file name, .docx bytes) of a draft, built by code; marked « projet à valider » until validated."""
    from modules.proc_drafts import service
    return service.render_document(draft_id)


def reminder_from_alert(alert_id: int, *, created_by: str = "system") -> Draft:
    """A reminder letter draft from a stored J120 / checkpoint / art. 72 alert, filled by code."""
    from modules.proc_drafts import service
    return service.reminder_from_alert(alert_id, created_by=created_by)


def opening_checklist_from_tender(tender_n: int, *, created_by: str = "system",
                                  now: datetime | None = None) -> Draft:
    """The opening checklist draft of a tender, filled by code from the facts Rassed holds; gaps stay blank."""
    from modules.proc_drafts import service
    return service.opening_checklist_from_tender(tender_n, created_by=created_by, now=now)


def opening_minutes_from_tender(tender_n: int, *, created_by: str = "system",
                                now: datetime | None = None) -> Draft:
    """The minutes draft of a tender's opening session; refused while a lot's opening is still in the future."""
    from modules.proc_drafts import service
    return service.opening_minutes_from_tender(tender_n, created_by=created_by, now=now)


def dalila_weekly_brief(*, created_by: str = "system", now: datetime | None = None) -> Draft:
    """The Dalila Monday brief draft (« projet à valider »), figures copied from the insights contract over the
    previous Monday..Sunday. Nothing is sent. Raises DraftRejected when the insights data is unavailable."""
    from modules.proc_drafts import dalila_weekly
    return dalila_weekly.dalila_weekly_brief(created_by, now)


def dg_synthesis(*, created_by: str = "system", now: datetime | None = None) -> Draft:
    """The one-page synthesis draft for the Director General, filled by code from the risk and alert figures.
    Raises DraftRejected when the tender data is unavailable."""
    from modules.proc_drafts import synthesis
    return synthesis.dg_synthesis(created_by, now)


def weekly_brief(*, created_by: str = "system", now: datetime | None = None) -> Draft:
    """The Monday brief draft (« projet à valider »), filled by code from insights.rassed_phase_two and the DG
    synthesis figures. Nothing is sent. Raises DraftRejected when tender data is unavailable."""
    from modules.proc_drafts import weekly
    return weekly.weekly_brief(created_by, now)


def mark_proposed_step(draft_id: int, index: int, status: Literal["confirmed", "rejected"], actor: Actor, *,
                       now: datetime | None = None) -> Draft:
    """Mark one proposed step of a pending commission_minutes draft as confirmed or rejected, once. It changes that
    entry's status and nothing else; the caller (proc_minutes) is the one that records the life-cycle event."""
    from modules.proc_drafts import minutes
    return minutes.mark_proposed_step(draft_id, index, status, actor, now)


def fingerprint(fields: dict[str, Any]) -> str:
    """Short stable hash of computed facts, for a draft target that changes when the facts change (#160, #165)."""
    from modules.proc_drafts import synthesis
    return synthesis.fingerprint(fields)


def health() -> ModuleHealth:
    from modules.proc_drafts import service
    return service.health()


def reset_memory_store_for_tests() -> None:
    """Tests only: empty the memory drafts store. Refused when the configured store is the database."""
    from modules.proc_drafts import service
    service.reset_memory_store_for_tests()
