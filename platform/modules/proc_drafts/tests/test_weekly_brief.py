"""The Monday brief draft on the memory store: the week is Monday..Sunday with both ends inside, the expiry lists are
capped but counted, figures are copied from the contracts, one draft per week and data, and nothing confidential is
kept. proc_contracts, insights and the synthesis figures are replaced by invented data; no real data is read."""
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

import kernel.config
from modules.audit import contract as audit
from modules.insights import contract as insights
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import service, synthesis, weekly
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, SYNTHESIS_READER_ROLES, Actor, DraftRejected,
    may_read,
)

AS_OF = date(2030, 6, 19)                   # a Wednesday
MONDAY, SUNDAY = date(2030, 6, 17), date(2030, 6, 23)
NOW = datetime(2030, 6, 19, 12, 0, tzinfo=UTC)
PERSON = Actor(id="u-officer", name="Nom Affichable Fictif")


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written: dict[str, audit.AuditEvent] = {}

    def record(event):
        audit.check_event(event)
        return written.setdefault(event.dedupe_key, event)

    monkeypatch.setattr(audit, "record", record)
    return written


def lot(lot_id, j120: date | None, status="opened", **over):
    n = int(lot_id.split(".")[0])
    return contracts.TenderLot(
        id=lot_id, n=n, lot_index=int(lot_id.split(".")[1]) if "." in lot_id else None, status=status,
        j120=None if j120 is None else datetime(j120.year, j120.month, j120.day, 9, 0), **over)


def committee(*points, status="computed"):
    load = insights.CommitteeLoad(
        optimised=[insights.CommitteeLoadPoint(kind=k, date=d, used=u, capacity=c, full=u >= c)
                   for k, d, u, c in points],
        current_practice=[], full_sessions=0, assumption="calendrier supposé", heading=insights.Heading(
            key="committeeLoad.room", params={"sessions": len(points)}))
    return (None, status) if status != "computed" else (load, status)


class World:
    """What the contracts return; a test replaces one piece at a time."""

    def __init__(self, monkeypatch):
        self.tenders: list = []
        self.base = {"critical_total": 2, "critical": [{"lot_id": "5.1", "lot": "AO 5, lot 1", "risk_display": "62 %",
                                                         "simulated": True, "expired": False, "j120": "2030-07-01",
                                                         "days_left": 12, "step": "passage en commission"}],
                     "alerts_total": 3, "alerts_urgent": 1}
        self.load = committee(("commission", date(2030, 6, 18), 5, 5), ("board", date(2030, 6, 24), 1, 3))
        self.penalty_total = Decimal("9000.000")
        self.capped = 1
        self.committed, self.paid, self.undated = Decimal("5085000"), Decimal("3332000"), 0
        self.tenders_raise = False
        monkeypatch.setattr(kernel.config, "get_settings", lambda: SimpleNamespace(today=lambda: AS_OF))
        monkeypatch.setattr(synthesis, "build_fields", lambda as_of: dict(self.base))
        monkeypatch.setattr(contracts, "list_tenders", self.list_tenders)
        monkeypatch.setattr(insights, "rassed_phase_two", self.phase_two)

    def list_tenders(self, *a, **k):
        if self.tenders_raise:
            raise RuntimeError("tenders down")
        return self.tenders

    def phase_two(self, filters, include_risk, as_of=None):
        assert include_risk is True and as_of == AS_OF      # the brief asks for risk readers' figures, same day
        heading = insights.Heading(key="budget.empty")
        load, status = self.load
        return SimpleNamespace(
            committee_load=load, committee_load_status=status,
            penalties=SimpleNamespace(total=self.penalty_total, capped_contracts=self.capped),
            budget=SimpleNamespace(committed_total=self.committed, paid_total=self.paid, undated=self.undated),
            heading=heading)


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def listed(fields, key="expiring_this_week"):
    return [row["lot_id"] for row in fields[key]]


def test_week_start_on_monday_is_itself():
    assert weekly.week_bounds(MONDAY) == (MONDAY, SUNDAY)


def test_week_start_on_sunday_is_previous_monday():
    assert weekly.week_bounds(SUNDAY) == (MONDAY, SUNDAY)
    assert weekly.week_bounds(date(2030, 6, 24)) == (date(2030, 6, 24), date(2030, 6, 30))   # next Monday: new week


