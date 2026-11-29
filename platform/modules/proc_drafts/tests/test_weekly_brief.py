"""The Monday brief draft on the memory store: the week is Monday..Sunday with both ends inside, the expiry lists are
capped but counted, figures are copied from the contracts, one draft per week and data, and nothing confidential is
kept. proc_contracts, insights and the synthesis figures are replaced by invented data; no real data is read."""
import importlib
import json
import logging
import re
import sys
import types
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

import pytest

import kernel.config
from modules.audit import contract as audit
from modules.insights import contract as insights
from modules.proc_contracts import contract as contracts
from modules.proc_execution import contract as execution
from modules.proc_drafts import documents, service, synthesis, weekly
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, SYNTHESIS_READER_ROLES, Actor, DraftRejected,
    may_read,
)
from modules.proc_or import contract as or_contract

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
                     "uncomputed_total": 1, "uncomputed": [{"lot_id": "6.1", "lot": "AO 6, lot 1"}],
                     "alerts_total": 3, "alerts_urgent": 1}
        self.load = committee(("commission", date(2030, 6, 18), 5, 5), ("board", date(2030, 6, 24), 1, 3))
        self.counts = {"contracts": 6, "late_contracts": 4, "capped_contracts": 1, "not_computable": 0}
        self.pinned: date | None = AS_OF           # the AS_OF of the settings; None = unset
        self.today = AS_OF                          # what the server date would say
        self.synthesis_dates: list[date] = []
        self.phase_two_dates: list[date] = []
        self.committed, self.paid, self.undated = Decimal("5085000"), Decimal("3332000"), 0
        self.tenders_raise = False
        monkeypatch.setattr(kernel.config, "get_settings",
                            lambda: SimpleNamespace(as_of=self.pinned, today=lambda: self.today))
        monkeypatch.setattr(synthesis, "build_fields", self.build_fields)
        monkeypatch.setattr(contracts, "list_tenders", self.list_tenders)
        monkeypatch.setattr(insights, "rassed_phase_two", self.phase_two)

    def list_tenders(self, *a, **k):
        if self.tenders_raise:
            raise RuntimeError("tenders down")
        return self.tenders

    def build_fields(self, as_of):
        self.synthesis_dates.append(as_of)
        return dict(self.base)

    def phase_two(self, filters, include_risk, as_of=None):
        assert include_risk is True                          # the brief asks for risk readers' figures
        self.phase_two_dates.append(as_of)
        heading = insights.Heading(key="budget.empty")
        load, status = self.load
        return SimpleNamespace(
            committee_load=load, committee_load_status=status,
            penalties=SimpleNamespace(**self.counts),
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
    assert listed(weekly.build_weekly_fields(AS_OF, AS_OF)) == ["1"]


def test_j120_on_week_end_listed(world):
    world.tenders = [lot("1", SUNDAY)]
    assert listed(weekly.build_weekly_fields(AS_OF, AS_OF)) == ["1"]


def test_j120_day_after_week_end_not_listed(world):
    world.tenders = [lot("1", date(2030, 6, 24))]
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert (fields["expiring_total"], fields["expired_last_week_total"]) == (0, 0)


def test_j120_day_before_week_start_is_last_week(world):
    world.tenders = [lot("1", date(2030, 6, 16)), lot("2", date(2030, 6, 10)), lot("3", date(2030, 6, 9))]
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert listed(fields) == [] and fields["expiring_total"] == 0
    assert listed(fields, "expired_last_week") == ["2", "1"]      # last Monday and last Sunday in, the day before out
    assert fields["expired_last_week_total"] == 2


def test_signed_lot_never_listed(world):
    world.tenders = [lot("1", MONDAY, status="signed"), lot("2", date(2030, 6, 12), status="signed"),
                     lot("3", MONDAY, status="unsuccessful"), lot("4", MONDAY, status="under_evaluation")]
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert listed(fields) == ["4"] and fields["expired_last_week_total"] == 0


def test_expiring_list_capped_at_10_total_kept(world):
    world.tenders = [lot(str(n), SUNDAY) for n in range(1, 12)]        # 11 lots on the same day
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert len(fields["expiring_this_week"]) == 10 and fields["expiring_total"] == 11
    assert listed(fields) == [str(n) for n in range(1, 11)]              # lot order breaks the tie, 10 before 11 stays out


def test_expiring_sorted_by_j120_then_lot(world):
    world.tenders = [lot("9", SUNDAY), lot("10", MONDAY), lot("2.1", MONDAY), lot("2", MONDAY)]
    assert listed(weekly.build_weekly_fields(AS_OF, AS_OF)) == ["2", "2.1", "10", "9"]


def test_lot_without_j120_is_not_listed(world):
    world.tenders = [lot("1", None)]
    assert weekly.build_weekly_fields(AS_OF, AS_OF)["expiring_total"] == 0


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
        service.edit_draft(draft.id, {"penalty_contracts": 1}, PERSON, store=s)
    edited = service.edit_draft(draft.id, {"observations": "À suivre lundi."}, PERSON, store=s)
    assert edited.fields["observations"] == "À suivre lundi." and edited.fields["penalty_contracts"] == 6
    assert EDITABLE_FIELDS["weekly_brief"] == frozenset({"observations"})


def test_figures_equal_phase_two_and_synthesis(world, s):
    world.tenders = [lot("7", date(2030, 6, 20))]
    fields = weekly.weekly_brief(now=NOW, store=s).fields
    assert (fields["critical_total"], fields["alerts_total"], fields["alerts_urgent"]) == (2, 3, 1)
    assert fields["critical"] == world.base["critical"]
    assert (fields["penalty_contracts"], fields["penalty_late_contracts"], fields["penalty_capped_contracts"],
            fields["penalty_not_computable"]) == (6, 4, 1, 0)
    assert "penalty_total" not in fields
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
    sessions = weekly.build_weekly_fields(AS_OF, AS_OF)["sessions_this_week"]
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


# --- the week follows the Tunis clock, the facts follow one date ---------------------------------------------------

def test_pinned_as_of_does_not_freeze_the_week(world, s):
    first = weekly.weekly_brief(now=datetime(2030, 6, 24, 8, 0, tzinfo=UTC), store=s)
    second = weekly.weekly_brief(now=datetime(2030, 7, 1, 8, 0, tzinfo=UTC), store=s)
    assert (first.fields["week_start"], second.fields["week_start"]) == ("2030-06-24", "2030-07-01")
    assert first.target != second.target and first.id != second.id
    assert first.fields["as_of"] == second.fields["as_of"] == AS_OF.isoformat()      # the pinned date dates the facts


def test_week_is_the_tunis_date_not_utc(world, s):
    world.pinned = None
    # a Sunday 23:30 UTC is already Monday 00:30 in Tunis (UTC+1 all year)
    after = weekly.weekly_brief(now=datetime(2030, 7, 7, 23, 30, tzinfo=UTC), store=s)
    before = weekly.weekly_brief(now=datetime(2030, 7, 7, 22, 30, tzinfo=UTC), store=s)
    assert after.fields["week_start"] == "2030-07-08"
    assert before.fields["week_start"] == "2030-07-01"


def test_facts_date_reaches_every_builder(world, s):
    world.pinned, world.today = None, date(2030, 7, 7)           # the server date lags the Tunis date by one day
    fields = weekly.weekly_brief(now=datetime(2030, 7, 7, 23, 30, tzinfo=UTC), store=s).fields
    assert world.synthesis_dates == [date(2030, 7, 8)] and world.phase_two_dates == [date(2030, 7, 8)]
    assert fields["as_of"] == "2030-07-08"
    world.synthesis_dates.clear()
    world.phase_two_dates.clear()
    world.pinned = AS_OF
    fields = weekly.weekly_brief(now=datetime(2030, 7, 7, 23, 30, tzinfo=UTC), store=s).fields
    assert world.synthesis_dates == [AS_OF] and world.phase_two_dates == [AS_OF]
    assert fields["as_of"] == AS_OF.isoformat() and fields["week_start"] == "2030-07-08"


def test_uncomputed_risks_are_copied(world, s):
    fields = weekly.weekly_brief(now=NOW, store=s).fields
    assert fields["uncomputed_total"] == 1 and fields["uncomputed"] == world.base["uncomputed"]
    world.base = {**world.base, "uncomputed_total": None, "uncomputed": []}      # a failed batch: unknown, not zero
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert fields["uncomputed_total"] is None and fields["uncomputed"] == []
    draft = weekly.weekly_brief(now=NOW, store=s)
    assert draft.calculation.output["uncomputed_total"] is None
    assert {"uncomputed_total", "uncomputed"} <= REQUIRED_FIELDS["weekly_brief"]


def test_late_count_is_late_contracts_not_all_contracts(world):
    fields = weekly.build_weekly_fields(AS_OF, AS_OF)
    assert (fields["penalty_contracts"], fields["penalty_late_contracts"]) == (6, 4)
    assert fields["penalty_late_contracts"] != fields["penalty_contracts"]
    assert fields["penalty_not_computable"] == 0
    assert {"penalty_contracts", "penalty_late_contracts", "penalty_not_computable"} <= REQUIRED_FIELDS["weekly_brief"]
    assert "penalty_total" not in REQUIRED_FIELDS["weekly_brief"]


# --- the proofs: no contract money, no model call, over the real builders ------------------------------------------

_NUMBER_RUN = re.compile(r"\d(?:[\d   .,]*\d)?")


def _readings(run: str) -> set[Decimal]:
    """A digit run read both ways: `.` decimal with `,` thousands, and `,` decimal with `.` thousands."""
    squeezed = re.sub(r"[   ]", "", run)
    found = set()
    for text in (squeezed.replace(",", ""), squeezed.replace(".", "").replace(",", ".")):
        try:
            found.add(Decimal(text))
        except InvalidOperation:
            pass
    return found


def forbidden_found(value, forbidden: set[Decimal], path: str = "") -> list[str]:
    """Every place where a forbidden amount shows, as a number leaf or inside a string, under any formatting."""
    if isinstance(value, dict):
        return [hit for key, item in value.items() for hit in forbidden_found(item, forbidden, f"{path}.{key}")]
    if isinstance(value, (list, tuple)):
        return [hit for i, item in enumerate(value) for hit in forbidden_found(item, forbidden, f"{path}[{i}]")]
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, Decimal)):
        return [path] if Decimal(str(value)) in forbidden else []
    return [path] if any(_readings(run) & forbidden for run in _NUMBER_RUN.findall(str(value))) else []


