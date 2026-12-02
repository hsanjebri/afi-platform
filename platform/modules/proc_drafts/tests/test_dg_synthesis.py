"""The Director General synthesis draft on the memory store: critical lots ranked as the briefing ranks them, caps with
their counts, failure parity, alerts kept with their qualification, recommendations from the save results, the same
gate as the other kinds. proc_or and proc_contracts are replaced by invented lots; no real data is read."""
import json
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest

import kernel.config
from modules.audit import contract as audit
from modules.proc_contracts import contract as contracts
from modules.proc_drafts import documents, service, synthesis
from modules.proc_drafts.adapters.memory import MemoryDraftStore
from modules.proc_drafts.contract import (
    DRAFT_KINDS, EDITABLE_FIELDS, KIND_READERS, REQUIRED_FIELDS, SYNTHESIS_READER_ROLES, Actor, DraftRejected,
    may_read,
)
from modules.proc_or import contract as or_contract

AS_OF = date(2030, 6, 20)
NOW = datetime(2030, 6, 20, 12, 0, tzinfo=UTC)
J120 = date(2030, 7, 15)
PERSON = Actor(id="u-officer", name="Nom Affichable Fictif")
RESTRICTED_KINDS = {"dg_synthesis", "preparation_checklist", "weekly_brief", "commission_minutes"}  # the kinds only SYNTHESIS_READER_ROLES read
DALILA_KIND = "dalila_weekly_brief"                                             # read by the Dalila readers only (#40)


@pytest.fixture
def s():
    return MemoryDraftStore()


@pytest.fixture(autouse=True)
def trail(monkeypatch):
    """audit.record captured; like the real one, a second event with the same dedupe key returns the stored one."""
    written: dict[str, audit.AuditEvent] = {}

    def record(event):
        audit.check_event(event)
        return written.setdefault(event.dedupe_key, event)

    monkeypatch.setattr(audit, "record", record)
    return written


class World:
    """What the contracts return, replaced one piece at a time by a test."""

    def __init__(self, monkeypatch):
        self.risks: list = []
        self.tenders: list = []
        self.alerts: list = []
        self.saves: list = []
        self.steps: dict = {}          # lot id -> remaining bottleneck step of its critical path
        self.failed_lots: set = set()  # lot ids the batched call reports as failed
        self.chunk_raises = False      # every batched call raises
        self.batches: list[list[str]] = []
        self.save_raises = False
        self.calls: list[str] = []
        self.save_dates: list = []
        monkeypatch.setattr(kernel.config, "get_settings", lambda: SimpleNamespace(today=lambda: AS_OF))
        monkeypatch.setattr(or_contract, "lot_risks_and_steps", self.lot_risks_and_steps)
        monkeypatch.setattr(or_contract, "save_all", self.save_all)
        monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: self.tenders or [
            tender_lot(r.lot_id, status=r.status) for r in self.risks])
        monkeypatch.setattr(contracts, "list_alerts", lambda as_of=None, *a, **k: self.alerts)

    def lot_risks_and_steps(self, lot_ids, settings=None, lots=None, as_of=None):
        self.batches.append(list(lot_ids))
        if self.chunk_raises:
            raise RuntimeError("batch failed")
        by_id = {r.lot_id: r for r in self.risks}
        found = [x for x in lot_ids if x in by_id and x not in self.failed_lots]
        return SimpleNamespace(
            lots=[SimpleNamespace(lot_id=x, risk=by_id[x], critical_path=SimpleNamespace(
                lot_id=x, remaining_bottleneck_step=self.steps.get(x))) for x in found],
            failed=[SimpleNamespace(lot_id=x, error="RuntimeError") for x in lot_ids if x not in found],
            run_info=SimpleNamespace(as_of=AS_OF))

    def save_all(self, threshold=0.5, settings=None, as_of=None):
        self.save_dates.append(as_of)
        if self.save_raises:
            raise RuntimeError("save failed")
        return self.saves


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


def lot_risk(lot_id, risk=0.8, days_left=20, flags=(), step="opening", status="published", simulated=True):
    n = int(lot_id.split(".")[0])
    return or_contract.LotRisk(lot_id=lot_id, n=n, lot=None, status=status, j120=J120, days_left=days_left,
                               risk=risk, simulated=simulated, current_step=step, elapsed_days=None,
                               flags=list(flags))


