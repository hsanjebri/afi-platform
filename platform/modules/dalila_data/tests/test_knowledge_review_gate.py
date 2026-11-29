"""R5, R6: a row leaves only when a person listed its id and the hash of its redacted text, under a ruling."""
import json

import pytest

from modules.dalila_data.contract import KNOWLEDGE_REDACTION_SCHEME
from modules.dalila_data.knowledge import build_export, content_sha256
from modules.dalila_data.knowledge_review import REVIEW_FILE, load_review
from modules.dalila_data.tests.knowledge_helpers import FakeRedactor, digest, review, row


def _export(rows, reviewed, scheme=KNOWLEDGE_REDACTION_SCHEME):
    return build_export(rows, known_names=[], review=reviewed, import_run_id="run", redact=FakeRedactor(),
                        scheme=scheme)


def test_unlisted_row_pending():
    export = _export([row(id=1)], review((2, digest(row(id=2)))))
    assert export.entries == [] and export.held == {"pending_review": 1}


def test_listed_row_with_other_hash_changed_since_review():
    export = _export([row(id=1)], review((1, "0" * 64)))
    assert export.entries == [] and export.held == {"changed_since_review": 1}


def test_listed_row_with_same_hash_exported():
    knowledge = row(id=1)
    export = _export([knowledge], review((1, digest(knowledge))))
    assert [e.id for e in export.entries] == [1] and export.held == {}
    assert export.entries[0].content_sha256 == digest(knowledge)


def test_text_changed_after_review_is_held_again():
    reviewed = review((1, digest(row(id=1))))
    export = _export([row(id=1, answer="Une autre reponse.")], reviewed)
    assert export.held == {"changed_since_review": 1}


def test_no_ruling_holds_every_row():
    knowledge = row(id=1)
    export = _export([knowledge], review((1, digest(knowledge)), ruling=False))
    assert export.entries == [] and export.held == {"pending_review": 1}


def test_duplicate_id_in_review_file_rejected():
    with pytest.raises(ValueError):
        review((1, "0" * 64), (1, "1" * 64))


def test_scheme_change_changes_hash():
    knowledge = row(id=1)
    changed = "guards.redact_personal_data/3"
    assert digest(knowledge) != digest(knowledge, changed)
    export = _export([knowledge], review((1, digest(knowledge))), scheme=changed)
    assert export.held == {"changed_since_review": 1}  # a reviewed row must be reviewed again


def test_hash_is_deterministic():
    """Hard-coded digests, computed outside this code with `printf ... | sha256sum` on the documented JSON form."""
    assert content_sha256(scheme="s", lang="fr", question="q", answer="a", keywords=None) == \
        "d967d6af7d30fcc590d0d3af7eb7a10e31bdcb8c86b671bc592013165ce84b8d"  # ["s","fr","q","a",null]
    assert content_sha256(scheme="s", lang="fr", question="\u00e9", answer="a", keywords="k") == \
        "a46e93db88bbe1e73e970f02ee102070e5e30c9489dfad174e7ed64f0a570a50"  # ["s","fr","\u00e9","a","k"]: ASCII-escaped, so one form whatever the platform


def test_committed_review_file_loads_and_holds_no_text():
    raw = json.loads(REVIEW_FILE.read_text(encoding="utf-8"))
    assert set(raw) == {"ruling", "rows"}
    for entry in raw["rows"]:
        assert set(entry) == {"id", "content_sha256"}
    loaded = load_review()
    assert len(loaded.rows) == len(raw["rows"])
    if loaded.ruling is not None:
        assert set(raw["ruling"]) == {"decided_on", "decided_by_role", "reference"}
    else:
        assert loaded.rows == []  # no ruling, nothing listed: the file ships closed


def test_unreadable_review_file_never_opens_the_gate(tmp_path):
    for content in ("not json", '{"ruling": null}', '{"ruling": null, "rows": [], "extra": 1}'):
        broken = tmp_path / "r.json"
        broken.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            load_review(broken)
    with pytest.raises(ValueError):
        load_review(tmp_path / "missing.json")
