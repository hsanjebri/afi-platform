"""Tools of the briefing agent: read-only, every line built by code. Contracts are monkeypatched with invented
objects; two tests run the real `proc_or` on invented lots (no AFI data)."""
import re
from datetime import date, datetime, timedelta

import pytest

import kernel.config
from modules.agent.contract import MAX_FACTS, ToolSpec  # noqa: F401  (the convention below mirrors modules/agent/tools.py)
from modules.proc_assistant import labels, tools
from modules.proc_assistant.tools import (
    AT_RISK_THRESHOLD, MAX_LINES, MAX_UNCOMPUTED_LINES, BriefingOutput, ContextOnly, TenderInput, WhatIfInput,
)
from modules.proc_contracts import contract as contracts
from modules.proc_contracts.contract import Alert, StoredAlert, TenderLot
from modules.proc_or import contract as or_contract
from modules.proc_or.contract import (
    MAX_LOTS_PER_CALL, Assignment, CriticalPathResult, LotDelta, LotRisk, LotRiskFailure, LotRiskStep,
    LotRiskStepBatch, ORSettings, RunInfo, SaveAction, SaveOption, SaveResult, ScheduleResult, TenderRisk,
    WhatIfResult,
)

AS_OF = date(2026, 11, 27)
J120 = date(2026, 12, 20)
UNCOMPUTABLE_FR = "risque non calculable : données manquantes"
UNCOMPUTABLE_AR = "تعذّر حساب الخطر : بيانات ناقصة"


# ---- invented objects ----------------------------------------------------------------------------------------
def risk_of(n, risk, idx=None, simulated=True, days_left=30, step="opening", flags=(), status="under_evaluation"):
    return LotRisk(lot_id=f"{n}.{idx}" if idx else str(n), n=n, lot=None, status=status, j120=J120,
                   days_left=days_left, risk=risk, simulated=simulated, label="simulé" if simulated else "constaté",
                   current_step=step, elapsed_days=10, flags=list(flags))


def run_info(as_of=AS_OF):
    return RunInfo(as_of=as_of, n_runs=100, seed=42, assumptions=[], data_anomalies=[], observed_samples={},
                   settings=ORSettings(n_runs=100))


def path_of(risk, remaining=None, projected=None):
    return CriticalPathResult(lot_id=risk.lot_id, n=risk.n, status=risk.status, critical_path=[], steps=[],
                              projected_signature=projected, j120=J120, slack_days=None, bottleneck_step=None,
                              remaining_bottleneck_step=remaining)


class World:
    """Invented `proc_or` answers: the batch of lot risks and steps, and one `TenderRisk` per tender."""

    def __init__(self):
        self.risks: list[LotRisk] = []
        self.remaining: dict[str, str | None] = {}
        self.projected: dict[str, date] = {}
        self.no_path: set[str] = set()          # open lots the batch answers without a critical path
        self.fail_lots: set[str] = set()        # lots the batch reports in `failed`
        self.omit_lots: set[str] = set()        # lots the batch silently leaves out
        self.raise_batch = False
        self.raise_tender: set[int] = set()
        self.as_of = AS_OF                      # the date the batch answers with
        self.batch_calls: list[tuple[list[str], list[TenderLot] | None, date | None]] = []
        self.legacy_calls: list[tuple] = []     # every call to a function the at-risk tool no longer uses

    def tender(self, n, settings=None):
        if n in self.raise_tender:
            raise ValueError("boom")
        lots = [r for r in self.risks if r.n == n]
        if not lots:
            return None
        return TenderRisk(n=n, risk=None, lots=lots, run=run_info(), critical_paths=[
            path_of(r, self.remaining.get(r.lot_id), self.projected.get(r.lot_id)) for r in lots
            if r.status in or_contract.OPEN_STATUSES])

    def batch(self, lot_ids, settings=None, lots=None, as_of=None):
        self.batch_calls.append((list(lot_ids), lots, as_of))
        if self.raise_batch:
            raise AttributeError("'NoneType' object has no attribute 'days'")
        known = {r.lot_id: r for r in self.risks}
        steps, failed = [], []
        for lot_id in lot_ids:
            risk = known.get(lot_id)
            if lot_id in self.omit_lots:
                continue
            if risk is None:
                failed.append(LotRiskFailure(lot_id=lot_id, error="not_found"))
            elif lot_id in self.fail_lots:
                failed.append(LotRiskFailure(lot_id=lot_id, error="ValueError"))
            else:
                path = None
                if risk.status in or_contract.OPEN_STATUSES and lot_id not in self.no_path:
                    path = path_of(risk, self.remaining.get(lot_id), self.projected.get(lot_id))
                steps.append(LotRiskStep(lot_id=lot_id, risk=risk, critical_path=path))
        return LotRiskStepBatch(lots=steps, failed=failed, run_info=run_info(self.as_of))

    def tender_lots(self) -> list[TenderLot]:
        return [TenderLot(id=r.lot_id, n=r.n, lot_index=int(r.lot_id.split(".")[1]) if "." in r.lot_id else None,
                          status=r.status) for r in self.risks]


@pytest.fixture
def world(monkeypatch):
    w = World()

    def tender_recorder(*args, **kwargs):
        w.legacy_calls.append(("tender_risk", args, kwargs))
        return w.tender(*args, **kwargs)

    def portfolio_recorder(*args, **kwargs):
        w.legacy_calls.append(("open_lot_risks", args, kwargs))
        return [], run_info()

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", w.batch)
    monkeypatch.setattr(or_contract, "tender_risk", tender_recorder)
    monkeypatch.setattr(or_contract, "open_lot_risks", portfolio_recorder)
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: w.tender_lots())
    return w


def lines_of(out: BriefingOutput) -> list[str]:
    return [i.line for i in out.items]


# ---- skeleton calling convention ----------------------------------------------------------------------------
def test_tool_signatures_match_skeleton_convention(world, monkeypatch):
    """Each tool is called as `modules/agent/tools.py` does: `func(**{name: getattr(validated, name) ...})`."""
    world.risks = [risk_of(1, 0.7)]
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [])
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: [])
    monkeypatch.setattr(or_contract, "schedule", lambda request: schedule_result([]))
    monkeypatch.setattr(or_contract, "what_if", lambda request: what_if_result([]))
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: [])
    cases = [(tools.lots_at_risk, ContextOnly, {}), (tools.tender_status, TenderInput, {"tender": 1}),
             (tools.save_tender_options, TenderInput, {"tender": 1}), (tools.save_all_options, ContextOnly, {}),
             (tools.commission_schedule, ContextOnly, {}),
             (tools.what_if_evaluation, WhatIfInput, {"evaluation_max_days": 30}),
             (tools.current_alerts, ContextOnly, {}), (tools.open_portfolio, ContextOnly, {})]
    for func, model, extra in cases:
        for language in ("fr", "ar", "aeb"):
            validated = model(language=language, **extra)
            result = func(**{name: getattr(validated, name) for name in model.model_fields})
            assert isinstance(result, BriefingOutput), func.__name__


