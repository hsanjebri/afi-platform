"""Confirmation service: checked against the corpus, row first, audit derived from the row and repaired."""
import ast
import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from modules.audit import contract as audit
from modules.proc_rules import citations, confirm, confirmations
from modules.proc_rules.citations import citation_state
from modules.proc_rules.confirm import ConfirmationRefused, confirm_rule, list_rule_states
from modules.proc_rules.tests.helpers import bind_text, invented_corpus, own_catalogue, real_catalogue, record

RID = "rule_test"
PLATFORM = Path(__file__).parents[3]


@pytest.fixture(autouse=True)
def _isolated():
    citations.clear_cache()
    yield
    citations.clear_cache()


def entries(rule_id: str = RID) -> list[audit.AuditEvent]:
    return [e for e in audit.list_events(f"rule:{rule_id}") if e.action == "proc_rules.rule_confirmed"]


def refused(reason: str, *args, **kwargs):
    kwargs.setdefault("attested", True)
    with pytest.raises(ConfirmationRefused) as exc:
        confirm_rule(*args, **kwargs)
    assert exc.value.reason == reason
    assert confirmations.store().list() == []
    assert entries() == []
    return exc.value


def test_confirmation_records_named_person_and_audit_event():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    at = datetime(2026, 3, 2, 10, 30, tzinfo=UTC)
    row, state = confirm_rule(RID, text_id, version, "  Personne Inventee ", attested=True, at=at, cat=cat)
    assert (row.id, row.confirmed_by, row.confirmed_at, row.article, row.text_id) == (
        1, "Personne Inventee", at, "53", text_id)
    assert state.status == "active" and state.version == version and state.missing == []
    [event] = entries()
    assert event.dedupe_key == "proc_rules:rule_confirmation:1"
    assert (event.actor, event.actor_kind, event.at) == ("Personne Inventee", "user", at)
    assert event.validation.by == "Personne Inventee" and event.validation.at == at
    assert event.validation.decision == "confirmed"
    assert event.human_confirmed
    assert event.details["repaired"] is False and event.details["confirmation_id"] == 1


def test_confirm_clears_the_citation_cache(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    calls = []
    monkeypatch.setattr(citations, "clear_cache", lambda: calls.append(1))
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert calls == [1]


@pytest.mark.parametrize("who", ["", "   ", "a", " b ", "system", "Agent", "  Claude ", "LLM", "Rassed", "bot",
                                 "API", "Cron", "worker", "TEST", "Automatic"])
def test_machine_identity_is_refused(who):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("confirmer_not_a_person", RID, text_id, version, who, cat=cat)


def test_confirm_refused_without_attestation():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("attestation_missing", RID, text_id, version, "Personne Inventee", attested=False, cat=cat)


def test_audit_failure_then_repair_completes_with_same_person_and_time(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    real_record = audit.record
    state = {"fail": True}

    def flaky(event):
        if state["fail"]:
            state["fail"] = False
            raise audit.AuditWriteFailed(event.action, event.target, event.dedupe_key, "OperationalError")
        return real_record(event)

    monkeypatch.setattr(audit, "record", flaky)
    with pytest.raises(audit.AuditWriteFailed):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    [row] = confirmations.store().list()
    assert entries() == []
    assert citation_state(RID, cat).status == "active"  # the row is the fact

    assert confirm.repair_confirmation_audit() == 1
    [event] = entries()
    assert event.actor == row.confirmed_by == event.validation.by
    assert event.at == row.confirmed_at == event.validation.at
    assert event.details["repaired"] is True
    assert confirm.repair_confirmation_audit() == 0  # idempotent
    assert len(entries()) == 1


def test_next_confirmation_by_the_same_person_completes_a_missing_entry(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    real_record = audit.record
    monkeypatch.setattr(audit, "record", lambda e: (_ for _ in ()).throw(
        audit.AuditWriteFailed(e.action, e.target, e.dedupe_key, "OperationalError")))
    with pytest.raises(audit.AuditWriteFailed):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    first = confirmations.store().list()[0]
    monkeypatch.setattr(audit, "record", real_record)
    row, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert row == first  # same row: first time and id kept
    [event] = entries()
    assert event.at == first.confirmed_at


def test_storage_failure_stores_and_audits_nothing(monkeypatch):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    store = confirmations.store()

    def boom(_row):
        raise RuntimeError("storage down")

    monkeypatch.setattr(store, "add", boom)
    with pytest.raises(RuntimeError, match="storage down"):
        confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    monkeypatch.undo()
    assert store.list() == []
    assert entries() == []
    assert citation_state(RID, cat).status == "to_confirm"


def test_two_people_confirming_concurrently_give_two_rows_and_two_matching_entries():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def work(person: str) -> None:
        try:
            barrier.wait(timeout=10)
            confirm_rule(RID, text_id, version, person, attested=True, cat=cat)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(p,)) for p in ("Personne Une", "Personne Deux")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []
    rows = confirmations.store().list(RID)
    assert len(rows) == 2 and {r.confirmed_by for r in rows} == {"Personne Une", "Personne Deux"}
    events = {e.dedupe_key: e for e in entries()}
    assert set(events) == {f"proc_rules:rule_confirmation:{r.id}" for r in rows}
    for r in rows:
        e = events[f"proc_rules:rule_confirmation:{r.id}"]
        assert (e.actor, e.at, e.validation.by, e.validation.at) == (
            r.confirmed_by, r.confirmed_at, r.confirmed_by, r.confirmed_at)
    assert citation_state(RID, cat).confirmation == max(rows, key=lambda r: r.id)


def test_latest_confirmation_is_the_effective_one():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    confirm_rule(RID, text_id, version, "Personne Une", attested=True, cat=cat)
    row2, state = confirm_rule(RID, text_id, version, "Personne Deux", attested=True, cat=cat)
    assert row2.id == 2 and state.confirmation.id == 2 and state.confirmation.confirmed_by == "Personne Deux"


def test_retry_by_the_same_person_is_one_row_one_entry():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    first, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                            at=datetime(2026, 3, 2, tzinfo=UTC), cat=cat)
    again, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                            at=datetime(2026, 4, 2, tzinfo=UTC), cat=cat)
    assert again == first
    assert len(confirmations.store().list()) == 1
    assert len(entries()) == 1


