"""The figures of the Director General synthesis equal the briefing's and the dashboard's, on the generated synthetic
set. The synthesis, the briefing and the dashboard are three readers of the same `proc_or` and `proc_contracts` answers:
a lot has one risk, one J120 and one blocking step wherever it is shown. Every tender here is invented.
"""
import re
from datetime import date

import pytest

from kernel.config import get_settings
from modules.insights import dashboard_timeline
from modules.insights.contract import DashboardFilters, rassed_dashboard
from modules.proc_assistant import labels, tools
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.tests.helpers import lot
from modules.proc_drafts import synthesis
from modules.proc_or import contract as or_contract

LINE = re.compile(r"^(?P<label>AO \d+(?:, lot \d+)?) : risque (?P<risk>.+?), (?:offres expirées, )?"
                  r"étape bloquante : (?P<step>.+), J120 le (?P<j120>\d{4}-\d{2}-\d{2})$")
UNCOMPUTED = re.compile(r"^(?P<label>AO \d+(?:, lot \d+)?) : risque non calculable : données manquantes$")
INVENTED = 900                       # an invented tender, absent from the synthetic set


@pytest.fixture(autouse=True)
def _no_recommendations(monkeypatch):
    """`save_all` runs a scheduler per critical lot: it is not what is compared here."""
    monkeypatch.setattr(or_contract, "save_all", lambda *args, **kwargs: [])


def _as_of() -> date:
    return get_settings().today()


def _briefing() -> tuple[list[re.Match], list[str]]:
    """The briefing's critical lines (parsed, in order) and its non-computable lot labels (in order)."""
    critical, uncomputed = [], []
    for item in tools.lots_at_risk("fr").items:
        if (m := UNCOMPUTED.match(item.line)):
            uncomputed.append(m["label"])
        elif (m := LINE.match(item.line)):
            critical.append(m)
        else:
            assert item.line.startswith("Non listés"), item.line   # the only other line the briefing writes here
    return critical, uncomputed


def _assert_lists_equal_briefing(fields: dict) -> None:
    critical, uncomputed = _briefing()
    expected = critical[:synthesis.MAX_LINES]
    assert [e["lot"] for e in fields["critical"]] == [m["label"] for m in expected]
    for entry, line in zip(fields["critical"], expected, strict=True):
        assert line["risk"] == entry["risk_display"]
        assert line["step"] == entry["step"]
        assert line["j120"] == entry["j120"]
    assert fields["critical_total"] == len(critical)
    assert fields["uncomputed_total"] == len(uncomputed)
    assert fields["uncomputed"] == uncomputed[:synthesis.MAX_UNCOMPUTED]


def test_synthesis_lots_and_order_equal_briefing():
    fields = synthesis.build_fields(_as_of())
    assert fields["as_of"] == _as_of().isoformat()
    assert len(fields["critical"]) >= 5            # not a vacuous comparison
    critical, _ = _briefing()
    assert [e["lot"] for e in fields["critical"]] == [m["label"] for m in critical[:synthesis.MAX_LINES]]
    lines = {m["label"]: m.group(0) for m in critical}
    for entry in fields["critical"]:
        line = lines[entry["lot"]]
        assert f"risque {entry['risk_display']}" in line
        assert f"étape bloquante : {entry['step']}" in line
        assert f"J120 le {entry['j120']}" in line
    _assert_lists_equal_briefing(fields)


def test_synthesis_uncomputed_equal_briefing():
    fields = synthesis.build_fields(_as_of())
    _, uncomputed = _briefing()
    assert fields["uncomputed_total"] == len(uncomputed)
    assert fields["uncomputed"] == uncomputed[:synthesis.MAX_UNCOMPUTED]


def _invented_tender():
    """Two open lots; the first carries a signature date although the lot is still open: an inconsistent record that
    makes the risk computation of that lot raise."""
    return [lot(INVENTED, "under_evaluation", 1, opening=-30, signature_date=-60),
            lot(INVENTED, "under_evaluation", 2, opening=-20, j120=60)]


def test_failure_case_lists_equal_briefing(monkeypatch):
    lots = contracts.list_tenders() + _invented_tender()
    monkeypatch.setattr(contracts, "list_tenders", lambda *args, **kwargs: lots)
    batch = or_contract.lot_risks_and_steps(["900.1", "900.2"], synthesis.OR_SETTINGS, lots=lots)
    assert [f.lot_id for f in batch.failed] == ["900.1"]     # the failing lot alone is reported
    assert [x.lot_id for x in batch.lots] == ["900.2"]
    fields = synthesis.build_fields(_as_of())
    critical, uncomputed = _briefing()
    # only the failing lot is non-computable, in the briefing and in the synthesis; its sibling is computed
    assert "AO 900, lot 1" in uncomputed and "AO 900, lot 2" not in uncomputed
    assert "AO 900, lot 1" in fields["uncomputed"] and "AO 900, lot 2" not in fields["uncomputed"]
    assert len(fields["critical"]) >= 5            # the other tenders keep their risk
    assert not any(e["lot"] == "AO 900, lot 1" for e in fields["critical"])
    _assert_lists_equal_briefing(fields)
    assert [m["label"] for m in critical][:synthesis.MAX_LINES] == [e["lot"] for e in fields["critical"]]


def test_synthesis_risk_and_j120_equal_dashboard_watchlist():
    fields = synthesis.build_fields(_as_of())
    dashboard = rassed_dashboard(DashboardFilters(), include_risk=True)
    rows = {r.lot_id: r for r in dashboard.watchlist.rows if r.risk_status == "computed"}
    compared = 0
    for entry in fields["critical"]:
        row = rows.get(entry["lot_id"])
        if row is None:
            continue
        compared += 1
        assert entry["risk_display"] == row.risk_display
        assert entry["j120"] == row.j120.isoformat()
    assert compared >= 3                           # not a vacuous comparison


def test_synthesis_alert_count_equals_dashboard():
    fields = synthesis.build_fields(_as_of())
    summary = rassed_dashboard(DashboardFilters(), include_risk=True).summary
    assert fields["alerts_total"] == summary.alerts
    assert fields["alerts_urgent"] == summary.urgent
    assert summary.alerts > 0


def test_constants_equal_briefing():
    assert synthesis.CRITICAL_THRESHOLD == tools.AT_RISK_THRESHOLD
    assert synthesis.MAX_LINES == tools.MAX_LINES
    assert synthesis.STEP_FR == {k: v["fr"] for k, v in labels.STEP.items()}
    assert synthesis.MILESTONE_FR == {k: v["fr"] for k, v in labels.MILESTONE.items()}
    assert synthesis.STEP_UNDETERMINED_FR == labels.STEP_UNDETERMINED["fr"]
    assert synthesis.URGENT_LEVELS == dashboard_timeline.URGENT_LEVELS
