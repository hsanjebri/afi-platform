from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from modules.dalila_data.contract import ImportReport, Zone
from modules.dalila_tools import catalogue, service
from modules.dalila_tools.catalogue import DEFAULT_PATH, evaluate, load_catalogue
from modules.dalila_tools.models import ConfigError, ProjectProfileInput, SubjectNotFound

FINISHED = datetime(2026, 1, 1, tzinfo=timezone.utc)
CITATION = {"text": "Invented text of an invented law", "article": "Art. 1", "version": "v-test",
            "text_id": "fictif-test", "quote": "Une phrase inventée (texte fictif)."}


def _cond(field, op, value) -> dict:
    return {"field": field, "op": op, "value": value}


def _entry(entry_id="e1", **over) -> dict:
    entry = {"id": entry_id, "kind": "incentive", "label": "legal", "status": "active", "citation": dict(CITATION),
             "title_fr": "Avantage inventé", "title_ar": "امتياز مخترع",
             "conditions": [_cond("project.direct_jobs", "gte", 1)]}
    entry.update(over)
    return entry


def _load(tmp_path: Path, entries: list[dict], status="to_confirm"):
    path = tmp_path / "catalogue.yaml"
    path.write_text(yaml.safe_dump({"status": status, "entries": entries}, allow_unicode=True), encoding="utf-8")
    return load_catalogue(path)


def _only(tmp_path, kind="incentive", **over):
    cat, _ = _load(tmp_path, [_entry(kind=kind, **over)])
    return cat


def _outcome(tmp_path, condition, **profile):
    cat = _only(tmp_path, conditions=[condition])
    return evaluate(ProjectProfileInput(**profile), "incentive", cat)[0].checks[0].outcome


class FakeReads:
    def __init__(self, zones: dict[int, Zone]):
        self.zones = zones

    def get_zone(self, code):
        return self.zones.get(code)

    def last_import(self):
        return ImportReport(run_id="r1", finished_at=FINISHED, content_sha256="d1", rows={}, issues={})


def _zone(code=7, visible=True, **over) -> Zone:
    data = dict(code=code, visible=visible, sanitized=False, location_status="missing", has_outline=False)
    data.update(over)
    return Zone(**data)


def test_shipped_catalogue_loads_empty():
    cat, ref = load_catalogue(DEFAULT_PATH)
    assert cat.entries == [] and ref.status == "to_confirm" and ref.file == "config/catalogue.yaml"
    with service.use_reads(FakeReads({})):
        for tool in (catalogue.check_incentives, catalogue.qualify_project):
            result = tool(ProjectProfileInput(sector="anything", direct_jobs=5))
            assert result.empty_reason == "no_written_source"
            assert result.evaluations == [] and result.data_version is None and result.sources == []
            assert result.catalogue == ref


def test_empty_catalogue_still_refuses_a_hidden_zone_and_reads_a_visible_one():
    with service.use_reads(FakeReads({1: _zone(1, visible=False), 2: _zone(2)})):
        with pytest.raises(SubjectNotFound):
            catalogue.check_incentives(ProjectProfileInput(zone_code=1))
        result = catalogue.qualify_project(ProjectProfileInput(zone_code=2))
    assert result.empty_reason == "no_written_source" and result.evaluations == []
    assert result.data_version is not None and result.sources[0].table == "zones"


@pytest.mark.parametrize("citation", [
    None,
    {"text": " ", "article": "Art. 1", "version": "v"},
    {"text": "t", "article": "", "version": "v"},
    {"text": "t", "article": "Art. 1", "version": "  "},
])
def test_entry_without_citation_cannot_be_active(tmp_path, citation):
    with pytest.raises(ConfigError, match="active entry needs a citation"):
        _load(tmp_path, [_entry(citation=citation)])


@pytest.mark.parametrize("benefit", [{"benefit_fr": "Un avantage"}, {"benefit_ar": "ميزة"}])
def test_qualification_entry_with_a_benefit_is_refused(tmp_path, benefit):
    with pytest.raises(ConfigError, match="benefits are for incentives"):
        _load(tmp_path, [_entry(kind="qualification", **benefit)])
    _load(tmp_path, [_entry(kind="incentive", **benefit)])
    _load(tmp_path, [_entry(kind="qualification")])


def test_to_confirm_entry_is_marked(tmp_path):
    cat, _ = _load(tmp_path, [_entry("a", status="to_confirm", citation=None, label="recommendation"),
                              _entry("b", status="active", label="contractual")])
    done = {e.entry.entry_id: e for e in evaluate(ProjectProfileInput(), "incentive", cat)}
    assert done["a"].presented_as == "to_confirm" and done["a"].entry.citation is None
    assert done["a"].entry.label == "recommendation" and done["a"].entry.status == "to_confirm"
    assert done["b"].presented_as == "cited_rule" and done["b"].entry.citation.article == "Art. 1"
    assert done["b"].entry.label == "contractual" and done["b"].entry.status == "active"


