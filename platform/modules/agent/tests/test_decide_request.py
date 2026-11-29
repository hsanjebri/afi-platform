"""The route request builder is the one the graph uses: the benchmark measures what production sends (#24)."""
from modules.agent.contract import build_decide_request, probe_decide_request
from modules.agent.tests.fakes import FakeModels
from modules.agent.tests.test_graph import DEADLINE_DESCRIPTION, OTHER_DESCRIPTION, QUESTION, agent, decision, go
from modules.inference import contract as inference


def test_build_decide_request_matches_production_call(monkeypatch):
    models = FakeModels(decide=[decision(OTHER_DESCRIPTION)])
    spec = agent(two_routes=True)
    go(monkeypatch, spec, models, level="internal")
    (sent,) = models.decide_requests
    masked = sent.messages[1].content
    assert masked != QUESTION and "⟦F1⟧" in masked  # the graph sends the masked question
    assert sent == build_decide_request(spec, masked, "internal")
    assert sent.options == [DEADLINE_DESCRIPTION, OTHER_DESCRIPTION] and sent.options_level == "public"
    assert [m.level for m in sent.messages] == ["public", "internal"]


def test_probe_is_public_and_follows_the_spec():
    spec = agent(two_routes=True)
    probe = probe_decide_request(spec)
    assert probe.messages[1].level == "public" and probe == probe_decide_request(spec)
    other = agent(two_routes=True, system_prompt="Tu réponds à d'autres questions.")
    assert inference.request_fingerprint(probe) != inference.request_fingerprint(probe_decide_request(other))