def test_audit_entry_carries_no_legal_text():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    [event] = entries()
    dump = json.dumps(event.model_dump(mode="json"), ensure_ascii=False)
    assert "Phrase inventée" not in dump and "Article 53" not in dump
    assert not {"name", "note", "comment", "text", "heading"} & set(event.details)
    assert set(event.details) == {"confirmation_id", "fingerprint", "text_id", "article", "version", "repaired"}


def test_confirm_refused_on_fictitious_version():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], fictitious=True, cat=cat)
    refused("fictitious_version", RID, text_id, version, "Personne Inventee", cat=cat)
    assert citation_state(RID, cat).status == "to_confirm"


@pytest.mark.parametrize("bad", [None, "periode", "", 3])
def test_confirm_refused_on_invalid_reading(bad):
    cat = own_catalogue(reading=bad)
    text_id, version = invented_corpus(["53"], cat=cat)
    err = refused("pending_fields:reading", RID, text_id, version, "Personne Inventee", cat=cat)
    assert "reading" in err.reason


def test_confirm_refused_on_reading_still_to_confirm():
    cat = own_catalogue(reading="to_confirm")
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("pending_fields:reading", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_pending_fields_lists_every_field():
    cat = own_catalogue(days="to_confirm", reading="to_confirm")
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("pending_fields:days,reading", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_unknown_rule():
    text_id, version = invented_corpus(["53"])
    refused("unknown_rule", "rule_nowhere", text_id, version, "Personne Inventee", cat=own_catalogue())


def test_confirm_refused_not_a_legal_rule():
    cat = real_catalogue()
    text_id, version = invented_corpus(["53"])
    for rid in ("offer_validity_j120", "late_penalty"):
        with pytest.raises(ConfirmationRefused) as exc:
            confirm_rule(rid, text_id, version, "Personne Inventee", attested=True, cat=cat)
        assert exc.value.reason == "not_a_legal_rule"
    assert confirmations.store().list() == []


def test_confirm_refused_rule_inactive():
    cat = own_catalogue(status="inactive_until_afi_note")
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("rule_inactive", RID, text_id, version, "Personne Inventee", cat=cat)


@pytest.mark.parametrize("citation", [{"text": "decree", "article": None}, {"text": "decree", "article": "Art. x"},
                                      {"text": "decree"}, None])
def test_confirm_refused_citation_article_missing(citation):
    cat = own_catalogue(citation=citation)
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("citation_article_missing", RID, text_id, version, "Personne Inventee", cat=cat)


def test_confirm_refused_not_in_corpus():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("not_in_corpus", RID, text_id, "v9", "Personne Inventee", cat=cat)
    other, other_version = invented_corpus(["54"], cat=cat)  # the mapped text lacks the cited article
    refused("not_in_corpus", RID, other, other_version, "Personne Inventee", cat=cat)
    bind_text(cat, "texte-inconnu")  # the mapped text is not in the corpus at all
    refused("not_in_corpus", RID, "texte-inconnu", version, "Personne Inventee", cat=cat)


@pytest.mark.parametrize("label,rank", [("recommendation", "guide"), ("legal", "circular"), ("recommendation", "circular")])
def test_confirm_refused_not_a_legal_text(label, rank):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], label=label, rank=rank, cat=cat)
    refused("not_a_legal_text", RID, text_id, version, "Personne Inventee", cat=cat)


