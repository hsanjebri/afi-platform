"""The thresholds committed in the shipped registry are placeholders (« simulé ») until a live benchmark run.

A placeholder must be inert (never applied by a consumer) and must sit on the right slot: its fingerprints equal
the ones computed today from the model and from each module's production request on its probe, so the operator
only has to swap in the measured block."""
import pytest

from modules.agent import contract as agent
from modules.dalila_semantic import contract as dalila
from modules.inference import contract as inference
from modules.language import contract as language
from modules.proc_assistant import contract as assistant

CASES = {
    "language.detect": ("lunaroute.chat", lambda: language.probe_decide_request()),
    "dalila.concept_decide": ("ollama.chat", lambda: dalila.probe_decide_request()),
    "proc.briefing_route": ("ollama.chat", lambda: agent.probe_decide_request(assistant.briefing_agent_spec())),
}


def test_committed_thresholds_are_simulated_until_live_run():
    for task in CASES:
        block = inference.threshold(task)
        assert block is not None, task
        assert block.basis == "simulated" and block.report.startswith(inference.SIMULATED_REPORT_PREFIX)
    # nothing else is committed: a measured block comes from a live run, never from a commit made offline
    assert {t for t in ("proc.briefing_bind", "dalila.route", "proc.legal_assistant_route")
            if inference.threshold(t) is not None} == set()


@pytest.mark.parametrize("task", sorted(CASES))
def test_committed_placeholder_is_ignored_by_consumers(task):
    _, probe = CASES[task]
    assert inference.applicable_threshold(probe()) is None


@pytest.mark.parametrize("task", sorted(CASES))
def test_committed_placeholder_fingerprints_are_current(task):
    model, probe = CASES[task]
    block = inference.threshold(task)
    assert block.model == model
    assert block.model_fingerprint == inference.model_fingerprint(model)
    assert block.request_fingerprint == inference.request_fingerprint(probe())
