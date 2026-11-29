"""The Dalila Monday brief draft on the memory store: figures copied from the insights contract, a held cell absent
and never 0, one draft per week and data, Monday boundary, no visitor word, pending until a person decides.
`insights.dalila_dashboard` and `dalila_phase_two` are replaced by invented payloads built from the real models."""
import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import pytest

import kernel.config
from modules.audit import contract as audit
from modules.insights import contract as insights
from modules.proc_drafts import dalila_weekly, documents, service
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DALILA_BRIEF_READER_ROLES, DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, Actor, DraftRejected,
    may_read,
)

KIND = "dalila_weekly_brief"
AS_OF = date(2030, 6, 19)                   # a Wednesday
MONDAY = date(2030, 6, 17)
D1, D2 = date(2030, 6, 11), date(2030, 6, 12)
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


class World:
    def __init__(self, monkeypatch):
        self.today = AS_OF
        self.journey = [insights.DalilaJourneyStep(step="governorate", day=D1, n_events=30, n_sessions=10),
                        insights.DalilaJourneyStep(step="zone", day=D1, n_events=20, n_sessions=8, continuation=0.8)]
        self.language = [insights.DalilaLanguageCell(language="fr", day=D1, n_events=40, n_sessions=9)]
        self.channel = insights.DalilaChannelView(status="ok", cells=[])
        self.unmet = [insights.DalilaCell(day=D1, value="", n_events=3, n_sessions=5)]
        self.unanswered = [insights.UnansweredDay(day=D1, unanswered=5, turns=20, rate=0.25)]
        self.rows = [insights.DemandSupplyRow(zone_code=1, zone_name_fr="Zone du port", zone_name_ar=None,
                                              supply_lots=4, supply_area_m2=20000, supply_area_missing=0,
                                              demand_searches=12, released_days=1),
                     insights.DemandSupplyRow(zone_code=2, zone_name_fr=None, zone_name_ar=None, supply_lots=1,
                                              supply_area_m2=0, supply_area_missing=0, demand_searches=None,
                                              released_days=0)]
        self.down = False
        self.windows: list[tuple[date, date]] = []
        monkeypatch.setattr(kernel.config, "get_settings", lambda: SimpleNamespace(today=lambda: self.today))
        monkeypatch.setattr(insights, "dalila_dashboard", self.dashboard)
        monkeypatch.setattr(insights, "dalila_phase_two", self.phase_two)

    def dashboard(self, day_from, day_to):
        if self.down:
            raise RuntimeError("down")
        self.windows.append((day_from, day_to))
        return insights.DalilaDashboard(
            day_from=day_from, day_to=day_to,
            demand_supply=insights.DemandSupply(rows=self.rows),
            unmet_demand=insights.UnmetDemand(daily_total=self.unmet, by_zone=[], by_governorate=[],
                                              by_area_band=[], by_outcome=[]),
            sector_trends=insights.SectorTrends(cells=[]),
            unanswered=insights.Unanswered(by_outcome=[], days=self.unanswered))

    def phase_two(self, day_from, day_to):
        return insights.DalilaPhaseTwoPayload(
            day_from=day_from, day_to=day_to, journey=self.journey, language=self.language, channel=self.channel,
            incentives=insights.DalilaIncentiveView(status="not_collected"))

    def empty(self):
        self.journey, self.language, self.unmet, self.unanswered = [], [], [], []
        self.rows = [self.rows[1]]


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def brief(s, **kw):
    return dalila_weekly.dalila_weekly_brief(now=NOW, store=s, **kw)


def test_figures_equal_the_insights_contract(world, s):
    f = brief(s).fields
    assert [(c["step"], c["n_sessions"], c["continuation"]) for c in f["journey"]] == [
        ("governorate", 10, None), ("zone", 8, 0.8)]
    assert [(c["language"], c["n_sessions"]) for c in f["language"]] == [("fr", 9)]
    assert f["unanswered_days"] == [{"day": "2030-06-11", "unanswered": 5, "turns": 20, "rate": 0.25}]
    assert [(z["zone_code"], z["demand_searches"], z["supply_lots"]) for z in f["demand_zones"]] == [(1, 12, 4)]
    assert (f["unmet_daily"][0]["n_events"], f["min_sessions"], f["no_data"]) == (3, insights.MIN_SESSIONS, False)
    assert (f["channel_status"], f["incentives_status"]) == ("ok", "not_collected")


def test_a_withheld_cell_is_absent_not_zero(world, s):  # zone 2 has demand None: no zero line
    f = brief(s).fields
    assert 2 not in [z["zone_code"] for z in f["demand_zones"]]
    assert 0 not in [c["n_sessions"] for c in f["journey"] + f["language"]]