def test_input_models_bounds():
    with pytest.raises(ValueError):
        TenderInput(tender=0, language="fr")
    with pytest.raises(ValueError):
        WhatIfInput(evaluation_max_days=-1, language="fr")
    assert WhatIfInput(evaluation_max_days=0, language="fr").evaluation_max_days == 0


# ---- lots_at_risk ----------------------------------------------------------------------------------------------
def test_at_risk_threshold_boundary(world):
    assert AT_RISK_THRESHOLD == 0.5 and MAX_LINES == 10
    world.risks = [risk_of(1, 0.5), risk_of(2, 0.4999), risk_of(3, 0.1, days_left=-5, flags=["expired"]),
                   risk_of(4, None, flags=[])]
    out = tools.lots_at_risk(language="fr")
    lines = lines_of(out)
    assert any(x.startswith("AO 1 :") for x in lines)
    assert not any(x.startswith("AO 2 :") for x in lines)
    assert any(x.startswith("AO 3 :") for x in lines)     # expired, whatever its risk
    assert f"AO 4 : {UNCOMPUTABLE_FR}" in lines             # open lot with no risk: listed, no number
    assert "2 lots à risque sur 4 ouverts ; 1 lot non calculable" in out.summary


def test_risk_line_is_one_code_built_string(world):
    world.risks = [risk_of(901, 0.62, idx=1, step="opening")]
    world.remaining["901.1"] = "evaluation_report"
    line = lines_of(tools.lots_at_risk(language="fr"))[0]
    assert line == "AO 901, lot 1 : risque 62 % (simulé), étape bloquante : évaluation des offres, J120 le 2026-12-20"
    ar = lines_of(tools.lots_at_risk(language="ar"))[0]
    assert ar == "طلب العروض 901، القسط 1 : الخطر 62 % (محاكاة)، المرحلة المعطلة : تقييم العروض، أجل J120 بتاريخ 2026-12-20"


def test_blocking_step_prefers_remaining_bottleneck(world):
    world.risks = [risk_of(1, 0.9, step="opening"), risk_of(2, 0.8, step="board_date"),
                   risk_of(3, 0.7, step=None), risk_of(4, 0.6, step="signature_date")]
    world.remaining["1"] = "evaluation_report"       # wins over current_step
    world.remaining["4"] = None                      # path without remaining bottleneck: current_step
    world.no_path = {"2", "3"}                       # no path: current_step, else undetermined
    lines = {x.split(" :")[0]: x for x in lines_of(tools.lots_at_risk(language="fr"))}
    assert "étape bloquante : évaluation des offres" in lines["AO 1"]
    assert "étape bloquante : conseil d'administration" in lines["AO 2"]
    assert "étape bloquante : étape non déterminée" in lines["AO 3"]
    assert "étape bloquante : signature," in lines["AO 4"]
    world.no_path = {"1", "2", "3", "4"}             # no path at all
    lines = {x.split(" :")[0]: x for x in lines_of(tools.lots_at_risk(language="fr"))}
    assert "étape bloquante : ouverture des offres" in lines["AO 1"]
    assert "étape bloquante : étape non déterminée" in lines["AO 3"]


def test_a_lot_whose_path_failed_has_an_undetermined_step(world, monkeypatch):
    risk = risk_of(1, 0.9, step="opening")
    entry = LotRiskStep(lot_id="1", risk=risk, critical_path=None, path_error="ZeroDivisionError")
    monkeypatch.setattr(or_contract, "lot_risks_and_steps", lambda lot_ids, settings=None, lots=None, as_of=None:
                        LotRiskStepBatch(lots=[entry], failed=[], run_info=run_info()))
    world.risks = [risk]
    line = lines_of(tools.lots_at_risk(language="fr"))[0]
    assert "risque 90 %" in line
    assert "étape bloquante : étape non déterminée" in line
    assert "ouverture des offres" not in line


def test_order_and_cap(world):
    # 13 at-risk lots: risks 0.92 down to 0.59, one tie broken by days_left then lot id
    world.risks = [risk_of(n, 0.95 - 0.03 * n) for n in range(1, 13)]
    world.risks.append(risk_of(30, 0.95 - 0.03, days_left=3))      # ties with tender 1: fewer days left, first
    out = tools.lots_at_risk(language="fr")
    lines = lines_of(out)
    assert len(lines) == MAX_LINES + 1
    assert [x.split(" :")[0] for x in lines[:3]] == ["AO 30", "AO 1", "AO 2"]
    assert lines[-1] == "Non listés : 3 lots à risque ; 0 lot non calculable"
    # exactly 12 at-risk lots: 2 left out, with the exact singular/plural wording of the plan
    world.risks = [risk_of(n, 0.95 - 0.02 * n) for n in range(1, 13)]
    assert lines_of(tools.lots_at_risk(language="fr"))[-1] == "Non listés : 2 lots à risque ; 0 lot non calculable"
    assert ("غير مدرجة : عدد الأقساط المعرضة للخطر : 2؛ عدد الأقساط التي تعذّر حساب خطرها : 0"
            == lines_of(tools.lots_at_risk(language="ar"))[-1])
    # nothing at risk: a summary and no line
    world.risks = [risk_of(1, 0.1), risk_of(2, 0.2)]
    out = tools.lots_at_risk(language="fr")
    assert out.items == [] and "0 lot à risque sur 2 ouverts" in out.summary


def test_uncomputable_line_survives_the_cap(world):
    world.risks = [risk_of(n, 0.9 - 0.01 * n) for n in range(1, 11)] + [risk_of(50, None)]
    lines = lines_of(tools.lots_at_risk(language="fr"))
    assert lines[0] == f"AO 50 : {UNCOMPUTABLE_FR}"
    assert len(lines) == 11 and all(x.startswith(f"AO {n} :") for n, x in zip(range(1, 11), lines[1:]))
    # eleven computed plus one non-computable: the computed list is cut, the non-computable one never is
    world.risks.append(risk_of(11, 0.5))
    lines = lines_of(tools.lots_at_risk(language="fr"))
    assert lines[0] == f"AO 50 : {UNCOMPUTABLE_FR}" and lines[-1].startswith("Non listés : 1 lot à risque ; 0 lot")
    assert lines_of(tools.lots_at_risk(language="ar"))[0] == f"طلب العروض 50 : {UNCOMPUTABLE_AR}"