def test_every_label_is_kept(tmp_path):
    labels = ["legal", "contractual", "internal", "recommendation"]
    cat, _ = _load(tmp_path, [_entry(f"e{i}", label=label) for i, label in enumerate(labels)])
    assert [e.entry.label for e in evaluate(ProjectProfileInput(), "incentive", cat)] == labels


def test_inactive_entry_is_skipped(tmp_path):
    cat, _ = _load(tmp_path, [_entry("a", status="inactive"), _entry("b")])
    assert [e.entry.entry_id for e in evaluate(ProjectProfileInput(), "incentive", cat)] == ["b"]


def test_kinds_are_separate_and_ordered_by_id(tmp_path):
    cat, ref = _load(tmp_path, [_entry("z"), _entry("a"), _entry("q", kind="qualification")])
    with catalogue.use_catalogue(cat, ref):
        assert [e.entry.entry_id for e in catalogue.check_incentives(ProjectProfileInput()).evaluations] == ["a", "z"]
        qual = catalogue.qualify_project(ProjectProfileInput())
        assert [e.entry.entry_id for e in qual.evaluations] == ["q"] and qual.empty_reason is None


def test_kind_without_entry_says_no_written_source(tmp_path):
    cat, ref = _load(tmp_path, [_entry("a")])
    with catalogue.use_catalogue(cat, ref):
        assert catalogue.qualify_project(ProjectProfileInput()).empty_reason == "no_written_source"
        assert catalogue.check_incentives(ProjectProfileInput()).empty_reason is None


@pytest.mark.parametrize("status,citation", [("active", dict(CITATION)), ("to_confirm", None)])
def test_entry_without_conditions_is_refused(tmp_path, status, citation):
    with pytest.raises(ConfigError, match="at least one condition"):
        _load(tmp_path, [_entry("e", status=status, citation=citation, conditions=[])])


def test_inactive_entry_without_conditions_loads(tmp_path):
    cat, _ = _load(tmp_path, [_entry("old", status="inactive", citation=None, conditions=[])])
    assert cat.entries[0].conditions == []


def test_only_inactive_entries_say_no_written_source(tmp_path):
    cat, ref = _load(tmp_path, [_entry("old", status="inactive", citation=None)])
    with catalogue.use_catalogue(cat, ref):
        result = catalogue.check_incentives(ProjectProfileInput(direct_jobs=5))
    assert result.empty_reason == "no_written_source" and result.evaluations == []


def test_only_to_confirm_entries_say_no_written_source_but_are_listed(tmp_path):
    cat, ref = _load(tmp_path, [_entry("draft", status="to_confirm", citation=None)])
    with catalogue.use_catalogue(cat, ref):
        result = catalogue.check_incentives(ProjectProfileInput(direct_jobs=5))
    assert result.empty_reason == "no_written_source"
    assert [e.entry.entry_id for e in result.evaluations] == ["draft"]
    assert result.evaluations[0].presented_as == "to_confirm"


def test_to_confirm_entry_withholds_benefit_text(tmp_path):
    cat, ref = _load(tmp_path, [_entry("draft", status="to_confirm", citation=None,
                                       benefit_fr="Avantage", benefit_ar="ميزة")])
    with catalogue.use_catalogue(cat, ref):
        done = catalogue.check_incentives(ProjectProfileInput(direct_jobs=5)).evaluations[0]
    assert done.benefit_fr is None and done.benefit_ar is None
    assert done.title_fr == "Avantage inventé"


def test_active_entry_keeps_benefit_text(tmp_path):
    cat, ref = _load(tmp_path, [_entry("rule", benefit_fr="Avantage", benefit_ar="ميزة")])
    with catalogue.use_catalogue(cat, ref):
        done = catalogue.check_incentives(ProjectProfileInput(direct_jobs=5)).evaluations[0]
    assert (done.benefit_fr, done.benefit_ar) == ("Avantage", "ميزة")


