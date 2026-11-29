"""Trigger lookup: the catalogue, not a hard-coded list, says which deadlines a trigger starts."""
import copy

import pytest

from modules.proc_rules.adapters.yaml_catalogue import Catalogue, get_catalogue
from modules.proc_rules.contract import rules_for_trigger

SEVEN = {
    "provisional_statement_received": "works_statement_acceptance",
    "delivery": "supplies_services_acceptance",
    "acceptance": "payment_refusal_notice",
    "rights_established_or_file_regularized": "payment_order",
    "payment_order_received": "payment_by_accountant",
    "final_acceptance": "final_settlement_submission",
    "all_documents_received_by_commission": "final_settlement_review",
}


def test_payment_order_received_gives_payment_by_accountant():
    assert [r.id for r in rules_for_trigger("payment_order_received")] == ["payment_by_accountant"]


def test_rights_established_gives_payment_order():
    assert [r.id for r in rules_for_trigger("rights_established_or_file_regularized")] == ["payment_order"]


@pytest.mark.parametrize("trigger,rule_id", sorted(SEVEN.items()))
def test_each_of_the_seven_triggers_gives_its_rule(trigger, rule_id):
    assert [r.id for r in rules_for_trigger(trigger)] == [rule_id]


@pytest.mark.parametrize("trigger", ["", "no_such_trigger", "DELIVERY"])
def test_unknown_trigger_gives_nothing(trigger):
    assert rules_for_trigger(trigger) == []


def test_rules_keep_to_confirm_status_and_no_version():
    for trigger in SEVEN:
        (rule,) = rules_for_trigger(trigger)
        assert rule.status == "to_confirm" and rule.article is None and rule.version is None
        assert rule.kind == "legal" and rule.trigger == trigger


def test_two_rules_same_trigger_keep_catalogue_order():
    data = copy.deepcopy(get_catalogue().data)
    extra = {"id": "extra_delivery_rule", "kind": "internal", "source": "test", "trigger": "delivery",
             "days": 3, "day_type": "calendar", "status": "to_confirm"}
    data["deadlines"].append(extra)
    cat = Catalogue(data)
    assert [r.id for r in rules_for_trigger("delivery", cat)] == ["supplies_services_acceptance", "extra_delivery_rule"]
    assert [r.id for r in rules_for_trigger("delivery")] == ["supplies_services_acceptance"]  # shipped one untouched