def tender_lot(lot_id, status="published", **over):
    n = int(lot_id.split(".")[0])
    return contracts.TenderLot(id=lot_id, n=n, lot_index=int(lot_id.split(".")[1]) if "." in lot_id else None,
                               status=status, **over)


def alert(lot_id="1.1", milestone="j120", level="reminder", kind="contractual", rule_status="active", flags=(),
          message="AO 1, lot 1 : J120 dans 5 jours (25/06/2030).", legal=None, days_left=5):
    n = int(lot_id.split(".")[0])
    return contracts.Alert(lot_id=lot_id, n=n, lot_label=f"AO {n}, lot {lot_id.split('.')[1]}", milestone=milestone,
                           due=date(2030, 6, 25), days_left=days_left, level=level, rule_id="rule_x", kind=kind,
                           rule_status=rule_status, source="Source fictive", audience=["procurement_officer"],
                           message=message, flags=list(flags), legal_reference=legal)


def make(s, **kw):
    return synthesis.dg_synthesis("u-1", NOW, store=s, **kw)


def text(draft):
    return documents.docx_text(documents.build_docx(draft))


def ids(draft):
    return [x["lot_id"] for x in draft.fields["critical"]]


def test_build_fields_dates_the_risk_batch(world, monkeypatch):
    monkeypatch.setattr(or_contract, "MAX_LOTS_PER_CALL", 2)
    world.risks = [lot_risk(f"{i}.1", 0.9) for i in (1, 2, 3, 4, 5)]
    real = world.lot_risks_and_steps
    seen: list = []

    def spy(lot_ids, settings=None, lots=None, as_of=None):
        seen.append(as_of)
        return real(lot_ids, settings, lots, as_of)

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", spy)
    given = date(2031, 1, 15)
    synthesis.build_fields(given)
    assert seen == [given, given, given]


def test_risk_date_is_not_the_server_date(world, monkeypatch):
    world.risks = [lot_risk("1.1", 0.9)]
    seen: list = []
    real = world.lot_risks_and_steps

    def spy(lot_ids, settings=None, lots=None, as_of=None):
        seen.append(as_of)
        return real(lot_ids, settings, lots, as_of)

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", spy)
    given = date(2031, 1, 15)
    assert kernel.config.get_settings().today() != given
    synthesis.build_fields(given)
    assert seen == [given]


# ---- selection and order ---------------------------------------------------------------------------


def test_critical_lots_ranked_by_risk_then_days_left_then_lot(s, world):
    world.risks = [lot_risk("10.1", 0.7, 5), lot_risk("2.2", 0.7, 9), lot_risk("2.1", 0.7, 9),
                   lot_risk("3.1", 0.95, 30), lot_risk("4.1", 0.7, 2), lot_risk("5.1", 0.7, None)]
    assert ids(make(s)) == ["3.1", "4.1", "10.1", "2.1", "2.2", "5.1"]


def test_threshold_boundary(s, world):
    world.risks = [lot_risk("1.1", 0.4999), lot_risk("2.1", 0.5), lot_risk("3.1", 0.1, flags=["expired"]),
                   lot_risk("4.1", 0.0)]
    draft = make(s)
    assert ids(draft) == ["2.1", "3.1"]
    assert draft.fields["critical_total"] == 2
    expired = next(x for x in draft.fields["critical"] if x["lot_id"] == "3.1")
    assert expired["expired"] is True
    assert draft.fields["open_lots"] == 4


def test_synthesis_threshold_is_proc_or_threshold():
    assert synthesis.CRITICAL_THRESHOLD is or_contract.CRITICAL_THRESHOLD


def test_not_open_lots_are_ignored(s, world):
    world.risks = [lot_risk("1.1", 0.9, status="signed"), lot_risk("2.1", 0.9)]
    draft = make(s)
    assert ids(draft) == ["2.1"]
    assert draft.fields["open_lots"] == 1