@pytest.mark.parametrize("op,value,actual,expected", [
    ("gte", 10, 10, "met"), ("gte", 10, 9, "not_met"), ("gte", 10, 11, "met"),
    ("gt", 10, 10, "not_met"), ("gt", 10, 11, "met"), ("gt", 10, 9, "not_met"),
    ("lte", 10, 10, "met"), ("lte", 10, 11, "not_met"), ("lte", 10, 9, "met"),
    ("lt", 10, 10, "not_met"), ("lt", 10, 9, "met"), ("lt", 10, 11, "not_met"),
    ("eq", 10, 10, "met"), ("eq", 10, 11, "not_met"), ("ne", 10, 10, "not_met"), ("ne", 10, 11, "met"),
    ("in", [1, 10], 10, "met"), ("in", [1, 2], 10, "not_met"),
    ("not_in", [1, 2], 10, "met"), ("not_in", [1, 10], 10, "not_met"),
])
def test_operator_boundaries(tmp_path, op, value, actual, expected):
    assert _outcome(tmp_path, _cond("project.direct_jobs", op, value), direct_jobs=actual) == expected


@pytest.mark.parametrize("op,actual,expected", [
    ("gte", "1000000.00", "met"), ("gte", "999999.99", "not_met"),
    ("gt", "1000000.00", "not_met"), ("gt", "1000000.01", "met"),
    ("lte", "1000000", "met"), ("lte", "1000000.01", "not_met"),
    ("lt", "1000000", "not_met"), ("lt", "999999.999999", "met"),
    ("eq", "1000000.0", "met"),
])
def test_decimal_amounts_are_compared_exactly(tmp_path, op, actual, expected):
    outcome = _outcome(tmp_path, _cond("project.investment_amount", op, "1000000"),
                       investment_amount=Decimal(actual))
    assert outcome == expected


def test_sector_equality_is_exact_and_in_works(tmp_path):
    assert _outcome(tmp_path, _cond("project.sector", "eq", "textile"), sector="textile") == "met"
    assert _outcome(tmp_path, _cond("project.sector", "eq", "textile"), sector="Textile") == "not_met"
    assert _outcome(tmp_path, _cond("project.sector", "in", ["a", "textile"]), sector="textile") == "met"


@pytest.mark.parametrize("condition,profile", [
    (_cond("project.sector", "eq", "textile"), {}),
    (_cond("project.investment_amount", "gte", "5"), {}),
    (_cond("project.direct_jobs", "gte", 5), {}),
    (_cond("project.area_needed", "lt", 5), {}),
    (_cond("zone.regional_development", "eq", 1), {}),
])
def test_missing_value_is_unknown_never_assumed(tmp_path, condition, profile):
    cat = _only(tmp_path, conditions=[condition])
    done = evaluate(ProjectProfileInput(**profile), "incentive", cat)[0]
    assert done.checks[0].outcome == "unknown" and done.checks[0].actual is None
    assert done.outcome == "undetermined"


def test_zero_is_a_value_not_a_missing_one(tmp_path):
    assert _outcome(tmp_path, _cond("project.direct_jobs", "gte", 0), direct_jobs=0) == "met"
    assert _outcome(tmp_path, _cond("project.direct_jobs", "gte", 1), direct_jobs=0) == "not_met"


def test_outcome_combination(tmp_path):
    jobs, sector, amount = (_cond("project.direct_jobs", "gte", 5), _cond("project.sector", "eq", "textile"),
                            _cond("project.investment_amount", "gte", "10"))

    def run(conditions, **profile):
        return evaluate(ProjectProfileInput(**profile), "incentive", _only(tmp_path, conditions=conditions))[0].outcome

    assert run([jobs, sector], direct_jobs=9, sector="textile") == "applies"
    assert run([jobs, sector], direct_jobs=9) == "undetermined"
    assert run([jobs, sector], direct_jobs=1) == "does_not_apply"      # not_met wins over unknown
    assert run([jobs, sector, amount], direct_jobs=1, investment_amount=Decimal(99)) == "does_not_apply"