def test_list_rule_states_covers_every_rule():
    cat = real_catalogue()
    states = list_rule_states(cat)
    ids = [s.rule_id for s in states]
    deadline_ids = [d["id"] for d in cat.data["deadlines"]]
    integrity_ids = [e["id"] for e in cat.data["integrity"]]
    assert cat.committee_routing == []
    assert ids == deadline_ids +["article_50_thresholds", *integrity_ids, "late_penalty"]
    by_id = {s.rule_id: s for s in states}
    assert not [s.rule_id for s in states if s.kind == "legal" and s.status == "active"]
    assert by_id["offer_validity_j120"].status == "active"
    for s in states:
        if s.kind == "legal":
            assert s.missing, s.rule_id


def test_list_rule_states_does_not_raise_on_a_bad_rule(monkeypatch):
    cat = real_catalogue()
    real = citations.citation_state

    def flaky(rule_id, c=None):
        if rule_id == "payment_order":
            raise RuntimeError("bad rule")
        return real(rule_id, c)

    monkeypatch.setattr(confirm, "citation_state", flaky)
    ids = [s.rule_id for s in list_rule_states(cat)]
    assert "payment_order" not in ids and "late_penalty" in ids and "offer_validity_j120" in ids


def test_list_rule_states_reports_what_is_missing_and_never_raises_on_a_broken_catalogue():
    cat = own_catalogue()
    [state] = list_rule_states(cat)
    assert state.status == "to_confirm" and state.missing == ["not_confirmed"]
    text_id, version = invented_corpus(["53"], cat=cat)
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert list_rule_states(cat)[0].status == "active"
    changed = own_catalogue(days="to_confirm")
    bind_text(changed, text_id)
    pending = list_rule_states(changed)[0]  # the row read another value: outdated
    assert pending.status == "to_confirm" and pending.missing == ["pending_fields", "confirmation_outdated"]
    assert list_rule_states(type(cat)({"deadlines": [{"id": "a", "kind": "legal"}, {"id": "a", "kind": "legal"}]})) == []


def test_confirmation_is_tied_to_the_cited_text():
    """The person names another text holding an article with the same number: refused, never active."""
    cat = real_catalogue()
    rid = "missing_documents_period"  # shipped: cites article 60 of the decree, no pending field
    cited, version = invented_corpus(["60"])
    unrelated, _ = invented_corpus(["60"])  # an invented text with an article "60", not the cited one
    bind_text(cat, cited)
    with pytest.raises(ConfirmationRefused) as exc:
        confirm_rule(rid, unrelated, version, "Personne Inventee", attested=True, cat=cat)
    assert exc.value.reason == "wrong_text"
    assert confirmations.store().list() == [] and entries(rid) == []
    assert citation_state(rid, cat).status == "to_confirm"
    record(rid, cat, unrelated, version, bind=False)  # even a row slipped in directly does not count
    assert citation_state(rid, cat).status == "to_confirm"
    row, state = confirm_rule(rid, cited, version, "Personne Inventee", attested=True, cat=cat)
    assert state.status == "active" and row.text_id == cited


