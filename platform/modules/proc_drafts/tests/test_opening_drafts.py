"""The opening checklist and the opening minutes on the memory store: facts only from other modules' contracts,
every gap a visible blank, no decision proposed, same gate as the other kinds."""
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from kernel.results import RuleResult
from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import documents, service
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import MAX_TEXT_LENGTH, Actor, DraftNotFound, DraftRejected
from modules.proc_rules import contract as rules

AFI = timezone(timedelta(hours=1))
OFFICER = Actor(id="u-officer", name="Nom Affichable Fictif")
NOW = datetime(2030, 6, 20, 12, 0, tzinfo=UTC)
KINDS = ["opening_checklist", "opening_minutes"]
BUILDERS = {"opening_checklist": service.opening_checklist_from_tender,
            "opening_minutes": service.opening_minutes_from_tender}
BLANK = documents.BLANK


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    written: list[audit.AuditEvent] = []

    def record(event):
        audit.check_event(event)
        written.append(event)
        return event

    monkeypatch.setattr(audit, "record", record)
    return written


def lot(n=7, index=1, opening=None, **over):
    fields = dict(id=f"{n}.{index}", n=n, lot_index=index, lot=f"Lot fictif {index}", reference="REF-FICTIVE-X",
                  object="Objet fictif de test", nature="ordinary", opening=opening, status="published")
    fields.update(over)
    return contracts.TenderLot(**fields)


def hold(monkeypatch, lots):
    monkeypatch.setattr(contracts, "get_tender", lambda n: [x for x in lots if x.n == n])


def build(kind, s, n=7, now=NOW, **kw):
    return BUILDERS[kind](n, now=now, store=s, **kw)


def text(draft):
    return documents.docx_text(documents.build_docx(draft))


def rule(rule_id, status, source, kind="legal", value=None):
    return RuleResult(rule_id=rule_id, value=value, unit="date", formula="f", source=source, kind=kind,
                      status=status)


def fake_rules(monkeypatch, status="active", source="Art. 58", value=None):
    monkeypatch.setattr(rules, "deadline_for", lambda rule_id, trigger, *a, **k: rule(rule_id, status, source,
                                                                                    value=value))
    monkeypatch.setattr(rules, "get_deadline", lambda rule_id, *a, **k: rules.DeadlineRule(
        id=rule_id, kind="legal", source=source, status=status, days=None))


# ---- R1 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_unheld_facts_render_as_blanks(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=None, lot=None, reference=None, object=None, nature=None)])
    d = build(kind, s)
    body = text(d)
    for key in ("reference", "object", "nature", "opening", "opening_time"):
        assert d.fields[key] is None
    for label in ("Référence", "Objet", "Procédure", "Date d'ouverture", "Heure"):
        assert f"{label} : {BLANK}" in body
    assert "None" not in body
    if kind == "opening_checklist":
        assert documents.HAND_FILLED_HEADING in body
        for line in documents.HAND_FILLED_LINES:
            assert f"{line} : {BLANK}" in body
    else:
        assert f"Lieu de la séance : {BLANK}" in body and f"Membres présents : {BLANK}" in body
        assert "Plis reçus" in body


@pytest.mark.parametrize("kind", KINDS)
def test_every_digit_has_a_source(kind, s, monkeypatch):
    hold(monkeypatch, [lot(n=41, index=2, opening=None, lot=None, reference=None, object=None, nature=None)])
    fake_rules(monkeypatch, source="Art. 58")
    d = build(kind, s, n=41)
    allowed = {"41", "2", "58"}   # tender number, lot id "41.2", digit run of the source string
    assert {r for r in re.findall(r"\d+", text(d))} <= allowed


@pytest.mark.parametrize("kind", KINDS)
def test_every_digit_has_a_source_with_held_date_and_time(kind, s, monkeypatch):
    hold(monkeypatch, [lot(n=41, index=2, opening=datetime(2030, 6, 10, 9, 30), lot=None, reference=None,
                           object=None, nature=None)])
    fake_rules(monkeypatch, source="Art. 58")
    d = build(kind, s, n=41)
    # tender number, lot id "41.2", source string, then the opening date 10/06/2030 and the time 09:30
    allowed = {"41", "2", "58", "10", "06", "2030", "09", "30"}
    found = set(re.findall(r"\d+", text(d)))
    assert {"10", "06", "2030", "09", "30"} <= found   # the guard really exercises the date and the time
    assert found <= allowed


