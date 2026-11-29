"""Every field of the evaluation models has an explicit data level in guards (#60), and a container field is as
sensitive as what it holds: labels are looked up by field name only."""
import types
import typing

from modules.guards.contract import known_fields, label_field
from modules.proc_evaluation.models import (
    EvaluationFlag, EvaluationTable, OfferRow, OfferStatistics, SessionRow,
)

RECORD_TYPES = {
    EvaluationTable: "evaluation_table",
    OfferRow: "evaluation_offer",
    SessionRow: "evaluation_session",
    EvaluationFlag: "evaluation_flag",
    OfferStatistics: "evaluation_statistics",
}


def confidential(record_type):
    return {f for f in known_fields(record_type) if label_field(record_type, f) == "confidential"}


def test_every_field_has_an_explicit_level():
    for model, record_type in RECORD_TYPES.items():
        assert known_fields(record_type), record_type
        assert set(model.model_fields) - known_fields(record_type) == set(), model.__name__


def test_confidential_sets_are_exactly_what_the_law_protects():
    assert confidential("evaluation_table") == {"offers", "sessions", "statistics"}
    assert confidential("evaluation_offer") == {"bidder", "amount_excl_vat", "deviation_from_others_pct"}
    assert confidential("evaluation_session") == {"opinion"}
    assert confidential("evaluation_flag") == set()
    assert confidential("evaluation_statistics") == set(known_fields("evaluation_statistics"))
    assert confidential("evaluation_statistics") == set(OfferStatistics.model_fields)


def models_in(annotation):
    found = []
    for arg in typing.get_args(annotation):
        found.extend(models_in(arg))
    if isinstance(annotation, type) and annotation in RECORD_TYPES:
        found.append(annotation)
    return found


def test_containers_take_the_level_of_their_children():
    checked = []
    for field, info in EvaluationTable.model_fields.items():
        for child in models_in(info.annotation):
            if child is EvaluationTable:
                continue
            if confidential(RECORD_TYPES[child]):
                checked.append(field)
                assert label_field("evaluation_table", field) == "confidential", field
    assert set(checked) == {"offers", "sessions", "statistics"}
