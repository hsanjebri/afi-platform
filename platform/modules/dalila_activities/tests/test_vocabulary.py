import copy
from pathlib import Path

import pytest
import yaml

from modules.dalila_activities import vocabulary
from modules.dalila_activities.vocabulary import (
    find_activities, load_vocabulary, normalise, normalise_with_map, resolve,
)

SHIPPED = Path(vocabulary.__file__).parent / "config" / "activities.yaml"

SEED_IDS = [
    "agro_food", "building_materials", "mechanical_metal", "electrical_electronic", "chemical",
    "textile_clothing", "leather_footwear", "miscellaneous_industry", "logistics_storage",
]


def _shipped_data() -> dict:
    return yaml.safe_load(SHIPPED.read_text(encoding="utf-8"))


def _write(tmp_path, data, name="v.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _small(**over) -> dict:
    data = {
        "version": 1, "status": "to_confirm", "specification_doc_types": ["cahier_charges"],
        "cues": {"forbidden": ["interdi"], "allowed": ["autoris"], "conditional": ["sauf"], "adjacency": ["voisin"]},
        "entries": [
            {"id": "alpha_one", "label_fr": "A", "label_ar": "أ", "terms": ["cimenterie", "ciment"]},
            {"id": "beta_two", "label_fr": "B", "label_ar": "ب", "terms": ["cimenterie bleue", "verrerie"]},
        ],
    }
    data.update(over)
    return data


@pytest.fixture(scope="module")
def vocab():
    return load_vocabulary(SHIPPED)


# ---------------------------------------------------------------- the shipped file

def test_shipped_file_loads_and_is_to_confirm(vocab):
    assert vocab.status == "to_confirm"
    assert [e.id for e in vocab.entries] == SEED_IDS
    assert all(e.label_fr and e.label_ar and e.terms for e in vocab.entries)
    assert len(vocab.fingerprint) == 64
    required = {
        "forbidden": ["interdi", "prohib", "ne sont pas autoris", "n'est pas autoris", "non autoris", "exclu"],
        "allowed": ["autoris", "admis", "permis", "peut etre implant", "peuvent etre implant"],
        "conditional": ["sous reserve", "a condition", "a la condition", "sauf", "moyennant", "soumis a l'avis"],
        "adjacency": ["voisin", "contigu", "adjacent", "mitoyen", "a proximite", "distance", "eloign"],
    }
    for kind, cues in required.items():
        assert set(cues) <= set(getattr(vocab.cues, kind))


def test_shipped_specification_types_are_cahier_charges_only(vocab):
    assert vocab.specification_doc_types == ["cahier_charges"]


def test_shipped_terms_are_specific_and_unshared(vocab):
    generic = {"industrie", "industries", "activite", "activites"}
    seen = {}
    for entry in vocab.entries:
        for term in entry.terms:
            key = normalise(term)
            assert key not in generic
            assert seen.setdefault(key, entry.id) == entry.id


# ---------------------------------------------------------------- refusals

def test_shared_term_refuses_the_file(tmp_path):
    data = _small()
    data["entries"][1]["terms"].append("Cimenterie")  # same term after folding
    with pytest.raises(ValueError, match="shared"):
        load_vocabulary(_write(tmp_path, data))


def test_duplicate_id_refuses_the_file(tmp_path):
    data = _small()
    data["entries"][1]["id"] = "alpha_one"
    with pytest.raises(ValueError, match="duplicate id"):
        load_vocabulary(_write(tmp_path, data))


@pytest.mark.parametrize("mutate", [
    lambda d: d["entries"][0].update(id="Bad Id"),
    lambda d: d["entries"][0].update(terms=["ciment", "  "]),
    lambda d: d["entries"][0].update(terms=[]),
    lambda d: d.update(surprise=1),
    lambda d: d["entries"][0].update(extra="x"),
    lambda d: d["cues"].update(forbidden=["interdi", ""]),
    lambda d: d["cues"].update(other=[]),
    lambda d: d.pop("entries"),
    lambda d: d.update(version="1"),
    lambda d: d.update(specification_doc_types=[]),
], ids=["bad_id", "empty_term", "no_terms", "unknown_key", "unknown_entry_key", "empty_cue", "unknown_cue_kind",
        "missing_key", "bad_version", "no_doc_types"])
def test_any_error_refuses_the_whole_file(tmp_path, mutate):
    data = _small()
    mutate(data)
    with pytest.raises(ValueError, match="vocabulary refused"):
        load_vocabulary(_write(tmp_path, data))


VALID_HEAD = (
    "version: 1\nstatus: to_confirm\nspecification_doc_types: [cahier_charges]\n"
    "cues: {forbidden: [interdi], allowed: [autoris], conditional: [sauf], adjacency: [voisin]}\n"
)


def test_unsafe_or_broken_yaml_is_refused(tmp_path):
    for name, text in {
        # each of these would load into a valid vocabulary without the safe-load rules
        "tag": VALID_HEAD + "entries:\n  - {id: alpha_one, label_fr: !!python/object/apply:str ['x'], "
                            "label_ar: b, terms: [ciment]}\n",
        "alias": VALID_HEAD + "entries:\n  - {id: alpha_one, label_fr: A, label_ar: &l b, terms: [ciment]}\n"
                              "  - {id: beta_two, label_fr: A, label_ar: *l, terms: [verre]}\n",
        "dupkey": VALID_HEAD + "entries:\n  - {id: alpha_one, label_fr: A, label_fr: B, label_ar: b, terms: [ciment]}\n",
        "broken": "version: [1\n",
        "list": "- 1\n- 2\n",
    }.items():
        path = tmp_path / f"{name}.yaml"
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="vocabulary refused"):
            load_vocabulary(path)
    good = tmp_path / "good.yaml"
    good.write_text(VALID_HEAD + "entries:\n  - {id: alpha_one, label_fr: A, label_ar: b, terms: [ciment]}\n",
                    encoding="utf-8")
    assert load_vocabulary(good).entries[0].id == "alpha_one"
    with pytest.raises(ValueError, match="vocabulary refused"):
        load_vocabulary(tmp_path / "absent.yaml")