def test_fields_read_only_allowed_lot_attributes(s, monkeypatch):
    class Spy:
        def __init__(self, real):
            self._real, self.read = real, set()

        def __getattr__(self, name):
            self.read.add(name)
            return getattr(self._real, name)

    spy = Spy(lot(opening=datetime(2030, 7, 1, 10, 30)))
    monkeypatch.setattr(contracts, "get_tender", lambda n: [spy])
    for kind in KINDS:
        build(kind, s, now=datetime(2030, 8, 1, tzinfo=UTC))
        s = MemoryDraftStore()
    assert spy.read <= {"n", "id", "lot", "reference", "object", "nature", "opening"}


@pytest.mark.parametrize("kind", KINDS)
def test_held_opening_time_is_rendered(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 10, 30))])
    d = build(kind, s)
    assert d.fields["opening_time"] == "10:30"
    body = text(d)
    assert "Heure : 10:30" in body and f"Heure : {BLANK}" not in body
    assert "10/06/2030" in body


@pytest.mark.parametrize("kind", KINDS)
def test_midnight_opening_renders_time_as_blank(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10))])
    d = build(kind, s)
    assert d.fields["opening_time"] is None and d.fields["opening"] == "2030-06-10"
    body = text(d)
    assert f"Heure : {BLANK}" in body and "00:00" not in body and "10/06/2030" in body


# ---- R2 ------------------------------------------------------------------------------------------


def test_to_confirm_rule_is_labelled_and_cites_only_its_source(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0))])
    fake_rules(monkeypatch, status="to_confirm", source="Art. 58")
    body = text(build("opening_checklist", s))
    assert "à confirmer (catalogue non confirmé)" in body
    assert "Source : Art. 58 (version : non renseignée au catalogue)" in body
    assert "Nature de la règle : légal" in body
    assert "Art. 58 " not in body.replace("Art. 58 (version", "")   # no decree version beyond the fixed text


def test_active_rule_has_no_to_confirm_label(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0))])
    fake_rules(monkeypatch, status="active")
    body = text(build("opening_checklist", s))
    assert "à confirmer" not in body and "Statut : actif" in body


@pytest.mark.parametrize("nature", ["framework", None])
def test_unknown_nature_cites_nothing(nature, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0), nature=nature)])
    d = build("opening_checklist", s)
    assert d.fields["checks"] == [{"rule_id": None, "kind": None, "status": None, "source": None, "due": None}]
    body = text(d)
    assert "Procédure non identifiée" in body and "Art. 58" not in body and "Art. 51" not in body


def test_missing_documents_period_has_blank_due_and_note(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0))])
    d = build("opening_checklist", s)
    assert d.fields["missing_documents"]["rule_id"] == "missing_documents_period"
    assert d.fields["missing_documents"]["due"] is None
    assert f"Date limite : {BLANK} — délai fixé par la commission" in text(d)


def test_real_catalogue_status_is_copied(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0))])
    d = build("opening_checklist", s)
    item = d.fields["checks"][0]
    held = rules.get_deadline("opening_commission_invitation")
    assert (item["rule_id"], item["status"], item["source"], item["kind"]) == (held.id, held.status, held.source,
                                                                               held.kind)


def test_simplified_uses_working_day_invitation_rule(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 1, 10, 0), nature="simplified")])
    d = build("opening_checklist", s)
    assert d.fields["checks"][0]["rule_id"] == "simplified_commission_invitation"
    assert d.fields["checks"][0]["source"] == rules.get_deadline("simplified_commission_invitation").source


def test_invitation_due_is_three_days_before_opening(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 7, 10, 10, 0))])
    d = build("opening_checklist", s)
    assert d.fields["checks"][0]["due"] == "2030-07-07"
    assert "Date limite : 07/07/2030" in text(d)
    assert d.calculation.output["invitation_due"] == "2030-07-07"


def test_checklist_without_opening_has_blank_due(s, monkeypatch):
    hold(monkeypatch, [lot(opening=None)])
    d = build("opening_checklist", s)
    item = d.fields["checks"][0]
    assert item["rule_id"] == "opening_commission_invitation" and item["due"] is None
    assert f"Date limite : {BLANK}" in text(d)


# ---- R3 ------------------------------------------------------------------------------------------

STEMS = ("attribu", "adjudica", "élimin", "retenu", "classement", "moins-disant")


