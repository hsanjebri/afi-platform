"""Checks on the labelled sentences file itself (not on the detector)."""

import json
import re
from collections import Counter
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data" / "labelled_sentences.jsonl"

VARIETIES = ("fr", "en", "de", "tr", "ar", "aeb", "aeb-Latn", "arq", "ayl")
KINDS = ("plain", "short", "mixed_aeb_matrix", "mixed_fr_matrix", "digits", "emoji", "url", "empty")
LATIN_VARIETIES = {"fr", "en", "de", "tr", "aeb-Latn"}
ARABIC_LETTER = re.compile("[ء-يٱ-ۓ]")
LATIN_LETTER = re.compile("[A-Za-zÀ-ɏ]")
MIN_KIND = {
    "plain": 12 * len(VARIETIES),
    "short": 9,
    "mixed_aeb_matrix": 6,
    "mixed_fr_matrix": 6,
    "digits": 6,
    "emoji": 3,
    "url": 3,
    "empty": 3,
}


@pytest.fixture(scope="module")
def items() -> list[dict]:
    rows = []
    for line in DATA.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def test_file_parses_and_ids_unique(items):
    assert items
    for row in items:
        assert {"id", "text", "variety", "kind"} <= set(row)
        assert isinstance(row["id"], str) and row["id"]
        assert isinstance(row["text"], str)
    ids = [row["id"] for row in items]
    assert len(ids) == len(set(ids))


def test_varieties_valid(items):
    allowed = {"fr", "en", "de", "tr", "ar", "aeb", "aeb-Latn", "arq", "ayl", None}
    assert set(VARIETIES) | {None} == allowed
    for row in items:
        assert row["variety"] in allowed, row["id"]
        assert row["kind"] in KINDS, row["id"]


def test_coverage_per_variety(items):
    plain = Counter(r["variety"] for r in items if r["kind"] == "plain")
    for variety in VARIETIES:
        assert plain[variety] >= 12, variety
    total = Counter(r["variety"] for r in items)
    for variety in VARIETIES:
        assert total[variety] >= 12, variety


def test_boundary_kinds_present(items):
    kinds = Counter(r["kind"] for r in items)
    for kind, minimum in MIN_KIND.items():
        assert kinds[kind] >= minimum, kind
    mixed_aeb = [r for r in items if r["kind"] == "mixed_aeb_matrix"]
    assert {r["variety"] for r in mixed_aeb} == {"aeb", "aeb-Latn"}
    # the named edge groups, by id prefix
    prefixes = Counter(re.sub(r"-\d+$", "", r["id"]) for r in items)
    assert prefixes["de-ascii"] >= 3
    assert prefixes["tr-ascii"] >= 3
    near = sum(n for p, n in prefixes.items() if p.startswith("near-msa-"))
    assert near >= 6
    assert any("TEST-" in r["text"] for r in items)
    assert any(r["variety"] == "aeb-Latn" and re.search(r"[2359]", r["text"]) for r in items)
    short = [r for r in items if r["kind"] == "short"]
    assert all(len(r["text"].split()) <= 2 for r in short)


def test_empty_kind_labelled_null(items):
    empties = [r for r in items if r["kind"] == "empty"]
    assert any(r["text"] == "" for r in empties)
    assert any(r["text"] != "" and not r["text"].strip() for r in empties)
    assert any(r["text"].strip() and not ARABIC_LETTER.search(r["text"])
               and not LATIN_LETTER.search(r["text"]) for r in empties)
    for row in empties:
        assert row["variety"] is None, row["id"]
        assert row["script"] is None, row["id"]
        assert not ARABIC_LETTER.search(row["text"]) and not LATIN_LETTER.search(row["text"])


def test_mixed_fr_matrix_labelled_fr(items):
    rows = [r for r in items if r["kind"] == "mixed_fr_matrix"]
    assert len(rows) >= 6
    for row in rows:
        assert row["variety"] == "fr", row["id"]
        assert len(row["text"].split()) >= 6, row["id"]


def test_scripts_match_labels(items):
    for row in items:
        variety, text = row["variety"], row["text"]
        if variety is None:
            assert row["script"] is None, row["id"]
            continue
        expected = "Latn" if variety in LATIN_VARIETIES else "Arab"
        assert row["script"] == expected, row["id"]
        if expected == "Arab":
            assert ARABIC_LETTER.search(text), row["id"]
        else:
            assert not ARABIC_LETTER.search(text), row["id"]
            assert LATIN_LETTER.search(text), row["id"]


def test_null_items_have_no_language_or_are_edge_kinds(items):
    for row in items:
        if row["variety"] is None:
            assert row["kind"] in {"digits", "url", "empty"}, row["id"]
            assert row["low_confidence_ok"] is True, row["id"]