@pytest.mark.parametrize("count,listed,left_out", [(11, 10, 1), (10, 10, 0), (9, 9, 0)])
def test_cap_ten_and_not_listed_count(s, world, count, listed, left_out):
    world.risks = [lot_risk(f"{i}.1", 0.9) for i in range(1, count + 1)]
    draft = make(s)
    assert len(draft.fields["critical"]) == listed
    assert draft.fields["critical_total"] == count
    assert draft.fields["not_listed"] == left_out
    assert ("Non listés : 1" in text(draft)) == (left_out == 1)


def test_uncomputed_lot_listed_never_numbered(s, world):
    world.risks = [lot_risk("1.1", 0.9), lot_risk("1.2", None, flags=["missing_j120"])]
    draft = make(s)
    assert ids(draft) == ["1.1"]
    assert draft.fields["uncomputed"] == ["AO 1, lot 2"]
    assert draft.fields["uncomputed_total"] == 1
    assert "AO 1, lot 2" in text(draft)


def test_failing_lot_is_uncomputed_and_its_sibling_computed(s, world):
    world.risks = [lot_risk("1.1", 0.9), lot_risk("1.2", 0.8), lot_risk("2.1", 0.7), lot_risk("9.1", 0.9, status="signed")]
    world.failed_lots = {"1.1"}
    draft = make(s)
    assert ids(draft) == ["1.2", "2.1"]
    assert draft.fields["uncomputed"] == ["AO 1, lot 1"]
    assert draft.fields["uncomputed_total"] == 1
    assert draft.fields["open_lots"] == 3
    assert world.batches == [["1.1", "1.2", "2.1"]]   # one call; a closed lot is not asked for


def test_failing_chunk_makes_only_its_lots_uncomputed(s, world, monkeypatch):
    monkeypatch.setattr(or_contract, "MAX_LOTS_PER_CALL", 2)
    world.risks = [lot_risk(f"{i}.1", 0.9) for i in (1, 2, 3, 4, 5)]
    real = world.lot_risks_and_steps

    def flaky(lot_ids, *a, **k):
        if lot_ids[0] == "3.1":
            world.batches.append(list(lot_ids))
            raise RuntimeError("batch failed")
        return real(lot_ids, *a, **k)

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", flaky)
    draft = make(s)
    assert ids(draft) == ["1.1", "2.1", "5.1"]
    assert draft.fields["uncomputed"] == ["AO 3, lot 1", "AO 4, lot 1"]
    assert world.batches == [["1.1", "2.1"], ["3.1", "4.1"], ["5.1"]]   # sorted ids, no retry


def test_every_call_failing_makes_all_lots_uncomputed(s, world):
    world.risks = [lot_risk("1.1", 0.9), lot_risk("2.1", 0.9)]
    world.chunk_raises = True
    draft = make(s)
    assert ids(draft) == [] and draft.fields["uncomputed"] == ["AO 1, lot 1", "AO 2, lot 1"]
    assert draft.fields["open_lots"] == 2


def test_uncomputed_capped_with_count(s, world):
    world.risks = [lot_risk(f"{i}.1", None) for i in range(1, 13)]
    draft = make(s)
    assert len(draft.fields["uncomputed"]) == 10
    assert draft.fields["uncomputed_total"] == 12
    assert "+ 2 autres" in text(draft)
    world.risks = [lot_risk(f"{i}.1", None) for i in range(1, 11)]
    exact = synthesis.dg_synthesis("u-1", NOW, store=MemoryDraftStore())
    assert exact.fields["uncomputed_total"] == 10
    assert "autre" not in text(exact)


def test_blocking_step_from_critical_path_then_current_step_then_undetermined(s, world):
    world.risks = [lot_risk("1.1", 0.9, step="opening"), lot_risk("2.1", 0.8, step="opening"),
                   lot_risk("3.1", 0.7, step=None), lot_risk("4.1", 0.6, step="evaluation_report")]
    world.steps = {"1.1": "board_date"}      # critical path wins; the others have no remaining step
    steps = {x["lot_id"]: x["step"] for x in make(s).fields["critical"]}
    assert steps == {"1.1": "conseil d'administration", "2.1": "ouverture des offres",
                     "3.1": "étape non déterminée", "4.1": "évaluation des offres"}


