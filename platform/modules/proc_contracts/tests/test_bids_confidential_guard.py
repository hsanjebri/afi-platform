"""Offers are confidential (golden rules): no module that talks to a model reads the bid stores or the evaluation table (#68, #60)."""
import re
from pathlib import Path

MODULES = Path(__file__).resolve().parents[2]
LLM_FACING = ("agent", "proc_assistant", "insights", "proc_conversation", "proc_legal_assistant", "inference")
READS_BIDS = re.compile(r"\blist_bids\b|\bBid\(|\bBidRecord\b|\bbidder_ref\b|\bevaluation_table\b|\bEvaluationTable\b|\bproc_evaluation\b")


def test_no_llm_facing_module_reads_bids():
    offenders = []
    for name in LLM_FACING:
        assert (MODULES / name).is_dir(), name                       # the guard must not go quiet on a rename
        for path in (MODULES / name).rglob("*.py"):
            if "tests" in path.parts:
                continue
            if READS_BIDS.search(path.read_text(encoding="utf-8")):
                offenders.append(str(path.relative_to(MODULES)))
    assert offenders == []


def test_guard_pattern_catches_the_reads_it_is_about():
    for source in ("from x import list_bids", "bids = contract.list_bids(lot)", "Bid(lot_id='1')",
                   "BidRecord(...)", "row.bidder_ref", "from modules.proc_evaluation.contract import x",
                   "EvaluationTable", "evaluation_table(lot)"):
        assert READS_BIDS.search(source), source
    assert not READS_BIDS.search("def forbid_stuff(): pass")