def test_uncomputable_lines_listed_first_by_lot(world):
    world.risks = [risk_of(5, 0.9), risk_of(3, None, idx=2), risk_of(3, None, idx=10), risk_of(3, None, idx=1)]
    lines = lines_of(tools.lots_at_risk(language="fr"))
    assert lines[:3] == [f"AO 3, lot {k} : {UNCOMPUTABLE_FR}" for k in (1, 2, 10)] and lines[3].startswith("AO 5")


def test_uncomputable_lines_grouped_past_bound(world):
    assert MAX_UNCOMPUTED_LINES == 150
    world.risks = [risk_of(n, None, idx=k) for n in range(1, 21) for k in range(1, 9 if n <= 11 else 8)]
    lines = lines_of(tools.lots_at_risk(language="fr"))
    assert len(lines) == 20 and lines[0] == f"AO 1 : 8 lots, {UNCOMPUTABLE_FR}"
    assert lines[-1] == f"AO 20 : 7 lots, {UNCOMPUTABLE_FR}"      # 151 = 11 x 8 + 9 x 7 : none dropped
    assert sum(int(re.search(r": (\d+) lots", x).group(1)) for x in lines) == 151
    assert "151 lots non calculables" in tools.lots_at_risk(language="fr").summary
    assert f"طلب العروض 1 : 8 أقساط، {UNCOMPUTABLE_AR}" == lines_of(tools.lots_at_risk(language="ar"))[0]


def test_failed_call_lists_its_lots_without_retry(world):
    world.risks = [risk_of(1, 0.8), risk_of(2, 0.9, idx=1), risk_of(2, 0.2, idx=2), risk_of(3, 0.1),
                   risk_of(9, 0.9, status="signed")]            # signed: never requested, never listed
    world.raise_batch = True
    out = tools.lots_at_risk(language="fr")
    assert lines_of(out) == [f"AO 1 : {UNCOMPUTABLE_FR}", f"AO 2, lot 1 : {UNCOMPUTABLE_FR}",
                             f"AO 2, lot 2 : {UNCOMPUTABLE_FR}", f"AO 3 : {UNCOMPUTABLE_FR}"]
    assert "0 lot à risque sur 4 ouverts ; 4 lots non calculables" in out.summary
    assert len(world.batch_calls) == 1 and world.batch_calls[0][0] == ["1", "2.1", "2.2", "3"]
    assert world.legacy_calls == []
    # a lot reported in `failed`, or absent from the answer, is listed alone
    world.raise_batch = False
    world.fail_lots, world.omit_lots = {"2.1"}, {"3"}
    world.batch_calls.clear()
    lines = lines_of(tools.lots_at_risk(language="fr"))
    assert lines[:2] == [f"AO 2, lot 1 : {UNCOMPUTABLE_FR}", f"AO 3 : {UNCOMPUTABLE_FR}"]
    assert [x for x in lines if UNCOMPUTABLE_FR in x] == lines[:2]
    assert any(x.startswith("AO 1 : risque 80 %") for x in lines) and "AO 9" not in " ".join(lines)
    assert len(world.batch_calls) == 1 and world.legacy_calls == []


def test_failed_chunk_does_not_stop_the_next_chunk(world, monkeypatch):
    world.risks = [risk_of(n, 0.9) for n in range(1, MAX_LOTS_PER_CALL + 2)]
    first = {"done": False}

    def flaky(lot_ids, settings=None, lots=None, as_of=None):
        if not first["done"]:
            first["done"] = True
            world.batch_calls.append((list(lot_ids), lots, as_of))
            raise RuntimeError("boom")
        return world.batch(lot_ids, settings, lots, as_of)

    monkeypatch.setattr(or_contract, "lot_risks_and_steps", flaky)
    out = tools.lots_at_risk(language="fr")
    assert [len(c[0]) for c in world.batch_calls] == [MAX_LOTS_PER_CALL, 1]
    assert world.batch_calls[1][2] is None            # no date known: the first chunk never answered
    assert f"1 lot à risque sur {MAX_LOTS_PER_CALL + 1} ouverts ; {MAX_LOTS_PER_CALL} lots non calculables" in out.summary
    assert world.legacy_calls == []