# ---- alerts ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("count,more", [(10, None), (11, "+ 1 autre"), (13, "+ 3 autres")])
def test_alerts_capped_with_count(s, world, count, more):
    world.alerts = [alert(lot_id=f"{i}.1", message=f"Alerte fictive numéro {i}.") for i in range(1, count + 1)]
    draft = make(s)
    assert len(draft.fields["alerts"]) == min(count, 10)
    assert draft.fields["alerts_total"] == count
    assert [a["message"] for a in draft.fields["alerts"]][0] == "Alerte fictive numéro 1."
    body = text(draft)
    if more is None:
        assert "autre" not in body
    else:
        lines = body.split("\n")
        assert more in lines
        assert not any(line == more.replace("autre", "autres") for line in lines if "autres" not in more)


def test_urgent_alerts_counted_like_the_dashboard(s, world):
    world.alerts = [alert(level="reminder"), alert(level="due"), alert(level="overdue"), alert(level="escalation")]
    draft = make(s)
    assert (draft.fields["alerts_total"], draft.fields["alerts_urgent"]) == (4, 2)


def test_alert_keeps_rule_label_flags_and_citation(s, world):
    message = "AO 2, lot 1 : avis de la commission de contrôle dans 3 jours (compté depuis le dépôt, dossier complet non validé)."
    legal = contracts.LegalReference(rule_id="offer_validity_legal_120", due=date(2030, 8, 1), kind="legal",
                                     rule_status="active", source="Décret fictif", article="art. 99",
                                     version="v-2030")
    world.alerts = [
        alert(lot_id="2.1", milestone="control_commission_opinion", kind="internal", rule_status="to_confirm",
              message=message, flags=["complete_file_not_validated", "to_confirm",
                                      "trigger_is_commission_submission"]),
        alert(lot_id="1.1", milestone="j120", legal=legal, message="AO 1, lot 1 : J120 le 25/06/2030."),
    ]
    draft = make(s)
    first, second = draft.fields["alerts"]
    assert first["message"] == message
    assert first["kind_label"] == "interne (à confirmer)" and first["to_confirm"] is True
    assert "dossier complet non validé" in first["qualifications"]
    assert "compté depuis le dépôt en commission" in first["qualifications"]
    assert first["article"] is None and first["version"] is None
    assert (second["article"], second["version"]) == ("art. 99", "v-2030")
    body = text(draft)
    assert message in body and "interne (à confirmer)" in body
    assert "dossier complet non validé" in body and "compté depuis le dépôt en commission" in body
    assert "art. art. 99, version v-2030" in body


KNOWN_FLAGS = ["active", "inactive", "to_confirm", "complete_file_not_validated", "trigger_is_commission_submission",
               "trigger_is_complete_file", "validity_to_confirm_per_tender", "escalation_after_days_assumed"]


def test_every_known_alert_flag_has_words(s, world):
    for flag in KNOWN_FLAGS:
        assert flag in synthesis.ALERT_FLAG_FR
        if flag not in ("active", "inactive"):
            assert synthesis.ALERT_FLAG_FR[flag].strip()
    assert synthesis._qualifications(["active", "inactive"]) == []
    world.alerts = [alert(flags=["flag_inconnu_fictif", "to_confirm"])]
    draft = make(s)
    assert draft.fields["alerts"][0]["qualifications"] == ["qualification : flag_inconnu_fictif", "règle à confirmer"]
    assert "qualification : flag_inconnu_fictif" in text(draft)


# ---- recommendations -------------------------------------------------------------------------------


def save(lot_id, status, options=(), alternatives=(), current=0.8):
    n = int(lot_id.split(".")[0])
    return or_contract.SaveResult(lot_id=lot_id, n=n, status=status, threshold=0.5, current_risk=current,
                                  current_simulated=True, options=list(options), alternatives=list(alternatives))


def option(descriptions, risk):
    return or_contract.SaveOption(
        actions=[or_contract.SaveAction(lever="sign_within", days=3, description=d) for d in descriptions],
        effort=1, risk=risk)


