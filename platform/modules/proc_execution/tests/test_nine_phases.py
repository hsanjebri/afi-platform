"""#68 done-when: every phase of the specification has a place in the data model, owned by exactly one module.

Imports only the two contracts. Before the change the specification's nine phases were not even listed, and offers,
sessions and the seven execution phases had no table."""
from typing import get_args

from modules.proc_contracts import contract as pre_award
from modules.proc_execution import contract as post_award


def test_every_spec_phase_has_exactly_one_owner():
    before, after = set(pre_award.PRE_AWARD_PHASES), set(post_award.POST_AWARD_PHASES)
    assert before.isdisjoint(after)
    assert before | after == set(pre_award.SPEC_PHASES)
    assert len(pre_award.SPEC_PHASES) == 9 == len(before) + len(after)


def test_every_phase_table_is_declared():
    tables = pre_award.phase_tables() | post_award.phase_tables()
    assert set(tables) == set(pre_award.SPEC_PHASES)
    assert len(set(tables.values())) == 9                                    # one table per phase, none shared
    assert {t.split(".")[0] for t in tables.values()} == {"proc_contracts", "proc_execution"}
    assert {p for p, t in tables.items() if t.startswith("proc_contracts.")} == set(pre_award.PRE_AWARD_PHASES)


def test_award_chain_unchanged():
    """proc_or sizes its Monte Carlo from len(STEPS): the nine phases are added beside the chain, not in it."""
    assert len(pre_award.STEPS) == 7
    assert pre_award.STEPS == ("tuneps_insertion", "opening", "sent_for_evaluation", "evaluation_report",
                               "commission_submission", "board_date", "signature_date")
    assert get_args(pre_award.TenderStatus) == (
        "not_launched", "published", "opened", "under_evaluation", "evaluated", "at_commission",
        "approved_waiting_signature", "signed", "unsuccessful")
    assert set(get_args(pre_award.Step)) == {*pre_award.STEPS, "commission_file_complete"}
