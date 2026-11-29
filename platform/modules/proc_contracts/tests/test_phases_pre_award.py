"""#68 regression: the specification has nine phases, and the two before the award need a table each.

Before the change the module declared no table for offers or committee sessions, and no list of phases."""
from modules.proc_contracts.adapters import sql
from modules.proc_contracts.contract import PRE_AWARD_PHASES, SCHEMA, SPEC_PHASES


def test_pre_award_phases_have_a_declared_table():
    assert set(PRE_AWARD_PHASES) == {"bids", "committee_sessions"}
    declared = set(sql.metadata.tables)                      # "proc_contracts.<table>", no database needed
    assert {f"{SCHEMA}.{table}" for table in PRE_AWARD_PHASES.values()} <= declared


def test_spec_lists_nine_phases():
    assert len(SPEC_PHASES) == 9 and len(set(SPEC_PHASES)) == 9
    assert SPEC_PHASES == ("bids", "committee_sessions", "contract", "service_orders", "payment_statements",
                           "amendments", "acceptances", "guarantees", "final_settlement")
    assert set(PRE_AWARD_PHASES) <= set(SPEC_PHASES)