def test_saved_lot_recommends_actions_with_resulting_risk(s, world):
    world.risks = [lot_risk("1.1", 0.9)]
    world.saves = [save("1.1", "saved", [option(["Signer sous 3 jours", "Convoquer la commission"], 0.2),
                                         option(["Autre option fictive"], 0.4)])]
    draft = make(s)
    rec = draft.fields["recommendations"][0]
    assert rec["status"] == "saved" and rec["label"] == "recommandation"
    assert rec["text"] == "Signer sous 3 jours ; Convoquer la commission"
    assert rec["risk_display"] == "risque après les actions : 20 % (simulé)"
    body = text(draft)
    assert "[recommandation] AO 1, lot 1 : Signer sous 3 jours ; Convoquer la commission" in body
    assert "risque après les actions : 20 % (simulé)" in body
    assert "Autre option fictive" not in body


def test_cannot_save_is_no_sufficient_option(s, world):
    world.risks = [lot_risk("1.1", 0.9)]
    world.saves = [save("1.1", "cannot_save", [option(["Action de la meilleure tentative"], 0.6)],
                        ["Demander une prolongation de validité aux soumissionnaires"])]
    draft = make(s)
    rec = draft.fields["recommendations"][0]
    assert rec["text"] == "aucune option suffisante"
    assert rec["risk_display"] == "risque après le meilleur essai : 60 % (simulé)"
    body = text(draft)
    assert "aucune option suffisante" in body and "risque après le meilleur essai : 60 % (simulé)" in body
    assert "Action de la meilleure tentative" not in body
    assert "Demander une prolongation de validité aux soumissionnaires" in body
    assert "Action de la meilleure tentative" not in json.dumps(draft.fields, ensure_ascii=False)


@pytest.mark.parametrize("status", ["already_safe", "expired", "not_open", "missing_dates"])
def test_other_save_statuses_have_no_action(s, world, status):
    world.risks = [lot_risk("1.1", 0.9)]
    world.saves = [save("1.1", status, [option(["Action qui ne doit pas sortir"], 0.1)], ["Alternative fictive"])]
    draft = make(s)
    rec = draft.fields["recommendations"][0]
    assert rec["status"] == status and rec["text"] == synthesis.SAVE_STATUS_FR[status]
    assert rec["risk_display"] is None and rec["alternatives"] == []
    assert "Action qui ne doit pas sortir" not in text(draft)


def test_recommendations_only_for_listed_lots(s, world):
    world.risks = [lot_risk(f"{i}.1", 0.9 - i / 100) for i in range(1, 12)]
    world.saves = [save(f"{i}.1", "saved", [option([f"Action {i}"], 0.1)]) for i in range(1, 13)]
    draft = make(s)
    assert len(draft.fields["recommendations"]) == 10
    assert "AO 11, lot 1" not in [r["lot"] for r in draft.fields["recommendations"]]


def test_build_fields_passes_its_date_to_save_all(s, world):
    day = date(2031, 3, 4)                                      # not the date the settings return
    assert day != AS_OF
    world.risks = [lot_risk("1.1", 0.9)]
    synthesis.build_fields(day)
    assert world.save_dates == [day]


def test_recommendations_note_when_save_all_raises(s, world):
    world.risks = [lot_risk("1.1", 0.9)]
    world.save_raises = True
    draft = make(s)
    assert draft.fields["recommendations"] == []
    assert draft.fields["recommendations_note"] == "Recommandations non calculées."
    assert "Recommandations non calculées." in text(draft)
    world.save_raises = False
    assert synthesis.dg_synthesis("u-1", NOW, store=MemoryDraftStore()).fields["recommendations_note"] == ""


# ---- the gate: stamp, audit, target, data ----------------------------------------------------------


def test_audit_failure_then_retry_one_creation_event(s, world, monkeypatch, trail):
    world.risks = [lot_risk("1.1", 0.9)]
    real = audit.record
    failures = []

    def flaky(event):
        if not failures:
            failures.append(event)
            raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")
        return real(event)

    monkeypatch.setattr(audit, "record", flaky)
    with pytest.raises(audit.AuditWriteFailed):
        make(s)
    assert len(s.list(None, None, None, 10)) == 1      # the draft stays stored
    again = make(s)
    assert again.id == s.list(None, None, None, 10)[0].id
    created = [e for e in trail.values() if e.action == "proc_drafts.draft_created"]
    assert len(created) == 1
    assert created[0].target == f"draft:{again.id}"
    assert make(s).id == again.id
    assert len([e for e in trail.values() if e.action == "proc_drafts.draft_created"]) == 1