@pytest.mark.parametrize("entries,match", [
    ([_entry("a"), _entry("a")], "duplicate id"),
    ([_entry(conditions=[_cond("project.unknown_field", "eq", 1)])], "field"),
    ([_entry(conditions=[_cond("project.sector", "gte", "a")])], "numeric"),
    ([_entry(conditions=[_cond("project.direct_jobs", "in", [])])], "non-empty list"),
    ([_entry(conditions=[_cond("project.direct_jobs", "not_in", 3)])], "non-empty list"),
    ([_entry(conditions=[_cond("project.direct_jobs", "gte", "five")])], "integer"),
    ([_entry(conditions=[_cond("project.direct_jobs", "gte", 1.5)])], "boolean or a float"),
    ([_entry(conditions=[_cond("project.direct_jobs", "gte", True)])], "boolean or a float"),
    ([_entry(conditions=[_cond("project.investment_amount", "gte", 5.0)])], "boolean or a float"),
    ([_entry(conditions=[_cond("project.direct_jobs", "in", [1, 2.5])])], "boolean or a float"),
    ([_entry(conditions=[_cond("project.investment_amount", "gte", 1.5)])], "boolean or a float"),
    ([_entry(conditions=[_cond("project.investment_amount", "gte", "abc")])], "decimal"),
    ([_entry(conditions=[_cond("project.investment_amount", "gte", "NaN")])], "finite"),
    ([_entry(conditions=[_cond("project.sector", "eq", 3)])], "string"),
    ([_entry(conditions=[_cond("project.sector", "eq", ["a"])])], "single value"),
    ([_entry(conditions=[_cond("project.direct_jobs", "between", 3)])], "op"),
    ([_entry("Bad Id")], "id"),
    ([_entry(label="advice")], "label"),
    ([_entry(status="maybe")], "status"),
    ([_entry(kind="penalty")], "kind"),
    ([_entry(unexpected="x")], "unexpected"),
    ([_entry(title_fr=None)], "title_fr"),
])
def test_bad_entries_rejected(tmp_path, entries, match):
    with pytest.raises(ConfigError, match=match):
        _load(tmp_path, entries)


def test_catalogue_is_refused_as_a_whole(tmp_path):
    with pytest.raises(ConfigError):
        _load(tmp_path, [_entry("good"), _entry("bad", conditions=[_cond("project.sector", "lt", "a")])])


@pytest.mark.parametrize("text", ["entries: [", "- a\n- b\n", "status: confirmed\nentries: []\nextra: 1\n",
                                  "status: later\nentries: []\n", "entries: []\n",
                                  "status: to_confirm\nentries: !!python/tuple []\n"])
def test_bad_file_is_refused(tmp_path, text):
    path = tmp_path / "c.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError):
        load_catalogue(path)
    with pytest.raises(ConfigError):
        load_catalogue(tmp_path / "missing.yaml")


def test_error_names_the_key_not_the_value(tmp_path):
    with pytest.raises(ConfigError) as err:
        _load(tmp_path, [_entry(conditions=[_cond("project.sector", "eq", "SECRET-VALUE"),
                                            _cond("project.direct_jobs", "gte", "SECRET-VALUE")])])
    assert "SECRET-VALUE" not in str(err.value) and "e1" in str(err.value)


def test_digest_and_status_follow_the_file(tmp_path):
    _, ref = _load(tmp_path, [], status="confirmed")
    raw = (tmp_path / "catalogue.yaml").read_bytes()
    import hashlib
    assert ref.digest == hashlib.sha256(raw).hexdigest() and ref.status == "confirmed"


def test_zone_conditions_read_the_zone_and_cite_it(tmp_path):
    cat, ref = _load(tmp_path, [_entry(conditions=[
        _cond("zone.regional_development", "eq", 2), _cond("zone.governorate_id", "in", [5, 6]),
        _cond("zone.zone_type", "gte", 1)])])
    zones = {7: _zone(7, regional_development=2, governorate_id=6, zone_type=1),
             8: _zone(8, regional_development=1, governorate_id=6, zone_type=1),
             9: _zone(9, regional_development=2)}
    with catalogue.use_catalogue(cat, ref), service.use_reads(FakeReads(zones)):
        ok = catalogue.check_incentives(ProjectProfileInput(zone_code=7))
        no = catalogue.check_incentives(ProjectProfileInput(zone_code=8))
        part = catalogue.check_incentives(ProjectProfileInput(zone_code=9))
        none = catalogue.check_incentives(ProjectProfileInput())
    assert ok.evaluations[0].outcome == "applies"
    assert [c.actual for c in ok.evaluations[0].checks] == ["2", "6", "1"]
    assert [(s.table, s.column, s.value) for s in ok.sources] == [("zones", "code", "7")]
    assert ok.data_version is not None and ok.data_version.run_id == "r1"
    assert no.evaluations[0].outcome == "does_not_apply"
    assert part.evaluations[0].outcome == "undetermined"
    assert none.evaluations[0].outcome == "undetermined" and none.sources == [] and none.data_version is None


@pytest.mark.parametrize("zone_code,reason", [(1, "zone_hidden"), (99, "not_found")])
def test_hidden_zone_refused(tmp_path, zone_code, reason):
    cat, ref = _load(tmp_path, [_entry(conditions=[_cond("zone.zone_type", "eq", 1)])])
    with catalogue.use_catalogue(cat, ref), service.use_reads(FakeReads({1: _zone(1, visible=False, zone_type=1)})):
        for tool in (catalogue.check_incentives, catalogue.qualify_project):
            with pytest.raises(SubjectNotFound) as err:
                tool(ProjectProfileInput(zone_code=zone_code))
            assert err.value.reason == reason