@pytest.mark.parametrize("raw,expected", [
    ("active", "active"), ("inactive", "inactive"), ("inactive_until_note", "inactive"),
    ("to_confirm", "to_confirm"), ("whatever", "to_confirm"), (None, "to_confirm"), (3, "to_confirm"),
])
def test_unknown_status_is_to_confirm(tmp_path, raw, expected):
    assert load_vocabulary(_write(tmp_path, _small(status=raw))).status == expected


# ---------------------------------------------------------------- fingerprint

def test_fingerprint_changes_with_a_term(tmp_path):
    base = load_vocabulary(_write(tmp_path, _small())).fingerprint
    data = _small()
    data["entries"][0]["terms"].append("beton")
    assert load_vocabulary(_write(tmp_path, data, "b.yaml")).fingerprint != base


def test_fingerprint_changes_with_an_entry_a_cue_or_a_type(tmp_path):
    base = load_vocabulary(_write(tmp_path, _small())).fingerprint
    variants = []
    d = _small(); d["entries"].append({"id": "gamma_three", "label_fr": "C", "label_ar": "ج", "terms": ["tannerie"]})
    variants.append(d)
    d = _small(); d["entries"][0]["label_fr"] = "Autre"
    variants.append(d)
    d = _small(); d["cues"]["forbidden"].append("prohib")
    variants.append(d)
    d = _small(); d["cues"]["adjacency"] = ["contigu"]
    variants.append(d)
    d = _small(); d["specification_doc_types"].append("plan_lotissement")
    variants.append(d)
    d = _small(); d["entries"][0]["terms"].remove("ciment")
    variants.append(d)
    prints = {load_vocabulary(_write(tmp_path, v, f"v{i}.yaml")).fingerprint for i, v in enumerate(variants)}
    assert base not in prints and len(prints) == len(variants)