def test_iso_week_label():
    assert weekly.iso_week(MONDAY) == "2030-W25"
    assert weekly.iso_week(date(2030, 12, 30)) == "2031-W01"      # the ISO year, not the calendar year


def test_j120_on_week_start_listed(world):
    world.tenders = [lot("1", MONDAY)]
    assert listed(weekly.build_weekly_fields(AS_OF)) == ["1"]


def test_j120_on_week_end_listed(world):
    world.tenders = [lot("1", SUNDAY)]
    assert listed(weekly.build_weekly_fields(AS_OF)) == ["1"]


def test_j120_day_after_week_end_not_listed(world):
    world.tenders = [lot("1", date(2030, 6, 24))]
    fields = weekly.build_weekly_fields(AS_OF)
    assert (fields["expiring_total"], fields["expired_last_week_total"]) == (0, 0)


def test_j120_day_before_week_start_is_last_week(world):
    world.tenders = [lot("1", date(2030, 6, 16)), lot("2", date(2030, 6, 10)), lot("3", date(2030, 6, 9))]
    fields = weekly.build_weekly_fields(AS_OF)
    assert listed(fields) == [] and fields["expiring_total"] == 0
    assert listed(fields, "expired_last_week") == ["2", "1"]      # last Monday and last Sunday in, the day before out
    assert fields["expired_last_week_total"] == 2


def test_signed_lot_never_listed(world):
    world.tenders = [lot("1", MONDAY, status="signed"), lot("2", date(2030, 6, 12), status="signed"),
                     lot("3", MONDAY, status="unsuccessful"), lot("4", MONDAY, status="under_evaluation")]
    fields = weekly.build_weekly_fields(AS_OF)
    assert listed(fields) == ["4"] and fields["expired_last_week_total"] == 0


def test_expiring_list_capped_at_10_total_kept(world):
    world.tenders = [lot(str(n), SUNDAY) for n in range(1, 12)]        # 11 lots on the same day
    fields = weekly.build_weekly_fields(AS_OF)
    assert len(fields["expiring_this_week"]) == 10 and fields["expiring_total"] == 11
    assert listed(fields) == [str(n) for n in range(1, 11)]              # lot order breaks the tie, 10 before 11 stays out


def test_expiring_sorted_by_j120_then_lot(world):
    world.tenders = [lot("9", SUNDAY), lot("10", MONDAY), lot("2.1", MONDAY), lot("2", MONDAY)]
    assert listed(weekly.build_weekly_fields(AS_OF)) == ["2", "2.1", "10", "9"]


def test_lot_without_j120_is_not_listed(world):
    world.tenders = [lot("1", None)]
    assert weekly.build_weekly_fields(AS_OF)["expiring_total"] == 0


def test_same_day_twice_creates_once(world, s):
    first = weekly.weekly_brief(now=NOW, store=s)
    second = weekly.weekly_brief(now=NOW, store=s)
    assert first.id == second.id
    assert len(service.list_drafts(kind="weekly_brief", store=s)) == 1


def test_changed_data_creates_new_draft(world, s):
    first = weekly.weekly_brief(now=NOW, store=s)
    world.base = {**world.base, "alerts_total": 4}
    second = weekly.weekly_brief(now=NOW, store=s)
    assert second.id != first.id
    assert first.target.startswith("weekly:2030-06-17:") and second.target.startswith("weekly:2030-06-17:")
    assert first.target != second.target


def test_draft_is_pending_and_labelled_projet_a_valider(world, s):
    draft = weekly.weekly_brief(now=NOW, store=s)
    assert (draft.kind, draft.status, draft.label) == ("weekly_brief", "pending", "projet à valider")
    assert draft.title == "Note du lundi, semaine du 17/06/2030 (projet à valider)"
    assert draft.calculation.name == "weekly_brief"


def test_only_observations_editable(world, s):
    draft = weekly.weekly_brief(now=NOW, store=s)
    with pytest.raises(DraftRejected):
        service.edit_draft(draft.id, {"penalty_total": "1.000"}, PERSON, store=s)
    edited = service.edit_draft(draft.id, {"observations": "À suivre lundi."}, PERSON, store=s)
    assert edited.fields["observations"] == "À suivre lundi." and edited.fields["penalty_total"] == "9000.000"
    assert EDITABLE_FIELDS["weekly_brief"] == frozenset({"observations"})