def test_confirm_refused_while_the_mapping_is_pending():
    cat = real_catalogue()  # shipped mapping: decree -> to_confirm
    rid = "missing_documents_period"
    text_id, version = invented_corpus(["60"])
    assert cat.data["citation_texts"]["decree"] == "to_confirm"
    with pytest.raises(ConfirmationRefused) as exc:
        confirm_rule(rid, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert exc.value.reason == "citation_text_unbound"
    assert confirmations.store().list() == [] and entries(rid) == []
    assert "citation_text_unbound" in citation_state(rid, cat).missing


def test_confirm_accepted_on_the_cited_text():
    cat = real_catalogue()
    rid = "missing_documents_period"
    text_id, version = invented_corpus(["60"], cat=cat)
    row, state = confirm_rule(rid, text_id, version, "Personne Inventee", attested=True, cat=cat)
    assert (row.text_id, row.article, row.version) == (text_id, "60", version)
    assert state.status == "active" and state.missing == []


@pytest.mark.parametrize("spelled", ["Legal", "legal ", None, "recommendation"])
def test_confirm_refused_when_the_kind_is_misspelt(spelled):
    cat = own_catalogue(kind=spelled)
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("kind_invalid", RID, text_id, version, "Personne Inventee", cat=cat)


@pytest.mark.parametrize("who", [
    "\u200b\u200b", "ci", "root", "admin", "Claude Code", "claude-bot", "gpt", "LLM Agent", "12",
    "\u200bci", "ro\u200bot", "R\u00d6\u00d6T\u200b", "Syst\u00e8me", "Mod\u00e8le IA", "chatgpt", "CRON", "cd", "ia",
    "robot", "administrator", "script", "automation", "scheduler", "job", "service", "api", "ai", "assistant",
    "Jean Agent", "a b", "A", "\u00e9", "1 2", "--", "\u2003\u2003", "\u200f\u200e", "x\u00a0", "\u0627",
    "\u0627 \u0628"])
def test_names_that_are_not_a_person_are_refused(who):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("confirmer_not_a_person", RID, text_id, version, who, cat=cat)


@pytest.mark.parametrize("who,stored", [
    ("Am\u00e9lie Ben Ali", "Am\u00e9lie Ben Ali"),
    ("  Jean-Pierre Dupont\u200b ", "Jean-Pierre Dupont"),
    ("\u200bSa\u00efd \u00d6zt\u00fcrk", "Sa\u00efd \u00d6zt\u00fcrk"),
    ("\u0645\u062d\u0645\u062f \u0628\u0646 \u0639\u0644\u064a", "\u0645\u062d\u0645\u062f \u0628\u0646 \u0639\u0644\u064a"),
    ("\u0633\u0645\u064a\u0631", "\u0633\u0645\u064a\u0631"),
    ("Anne-Claire O'Neil", "Anne-Claire O'Neil"),
    ("Ben Testa", "Ben Testa"),
    ("Li Wu", "Li Wu")])
def test_ordinary_names_are_accepted_and_stored_as_typed(who, stored):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    row, _ = confirm_rule(RID, text_id, version, who, attested=True, cat=cat)
    assert row.confirmed_by == stored


@pytest.mark.parametrize("flag", ["yes", "true", 1, "1", [True], object(), None, False])
def test_attestation_must_be_exactly_true(flag):
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("attestation_missing", RID, text_id, version, "Personne Inventee", attested=flag, cat=cat)


def test_at_may_not_be_in_the_future():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("at_in_future", RID, text_id, version, "Personne Inventee",
            at=datetime.now(UTC) + timedelta(minutes=5), cat=cat)
    refused("at_in_future", RID, text_id, version, "Personne Inventee", at=datetime(2999, 1, 1, tzinfo=UTC), cat=cat)
    row, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                          at=datetime.now(UTC) + timedelta(seconds=20), cat=cat)  # within the minute of tolerance
    assert row.id == 1


def test_at_may_not_precede_the_corpus_version_effective_date():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)  # effective 2020-01-01
    refused("at_before_effective_date", RID, text_id, version, "Personne Inventee",
            at=datetime(2019, 12, 31, 23, 0, tzinfo=UTC), cat=cat)
    row, _ = confirm_rule(RID, text_id, version, "Personne Inventee", attested=True,
                          at=datetime(2020, 1, 1, 0, 0, tzinfo=UTC), cat=cat)
    assert row.confirmed_at == datetime(2020, 1, 1, tzinfo=UTC)


