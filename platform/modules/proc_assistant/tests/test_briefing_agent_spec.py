"""The briefing spec the decision benchmark routes with is the one the briefing builds (#24)."""
from modules.proc_assistant import briefing
from modules.proc_assistant.contract import briefing_agent_spec


def test_spec_is_the_one_brief_routes_with():
    spec = briefing_agent_spec("fr", can_read_risk=True)
    assert spec == briefing.build_spec("fr", None, can_read_risk=True)
    assert spec.route_task == briefing.ROUTE_TASK and len(spec.routes) == 11


def test_risk_routes_stay_closed_by_default():
    open_routes = {r.name for r in briefing_agent_spec("fr", can_read_risk=True).routes}
    closed_routes = {r.name for r in briefing_agent_spec("fr").routes}
    assert "risk_reserved" in closed_routes and "risk_reserved" not in open_routes
    assert "at_risk" in open_routes and "at_risk" not in closed_routes
