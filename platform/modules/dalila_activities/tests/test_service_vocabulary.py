"""The configured vocabulary is re-read per operation: a replaced file is seen at once and fails closed.

Every vocabulary file, zone, document and clause here is invented.
"""
import builtins
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from modules.dalila_activities import contract, service
from modules.dalila_activities import vocabulary as vocabulary_module
from modules.dalila_activities.contract import Actor, ProposedRow
from modules.dalila_activities.store import MemoryStore

ZONE = 8801
ACTOR = Actor(id="alice", name="Alice Reviewer")
T0 = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
PAGE = ("Les activites de plasturgie sont interdites.\n"
        "Les activites textiles sont autorisees.\n"
        "La plasturgie et le textile ne sont pas voisins.")
Q_CHEM = "Les activites de plasturgie sont interdites."
Q_TEXT = "Les activites textiles sont autorisees."
Q_ADJ = "La plasturgie et le textile ne sont pas voisins."

VOCAB_A = """version: 1
status: to_confirm
specification_doc_types: [cahier_charges]
cues:
  forbidden: [interdi]
  allowed: [autoris]
  conditional: [sauf]
  adjacency: [voisin]
entries:
  - id: chemical
    label_fr: Chimie
    label_ar: كيمياء
    terms: [plasturgie]
  - id: textile_clothing
    label_fr: Textile
    label_ar: نسيج
    terms: [textile]
"""

VOCAB_B = VOCAB_A.replace("terms: [plasturgie]", "terms: [plastiques]").replace(
    "terms: [textile]", "terms: [textile, plasturgie]")

# Same byte length as VOCAB_A, and the term no longer matches the same entry.
VOCAB_SAME_SIZE = VOCAB_A.replace("plasturgie", "plasturqie")


class FakeDirectory:
    def zone_exists(self, zone_code):
        return zone_code == ZONE

    def zone_documents(self, zone_code):
        return []

    def all_documents(self):
        return []

    def lot_zone(self, lot_id):
        return ZONE if lot_id == 5 else None


def _rows():
    return [
        ProposedRow(kind="activity", activity_id="chemical", status="forbidden", page=1, quote=Q_CHEM),
        ProposedRow(kind="activity", activity_id="textile_clothing", status="allowed", page=1, quote=Q_TEXT),
        ProposedRow(kind="adjacency", activity_id="chemical", other_activity_id="textile_clothing",
                    status="forbidden", page=1, quote=Q_ADJ),
    ]


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "activities.yaml"
    path.write_text(VOCAB_A, encoding="utf-8")
    monkeypatch.setenv("DALILA_ACTIVITIES_CONFIG_FILE", str(path))
    monkeypatch.setenv("DALILA_ACTIVITIES_STORE", "memory")
    service._reset_for_tests()
    store = MemoryStore()
    monkeypatch.setattr(service, "store", lambda: store)
    monkeypatch.setattr(service, "zone_directory", lambda: FakeDirectory())
    document = store.save_extraction(
        ZONE, 1, "cahier.pdf", "a" * 64, [(1, "text_layer", PAGE)], _rows(), T0)
    yield SimpleNamespace(path=path, store=store, document=document)
    service._reset_for_tests()


def _confirm():
    table = contract.get_zone_table(ZONE)
    return contract.confirm_zone(ZONE, table.pending_fingerprint, ACTOR)


def _assert_stale(answer):
    assert (answer.answer, answer.reason, answer.stale_because) == (
        "not_confirmed", "confirmation_stale", "vocabulary_changed")
    assert getattr(answer, "citations", []) == []
    assert getattr(answer, "findings", []) == []
    assert answer.labels == {"fr": "non confirmée", "ar": "غير مؤكدة"}


# ---------------------------------------------------------------- public surfaces


def test_public_checks_and_table_stale_when_vocabulary_file_changes(env):
    confirmed = _confirm()
    answer = contract.check_activity(ZONE, "plasturgie")
    assert (answer.answer, answer.activity_id) == ("forbidden", "chemical")
    assert answer.citations[0].quote == Q_CHEM
    neighbours = contract.check_neighbours(ZONE, 5, "plasturgie")
    assert (neighbours.answer, neighbours.findings[0].outcome) == ("undetermined", "not_evaluable")

    fingerprint_a = contract.load_vocabulary().fingerprint
    env.path.write_text(VOCAB_B, encoding="utf-8")
    fingerprint_b = contract.load_vocabulary().fingerprint
    assert fingerprint_b != fingerprint_a

    _assert_stale(contract.check_activity(ZONE, "plasturgie"))
    neighbour_after = contract.check_neighbours(ZONE, 5, "plasturgie")
    _assert_stale(neighbour_after)
    assert neighbour_after.findings == [] and neighbour_after.neighbours_checked == 0
    table = contract.get_zone_table(ZONE)
    assert table.confirmation_current is False
    assert table.confirmation.id == confirmed.id
    assert table.vocabulary_fingerprint == fingerprint_b
    assert table.pending_fingerprint != table.confirmation.fingerprint
    assert table.edited_since_confirmation is True

    reconfirmed = _confirm()
    answer = contract.check_activity(ZONE, "plasturgie")
    assert (answer.answer, answer.activity_id) == ("allowed", "textile_clothing")
    assert answer.citations[0].quote == Q_TEXT
    assert answer.confirmation_id == reconfirmed.id

    # a comment alone leaves the semantic fingerprint and the confirmation unchanged
    env.path.write_text(VOCAB_B + "\n# commentaire sans effet\n", encoding="utf-8")
    assert contract.load_vocabulary().fingerprint == fingerprint_b
    still = contract.check_activity(ZONE, "plasturgie")
    assert (still.answer, still.confirmation_id) == ("allowed", reconfirmed.id)
    assert contract.get_zone_table(ZONE).confirmation_current is True