def test_window_is_the_previous_monday_to_sunday(world, s):
    f = brief(s).fields
    assert world.windows == [(date(2030, 6, 10), date(2030, 6, 16))]
    assert (f["week_start"], f["window_from"], f["window_to"], f["iso_week"]) == (
        "2030-06-17", "2030-06-10", "2030-06-16", "2030-W25")


@pytest.mark.parametrize("today, start", [
    (date(2030, 6, 17), date(2030, 6, 17)),     # Monday is its own week start
    (date(2030, 6, 16), date(2030, 6, 10)),     # Sunday still belongs to the week before
    (date(2030, 6, 23), date(2030, 6, 17)),
    (date(2030, 6, 24), date(2030, 6, 24)),     # next Monday: a new week
])
def test_week_start_boundary(world, s, today, start):
    world.today = today
    assert brief(s).fields["week_start"] == start.isoformat()
    assert dalila_weekly.week_start(today) == start


def test_rebuilding_the_same_week_gives_one_draft(world, s):
    first, second = brief(s), brief(s)
    assert first.id == second.id and len(service.list_drafts(store=s)) == 1
    assert first.target.startswith("dalila_weekly:2030-06-17:")


def test_a_new_week_gives_a_new_draft(world, s):
    first = brief(s)
    world.today = AS_OF + timedelta(days=7)
    second = brief(s)
    assert first.id != second.id and second.target.startswith("dalila_weekly:2030-06-24:")


def test_other_figures_same_week_give_another_target(world, s):
    first = brief(s)
    world.language = [insights.DalilaLanguageCell(language="ar", day=D2, n_events=1, n_sessions=6)]
    assert brief(s).target != first.target


def test_created_pending_and_labelled(world, s):
    d = brief(s)
    assert (d.status, d.label, d.created_by, d.version) == ("pending", "projet à valider", "system", 1)
    assert "(projet à valider)" in d.title


def test_no_data_is_stated_not_zero(world, s):
    world.empty()
    d = brief(s)
    assert d.fields["no_data"] is True
    assert d.fields["journey"] == d.fields["language"] == d.fields["demand_zones"] == []
    text = _document_text(d)
    assert "Aucune donnée publiable" in text and "Non publié." in text


def test_no_visitor_text_or_ids_in_the_payload(world, s):
    d = brief(s)
    text = json.dumps(d.fields, ensure_ascii=False).lower()
    for key in ("device", "conversation", "session_ref", "text", "transcript", "referrer", "utm", "country"):
        assert key not in text
    cells = d.fields["journey"] + d.fields["language"]
    assert all(set(c) <= {"step", "language", "day", "n_sessions", "continuation"} for c in cells)


def test_unavailable_insights_raise_draft_rejected(world, s):
    world.down = True
    with pytest.raises(DraftRejected):
        brief(s)
    assert service.list_drafts(store=s) == []


def test_only_the_observations_are_editable_and_start_empty(world, s):
    d = brief(s)
    assert EDITABLE_FIELDS[KIND] == {"observations"} and d.fields["observations"] == ""
    assert not {"observations"} & REQUIRED_FIELDS[KIND]
    with pytest.raises(DraftRejected):
        service.edit_draft(d.id, {"journey": "x"}, PERSON, now=NOW, store=s)
    edited = service.edit_draft(d.id, {"observations": "À suivre."}, PERSON, now=NOW, store=s)
    assert edited.fields["observations"] == "À suivre." and edited.fields["journey"] == d.fields["journey"]


def test_a_person_validates_and_nothing_is_sent(world, s):
    d = brief(s)
    assert service.decide(d.id, "validated", PERSON, now=NOW, store=s).status == "validated"
    assert not [n for n in dir(dalila_weekly) if n.startswith(("send", "notify", "email"))]


def test_readers_are_the_dalila_insight_readers():
    assert KIND in DRAFT_KINDS and KIND_READERS[KIND] == DALILA_BRIEF_READER_ROLES
    assert may_read(KIND, ["afi_agent"]) and may_read(KIND, ["dalila_admin"])
    assert not may_read(KIND, ["director_general"]) and not may_read(KIND, ["procurement_officer"])


def test_dalila_roles_cannot_read_the_other_kinds():
    for kind in DRAFT_KINDS:
        if kind != KIND:
            assert not may_read(kind, ["afi_agent"]) and not may_read(kind, ["dalila_admin"]), kind


def test_creation_is_audited_once(world, s, trail):
    brief(s)
    brief(s)
    assert len(trail) == 1


def _document_text(draft) -> str:
    import io

    from docx import Document
    doc = Document(io.BytesIO(documents.build_docx(draft)))
    return "\n".join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])


def test_document_carries_the_label_and_the_cells(world, s):
    text = _document_text(brief(s))
    assert "projet à valider" in text.lower() and "80 %" in text and "Zone du port" in text
    assert "Non collecté." in text            # incentives