def test_at_must_be_timezone_aware():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    refused("at_not_aware", RID, text_id, version, "Personne Inventee", at=datetime(2026, 3, 2, 10, 30), cat=cat)


def test_the_command_never_passes_at():
    tree = ast.parse((PLATFORM / "app/cli.py").read_text(encoding="utf-8"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "confirm_rule"]
    assert calls and all("at" not in {k.arg for k in c.keywords} for c in calls)


def test_the_audit_entry_equals_the_stored_row():
    cat = own_catalogue()
    text_id, version = invented_corpus(["53"], cat=cat)
    confirm_rule(RID, text_id, version, "Personne Inventee", attested=True, cat=cat)
    [row] = confirmations.store().list(RID)
    [event] = entries()
    assert event.details["version"] == row.version == version
    assert event.details["article"] == row.article == "53"
    assert event.details["text_id"] == row.text_id == text_id
    [article] = [s for s in event.sources if s.kind == "article"]
    assert article.ref == f"{row.text_id} art. {row.article}" and article.version == row.version
    assert event.details["fingerprint"] == row.fingerprint and event.details["confirmation_id"] == row.id


# the AST scan behind test_confirm_rule_is_called_only_from_the_cli

def confirm_rule_uses(source: str) -> list[str]:
    """Every way a module can reach confirm_rule: an import of the name (aliased or not), an attribute access
    `.confirm_rule`, a `getattr(..., "confirm_rule")`, or the bare name."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and any(a.name == "confirm_rule" for a in node.names):
            found.append("import")
        elif isinstance(node, ast.Import) and any(a.name.split(".")[-1] == "confirm_rule" for a in node.names):
            found.append("import")
        elif isinstance(node, ast.Attribute) and node.attr == "confirm_rule":
            found.append("attribute")
        elif isinstance(node, ast.Name) and node.id == "confirm_rule":
            found.append("name")
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("getattr", "hasattr")
              and any(isinstance(a, ast.Constant) and a.value == "confirm_rule" for a in node.args)):
            found.append("getattr")
    return found


@pytest.mark.parametrize("source", [
    "from modules.proc_rules.contract import confirm_rule\n",
    "from modules.proc_rules.confirm import confirm_rule as go\ngo('a', 'b', 'c', 'd')\n",
    "from modules.proc_rules import confirm_rule as _x\n",
    "from modules.proc_rules.contract import (\n    ConfirmationRefused,\n    confirm_rule as quietly,\n)\n",
    "import confirm_rule\n",
    "import modules.proc_rules.confirm_rule as c\n",
    "from modules.proc_rules import contract as r\nr.confirm_rule('a', 'b', 'c', 'd')\n",
    "from modules.proc_rules import contract as r\nf = r.confirm_rule\n",
    "from modules.proc_rules import contract\ngetattr(contract, 'confirm_rule')('a')\n",
    "getattr(m, \"confirm_rule\", None)\n",
    "def f(m):\n    return m.confirm_rule\n",
])
def test_the_scan_flags_every_evasion(source):
    assert confirm_rule_uses(source)


@pytest.mark.parametrize("source", [
    "from modules.proc_rules.contract import citation_state\n",
    "x = 'confirm_rule is only a word in a string'\n# confirm_rule( in a comment\n",
    "def confirm_rules():\n    return []\n",
])
def test_the_scan_leaves_innocent_sources_alone(source):
    assert confirm_rule_uses(source) == []


def test_confirm_rule_is_called_only_from_the_cli():
    allowed = {PLATFORM / "modules/proc_rules/confirm.py", PLATFORM / "modules/proc_rules/contract.py",
               PLATFORM / "app/cli.py"}
    offenders = []
    for path in PLATFORM.rglob("*.py"):
        rel = path.relative_to(PLATFORM)
        if any(p in ("tests", ".venv", "node_modules", "__pycache__") for p in rel.parts) or path in allowed:
            continue
        if confirm_rule_uses(path.read_text(encoding="utf-8", errors="ignore")):
            offenders.append(str(rel))
    assert offenders == []