def test_same_size_same_mtime_vocabulary_rewrite_is_detected(env):
    _confirm()
    fingerprint_a = contract.load_vocabulary().fingerprint
    before = env.path.stat()
    env.path.write_text(VOCAB_SAME_SIZE, encoding="utf-8")
    os.utime(env.path, ns=(before.st_atime_ns, before.st_mtime_ns))
    after = env.path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert contract.load_vocabulary().fingerprint != fingerprint_a
    _assert_stale(contract.check_activity(ZONE, "plasturgie"))


def test_atomic_vocabulary_file_replace_is_detected(env):
    _confirm()
    replacement = env.path.with_name("replacement.yaml")
    replacement.write_text(VOCAB_B, encoding="utf-8")
    os.replace(replacement, env.path)
    _assert_stale(contract.check_activity(ZONE, "plasturgie"))
    assert contract.get_zone_table(ZONE).confirmation_current is False


def test_unreadable_or_invalid_vocabulary_never_serves_cached_rules(env):
    _confirm()
    env.path.unlink()
    with pytest.raises(ValueError) as absent:
        contract.check_activity(ZONE, "plasturgie")
    assert "unreadable" in str(absent.value) and str(env.path) not in str(absent.value)
    assert contract.health().status == "down"

    env.path.write_text("version: [1\n", encoding="utf-8")
    with pytest.raises(ValueError) as broken:
        contract.get_zone_table(ZONE)
    assert "vocabulary refused" in str(broken.value) and "version: [1" not in str(broken.value)
    assert contract.health().details == {"error": "ValueError"}

    env.path.write_bytes(b"x" * (vocabulary_module.MAX_FILE_BYTES + 1))
    with pytest.raises(ValueError) as huge:
        contract.check_activity(ZONE, "plasturgie")
    assert "too large" in str(huge.value) and "xxxx" not in str(huge.value)

    env.path.write_text(VOCAB_B, encoding="utf-8")
    assert contract.health().status == "ok"
    _assert_stale(contract.check_activity(ZONE, "plasturgie"))


# ---------------------------------------------------------------- bounded read


def _padded(base: str, size: int) -> bytes:
    raw = base.encode("utf-8")
    padding = size - len(raw)
    assert padding >= 2
    return raw + b"#" + b"x" * (padding - 2) + b"\n"


def _recording_open(sizes):
    real_open = builtins.open

    def opener(file, *args, **kwargs):
        stream = real_open(file, *args, **kwargs)

        class _Proxy:
            def read(self, size=-1):
                sizes.append(size)
                return stream.read(size)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                stream.close()
                return False

        return _Proxy()

    return opener


def test_vocabulary_read_is_bounded_at_limit(tmp_path, monkeypatch):
    path = tmp_path / "exactly.yaml"
    path.write_bytes(_padded(VOCAB_A, vocabulary_module.MAX_FILE_BYTES))
    sizes = []
    monkeypatch.setattr(builtins, "open", _recording_open(sizes))
    loaded = vocabulary_module.load_vocabulary(path)
    assert sizes == [vocabulary_module.MAX_FILE_BYTES + 1]
    assert loaded.entries[0].id == "chemical"


def test_vocabulary_read_rejects_one_byte_over_limit(tmp_path, monkeypatch):
    path = tmp_path / "over.yaml"
    path.write_bytes(_padded(VOCAB_A, vocabulary_module.MAX_FILE_BYTES + 1))
    sizes = []
    monkeypatch.setattr(builtins, "open", _recording_open(sizes))
    with pytest.raises(ValueError, match="too large"):
        vocabulary_module.load_vocabulary(path)
    assert sizes == [vocabulary_module.MAX_FILE_BYTES + 1]


@pytest.mark.parametrize(("method", "replacement", "reason"), [
    ("begin_confirmation", VOCAB_B, "table_changed"),
    ("activate_confirmation", VOCAB_B, "superseded"),
    ("activate_confirmation", "version: [invalid\n", "superseded"),
])
def test_public_confirmation_reloads_file_inside_store_lock(env, monkeypatch, method, replacement, reason):
    from modules.audit import contract as audit
    from modules.dalila_activities.contract import ACTION_CONFIRMATION_ABANDONED, ReviewRefused

    fingerprint = contract.get_zone_table(ZONE).pending_fingerprint
    original = getattr(env.store, method)

    def intercept(*args, **kwargs):
        env.path.write_text(replacement, encoding="utf-8")
        return original(*args, **kwargs)

    monkeypatch.setattr(env.store, method, intercept)
    with pytest.raises(ReviewRefused) as exc:
        contract.confirm_zone(ZONE, fingerprint, ACTOR)
    assert exc.value.reason == reason
    assert env.store.active_confirmation(ZONE) is None
    abandoned = [event for event in audit.list_events(f"zone:{ZONE}", module="dalila_activities")
                 if event.action == ACTION_CONFIRMATION_ABANDONED]
    assert [event.actor for event in abandoned] == ([] if reason == "table_changed" else [ACTOR.id])