def test_missing_json_source_raises_inside_tool_only(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("tenders_2026.json")
    monkeypatch.setattr(or_contract, "lot_risks_and_steps", missing)
    monkeypatch.setattr(contracts, "list_tenders", missing)
    with pytest.raises(FileNotFoundError):
        tools.lots_at_risk(language="fr")
    with pytest.raises(FileNotFoundError):
        tools.open_portfolio(language="fr")


def invented_lots() -> list[TenderLot]:
    def at(offset):
        return datetime.combine(AS_OF + timedelta(days=offset), datetime.min.time())

    def lot(n, status, **steps):
        fields = {k: at(v) for k, v in steps.items()}
        if "opening" in steps:
            fields["j120"] = at(steps["opening"] + 121)
        return TenderLot(id=str(n), n=n, status=status, **fields)

    return [lot(901, "opened", tuneps_insertion=-150, opening=-100),
            lot(902, "under_evaluation", opening=-60, sent_for_evaluation=-50),
            lot(903, "published"),                                # published, no opening, no J120
            lot(904, "signed", opening=-200, signature_date=-20)]


def test_published_tender_without_opening_is_listed_not_computable(monkeypatch):
    lots = invented_lots()
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    monkeypatch.setattr(contracts, "list_plan", lambda: [])
    monkeypatch.setattr(tools, "OR_SETTINGS", ORSettings(n_runs=100))
    out = tools.lots_at_risk(language="fr")                      # must not raise whatever proc_or does
    lines = lines_of(out)
    incomplete = [x for x in lines if x.startswith("AO 903")]
    assert incomplete == [f"AO 903 : {UNCOMPUTABLE_FR}"]
    assert lines[0] == incomplete[0]                              # first
    assert not re.search(r"\d", incomplete[0].replace("AO 903", ""))   # no number but the lot label
    assert any(x.startswith("AO 901 : risque") for x in lines)    # the others keep their risk line
    assert "AO 904" not in " ".join(lines)                        # signed: not open
    ar = lines_of(tools.lots_at_risk(language="ar"))
    assert ar[0] == f"طلب العروض 903 : {UNCOMPUTABLE_AR}"


def test_real_proc_or_smoke_every_tool(monkeypatch):
    """The real `proc_or` and `proc_contracts` functions on invented lots: every tool returns an output."""
    lots = invented_lots()[:2] + invented_lots()[3:]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    monkeypatch.setattr(contracts, "list_plan", lambda: [])
    monkeypatch.setattr(tools, "OR_SETTINGS", ORSettings(n_runs=100, solver_time_limit_s=2))
    assert isinstance(tools.lots_at_risk(language="fr"), BriefingOutput)
    status = tools.tender_status(tender=901, language="fr")
    assert any("signature projetée" in x for x in lines_of(status))
    assert "marché introuvable" in tools.tender_status(tender=777, language="fr").summary
    assert isinstance(tools.save_tender_options(tender=901, language="ar"), BriefingOutput)
    assert isinstance(tools.save_all_options(language="fr"), BriefingOutput)
    assert isinstance(tools.commission_schedule(language="fr"), BriefingOutput)
    out = tools.what_if_evaluation(evaluation_max_days=20, language="fr")
    assert "20 jours" in out.summary
    assert tools.open_portfolio(language="fr").summary.startswith("2 lots ouverts")


@pytest.fixture
def pinned_date(monkeypatch):
    monkeypatch.setenv("AS_OF", AS_OF.isoformat())
    kernel.config.get_settings.cache_clear()
    yield
    monkeypatch.undo()
    kernel.config.get_settings.cache_clear()


def test_at_risk_lines_equal_the_per_tender_call(monkeypatch, pinned_date):
    """With the real `proc_or`, each line of the tool is the line built from the per-tender call."""
    def at(offset):
        return datetime.combine(AS_OF + timedelta(days=offset), datetime.min.time())

    lots = invented_lots() + [
        TenderLot(id="905.1", n=905, lot_index=1, status="under_evaluation", opening=at(-40), j120=at(81),
                  sent_for_evaluation=at(-30)),
        TenderLot(id="905.2", n=905, lot_index=2, status="opened", opening=at(-30), j120=at(91))]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    monkeypatch.setattr(contracts, "list_plan", lambda: [])
    monkeypatch.setattr(tools, "OR_SETTINGS", ORSettings(n_runs=100))
    monkeypatch.setattr(tools, "AT_RISK_THRESHOLD", 0.0)            # every computed lot is shown
    got = lines_of(tools.lots_at_risk(language="fr"))
    expected = []
    for n in (901, 902, 905):
        result = or_contract.tender_risk(n, tools.OR_SETTINGS)
        paths = {p.lot_id: p for p in result.critical_paths}
        for r in result.lots:
            if r.risk is not None and r.status in or_contract.OPEN_STATUSES:
                path = paths.get(r.lot_id)
                step = path.remaining_bottleneck_step if path is not None and path.remaining_bottleneck_step \
                    else (r.current_step or None)
                expected.append(tools._risk_line(r, step, "fr"))
    assert len(expected) == 4 and all(line in got for line in expected)
    assert len([x for x in got if "risque" in x and UNCOMPUTABLE_FR not in x]) == len(expected)


# ---- labels and simulation ----------------------------------------------------------------------------------
def test_simulated_label_is_carried_in_every_risk_line(world):
    world.risks = [risk_of(1, 0.8), risk_of(2, 1.0, days_left=-3, simulated=False, flags=["expired"]),
                   risk_of(3, 0.95, idx=1, status="under_evaluation")]
    for language, simulated, observed in (("fr", "(simulé)", "(constaté)"), ("ar", "(محاكاة)", "(مثبت)")):
        by_lot = {x.split(" :")[0]: x for x in lines_of(tools.lots_at_risk(language=language))}
        assert len(by_lot) == 3
        for lot, line in by_lot.items():
            has_sim, has_obs = simulated in line, observed in line
            assert has_sim != has_obs                              # exactly one label, inside the same line
        expired = next(x for lot, x in by_lot.items() if "2" in lot and "3" not in lot)
        assert observed in expired and "100 %" in expired
    # the fact line of a tender carries its label too
    assert "(simulé)" in lines_of(tools.tender_status(tender=1, language="fr"))[0]


def test_summary_states_simulation(world):
    world.risks = [risk_of(1, 0.8)]
    assert "Risques simulés, ce ne sont pas des mesures." in tools.lots_at_risk(language="fr").summary
    assert labels.SIMULATED_NOTE["ar"] in tools.lots_at_risk(language="ar").summary
    world.risks = [risk_of(2, 1.0, days_left=-3, simulated=False, flags=["expired"])]   # only a fact: no claim
    assert "simulés" not in tools.lots_at_risk(language="fr").summary


def test_localise_risk_replaces_the_trailing_label():
    assert labels.localise_risk("62 % (simulé)", "ar") == "62 % (محاكاة)"
    assert labels.localise_risk("100 % (constaté)", "aeb") == "100 % (مثبت)"
    assert labels.localise_risk("< 1 % (simulé)", "ar") == "< 1 % (محاكاة)"
    assert labels.localise_risk("62 % (simulé)", "fr") == "62 % (simulé)"
    assert labels.localise_risk("—", "ar") == "—"


def test_label_maps_cover_their_source_literals():
    for name, values in labels.covered_literals().items():
        table = {"status": labels.STATUS, "lever": labels.LEVER, "save_status": labels.SAVE_STATUS,
                 "step": labels.STEP}[name]
        assert set(table) == set(values), name
        for key in values:
            for lang in ("fr", "ar"):
                assert table[key][lang].strip(), (name, key, lang)
    for table in (labels.MILESTONE, labels.ALERT_LEVEL, labels.RULE_KIND):
        assert all(table[k]["fr"] and table[k]["ar"] for k in table)
    assert set(labels.MILESTONE) == {
        "j60", "j120_minus_45", "j90", "j120", "control_commission_opinion",
        "works_statement_acceptance", "supplies_services_acceptance", "payment_refusal_notice", "payment_order",
        "payment_by_accountant", "final_settlement_submission", "final_settlement_review"}
    assert set(labels.ALERT_LEVEL) == {"reminder", "due", "overdue", "escalation"}
    assert set(labels.RULE_KIND) == {"legal", "contractual", "internal", "recommendation"}
    assert set(labels.LEVER_NAME) == set(labels.LEVER) == set(labels.LEVER_SLOT)
    assert labels.lookup(labels.STEP, "some_new_step", "fr") == "some new step"
    assert labels.step_label(None, "ar") == labels.STEP_UNDETERMINED["ar"]


def test_lot_label():
    assert labels.lot_label(901, "901", "fr") == "AO 901"
    assert labels.lot_label(901, "901.2", "fr") == "AO 901, lot 2"
    assert labels.lot_label(901, "901.2", "ar") == "طلب العروض 901، القسط 2"
    assert labels.lot_label(901, "901.2", "aeb") == "طلب العروض 901، القسط 2"


# ---- tender_status -------------------------------------------------------------------------------------------
def test_tender_status_lines(world):
    world.risks = [risk_of(7, 0.62, idx=1), risk_of(7, None, idx=2), risk_of(7, None, idx=3, status="signed")]
    world.remaining["7.1"] = "board_date"
    world.projected["7.1"] = date(2026, 12, 30)
    out = tools.tender_status(tender=7, language="fr")
    lines = lines_of(out)
    assert lines[0] == f"AO 7, lot 2 : {UNCOMPUTABLE_FR}"
    assert ("AO 7, lot 1 : risque 62 % (simulé), étape bloquante : conseil d'administration, "
            "J120 le 2026-12-20, signature projetée le 2026-12-30") in lines
    assert "AO 7, lot 3 : statut signé" in lines
    assert "AO 7 : 3 lots suivis" in out.summary


def test_unknown_tender(world, monkeypatch):
    out = tools.tender_status(tender=999, language="fr")
    assert out.summary == "AO 999 : marché introuvable" and out.items == []
    assert tools.tender_status(tender=999, language="ar").summary == "طلب العروض 999 : الصفقة غير موجودة"
    world.risks = [risk_of(5, 0.9)]
    world.raise_tender = {5}                                       # a raising call: not computable, no line
    out = tools.tender_status(tender=5, language="fr")
    assert out.summary == f"AO 5 : {UNCOMPUTABLE_FR}" and out.items == []
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [])
    assert tools.save_tender_options(tender=999, language="fr").summary == "AO 999 : marché introuvable"