def test_fingerprint_is_stable_for_comments_and_layout(tmp_path):
    first = tmp_path / "a.yaml"
    first.write_text("# a comment\nversion: 1\nstatus: to_confirm\nspecification_doc_types: [cahier_charges]\n"
                     "cues: {forbidden: [interdi], allowed: [autoris], conditional: [sauf], adjacency: [voisin]}\n"
                     "entries:\n  - {id: alpha_one, label_fr: A, label_ar: أ, terms: [ciment]}\n", encoding="utf-8")
    second = tmp_path / "b.yaml"
    second.write_text("entries:\n\n  # another comment\n  - id: alpha_one\n    label_ar: أ\n    label_fr: A\n"
                      "    terms:\n      - ciment\ncues:\n  adjacency: [voisin]\n  conditional: [sauf]\n"
                      "  allowed: [autoris]\n  forbidden: [interdi]\nspecification_doc_types:\n  - cahier_charges\n"
                      "status: to_confirm\nversion: 1\n", encoding="utf-8")
    assert load_vocabulary(first).fingerprint == load_vocabulary(second).fingerprint


def test_fingerprint_of_the_shipped_file_follows_its_content(tmp_path):
    data = _shipped_data()
    assert load_vocabulary(SHIPPED).fingerprint == load_vocabulary(_write(tmp_path, data)).fingerprint
    changed = copy.deepcopy(data)
    changed["entries"][3]["terms"].append("nouveau terme")
    assert load_vocabulary(_write(tmp_path, changed, "c.yaml")).fingerprint != load_vocabulary(SHIPPED).fingerprint


# ---------------------------------------------------------------- matching

def test_accents_and_case_are_ignored(vocab):
    assert normalise("  CÉRAMIQUE  et\tVERRERIE ") == " ceramique et verrerie "
    assert normalise("l’usine") == "l'usine"
    assert normalise("ÉLECTROMÉNAGER") == normalise("electromenager")
    assert resolve(vocab, "CIMENTERIE") == ("building_materials", [])
    assert resolve(vocab, "Électroménager") == ("electrical_electronic", [])
    assert resolve(vocab, "  industries  CHIMIQUES ") == ("chemical", [])


def test_longest_term_wins():
    vocab = load_vocabulary_from(_small())
    text = normalise("une cimenterie bleue et un ciment")
    found = find_activities(vocab, text)
    assert [(a, text[s:e]) for a, s, e in found] == [("beta_two", "cimenterie bleue"), ("alpha_one", "ciment")]


def test_whole_words_only(vocab):
    assert find_activities(vocab, normalise("des cuirassiers")) == []
    assert find_activities(vocab, normalise("la supercimenterie")) == []
    assert [a for a, _, _ in find_activities(vocab, normalise("les cuirs, textiles."))] == [
        "leather_footwear", "textile_clothing"]


def test_resolve_exact_id_term_ambiguous_unknown(vocab):
    assert resolve(vocab, "chemical") == ("chemical", [])  # an id
    assert resolve(vocab, "Agro_Food") == ("agro_food", [])
    assert resolve(vocab, "tannerie") == ("leather_footwear", [])  # an exact term
    assert resolve(vocab, "une grande fonderie de la zone") == ("mechanical_metal", [])  # a term in the query
    assert resolve(vocab, "une tannerie et une fonderie") == (None, ["leather_footwear", "mechanical_metal"])
    assert resolve(vocab, "boulangerie de quartier") == (None, [])
    assert resolve(vocab, "   ") == (None, [])


def test_two_terms_of_one_entry_resolve_to_it(vocab):
    assert resolve(vocab, "cimenterie et briqueterie") == ("building_materials", [])


def test_offset_map_points_back_to_the_original():
    text = "  Les  ÉLECTRO­MÉNAGERS  sont\n autorisés ß"
    norm, index = normalise_with_map(text)
    assert len(norm) == len(index)
    for i, ch in enumerate(norm):
        original = text[index[i]]
        if ch == " ":
            assert original.isspace()
        else:
            assert normalise(original).startswith(ch) or normalise(original) == ch
    assert text[index[norm.index("menagers")]] in "M"
    assert norm.endswith("ss")
    assert index[-1] == index[-2] == len(text) - 1  # ß expands to two characters of one original
    assert "  " not in norm


def load_vocabulary_from(data):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        return load_vocabulary(_write(Path(d), data))
