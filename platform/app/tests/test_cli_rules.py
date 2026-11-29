"""`rassed rules-status`, `confirm-rule`, `rules-audit-repair`: a legal rule becomes active only through a named
person's confirmation made here. Invented legal text only, memory stores (conftest forces them)."""
import copy
import os
import shutil
import uuid

import pytest
import yaml

from app.cli import main
from kernel.config import get_settings
from modules.audit import contract as audit
from modules.proc_legal import contract as legal
from modules.proc_rules import contract as rules

RULE = "missing_documents_period"  # shipped: cites article 60, no pending field


class Mapping:
    """The shipped catalogue copied to a temporary file (read through RASSED_RULES_FILE) whose `citation_texts.decree`
    a test sets: in the shipped file nobody has bound it yet."""

    def __init__(self, tmp_path, monkeypatch):
        shipped = get_settings().rules_path
        self.data = copy.deepcopy(yaml.safe_load(shipped.read_text(encoding="utf-8")))
        self.path = tmp_path / "rules.yaml"
        for sibling in shipped.parent.glob("holidays*.yaml"):  # read beside the rules file
            shutil.copy(sibling, tmp_path / sibling.name)
        self.monkeypatch, self.writes = monkeypatch, 0
        self.write()

    def bind(self, text_id: str) -> None:
        self.data["citation_texts"]["decree"] = text_id
        self.write()

    def write(self) -> None:
        self.path.write_text(yaml.safe_dump(self.data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        self.monkeypatch.setenv("RASSED_RULES_FILE", str(self.path))
        self.writes += 1
        stat = self.path.stat()
        os.utime(self.path, ns=(stat.st_atime_ns, stat.st_mtime_ns + self.writes * 5_000_000_000))
        get_settings.cache_clear()


_mapping: list[Mapping] = []


@pytest.fixture(autouse=True)
def mapping(tmp_path, monkeypatch):
    _mapping[:] = [Mapping(tmp_path, monkeypatch)]
    yield _mapping[0]
    _mapping.clear()
    monkeypatch.delenv("RASSED_RULES_FILE", raising=False)
    get_settings.cache_clear()


def invented_text(article: str = "60", *, fictitious: bool = False, label: str = "legal",
                  bind: bool = True) -> tuple[str, str]:
    """An invented text in the corpus; by default the catalogue's decree mapping is set to it (a person did it)."""
    text_id = f"reel-test-{uuid.uuid4().hex[:8]}"
    legal.import_source(legal.LegalSource(
        text_id=text_id, title="Texte inventé pour un test", rank="decree", label=label, version="v1",
        effective_date="2020-01-01", language="fr", fictitious=fictitious,
        articles=[legal.SourceArticle(key=article, heading=f"Article {article}",
                                      text="Phrase inventée pour un test.")]))
    if bind:
        _mapping[0].bind(text_id)
    return text_id, "v1"


def confirm(text_id: str, version: str, *extra: str, rule: str = RULE, by: str = "Personne Inventee") -> int:
    return main(["confirm-rule", rule, "--text-id", text_id, "--version", version, "--by", by, *extra])


def line_of(out: str, rule: str) -> str:
    [line] = [x for x in out.splitlines() if x.startswith(rule + " ")]
    return line


def test_rules_status_lists_every_rule_without_active_legal(capsys):
    assert main(["rules-status"]) == 0
    out = capsys.readouterr().out
    states = rules.list_rule_states()
    assert states
    for state in states:
        assert line_of(out, state.rule_id)
        if state.kind == "legal":
            assert f"effectif : {state.status}" in line_of(out, state.rule_id)
            assert state.status != "active"
    assert "texte cité non désigné dans le catalogue" in line_of(out, RULE)  # shipped: the decree is not bound to a corpus text yet
    invented_text()  # a person binds the decree to a loaded text: what is missing is now the confirmation
    assert main(["rules-status", "--rule", RULE]) == 0
    assert "manque : aucune confirmation enregistrée" in capsys.readouterr().out
    assert "article" in line_of(out, "article_50_thresholds")


def test_rules_status_missing_only(capsys):
    text_id, version = invented_text()
    assert confirm(text_id, version, "--attest") == 0
    capsys.readouterr()
    assert main(["rules-status", "--missing-only"]) == 0
    out = capsys.readouterr().out
    assert RULE not in out
    assert "offer_validity_legal_120" in out
    assert main(["rules-status", "--rule", "no_such_rule"]) == 2
    assert "Refusé : unknown_rule" in capsys.readouterr().err


def test_confirm_rule_refused_on_fictitious_corpus(capsys):
    text_id, version = invented_text(fictitious=True)
    assert confirm(text_id, version, "--attest") == 2
    assert "Refusé : fictitious_version" in capsys.readouterr().err
    assert rules.citation_state(RULE).status == "to_confirm"
    assert audit.list_events(f"rule:{RULE}") == []


def test_confirm_rule_records_and_audits(capsys):
    text_id, version = invented_text()
    assert confirm(text_id, version, "--attest") == 0
    out = capsys.readouterr().out
    assert "Personne Inventee" in out and "Statut effectif de la règle : active" in out
    assert main(["rules-status", "--rule", RULE]) == 0
    line = capsys.readouterr().out
    assert "effectif : active" in line and f"version {version}" in line
    assert main(["audit", "--target", f"rule:{RULE}"]) == 0
    audited = capsys.readouterr().out
    assert "Personne Inventee" in audited and f"{text_id} art. 60" in audited


def test_confirm_rule_requires_attest_and_by(capsys):
    text_id, version = invented_text()
    assert confirm(text_id, version) == 2  # no --attest
    assert "Refusé : attestation_missing" in capsys.readouterr().err
    with pytest.raises(SystemExit) as exc:  # --by is required
        main(["confirm-rule", RULE, "--text-id", text_id, "--version", version, "--attest"])
    assert exc.value.code == 2
    capsys.readouterr()
    assert rules.citation_state(RULE).status == "to_confirm"
    assert audit.list_events(f"rule:{RULE}") == []


@pytest.mark.parametrize("who", ["system", "Agent", "claude"])
def test_confirm_rule_refuses_machine_identity(capsys, who):
    text_id, version = invented_text()
    assert confirm(text_id, version, "--attest", by=who) == 2
    assert "Refusé : confirmer_not_a_person" in capsys.readouterr().err
    assert rules.citation_state(RULE).status == "to_confirm"


def test_rules_audit_repair_writes_missing_entries(monkeypatch, capsys):
    text_id, version = invented_text()
    real_record = audit.record

    def failing(event):
        raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")

    monkeypatch.setattr(audit, "record", failing)
    assert confirm(text_id, version, "--attest") == 2
    err = capsys.readouterr().err
    assert "AuditWriteFailed" in err and "rassed rules-audit-repair" in err
    assert rules.citation_state(RULE).status == "active"  # the row is stored
    assert audit.list_events(f"rule:{RULE}") == []
    monkeypatch.setattr(audit, "record", real_record)
    assert main(["rules-audit-repair"]) == 0
    assert capsys.readouterr().out.startswith("1 ")
    [event] = audit.list_events(f"rule:{RULE}")
    assert event.actor == "Personne Inventee"
    assert main(["rules-audit-repair"]) == 0
    assert capsys.readouterr().out.startswith("0 ")


def test_no_http_route_confirms_a_rule():
    from app.api import app
    paths = app.openapi()["paths"]
    assert {p: sorted(m) for p, m in paths.items() if p.startswith("/rules")} == {
        "/rules/penalty": ["get"],
        "/rules/internal": ["get"],
        "/rules/internal/{rule_id}/decisions": ["get"],
        "/rules/internal/{rule_id}/validate": ["post"],
        "/rules/internal/{rule_id}/deactivate": ["post"],
        "/rules/internal/{rule_id}/undo": ["post"],
    }
    # a zone activity table, not a legal rule, is confirmed there by a dalila_admin
    assert {p for p in paths if "confirm" in p} <= {"/dalila/activities/zone/confirm"}


def test_confirm_rule_refused_while_the_mapping_is_pending(capsys, mapping):
    text_id, version = invented_text(bind=False)
    assert mapping.data["citation_texts"] == {"decree": "to_confirm"}
    assert confirm(text_id, version, "--attest") == 2
    assert "Refusé : citation_text_unbound" in capsys.readouterr().err
    assert rules.citation_state(RULE).status == "to_confirm"
    assert audit.list_events(f"rule:{RULE}") == []


def test_confirm_rule_refused_on_another_text_with_the_same_article(capsys):
    cited, version = invented_text()
    unrelated, _ = invented_text(bind=False)  # holds an article 60 too, but is not the cited text
    assert confirm(unrelated, version, "--attest") == 2
    assert "Refusé : wrong_text" in capsys.readouterr().err
    assert rules.citation_state(RULE).status == "to_confirm"
    assert audit.list_events(f"rule:{RULE}") == []
    assert confirm(cited, version, "--attest") == 0
    assert rules.citation_state(RULE).status == "active"


@pytest.mark.parametrize("who", ["root", "\u200b\u200b", "Claude Code", "12"])
def test_confirm_rule_refuses_invisible_or_machine_names(capsys, who):
    text_id, version = invented_text()
    assert confirm(text_id, version, "--attest", by=who) == 2
    assert "Refusé : confirmer_not_a_person" in capsys.readouterr().err
    assert rules.citation_state(RULE).status == "to_confirm"


def test_rules_status_prints_no_raw_code_for_any_missing_reason(capsys, monkeypatch):
    """Every reason the citation state can produce has a French text: iterate over the `Missing` literal."""
    import typing
    reasons = typing.get_args(typing.get_args(rules.CitationState.model_fields["missing"].annotation)[0])
    assert {"citation_text_unbound", "kind_invalid"} <= set(reasons)
    base = rules.citation_state(RULE)
    monkeypatch.setattr(rules, "list_rule_states", lambda cat=None: [base.model_copy(update={"missing": list(reasons)})])
    assert main(["rules-status"]) == 0
    line = line_of(capsys.readouterr().out, RULE)
    for reason in reasons:
        assert reason not in line
    assert "texte cité non désigné dans le catalogue" in line and "nature de la règle mal écrite" in line
