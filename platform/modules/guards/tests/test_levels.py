import ast
import sys
from pathlib import Path

import pytest

from kernel.data_levels import DATA_LEVELS
from modules.guards import levels
from modules.guards.levels import (
    DOCUMENT_LEVELS, FIELD_LEVELS, label_document, label_field, label_fields,
)


def test_unknown_keys_are_confidential():
    assert label_document("unknown_type") == "confidential"
    assert label_document("Offer") == "confidential"
    assert label_document("") == "confidential"
    assert label_field("unknown_record", "n") == "confidential"
    assert label_field("tender_lot", "unknown_field") == "confidential"
    assert label_field("tender_lot", "Amount_TND") == "confidential"
    assert label_field("Tender_Lot", "n") == "confidential"
    assert label_fields("tender_lot", ["n", "unknown_field"]) == "confidential"


def test_empty_field_list_is_confidential():
    assert label_fields("tender_lot", []) == "confidential"
    assert label_fields("unknown_record", []) == "confidential"


def test_estimate_and_amounts_are_confidential():
    assert label_document("estimate") == "confidential"
    assert label_document("financial_offer") == "confidential"
    assert label_field("plan_item", "estimated_cost_kdt") == "confidential"
    assert label_field("tender_lot", "amount_tnd") == "confidential"
    assert label_field("tender_lot", "awardee") == "confidential"
    assert label_field("lifecycle_event", "note") == "confidential"


def test_person_fields_are_personal():
    assert label_field("lifecycle_event", "recorded_by") == "personal"
    assert label_document("identity_document") == "personal"


def test_known_levels_match_the_table_of_the_plan():
    assert label_document("legal_text") == "public"
    assert label_document("tender_notice") == "public"
    assert label_document("procurement_plan") == "internal"
    assert label_document("commission_minutes") == "confidential"
    assert label_field("tender_lot", "j120") == "internal"
    assert label_field("tender_lot", "reference") == "internal"
    assert label_field("plan_item", "method") == "internal"
    assert label_field("lifecycle_event", "step") == "internal"


def test_label_fields_takes_the_highest():
    assert label_fields("tender_lot", ["n"]) == "internal"
    assert label_fields("tender_lot", ["n", "j120", "status"]) == "internal"
    assert label_fields("tender_lot", ["n", "amount_tnd"]) == "confidential"
    assert label_fields("lifecycle_event", ["step", "note", "recorded_by"]) == "personal"
    assert label_fields("lifecycle_event", ["recorded_by", "step"]) == "personal"


def test_every_entry_is_a_valid_level():
    assert DOCUMENT_LEVELS
    for key, level in DOCUMENT_LEVELS.items():
        assert level in DATA_LEVELS, key
    assert FIELD_LEVELS
    for record_type, fields in FIELD_LEVELS.items():
        assert fields, record_type
        for field, level in fields.items():
            assert level in DATA_LEVELS, (record_type, field)


def test_tables_are_read_only():
    with pytest.raises(TypeError):
        DOCUMENT_LEVELS["offer"] = "public"  # type: ignore[index]
    with pytest.raises(TypeError):
        FIELD_LEVELS["tender_lot"] = {}  # type: ignore[index]
    with pytest.raises(TypeError):
        FIELD_LEVELS["tender_lot"]["amount_tnd"] = "public"  # type: ignore[index]
    with pytest.raises(TypeError):
        FIELD_LEVELS["plan_item"]["estimated_cost_kdt"] = "public"  # type: ignore[index]
    with pytest.raises(TypeError):
        FIELD_LEVELS["lifecycle_event"]["note"] = "public"  # type: ignore[index]
    assert label_document("offer") == "confidential"


def test_levels_module_imports_no_model():
    tree = ast.parse(Path(levels.__file__).read_text(encoding="utf-8"))
    stdlib = set(sys.stdlib_module_names)
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import"
            imported.append(node.module or "")
    assert imported
    for name in imported:
        assert name.split(".")[0] in stdlib or name == "kernel.data_levels", name


def test_record_entry_bidder_and_amounts_are_confidential():
    for field in ("bidder", "amount_excl_vat", "amount", "amount_delta", "opinion", "note", "reference"):
        assert label_field("record_entry", field) == "confidential", field
    assert label_fields("record_entry", ["kind", "on", "bidder"]) == "confidential"
    assert label_fields("record_entry", ["kind", "on", "number"]) == "internal"


def test_record_entry_recorded_by_is_personal():
    assert label_field("record_entry", "recorded_by") == "personal"
    assert label_fields("record_entry", ["kind", "amount", "recorded_by"]) == "personal"


def test_record_entry_unknown_field_is_confidential():
    assert label_field("record_entry", "bank_account") == "confidential"
    assert label_field("record_entry", "Bidder") == "confidential"
    assert label_fields("record_entry", ["kind", "bank_account"]) == "confidential"
    from modules.guards import contract
    assert "bank_account" not in contract.known_fields("record_entry")   # fail closed, and visibly so


def test_contract_record_amounts_are_confidential():
    for field in ("original_amount", "current_amount", "total_paid", "outstanding_guarantees"):
        assert label_field("contract_record", field) == "confidential", field
    assert label_field("contract_record", "stage") == "internal"
    assert label_field("contract_record", "contract_days") == "internal"
    # the timeline and the lifecycle carry whole entries: bidders, amounts, the name of who recorded
    assert label_field("contract_record", "timeline") == "personal"
    assert label_field("contract_record", "lifecycle") == "personal"


def test_known_fields_lists_explicit_entries_only():
    from modules.guards import contract
    fields = contract.known_fields("record_entry")
    assert {"bidder", "recorded_by", "on"} <= fields
    assert "bank_account" not in fields
    assert fields == frozenset(FIELD_LEVELS["record_entry"])
    assert contract.known_fields("unknown_record") == frozenset()
    assert contract.known_fields("Record_Entry") == frozenset()