# ---- save proposals ------------------------------------------------------------------------------------------
def save_result(n=1, status="saved", options=None, alternatives=(), current=0.8, idx=None):
    return SaveResult(lot_id=f"{n}.{idx}" if idx else str(n), n=n, status=status, threshold=0.5,
                      current_risk=current, current_simulated=True, options=options or [],
                      alternatives=list(alternatives))


LEVER_CASES = [
    ("sign_within", {"days": 5}, "5", "signer au plus tard 5 jours après le conseil",
     "التوقيع في أجل أقصاه 5 يوما بعد مجلس الإدارة"),
    ("report_by", {"on": date(2026, 12, 20)}, "2026-12-20", "rapport d'évaluation au plus tard le 2026-12-20",
     "تقرير التقييم في أجل أقصاه 2026-12-20"),
    ("commission_session", {"on": date(2026, 12, 21)}, "2026-12-21", "séance de commission le 2026-12-21",
     "جلسة اللجنة بتاريخ 2026-12-21"),
    ("board_session", {"on": date(2026, 12, 22)}, "2026-12-22", "séance du conseil le 2026-12-22",
     "جلسة مجلس الإدارة بتاريخ 2026-12-22"),
]


@pytest.mark.parametrize("language", ["fr", "ar", "aeb"])
@pytest.mark.parametrize("lever,value,shown,fr_text,ar_text", LEVER_CASES, ids=[c[0] for c in LEVER_CASES])
def test_save_line_carries_action_value(monkeypatch, lever, value, shown, fr_text, ar_text, language):
    # the French description is deliberately wrong: the line is built from lever / on / days, never from it
    action = SaveAction(lever=lever, description="DESCRIPTION NE DOIT PAS APPARAÎTRE 99", **value)
    option = SaveOption(actions=[action], effort=1, risk=0.2)
    monkeypatch.setattr(or_contract, "save_tender",
                        lambda n, threshold=0.5, settings=None: [save_result(options=[option])])
    line = lines_of(tools.save_tender_options(tender=1, language=language))[0]
    assert shown in line and "DESCRIPTION" not in line
    assert (fr_text if language == "fr" else ar_text) in line


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("lever,value", [(c[0], c[1]) for c in LEVER_CASES], ids=[c[0] for c in LEVER_CASES])
def test_save_action_missing_value_is_not_dropped(monkeypatch, lever, value, language):
    action = SaveAction(lever=lever, description="x")           # neither `on` nor `days`
    option = SaveOption(actions=[action], effort=1, risk=0.2)
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: [save_result(options=[option])])
    line = lines_of(tools.save_all_options(language=language))[0]
    assert labels.DATE_UNSPECIFIED[language] in line


def test_save_line_shape_and_risk_labels(monkeypatch):
    option = SaveOption(actions=[SaveAction(lever="report_by", on=date(2026, 12, 20), description="x"),
                                 SaveAction(lever="sign_within", days=3, description="y")], effort=3, risk=0.12)
    monkeypatch.setattr(or_contract, "save_tender",
                        lambda n, threshold=0.5, settings=None: [save_result(n=4, idx=2, options=[option])])
    assert lines_of(tools.save_tender_options(tender=4, language="fr")) == [
        "AO 4, lot 2 : peut être sauvé, risque actuel 80 % (simulé) ; actions : rapport d'évaluation au plus tard "
        "le 2026-12-20 ; signer au plus tard 3 jours après le conseil ; risque avec ces actions 12 % (simulé)"]
    ar = lines_of(tools.save_tender_options(tender=4, language="ar"))[0]
    assert "(محاكاة)" in ar and "(simulé)" not in ar


def test_save_alternatives_are_recommendations(monkeypatch):
    result = save_result(status="cannot_save", alternatives=["Vérifier la prolongation (à confirmer)."])
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [result])
    lines = lines_of(tools.save_tender_options(tender=1, language="fr"))
    assert lines[1] == "Recommandation (à confirmer) : Vérifier la prolongation (à confirmer). (AO 1)"
    assert lines_of(tools.save_tender_options(tender=1, language="ar"))[1].startswith("توصية للتأكيد (النص بالفرنسية) : ")
    monkeypatch.setattr(or_contract, "save_all",
                        lambda threshold=0.5, settings=None, as_of=None: [save_result(n=k) for k in range(1, 14)])
    out = tools.save_all_options(language="fr")
    assert len(out.items) == MAX_LINES + 1 and out.items[-1].line == "Non listés : 3 lots"
    assert out.summary.startswith("13 lots examinés")