def test_the_money_walker_flags_a_planted_amount():
    forbidden = {Decimal("9000")}
    assert forbidden_found({"a": [{"b": "retard: 9 000,000 TND"}]}, forbidden) == [".a[0].b"]
    assert forbidden_found({"a": Decimal("9000.000")}, forbidden) == [".a"]
    assert forbidden_found("9 000,00 TND", forbidden) and forbidden_found("9 000.0", forbidden)
    assert forbidden_found({"n": 0, "m": 12, "t": "2026-11-27, 3 contrats"}, forbidden) == []


@pytest.fixture
def real(monkeypatch, s):
    """No double: the real synthesis, phase 2 charts, proc_or schedule and risk batch run on the conftest synthetic
    data. Only the solver effort is lowered."""
    settings = or_contract.ORSettings(n_runs=200, solver_time_limit_s=2.0)
    monkeypatch.setattr(synthesis, "OR_SETTINGS", settings)
    monkeypatch.setattr("modules.insights.dashboard_phase2.OR_SETTINGS", settings)
    return kernel.config.get_settings().as_of


def forbidden_penalties(day: date) -> set[Decimal]:
    out = set()
    for line in execution.penalty_lines(day):
        out |= {line.penalty, line.uncapped, line.cap}
    out.discard(Decimal(0))
    assert out, "the sample contracts must carry a non-zero penalty for this proof to mean anything"
    return out


