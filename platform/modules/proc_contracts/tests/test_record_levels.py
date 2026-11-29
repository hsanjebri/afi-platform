"""Every field of the record models has an explicit data level in guards (#56). Guards fails closed, so a
forgotten field would stay confidential and silently invisible; this test makes the omission loud."""
import typing

from modules.guards.contract import known_fields, label_field
from modules.proc_contracts.contract import ContractRecord, RecordEntry, RecordedEntry


def entry_models():
    union = typing.get_args(RecordEntry)[0]
    return typing.get_args(union)


def test_every_entry_field_has_an_explicit_level():
    explicit = known_fields("record_entry")
    assert explicit, "guards knows no record_entry"
    models = entry_models()
    assert len(models) == 8
    for model in models:
        missing = set(model.model_fields) - {"kind"} - explicit
        assert missing == set(), (model.__name__, missing)
    wrapper = set(RecordedEntry.model_fields) - {"entry"}
    assert wrapper - explicit == set()


def test_every_contract_record_field_has_an_explicit_level():
    assert set(ContractRecord.model_fields) - known_fields("contract_record") == set()


def test_levels_protect_what_the_law_protects():
    assert label_field("record_entry", "bidder") == "confidential"
    assert label_field("record_entry", "amount_excl_vat") == "confidential"
    assert label_field("record_entry", "recorded_by") == "personal"
    assert label_field("contract_record", "current_amount") == "confidential"