def test_save_call_failure_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(or_contract, "save_all", boom)
    with pytest.raises(RuntimeError):
        tools.save_all_options(language="fr")


# ---- schedule, what-if, alerts, portfolio -----------------------------------------------------------------------
def assignment(n, expired=False, weight=777):
    return Assignment(lot_id=str(n), n=n, j120=J120 + timedelta(days=n), needs_commission=True,
                      release_date=AS_OF, commission_session=date(2026, 12, 4), board_session=date(2026, 12, 17),
                      projected_signature=date(2026, 12, 20), expired=expired, waiting_days=3, weight_kdt=weight,
                      weight_source="contract_amount")


def schedule_result(assignments):
    return ScheduleResult(solver_status="OPTIMAL", assignments=assignments, expired_count=0,
                          expired_weight_kdt=424242, total_weighted_waiting=0, already_expired=[], session_load=[],
                          run=run_info())


def test_schedule_has_no_weight(monkeypatch):
    monkeypatch.setattr(or_contract, "schedule",
                        lambda request: schedule_result([assignment(1), assignment(2, expired=True, weight=313131)]))
    out = tools.commission_schedule(language="fr")
    dump = out.model_dump_json()
    for weight in ("777", "313131", "424242"):
        assert weight not in dump
    assert lines_of(out)[0].startswith("AO 2 :") and "offres expirées" in lines_of(out)[0]    # expired first
    assert lines_of(out)[1] == ("AO 1 : commission le 2026-12-04, conseil le 2026-12-17, "
                                "signature projetée le 2026-12-20, J120 le 2026-12-21")
    assert "solveur : optimal" in out.summary and "2 lots à placer" in out.summary
    ar = tools.commission_schedule(language="ar")
    assert "جلسة اللجنة 2026-12-04" in lines_of(ar)[1] and "الحل : أمثل" in ar.summary


def what_if_result(deltas, saved=()):
    sched = schedule_result([])
    return WhatIfResult(as_of=AS_OF, risk_threshold=0.5, lots=deltas, expected_expirations_old=3.14159,
                        expected_expirations_new=1.25, saved_by_risk=list(saved), saved_by_schedule=[],
                        old_schedule=sched, new_schedule=sched)


def test_what_if_echoes_the_cap(monkeypatch):
    seen = {}

    def fake(request):
        seen["max"] = request.changes.evaluation_max_days
        deltas = [LotDelta(lot_id="1", n=1, old_risk=0.7, new_risk=0.3, delta=-0.4, saved=True),
                  LotDelta(lot_id="2.1", n=2, old_risk=0.6, new_risk=0.55, delta=-0.05, saved=False),
                  LotDelta(lot_id="3", n=3, old_risk=0.2, new_risk=0.2, delta=0.0, saved=False)]
        return what_if_result(deltas, saved=["1"])

    monkeypatch.setattr(or_contract, "what_if", fake)
    monkeypatch.setattr(tools, "OR_SETTINGS", ORSettings(n_runs=100))
    out = tools.what_if_evaluation(evaluation_max_days=21, language="fr")
    assert seen["max"] == 21
    assert out.summary.startswith("Plafond d'évaluation testé : 21 jours.")
    assert "3.1 (simulé) contre 1.2 (simulé)" in out.summary or "3.1 (simulé) contre 1.3 (simulé)" in out.summary
    assert lines_of(out) == ["AO 1 : risque 70 % (simulé) → 30 % (simulé), sort de la zone de risque",
                             "AO 2, lot 1 : risque 60 % (simulé) → 55 % (simulé)"]   # unchanged lot 3 absent
    assert "1 lot sort de la zone de risque sur 2 lots" in out.summary
    ar = tools.what_if_evaluation(evaluation_max_days=0, language="ar")
    assert "السقف المختبر لمدة التقييم : 0 يوما" in ar.summary and "(محاكاة)" in ar.summary


def alert(n=11, idx=2, milestone="j120", days_left=12, level="due", kind="contractual", rule_status="active"):
    return Alert(lot_id=f"{n}.{idx}", n=n, lot_label=f"AO {n}, lot {idx}", milestone=milestone,
                 due=J120, days_left=days_left, level=level, rule_id="r", kind=kind, rule_status=rule_status,
                 source="s", audience=[], message="m")


def stored(alert_, id_):
    return StoredAlert(id=id_, alert_key=f"{alert_.lot_id}:{alert_.milestone}", lot_id=alert_.lot_id, n=alert_.n,
                       milestone=alert_.milestone, level=alert_.level, due=alert_.due, days_left=alert_.days_left,
                       rule_id="r", kind=alert_.kind, rule_status=alert_.rule_status, source="s", message="m",
                       audience=[], status="new", first_raised_at=datetime(2026, 11, 1),
                       last_seen_at=datetime(2026, 11, 2))


def test_alert_stored_id_attached(monkeypatch):
    a1, a2 = alert(), alert(n=12, idx=1, milestone="j90", days_left=-4, level="overdue")
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [a1, a2])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [stored(a1, 17)])
    out = tools.current_alerts(language="fr")
    assert lines_of(out) == [
        "AO 11, lot 2 : J120, échéance le 2026-12-20, 12 jours restants, niveau échéance, règle contractuelle, alerte 17",
        "AO 12, lot 1 : J90, échéance le 2026-12-20, dépassée de 4 jours, niveau retard, règle contractuelle"]
    assert out.summary == "2 alertes actives."
    assert "تنبيه 17" in lines_of(tools.current_alerts(language="ar"))[0]
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    assert "alerte 17" not in lines_of(tools.current_alerts(language="fr"))[0]   # the stored lookup is optional


def test_alert_to_confirm_labelled(monkeypatch):
    monkeypatch.setattr(contracts, "list_alerts",
                        lambda *a, **k: [alert(rule_status="to_confirm", kind="internal")])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    assert "règle interne (à confirmer)" in lines_of(tools.current_alerts(language="fr"))[0]
    assert "قاعدة داخلية (للتأكيد)" in lines_of(tools.current_alerts(language="ar"))[0]


def test_alerts_are_capped(monkeypatch):
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [alert(n=k) for k in range(1, 15)])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    lines = lines_of(tools.current_alerts(language="fr"))
    assert len(lines) == MAX_LINES + 1 and lines[-1] == "Non listées : 4 alertes"