def test_figures_equal_phase_two_and_synthesis(world, s):
    world.tenders = [lot("7", date(2030, 6, 20))]
    fields = weekly.weekly_brief(now=NOW, store=s).fields
    assert (fields["critical_total"], fields["alerts_total"], fields["alerts_urgent"]) == (2, 3, 1)
    assert fields["critical"] == world.base["critical"]
    assert (fields["penalty_total"], fields["penalty_capped_contracts"]) == ("9000.000", 1)
    assert (fields["committed_total"], fields["paid_total"], fields["budget_undated"]) == ("5085000", "3332000", 0)
    assert fields["committee_load_status"] == "computed"
    assert fields["sessions_this_week"] == [
        {"kind": "commission", "date": "2030-06-18", "used": 5, "capacity": 5, "full": True}]   # 24/06 is next week
    assert (fields["week_start"], fields["week_end"], fields["iso_week"], fields["as_of"]) == (
        "2030-06-17", "2030-06-23", "2030-W25", "2030-06-19")
    assert (fields["sample_label"], fields["simulated_label"]) == ("simulé", "simulé")
    assert REQUIRED_FIELDS["weekly_brief"] <= fields.keys()


def test_session_on_week_boundaries(world):
    world.load = committee(("commission", date(2030, 6, 16), 1, 5), ("commission", MONDAY, 1, 5),
                           ("board", SUNDAY, 1, 5), ("board", date(2030, 6, 24), 1, 5))
    sessions = weekly.build_weekly_fields(AS_OF)["sessions_this_week"]
    assert [x["date"] for x in sessions] == ["2030-06-17", "2030-06-23"]


def test_committee_unavailable_still_creates_brief(world, s):
    world.load = committee(status="unavailable")
    fields = weekly.weekly_brief(now=NOW, store=s).fields
    assert (fields["sessions_this_week"], fields["committee_load_status"]) == ([], "unavailable")


def test_no_awardee_amount_or_estimate_in_fields(world, s):
    world.tenders = [lot("7", date(2030, 6, 20), awardee="Société Fictive SARL", amount_tnd=123456.0,
                         object="Objet fictif confidentiel")]
    fields = weekly.weekly_brief(now=NOW, store=s).fields
    assert listed(fields) == ["7"]
    text = json.dumps(fields, ensure_ascii=False)
    for secret in ("Société Fictive", "123456", "Objet fictif confidentiel"):
        assert secret not in text
    assert not {"awardee", "amount_tnd", "estimated_cost_kdt"} & set(json.loads(text)["expiring_this_week"][0])


def test_unavailable_tenders_raise_draft_rejected(world, s):
    world.tenders_raise = True
    with pytest.raises(DraftRejected):
        weekly.weekly_brief(now=NOW, store=s)
    assert service.list_drafts(store=s) == []


def test_synthesis_failure_is_passed_on(world, s, monkeypatch):
    def down(as_of):
        raise DraftRejected(synthesis.UNAVAILABLE)
    monkeypatch.setattr(synthesis, "build_fields", down)
    with pytest.raises(DraftRejected):
        weekly.weekly_brief(now=NOW, store=s)


def test_weekly_brief_readers_are_synthesis_readers():
    assert "weekly_brief" in DRAFT_KINDS
    assert KIND_READERS["weekly_brief"] == SYNTHESIS_READER_ROLES
    assert may_read("weekly_brief", ["director_general"]) and not may_read("weekly_brief", ["finance"])


def test_creation_is_audited_once(world, s, trail):
    weekly.weekly_brief(now=NOW, store=s)
    weekly.weekly_brief(now=NOW, store=s)
    assert len(trail) == 1


def test_contract_function_builds_the_draft(world, s, monkeypatch):
    from modules.proc_drafts import contract
    monkeypatch.setattr(service, "_use", lambda store=None: s)
    draft = contract.weekly_brief(created_by="system", now=NOW)
    assert draft.kind == "weekly_brief" and draft.created_by == "system"