def test_no_confidential_field_in_draft(s, world):
    secret_name, secret_amount = "Société Fictive Zéta", 123456.789
    world.tenders = [tender_lot("1.1", awardee=secret_name, amount_tnd=secret_amount, object="Objet fictif"),
                     tender_lot("1.2", awardee=secret_name, amount_tnd=secret_amount)]
    world.risks = [lot_risk("1.1", 0.9), lot_risk("1.2", None)]
    draft = make(s)
    blob = json.dumps([draft.fields, draft.title, draft.calculation.model_dump(mode="json"), text(draft)],
                      ensure_ascii=False)
    for secret in (secret_name, "Zéta", "123456", "123 456", "Objet fictif"):
        assert secret not in blob
    assert set(draft.fields) == REQUIRED_FIELDS["dg_synthesis"] | {"observations"}


def test_stamp_audit_and_document(s, world, trail):
    world.risks = [lot_risk("1.1", 0.9)]
    draft = make(s)
    assert draft.label == "projet à valider" and draft.status == "pending" and draft.kind == "dg_synthesis"
    assert draft.title == "Synthèse pour la Direction générale du 20/06/2030 (risques simulés)"
    assert draft.target.startswith("portfolio:2030-06-20:") and len(draft.target.split(":")[2]) == 12
    assert draft.calculation.name == "dg_synthesis"
    assert set(draft.calculation.inputs) == {"as_of", "threshold", "max_lines", "n_runs", "seed"}
    assert set(draft.calculation.output) == {"open_lots", "critical_total", "alerts_total"}
    body = text(draft)
    assert body.count(documents.BANNER_PENDING) == 2
    assert "Situation au 20/06/2030" in body and "Lots critiques" in body and "Alertes en cours" in body
    assert "Actions recommandées" in body and synthesis_note() in body
    assert "AO 1, lot 1" in body and "ouverture des offres" in body and "15/07/2030" in body
    events = [e for e in trail.values() if e.action == "proc_drafts.draft_created"]
    assert len(events) == 1
    event = events[0]
    assert event.sources[0].kind == "record" and event.sources[0].ref == draft.target
    assert event.sources[0].ref.startswith("portfolio:")
    assert set(event.details) == {"kind", "version", "status"}
    assert event.details == {"kind": "dg_synthesis", "version": 1, "status": "pending"}


def synthesis_note():
    return documents.SYNTHESIS_SCOPE_NOTE


def test_same_figures_same_pending_draft(s, world, trail):
    world.risks = [lot_risk("1.1", 0.9)]
    first, second = make(s), make(s)
    assert first.id == second.id and first.target == second.target
    assert len(s.list(None, None, None, 10)) == 1
    assert len([e for e in trail.values() if e.action == "proc_drafts.draft_created"]) == 1


def test_changed_figures_new_draft(s, world):
    world.risks = [lot_risk("1.1", 0.9)]
    first = make(s)
    world.risks = [lot_risk("1.1", 0.91)]
    second = make(s)
    assert first.id != second.id and first.target != second.target
    assert first.target.split(":")[:2] == second.target.split(":")[:2]
    assert len(s.list("pending", "dg_synthesis", None, 10)) == 2


def test_no_draft_when_data_unavailable(s, world, trail, monkeypatch):
    world.risks = [lot_risk("1.1", 0.9)]

    def down(*a, **k):
        raise RuntimeError("down")

    monkeypatch.setattr(contracts, "list_tenders", down)
    with pytest.raises(DraftRejected, match="indisponibles"):
        make(s)
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "list_alerts", down)
    with pytest.raises(DraftRejected, match="synthèse non préparée"):
        make(s)
    assert s.list(None, None, None, 10) == [] and trail == {}


