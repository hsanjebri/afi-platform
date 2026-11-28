from modules.proc_or.save import ALTERNATIVES
from modules.proc_or.tests.test_save import approved, like_12, run

KEYS = ["extend_offer_validity", "relaunch_consultation"]


def test_expired_result_has_aligned_keys():
    res = run(approved(j120=-1))
    assert res.status == "expired"
    assert res.alternatives == ALTERNATIVES
    assert len(res.alternative_keys) == len(res.alternatives)
    assert res.alternative_keys == KEYS


def test_cannot_save_result_has_aligned_keys():
    res = run(like_12(j120=2))
    assert res.status == "cannot_save"
    assert res.alternatives == ALTERNATIVES
    assert len(res.alternative_keys) == len(res.alternatives)
    assert res.alternative_keys == KEYS


def test_saved_result_has_no_alternatives_and_no_keys():
    res = run(like_12())
    assert res.status == "saved"
    assert res.alternatives == [] and res.alternative_keys == []