def test_minutes_never_carry_post_award_facts(s, monkeypatch):
    sentinel = dict(awardee="SENTINELLE-TITULAIRE", amount_tnd=987654.321, commission_opinion="SENTINELLE-AVIS",
                    board_number="SENTINELLE-CA", board_opinion="SENTINELLE-CA-AVIS",
                    board_date=datetime(2031, 1, 2), signature_date=datetime(2031, 1, 3))
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0), **sentinel)])
    for kind in KINDS:
        d = build(kind, MemoryDraftStore())
        dump = d.model_dump_json() + text(d)
        for marker in ("SENTINELLE", "987654", "2031"):
            assert marker not in dump


def test_minutes_propose_no_decision(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    body = text(build("opening_minutes", s))
    assert documents.MINUTES_SCOPE_NOTE in body
    rest = body.replace(documents.MINUTES_SCOPE_NOTE, "").lower()
    for stem in STEMS:
        assert stem not in rest


def test_minutes_copy_held_decision_words_verbatim_and_add_none(s, monkeypatch):
    obj = "Étude d'attribution et d'élimination des risques"
    label = "Lot retenu pour le classement moins-disant"
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0), object=obj, lot=label)])
    body = text(build("opening_minutes", s))
    assert obj in body and label in body
    rest = body.replace(documents.MINUTES_SCOPE_NOTE, "").replace(obj, "").replace(label, "").lower()
    for stem in STEMS:
        assert stem not in rest


# ---- R4 ------------------------------------------------------------------------------------------


def test_minutes_refused_one_minute_before_held_time(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 20, 10, 30))])
    with pytest.raises(DraftRejected, match="n'a pas encore eu lieu"):
        build("opening_minutes", s, now=datetime(2030, 6, 20, 10, 29, tzinfo=AFI))
    assert service.list_drafts(store=s) == []


def test_minutes_accepted_at_held_time(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 20, 10, 30))])
    assert build("opening_minutes", s, now=datetime(2030, 6, 20, 10, 30, tzinfo=AFI)).status == "pending"


def test_minutes_refused_day_before_date_only_opening(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 20))])
    with pytest.raises(DraftRejected):
        build("opening_minutes", s, now=datetime(2030, 6, 19, 23, 59, tzinfo=AFI))


def test_minutes_accepted_on_date_only_opening_day(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 20))])
    assert build("opening_minutes", s, now=datetime(2030, 6, 19, 23, 0, tzinfo=UTC)).status == "pending"


def test_minutes_accepted_without_opening_date(s, monkeypatch):
    hold(monkeypatch, [lot(opening=None)])
    d = build("opening_minutes", s)
    body = text(d)
    assert f"Date d'ouverture : {BLANK}" in body and f"Heure : {BLANK}" in body


def test_minutes_refused_when_one_lot_is_still_in_the_future(s, monkeypatch):
    hold(monkeypatch, [lot(index=1, opening=datetime(2030, 6, 1, 10, 0)),
                       lot(index=2, opening=datetime(2030, 7, 1, 10, 0))])
    with pytest.raises(DraftRejected):
        build("opening_minutes", s)


def test_checklist_has_no_date_condition(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2035, 1, 1, 10, 0))])
    assert build("opening_checklist", s).status == "pending"


# ---- R5 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_facts_are_not_editable(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    assert d.fields["opening_time"] == "09:00"
    fact_keys = set(d.fields) - {"observations"}
    assert {"opening", "opening_time", "lots", "missing_documents", "reference", "tender_n"} <= fact_keys
    if kind == "opening_checklist":
        assert "checks" in fact_keys
    before = dict(d.fields)
    for field in sorted(fact_keys):
        with pytest.raises(DraftRejected, match="calculés"):
            service.edit_draft(d.id, {field: "x"}, OFFICER, now=NOW, store=s)
        assert service.get_draft(d.id, store=s).draft.version == 1
        assert service.get_draft(d.id, store=s).draft.fields == before, field
    with pytest.raises(DraftRejected, match="calculés"):   # a fact mixed with the editable key refuses the whole edit
        service.edit_draft(d.id, {"observations": "ok", "opening_time": "23:59"}, OFFICER, now=NOW, store=s)
    assert service.get_draft(d.id, store=s).draft.fields == before


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("delta,accepted", [(0, True), (1, False)])
def test_observations_length_limit(kind, delta, accepted, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    value = "a" * (MAX_TEXT_LENGTH + delta)
    assert MAX_TEXT_LENGTH == 2000
    if accepted:
        assert service.edit_draft(d.id, {"observations": value}, OFFICER, now=NOW,
                                  store=s).fields["observations"] == value
    else:
        with pytest.raises(DraftRejected):
            service.edit_draft(d.id, {"observations": value}, OFFICER, now=NOW, store=s)
        assert service.get_draft(d.id, store=s).draft.version == 1


@pytest.mark.parametrize("kind", KINDS)
def test_pending_draft_keeps_original_facts_when_tender_changes(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0), object="Objet initial fictif")])
    first = build(kind, s)
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 12, 14, 0), object="Objet modifié fictif")])
    again = build(kind, s)
    assert again.id == first.id and again.fields == first.fields
    assert again.fields["object"] == "Objet initial fictif" and again.fields["opening"] == "2030-06-10"
    assert len(service.list_drafts(store=s)) == 1