def test_open_portfolio_counts_by_status(monkeypatch):
    lots = [TenderLot(id=str(k), n=k, status=s) for k, s in enumerate(
        ["opened", "opened", "under_evaluation", "signed", "unsuccessful", "not_launched"], start=1)]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    out = tools.open_portfolio(language="fr")
    assert out.summary == "3 lots ouverts (2 offres ouvertes ; 1 en évaluation)." and out.items == []
    assert tools.open_portfolio(language="ar").summary == "الأقساط المفتوحة : 3 (تم فتح العروض 2، قيد التقييم 1)."


# ---- confidentiality -----------------------------------------------------------------------------------------
def test_outputs_carry_no_confidential_field(world, monkeypatch):
    awardee, amount, obj = "SOCIETE INVENTEE SARL", "123456.789", "Travaux inventés de la zone zéro"
    world.risks = [risk_of(1, 0.8), risk_of(2, None)]
    lots = [TenderLot(id="1", n=1, status="under_evaluation", awardee=awardee, amount_tnd=123456.789, object=obj,
                      j120=datetime(2026, 12, 20)), TenderLot(id="2", n=2, status="under_evaluation")]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [alert(n=1, idx=1)])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [save_result()])
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: [save_result()])
    monkeypatch.setattr(or_contract, "schedule", lambda request: schedule_result([assignment(1)]))
    monkeypatch.setattr(or_contract, "what_if", lambda request: what_if_result([]))
    outputs = [tools.lots_at_risk(language="fr"), tools.tender_status(tender=1, language="fr"),
               tools.save_tender_options(tender=1, language="fr"), tools.save_all_options(language="fr"),
               tools.commission_schedule(language="fr"), tools.what_if_evaluation(evaluation_max_days=9, language="fr"),
               tools.current_alerts(language="fr"), tools.open_portfolio(language="fr")]
    for out in outputs:
        dump = out.model_dump_json()
        assert awardee not in dump and "123456" not in dump and obj not in dump
        assert set(out.model_dump()) == {"summary", "items"}


# ---- amendments after the first build -------------------------------------------------------------------------
def _count_outputs(world, monkeypatch, language):
    """Every tool that states a count, on invented data with counts of 0, 1 and several."""
    world.risks = [risk_of(1, 0.8), risk_of(2, 0.9), risk_of(3, None)]
    lots = [TenderLot(id=str(k), n=k, status="opened") for k in (1, 2, 3)]
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: lots)
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [])
    monkeypatch.setattr(or_contract, "save_tender", lambda n, threshold=0.5, settings=None: [save_result()])
    monkeypatch.setattr(or_contract, "save_all",
                        lambda threshold=0.5, settings=None, as_of=None: [save_result(n=k) for k in range(1, 14)])
    monkeypatch.setattr(or_contract, "schedule", lambda request: schedule_result([assignment(1)]))
    monkeypatch.setattr(or_contract, "what_if", lambda request: what_if_result(
        [LotDelta(lot_id="1", n=1, old_risk=0.7, new_risk=0.3, delta=-0.4, saved=True)], saved=["1"]))
    return [tools.lots_at_risk(language=language), tools.tender_status(tender=1, language=language),
            tools.save_tender_options(tender=1, language=language), tools.save_all_options(language=language),
            tools.commission_schedule(language=language),
            tools.what_if_evaluation(evaluation_max_days=9, language=language),
            tools.open_portfolio(language=language)]


def test_counts_say_lots(world, monkeypatch):
    for out in _count_outputs(world, monkeypatch, "fr"):
        assert "lot" in out.summary and "marché" not in out.summary, out.summary
    for out in _count_outputs(world, monkeypatch, "ar"):
        assert "قسط" in out.summary or "قساط" in out.summary, out.summary
    for language in ("fr", "ar", "aeb"):
        assert all("marché" not in x for out in _count_outputs(world, monkeypatch, language)
                   for x in lines_of(out) if x.startswith(("Non list", "غير مدرجة")))
    monkeypatch.setattr(contracts, "list_tenders", lambda *a, **k: world.tender_lots())   # the lots follow `world` again
    # the not-listed line of lots_at_risk is code-written too, singular and plural, in both languages
    world.risks = [risk_of(n, 0.95 - 0.02 * n) for n in range(1, 12)]
    assert lines_of(tools.lots_at_risk(language="fr"))[-1] == "Non listés : 1 lot à risque ; 0 lot non calculable"
    assert "marché" not in lines_of(tools.lots_at_risk(language="fr"))[-1]
    assert "الأقساط" in lines_of(tools.lots_at_risk(language="ar"))[-1]
    world.risks = []
    assert tools.lots_at_risk(language="fr").summary.startswith("0 lot à risque sur 0 ouverts")
    world.risks = [risk_of(1, 0.8)]
    assert tools.lots_at_risk(language="fr").summary.startswith("1 lot à risque sur 1 ouverts")
    world.risks = [risk_of(1, 0.8), risk_of(2, 0.8)]
    assert tools.lots_at_risk(language="fr").summary.startswith("2 lots à risque sur 2 ouverts")


def test_arabic_alternative_is_labelled_french_recommendation(monkeypatch):
    text = "Vérifier la prolongation (à confirmer)."
    results = [save_result(n=1, status="cannot_save", alternatives=[text]),
               save_result(n=2, status="cannot_save", alternatives=[text])]      # identical texts, two lots
    monkeypatch.setattr(or_contract, "save_all", lambda threshold=0.5, settings=None, as_of=None: results)
    prefix = "توصية للتأكيد (النص بالفرنسية) : "
    for language in ("ar", "aeb"):
        lines = [x for x in lines_of(tools.save_all_options(language=language)) if text in x]
        assert lines == [f"{prefix}{text} (طلب العروض 1)", f"{prefix}{text} (طلب العروض 2)"]
        assert len(set(lines)) == 2                               # the lot keeps identical texts distinct facts
    fr = [x for x in lines_of(tools.save_all_options(language="fr")) if text in x]
    assert fr == [f"Recommandation (à confirmer) : {text} (AO 1)", f"Recommandation (à confirmer) : {text} (AO 2)"]


@pytest.mark.parametrize("failure", ["raises", "none"])
def test_stored_alerts_failure_is_tolerated(monkeypatch, failure):
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [alert(), alert(n=12, idx=1, milestone="j90")])

    def stored_alerts(*a, **k):
        if failure == "raises":
            raise RuntimeError("database unavailable")
        return None
    monkeypatch.setattr(contracts, "list_stored_alerts", stored_alerts)
    for language, word in (("fr", "alerte "), ("ar", "تنبيه ")):
        out = tools.current_alerts(language=language)
        assert len(out.items) == 2
        assert not any(re.search(word + r"\d", x.line) for x in out.items)     # no stored id on any line
    assert tools.current_alerts(language="fr").summary == "2 alertes actives."


