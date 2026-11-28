"""`rassed rules-status`, `confirm-rule`, `rules-audit-repair`: a legal rule becomes active only through a named
person's confirmation made here. Invented legal text only, memory stores (conftest forces them)."""
import uuid

import pytest

from app.cli import main
from modules.audit import contract as audit
from modules.proc_legal import contract as legal
from modules.proc_rules import contract as rules

RULE = "missing_documents_period"  # shipped: cites article 60, no pending field


def invented_text(article: str = "60", *, fictitious: bool = False, label: str = "legal") -> tuple[str, str]:
    text_id = f"reel-test-{uuid.uuid4().hex[:8]}"
    legal.import_source(legal.LegalSource(
        text_id=text_id, title="Texte inventé pour un test", rank="decree", label=label, version="v1",
        effective_date="2020-01-01", language="fr", fictitious=fictitious,
        articles=[legal.SourceArticle(key=article, heading=f"Article {article}",
                                      text="Phrase inventée pour un test.")]))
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
    assert "manque : aucune confirmation enregistrée" in line_of(out, RULE)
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
    assert {p: sorted(m) for p, m in paths.items() if p.startswith("/rules")} == {"/rules/penalty": ["get"]}
    assert [p for p in paths if "confirm" in p] == []