def test_minutes_missing_documents_rule_from_real_catalogue(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build("opening_minutes", s)
    held = rules.get_deadline("missing_documents_period")
    item = d.fields["missing_documents"]
    assert (item["rule_id"], item["status"], item["source"], item["kind"]) == (held.id, held.status, held.source,
                                                                               held.kind)
    assert (held.status, held.source) == ("to_confirm", "Art. 60")
    body = text(d)
    assert f"Source : {held.source} (version : non renseignée au catalogue)" in body
    assert "à confirmer" in body and "Statut : actif" not in body and "actif" not in body
    assert "Art. 60 " not in body.replace("Art. 60 (version", "")   # no version cited


@pytest.mark.parametrize("kind", KINDS)
def test_observations_are_editable(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    e = service.edit_draft(d.id, {"observations": "Remarque fictive."}, OFFICER, now=NOW, store=s)
    assert e.fields["observations"] == "Remarque fictive." and "Remarque fictive." in text(e)


# ---- R6 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_lifecycle_is_recorded(kind, s, trail, monkeypatch):
    hold(monkeypatch, [lot(n=7, opening=datetime(2030, 6, 10, 9, 0)), lot(n=8, opening=datetime(2030, 6, 10, 9, 0))])
    first = build(kind, s, n=7)
    service.edit_draft(first.id, {"observations": "Texte libre fictif"}, OFFICER, now=NOW, store=s)
    service.decide(first.id, "validated", OFFICER, note="Note de décision fictive", now=NOW, store=s)
    second = build(kind, s, n=8)
    service.decide(second.id, "discarded", OFFICER, now=NOW, store=s)
    assert [e.action for e in service.get_draft(first.id, store=s).history] == ["created", "edited", "validated"]
    assert [e.action for e in service.get_draft(second.id, store=s).history] == ["created", "discarded"]
    assert len(trail) == 5
    mine = [e for e in trail if e.details["kind"] == kind]
    assert [e.action for e in mine] == ["proc_drafts.draft_created", "proc_drafts.draft_edited",
                                        "proc_drafts.draft_validated", "proc_drafts.draft_created",
                                        "proc_drafts.draft_discarded"]
    for e, draft, n in zip(mine, [first] * 3 + [second] * 2, [7] * 3 + [8] * 2):
        assert e.target == f"draft:{draft.id}"
        assert [(x.kind, x.ref) for x in e.sources] == [("record", f"tender:{n}")]
    for e in mine:
        assert set(e.details) == {"kind", "version", "status"}
        assert e.details["kind"] == kind and isinstance(e.details["version"], int)
        assert e.details["status"] in {"pending", "validated", "discarded"}
    created = mine[0]
    assert created.calculation.name == kind and created.calculation.version == "1"
    assert set(created.calculation.inputs) == {"tender_n", "lot_ids", "opening", "opening_time"}
    assert set(created.calculation.output) == {"rule_ids", "rule_statuses", "invitation_due"}
    assert created.calculation.inputs["opening_time"] == "09:00"
    if kind == "opening_minutes":
        assert created.calculation.output["invitation_due"] is None


@pytest.mark.parametrize("kind", KINDS)
def test_audit_carries_no_wording(kind, s, trail, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    service.edit_draft(d.id, {"observations": "Observation secrète fictive"}, OFFICER, now=NOW, store=s)
    service.decide(d.id, "validated", OFFICER, note="Note secrète fictive", now=NOW, store=s)
    assert len(trail) == 3
    for e in trail:
        dump = e.model_dump_json()
        for wording in ("Objet fictif de test", "Observation secrète fictive", "Note secrète fictive",
                        "Nom Affichable Fictif", "REF-FICTIVE-X", "Lot fictif"):
            assert wording not in dump


# ---- R7 ------------------------------------------------------------------------------------------


def test_no_model_call_in_proc_drafts():
    root = Path(service.__file__).parent
    files = [p for p in root.rglob("*.py") if "tests" not in p.parts]
    assert any(p.name == "documents.py" for p in files)
    for path in files:
        source = path.read_text(encoding="utf-8").lower()
        for banned in ("inference", "openai", "anthropic", "ollama", "langchain"):
            assert banned not in source, f"{path.name} mentions {banned}"


# ---- R8 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_one_pending_per_tender_and_kind(kind, s, trail, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    first = build(kind, s)
    assert build(kind, s).id == first.id and len(service.list_drafts(store=s)) == 1
    assert len(trail) == 1
    assert first.target == "tender:7"
    assert first.title.endswith("AO 7")


@pytest.mark.parametrize("kind", KINDS)
def test_both_documents_marked_projet_a_valider(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    body = text(d)
    assert body.count(documents.BANNER_PENDING) == 2 and "projet à valider" in body
    service.decide(d.id, "validated", OFFICER, now=NOW, store=s)
    assert documents.BANNER_PENDING not in text(s.get(d.id))
    assert "Validé par" in text(s.get(d.id))


@pytest.mark.parametrize("kind", KINDS)
def test_document_content_is_stable(kind, s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    name1, data1 = service.render_document(d.id, store=s)
    time.sleep(1.1)
    name2, data2 = service.render_document(d.id, store=s)
    assert name1 == name2 and documents.docx_text(data1) == documents.docx_text(data2)


# ---- tender shape ----------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_unknown_tender_not_found(kind, s, monkeypatch):
    hold(monkeypatch, [])
    with pytest.raises(DraftNotFound, match="Appel d'offres inconnu"):
        build(kind, s, n=999)


@pytest.mark.parametrize("kind", KINDS)
def test_lots_with_different_openings_blank_the_header_date(kind, s, monkeypatch):
    hold(monkeypatch, [lot(index=2, opening=datetime(2030, 6, 12, 9, 0)),
                       lot(index=1, opening=datetime(2030, 6, 10, 9, 0))])
    d = build(kind, s)
    f = d.fields
    assert f["opening"] is None and f["opening_time"] is None and f["opening_varies"] is True
    assert [x["id"] for x in f["lots"]] == ["7.1", "7.2"]
    body = text(d)
    assert f"Date d'ouverture : {BLANK} — différentes selon les lots, voir le tableau" in body
    assert "10/06/2030" in body and "12/06/2030" in body


@pytest.mark.parametrize("kind", KINDS)
def test_lots_same_date_different_times_keep_date_blank_time(kind, s, monkeypatch):
    hold(monkeypatch, [lot(index=1, opening=datetime(2030, 6, 10, 9, 0)),
                       lot(index=2, opening=datetime(2030, 6, 10, 11, 15))])
    d = build(kind, s)
    assert d.fields["opening"] == "2030-06-10" and d.fields["opening_time"] is None
    assert d.fields["opening_varies"] is True
    body = text(d)
    assert "Date d'ouverture : 10/06/2030" in body
    assert f"Heure : {BLANK} — différentes selon les lots, voir le tableau" in body
    assert "09:00" in body and "11:15" in body


def test_some_lots_without_opening_blank_the_header_date(s, monkeypatch):
    hold(monkeypatch, [lot(index=1, opening=datetime(2030, 6, 10, 9, 0)), lot(index=2, opening=None)])
    d = build("opening_checklist", s)
    assert d.fields["opening"] is None and d.fields["opening_varies"] is False
    assert d.fields["checks"][0]["due"] is None


def test_lot_without_label_renders_blank(s, monkeypatch):
    hold(monkeypatch, [lot(lot=None, opening=datetime(2030, 6, 10, 9, 0))])
    d = build("opening_checklist", s)
    assert d.fields["lots"][0]["label"] is None and BLANK in text(d)


def test_aware_opening_is_converted_to_afi_time(s, monkeypatch):
    hold(monkeypatch, [lot(opening=datetime(2030, 6, 10, 8, 30, tzinfo=UTC))])
    d = build("opening_checklist", s)
    assert d.fields["opening"] == "2030-06-10" and d.fields["opening_time"] == "09:30"