def test_fields_and_document_carry_no_contract_penalty_money(real, s):
    forbidden = forbidden_penalties(real)
    draft = weekly.weekly_brief(now=NOW, store=s)
    text = documents.docx_text(documents.build_docx(draft))
    assert "penalty_total" not in draft.fields
    assert forbidden_found(draft.fields, forbidden) == []
    assert forbidden_found(text, forbidden) == []
    assert "Pénalités" in text or "pénalit" in text.lower()         # the penalty line is there, in counts


def test_building_the_brief_logs_no_money(real, s, caplog, monkeypatch):
    forbidden = forbidden_penalties(real)
    probe_name = "modules.proc_drafts.probe"
    real_build = synthesis.build_fields

    def build_and_log(as_of):
        # the plant is emitted from inside the build, so the capture is proven to work during the call
        logging.getLogger(probe_name).debug("retard %s TND", f"{max(forbidden):,}".replace(",", " "))
        return real_build(as_of)

    def leaks(record):
        return forbidden_found([record.getMessage(), str(record.msg), [str(a) for a in record.args or ()]],
                               forbidden)

    monkeypatch.setattr(synthesis, "build_fields", build_and_log)
    with caplog.at_level(logging.DEBUG):
        weekly.weekly_brief(now=NOW, store=s)
    probe = [record for record in caplog.records if record.name == probe_name]
    assert len(probe) == 1 and leaks(probe[0])          # the plant was captured during the build and the scan flags it
    assert [leaks(record) for record in caplog.records if record.name != probe_name and leaks(record)] == []