def test_at_risk_makes_one_proc_or_call(world):
    # 10 at-risk lots over 4 tenders (some multi-lot), listed out of order: one call holds every open lot id
    world.risks = [risk_of(4, 0.82, idx=2), risk_of(1, 0.9, idx=1), risk_of(3, 0.84, idx=1),
                   risk_of(2, 0.87, idx=1), risk_of(1, 0.89, idx=2), risk_of(2, 0.86, idx=2),
                   risk_of(1, 0.88, idx=3), risk_of(4, 0.81, idx=1), risk_of(2, 0.85, idx=3),
                   risk_of(3, 0.83, idx=2), risk_of(5, 0.7, status="signed")]
    assert len(tools.lots_at_risk(language="fr").items) == 10
    [(ids, _, _)] = world.batch_calls
    assert ids == sorted((r.lot_id for r in world.risks if r.status != "signed"), key=tools._lot_sort_key)
    assert len(ids) == 10 and world.legacy_calls == []
    # tender_status: one tender, one `tender_risk` call
    world.batch_calls.clear()
    tools.tender_status(tender=1, language="fr")
    assert [c[0] for c in world.legacy_calls] == ["tender_risk"] and world.legacy_calls[0][1][0] == 1
    assert world.batch_calls == []


def open_lots_world(world, count):
    world.risks = [risk_of(n, 0.1) for n in range(1, count + 1)]     # not at risk: the lines stay few
    world.as_of = date(2026, 11, 20)


@pytest.mark.parametrize("count, chunks", [(0, []), (MAX_LOTS_PER_CALL, [MAX_LOTS_PER_CALL]),
                                           (MAX_LOTS_PER_CALL + 1, [MAX_LOTS_PER_CALL, 1])])
def test_open_lots_are_split_at_the_bound(world, count, chunks):
    open_lots_world(world, count)
    portfolio = world.tender_lots()
    out = tools.lots_at_risk(language="fr")
    assert [len(c[0]) for c in world.batch_calls] == chunks and len(world.batch_calls) == len(chunks)
    requested = [i for c in world.batch_calls for i in c[0]]
    assert sorted(requested) == sorted(r.lot_id for r in world.risks) and len(set(requested)) == count
    assert world.legacy_calls == []
    assert f"sur {count} ouverts" in out.summary
    if len(chunks) == 2:
        first, second = world.batch_calls
        assert first[2] is None and second[2] == world.as_of          # the second chunk keeps the first one's date
        assert first[1] is second[1] and first[1] == portfolio         # one portfolio for both
        assert second[0] == [world.risks[-1].lot_id]                   # the sorted tail
    elif chunks:
        assert world.batch_calls[0][2] is None


# ---- the fact budget of the agent skeleton ------------------------------------------------------------------
def _facts_in(out: BriefingOutput) -> int:
    return 1 + len(out.items)


@pytest.mark.parametrize("language", ["fr", "ar"])
@pytest.mark.parametrize("total", [250, 1000, 5000])
def test_uncomputable_lots_in_distinct_tenders_fit_the_fact_budget(world, total, language):
    world.risks = [risk_of(n, None) for n in range(1, total + 1)]
    world.risks += [risk_of(10_000 + k, 0.9 - 0.01 * k) for k in range(15)]       # 15 computed at-risk lots
    out = tools.lots_at_risk(language=language)
    assert _facts_in(out) <= MAX_FACTS
    lines = lines_of(out)
    assert lines[-1].startswith("Non listés") or lines[-1].startswith("غير مدرجة")
    tender_lines = [x for x in lines if UNCOMPUTABLE_FR in x or UNCOMPUTABLE_AR in x]
    further = lines[len(tender_lines)]
    k = int(re.search(r"\d+", further).group(0))
    assert len(tender_lines) + k == total                          # every tender is listed or counted
    assert k > 0
    assert f"{total} " in out.summary or f"{total}." in out.summary  # the summary keeps the full lot count
    assert ("liste de surveillance du tableau de bord" in out.summary) if language == "fr" \
        else ("قائمة المراقبة" in out.summary)


def test_uncomputable_lots_that_fit_are_not_cut(world):
    world.risks = [risk_of(n, None) for n in range(1, 200)]       # 199 tenders: exactly the room left
    out = tools.lots_at_risk(language="fr")
    assert len(out.items) == 199 and _facts_in(out) == MAX_FACTS
    assert all(UNCOMPUTABLE_FR in x for x in lines_of(out)) and "surveillance" not in out.summary
    world.risks.append(risk_of(300, None))       # 200 tenders: one too many
    out = tools.lots_at_risk(language="fr")
    assert _facts_in(out) <= MAX_FACTS and lines_of(out)[-1] == (
        "2 autres AO ont des lots dont le risque n'est pas calculable")   # 198 listed + the line


def test_every_list_tool_fits_the_fact_budget_at_its_worst(monkeypatch):
    # save: MAX_LINES results, each with its head and two recommendations, plus the "not listed" line
    results = [save_result(n=k, status="cannot_save", alternatives=["a", "b"]) for k in range(1, 400)]
    monkeypatch.setattr(or_contract, "save_all", lambda *a, **k: results)
    assert _facts_in(tools.save_all_options(language="fr")) <= MAX_FACTS
    monkeypatch.setattr(or_contract, "schedule",
                        lambda request: schedule_result([assignment(k) for k in range(1, 400)]))
    assert _facts_in(tools.commission_schedule(language="fr")) <= MAX_FACTS
    deltas = [LotDelta(lot_id=str(k), n=k, old_risk=0.7, new_risk=0.3, delta=-0.4, saved=True) for k in range(1, 400)]
    monkeypatch.setattr(or_contract, "what_if", lambda request: what_if_result(deltas))
    assert _facts_in(tools.what_if_evaluation(evaluation_max_days=5, language="fr")) <= MAX_FACTS
    monkeypatch.setattr(contracts, "list_alerts", lambda *a, **k: [alert(n=k) for k in range(1, 400)])
    monkeypatch.setattr(contracts, "list_stored_alerts", lambda *a, **k: [])
    assert _facts_in(tools.current_alerts(language="fr")) <= MAX_FACTS
    assert MAX_LINES * 3 + 2 <= MAX_FACTS          # the worst save answer, whatever the lines kept