def test_only_observations_editable(s, world):
    world.risks = [lot_risk("1.1", 0.9)]
    draft = make(s)
    assert EDITABLE_FIELDS["dg_synthesis"] == {"observations"}
    with pytest.raises(DraftRejected, match="critical"):
        service.edit_draft(draft.id, {"critical": "x"}, PERSON, store=s)
    edited = service.edit_draft(draft.id, {"observations": "À suivre en comité."}, PERSON, store=s)
    assert edited.fields["observations"] == "À suivre en comité."
    assert edited.fields["critical"] == draft.fields["critical"]
    assert "À suivre en comité." in text(edited)


def test_kind_registered_and_contract_function(world, monkeypatch):
    from modules.proc_drafts import contract as drafts
    assert "dg_synthesis" in DRAFT_KINDS
    seen = {}
    monkeypatch.setattr(synthesis, "dg_synthesis", lambda created_by, now: seen.update(by=created_by, now=now) or 1)
    assert drafts.dg_synthesis(created_by="u-9", now=NOW) == 1
    assert seen == {"by": "u-9", "now": NOW}


# ---- who may read ----------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["procurement_officer", "committee_secretariat", "director_general"])
def test_may_read_by_kind_readers(role):
    assert may_read("dg_synthesis", [role]) is True
    assert may_read("dg_synthesis", ["finance", role]) is True


@pytest.mark.parametrize("role", ["finance", "technical", "evaluation_member", "legal_admin"])
def test_may_read_by_kind_others_refused(role):
    assert may_read("dg_synthesis", [role]) is False
    assert may_read("dg_synthesis", []) is False
    for kind in DRAFT_KINDS:
        if kind not in RESTRICTED_KINDS | {DALILA_KIND}:
            assert may_read(kind, [role]) is True
            assert kind not in KIND_READERS


def test_reader_roles_value():
    assert SYNTHESIS_READER_ROLES == {"procurement_officer", "committee_secretariat", "director_general"}
    assert KIND_READERS == {kind: SYNTHESIS_READER_ROLES for kind in RESTRICTED_KINDS} | {
        DALILA_KIND: frozenset({"dalila_admin", "afi_agent"})}


def test_may_read_by_kind():
    for role in ("procurement_officer", "committee_secretariat", "director_general"):
        assert may_read("dg_synthesis", [role])
    for role in ("finance", "technical", "evaluation_member", "legal_admin"):
        assert not may_read("dg_synthesis", [role])
        assert all(may_read(k, [role]) for k in DRAFT_KINDS if k not in RESTRICTED_KINDS | {DALILA_KIND})


# ---- audit round: behaviours pinned after review -----------------------------------------------------


def test_answered_lot_with_no_risk_is_uncomputed(s, world):
    world.risks = [lot_risk("1.1", 0.9), lot_risk("1.2", None, flags=["missing_j120"])]
    draft = make(s)
    assert ids(draft) == ["1.1"]
    assert draft.fields["uncomputed_total"] == 1
    assert draft.fields["uncomputed"] == ["AO 1, lot 2"]
    assert draft.fields["critical_total"] == 1


def test_uncomputed_sorted_by_numeric_lot_key(s, world):
    world.risks = [lot_risk("10.1", None), lot_risk("2.1", None), lot_risk("2.10", None), lot_risk("2.2", None)]
    draft = make(s)
    assert draft.fields["uncomputed"] == ["AO 2, lot 1", "AO 2, lot 2", "AO 2, lot 10", "AO 10, lot 1"]


def test_critical_tie_break_numeric(s, world):
    world.risks = [lot_risk("10.1", 0.7, 9), lot_risk("2.1", 0.7, 9)]
    assert ids(make(s)) == ["2.1", "10.1"]


def test_observations_appear_in_document(s, world):
    draft = make(s)
    assert "Note de la direction fictive" not in text(draft)
    draft = draft.model_copy(update={"fields": {**draft.fields, "observations": "Note de la direction fictive."}})
    assert "Note de la direction fictive." in text(draft)


def test_empty_critical_list_says_none(s, world):
    world.risks = [lot_risk("1.1", 0.1)]
    draft = make(s)
    assert draft.fields["critical"] == []
    assert "Aucun lot critique." in text(draft)
    world.risks = [lot_risk("1.1", 0.9)]
    assert "Aucun lot critique." not in text(make(s))