def _model_spy(monkeypatch) -> list[str]:
    """Replace, in every loaded module, each public inference function (by identity, so a by-name import is caught
    too) with a recorder that records the call and raises."""
    from modules.inference import contract as inference_contract
    inference_service = importlib.import_module("modules.inference.service")   # not a contract: loaded by name
    originals = {}
    for module in (inference_contract, inference_service):
        for name, obj in vars(module).items():
            if isinstance(obj, types.FunctionType) and not name.startswith("_") and obj.__module__ == module.__name__:
                originals[id(obj)] = f"{module.__name__}.{name}"
    assert originals
    calls: list[str] = []

    def recorder(label):
        def record(*args, **kwargs):
            calls.append(label)
            raise AssertionError(f"model call {label}")
        return record

    for module in list(sys.modules.values()):
        for name, obj in list(getattr(module, "__dict__", {}).items()):
            if id(obj) in originals and isinstance(obj, types.FunctionType):
                monkeypatch.setattr(module, name, recorder(originals[id(obj)]))
    return calls


def test_the_model_spy_records_a_by_name_import(monkeypatch):
    from modules.inference.contract import generate    # noqa: F401  # imported by name before the spy is installed
    holder = types.ModuleType("spy_probe")
    holder.generate = generate
    monkeypatch.setitem(sys.modules, "spy_probe", holder)
    calls = _model_spy(monkeypatch)
    with pytest.raises(AssertionError):
        holder.generate(None)
    assert calls == ["modules.inference.contract.generate"]


def test_brief_with_real_builders_never_calls_a_model(real, s, monkeypatch):
    calls = _model_spy(monkeypatch)
    draft = weekly.weekly_brief(now=NOW, store=s)
    assert calls == []
    assert draft.fields["committee_load_status"] == "computed"                       # the scheduler really ran
    assert draft.fields["critical_total"] + draft.fields["uncomputed_total"] > 0     # the risk batch had open lots
    assert draft.fields["as_of"] == real.isoformat()


def test_server_date_lag_reaches_every_real_builder(real, s, monkeypatch):
    """The server date lags the Tunis date: every date-dependent proc_or call still gets the facts date."""
    settings = kernel.config.get_settings()
    lagging = date(2026, 11, 27)
    facts_day = date(2026, 11, 29)
    monkeypatch.setattr(settings, "as_of", None)                                     # AS_OF unset: the Tunis date rules
    monkeypatch.setattr(type(settings), "today", lambda self: lagging)
    assert settings.today() != facts_day
    seen: dict[str, list] = {"schedule": [], "save_all": [], "lot_risks_and_steps": []}
    real_schedule, real_save_all, real_batch = (or_contract.schedule, or_contract.save_all,
                                                or_contract.lot_risks_and_steps)

    def schedule(request, *args, **kwargs):
        seen["schedule"].append(request.as_of)
        return real_schedule(request, *args, **kwargs)

    def save_all(*args, **kwargs):
        seen["save_all"].append(kwargs.get("as_of"))
        return real_save_all(*args, **kwargs)

    def batch(*args, **kwargs):
        seen["lot_risks_and_steps"].append(kwargs.get("as_of"))
        return real_batch(*args, **kwargs)

    monkeypatch.setattr(or_contract, "schedule", schedule)
    monkeypatch.setattr(or_contract, "save_all", save_all)
    monkeypatch.setattr(or_contract, "lot_risks_and_steps", batch)
    fields = weekly.weekly_brief(now=datetime(2026, 11, 28, 23, 30, tzinfo=UTC), store=s).fields   # 29 Nov in Tunis
    assert fields["as_of"] == facts_day.isoformat()
    assert fields["committee_load_status"] == "computed"
    assert all(seen.values())               # every date-dependent builder really ran
    for name, dates in seen.items():
        assert set(dates) == {facts_day}, name
