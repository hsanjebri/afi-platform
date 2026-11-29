"""Data levels assigned at entry by rule: typed lookup tables, never a model.

Every key is exact and case-sensitive. An unknown document type, record type or field is
confidential (fail closed). Each entry is marked `law` (fixed by a legal or project rule) or
`to_confirm` (a conservative choice AFI has not confirmed yet).
"""
from collections.abc import Mapping
from types import MappingProxyType

from kernel.data_levels import DataLevel, highest_level

__all__ = ["DOCUMENT_LEVELS", "FIELD_LEVELS", "label_document", "label_field", "label_fields", "known_fields"]

DOCUMENT_LEVELS: Mapping[str, DataLevel] = MappingProxyType({
    "legal_text": "public",  # law: published decree and guides
    "procurement_guide": "public",  # law: published guide
    "tender_notice": "public",  # law: published tender notice
    "procurement_plan": "internal",  # to_confirm
    "internal_note": "internal",  # to_confirm
    "contract": "internal",  # to_confirm
    "offer": "confidential",  # law: offers never go to an external model
    "technical_offer": "confidential",  # law
    "financial_offer": "confidential",  # law
    "evaluation_report": "confidential",  # law
    "estimate": "confidential",  # law
    "commission_minutes": "confidential",  # law: bidders are named during evaluation
    "identity_document": "personal",  # law: personal data
})

_INTERNAL_LOT_FIELDS = (
    "n", "lot_index", "kind", "nature", "contract_days", "plan_month",
    "tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
    "commission_submission", "commission_file_complete", "board_date", "signature_date",
    "registration_date", "j60", "j90", "j120", "j120_minus_45", "evaluation_days", "status",
    "days_left_to_j120", "board_after_j120", "dg_authorization_needed",
)  # to_confirm: dates and computed deadlines of AFI's tracking file

FIELD_LEVELS: Mapping[str, Mapping[str, DataLevel]] = MappingProxyType({
    "tender_lot": MappingProxyType({
        **{name: "internal" for name in _INTERNAL_LOT_FIELDS},
        "reference": "internal",  # to_confirm
        "object": "internal",  # to_confirm
        "lot": "internal",  # to_confirm
        "awardee": "confidential",  # law: bidder name
        "amount_tnd": "confidential",  # law: amount
        "commission_opinion": "confidential",  # law
        "board_opinion": "confidential",  # law
        "commission_number": "confidential",  # law
        "board_number": "confidential",  # law
    }),
    "plan_item": MappingProxyType({
        "n": "internal", "kind": "internal", "object": "internal", "duration_days": "internal",
        "method": "internal", "procedure": "internal", "funding": "internal",
        "planned": "internal",  # to_confirm
        "estimated_cost_kdt": "confidential",  # law: estimates
    }),
    "lifecycle_event": MappingProxyType({
        "lot_id": "internal", "step": "internal", "on": "internal", "confirmed": "internal",
        "correction": "internal",  # to_confirm
        "recorded_by": "personal",  # law: a person's name
        "note": "confidential",  # free text, may hold anything
    }),
    # one entry of the nine-phase contract record (#56): bids, sessions, orders, statements, amendments,
    # acceptances, guarantees. Wrapper fields (id, phase, trigger...) come with the entry.
    "record_entry": MappingProxyType({
        **{name: "internal" for name in (
            "id", "lot_id", "n", "lot_label", "kind", "on", "confirmed", "correction", "corrects", "label",
            "number", "body", "order", "statement", "acceptance", "with_reserves", "guarantee", "days_delta",
            "of_entry", "phase", "trigger", "recorded_at", "superseded_by", "flags", "event",
        )},  # to_confirm: dates, numbers and kinds of the contract's life
        "bidder": "confidential",  # law: bidder name
        "amount_excl_vat": "confidential",  # law: amount of a bid or a statement
        "amount": "confidential",  # law: guarantee amount
        "amount_delta": "confidential",  # law: amendment amount
        "opinion": "confidential",  # law, like commission_opinion
        "reference": "confidential",  # to_confirm: bank reference of a guarantee, conservative
        "note": "confidential",  # free text, may hold anything
        "recorded_by": "personal",  # law: a person's name
    }),
    # the read model of one contract (#56): amounts are confidential, the timeline holds whole entries
    "contract_record": MappingProxyType({
        **{name: "internal" for name in (
            "lot_id", "n", "stage", "phases", "missing_phases", "flags", "simulated", "contract_days",
            "current_days", "plan_line", "deadlines",
        )},
        "original_amount": "confidential",  # law: amount
        "current_amount": "confidential",  # law: amount
        "total_paid": "confidential",  # law: amount
        "outstanding_guarantees": "confidential",  # law: amount
        "timeline": "personal",  # holds entries: bidders, amounts and the name of who recorded
        "lifecycle": "personal",  # holds recorded steps: the name of who confirmed, free notes
    }),
    # the evaluation preparation table (#60). Labels are looked up by field name only, so a container field takes
    # the level of the most sensitive thing it holds.
    "evaluation_table": MappingProxyType({
        **{name: "internal" for name in (
            "lot_id", "n", "lot_label", "as_of", "opening", "j120", "days_to_j120", "evaluation_days", "flags",
            "simulated", "label", "level",
        )},
        "offers": "confidential",  # law: holds bidder names and amounts
        "sessions": "confidential",  # law: holds the commission opinion
        "statistics": "confidential",  # law: holds amounts
    }),
    "evaluation_offer": MappingProxyType({
        **{name: "internal" for name in (
            "position", "entry_id", "received_on", "label", "flags",
        )},
        "bidder": "confidential",  # law: bidder name
        "amount_excl_vat": "confidential",  # law: amount of an offer
        "deviation_from_others_pct": "confidential",  # law: derived from the amounts
    }),
    "evaluation_session": MappingProxyType({
        **{name: "internal" for name in ("entry_id", "body", "number", "held_on", "label")},
        "opinion": "confidential",  # law: commission opinion
    }),
    "evaluation_flag": MappingProxyType({
        name: "internal" for name in ("code", "kind", "rule_id", "status", "article", "version", "flags")
    }),
    "evaluation_statistics": MappingProxyType({
        "count": "confidential",  # law: derived from the offers
        "minimum": "confidential",  # law: amount
        "maximum": "confidential",  # law: amount
        "median": "confidential",  # law: amount
        "spread_pct": "confidential",  # law: derived from the amounts
    }),
})


def label_document(document_type: str) -> DataLevel:
    """Level of a document type; unknown is confidential."""
    return DOCUMENT_LEVELS.get(document_type, "confidential")


def label_field(record_type: str, field: str) -> DataLevel:
    """Level of one field of a record type; unknown record type or field is confidential."""
    fields = FIELD_LEVELS.get(record_type)
    if fields is None:
        return "confidential"
    return fields.get(field, "confidential")


def label_fields(record_type: str, fields: list[str]) -> DataLevel:
    """Highest level among the fields; an empty list is confidential."""
    return highest_level([label_field(record_type, field) for field in fields])


def known_fields(record_type: str) -> frozenset[str]:
    """Fields that have an explicit level for a record type; empty for an unknown record type.
    `label_field` cannot tell an explicit level from the fail-closed default: this can."""
    return frozenset(FIELD_LEVELS.get(record_type, ()))
