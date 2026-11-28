import datetime
import json
from pathlib import Path

import pytest

from modules.proc_legal.contract import LegalSource, SourceRefused
from modules.proc_legal import sources
from modules.proc_legal.sources import content_hash, load_source_file

FIXTURES = Path(__file__).parent / "fixtures"


def write(tmp_path, text: str, name="s.yaml") -> Path:
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))
    return path


HEADER = (
    "text_id: fictif-x\ntitle: \"Titre (texte fictif)\"\nrank: decree\nlabel: legal\nversion: v1\n"
    "effective_date: 2018-08-01\nlanguage: fr\nfictitious: true\n"
)


@pytest.mark.parametrize("name,text_id,version,language,keys,preamble", [
    ("fictif_decret_v1_fr.yaml", "fictif-decret-achats", "v1", "fr", ["1", "2", "50", "50 bis"], 0),
    ("fictif_decret_v1_ar.yaml", "fictif-decret-achats", "v1", "ar", ["1", "2", "50", "50 bis"],
     len("مرسوم وهمي للاختبار (نص وهمي)")),
    ("fictif_decret_v2_fr.yaml", "fictif-decret-achats", "v2", "fr", ["1", "2", "50", "50 bis"], 0),
    ("fictif_guide_fr.yaml", "fictif-guide-achats", "v1", "fr", ["1", "3.2"], 0),
])
def test_each_fixture_loads(name, text_id, version, language, keys, preamble):
    source, got_preamble = load_source_file(FIXTURES / name)
    assert (source.text_id, source.version, source.language) == (text_id, version, language)
    assert [a.key for a in source.articles] == keys
    assert source.fictitious is True
    assert got_preamble == preamble
    assert "texte fictif" in source.title or "نص وهمي" in source.title


def test_fixture_facts():
    v1, _ = load_source_file(FIXTURES / "fictif_decret_v1_fr.yaml")
    v2, _ = load_source_file(FIXTURES / "fictif_decret_v2_fr.yaml")
    ar, _ = load_source_file(FIXTURES / "fictif_decret_v1_ar.yaml")
    guide, _ = load_source_file(FIXTURES / "fictif_guide_fr.yaml")
    assert str(v1.effective_date) == "2018-08-01" and str(v2.effective_date) == "2020-01-01"
    assert (guide.rank, guide.label, str(guide.effective_date)) == ("guide", "recommendation", "2019-03-01")
    diff = [a.key for a, b in zip(v1.articles, v2.articles) if a.text != b.text]
    assert diff == ["50"]
    by_key = {a.key: a for a in ar.articles}
    assert by_key["2"].heading == "الفـصل ٢"
    assert by_key["50"].text.endswith("(نص وهمي).") and "\n\n" in by_key["50"].text


def test_crlf_becomes_lf(tmp_path):
    text = HEADER + "articles:\n  - key: '1'\n    heading: H\n    text: \"a\\r\\nb\\rc\"\n"
    source, _ = load_source_file(write(tmp_path, text))
    assert source.articles[0].text == "a\nb\nc"
    crlf = (HEADER + "body: |\n  Article 1\n  un\n  deux\n").replace("\n", "\r\n")
    source, _ = load_source_file(write(tmp_path, crlf, "c.yaml"))
    assert source.articles[0].text == "un\ndeux"
    assert "\r" not in source.title


def test_exactly_one_of_articles_or_body(tmp_path):
    both = HEADER + "body: 'Article 1\nx'\narticles:\n  - {key: '1', heading: H, text: t}\n"
    neither = HEADER
    for text in (both, neither):
        with pytest.raises(SourceRefused) as error:
            load_source_file(write(tmp_path, text))
        assert error.value.reason == "invalid_source"


def test_hash_stable_and_sensitive():
    path = FIXTURES / "fictif_decret_v1_fr.yaml"
    a, _ = load_source_file(path)
    b, _ = load_source_file(path)
    digest = content_hash(a)
    assert digest == content_hash(b) and len(digest) == 64
    changed = a.model_copy(deep=True)
    changed.articles[2].text = changed.articles[2].text.replace("trois", "quatre", 1)
    assert content_hash(changed) != digest
    other_header = LegalSource(**{**a.model_dump(), "version": "v9"})
    assert content_hash(other_header) != digest


def test_invalid_source_error_has_no_value(tmp_path):
    secret = "VALEUR-SECRETE-INVENTEE"
    text = HEADER.replace("rank: decree", f"rank: {secret}") + "articles:\n  - {key: '1', heading: H, text: t}\n"
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert error.value.reason == "invalid_source"
    assert secret not in str(error.value) and secret not in repr(error.value.__cause__)
    assert error.value.__cause__ is None


def test_bad_key_refused_with_key(tmp_path):
    text = HEADER + "articles:\n  - {key: 'zzz', heading: H, text: t}\n"
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert (error.value.reason, error.value.key) == ("bad_key", "zzz")


def test_yaml_escaped_nul_and_surrogate_refused(tmp_path):
    nul = HEADER + 'articles:\n  - {key: "1", heading: H, text: "a\\0b"}\n'
    surrogate = HEADER + 'articles:\n  - {key: "1", heading: "H\\ud800", text: t}\n'
    in_title = HEADER.replace('"Titre (texte fictif)"', '"T\\0"') + "articles:\n  - {key: '1', heading: H, text: t}\n"
    for text in (nul, surrogate, in_title):
        with pytest.raises(SourceRefused) as error:
            load_source_file(write(tmp_path, text))
        assert error.value.reason == "unsupported_character"
        assert "\x00" not in str(error.value)
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, nul))
    assert error.value.key is None


def test_raw_nul_in_file_refused(tmp_path):
    path = tmp_path / "raw.yaml"
    path.write_bytes((HEADER + "articles: []\n").encode() + b"\x00")
    with pytest.raises(SourceRefused) as error:
        load_source_file(path)
    assert error.value.reason == "unsupported_character"


def test_invalid_yaml_and_unreadable_file(tmp_path):
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, "a: 1\nb:\n  - x\n y: [\n"))
    assert error.value.reason == "invalid_yaml" and isinstance(error.value.line, int) and error.value.line >= 1
    bad = tmp_path / "latin1.yaml"
    bad.write_bytes("title: café\n".encode("latin-1"))
    with pytest.raises(SourceRefused) as error:
        load_source_file(bad)
    assert error.value.reason == "not_utf8"
    with pytest.raises(SourceRefused) as error:
        load_source_file(tmp_path / "missing.yaml")
    assert error.value.reason == "unreadable"


def test_not_a_mapping_refused(tmp_path):
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, "- a\n- b\n"))
    assert error.value.reason == "invalid_source"


def test_numeric_yaml_key_is_accepted(tmp_path):
    text = HEADER + "articles:\n  - {key: 50, heading: H, text: t}\n  - {key: 3.2, heading: H, text: t}\n"
    source, _ = load_source_file(write(tmp_path, text))
    assert [a.key for a in source.articles] == ["50", "3.2"]


def test_utf8_bom_is_accepted_and_removed(tmp_path):
    text = HEADER + "articles:\n  - {key: '1', heading: H, text: t}\n"
    plain = write(tmp_path, text, "plain.yaml")
    bom = tmp_path / "bom.yaml"
    bom.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    a, _ = load_source_file(plain)
    b, _ = load_source_file(bom)
    assert a == b and content_hash(a) == content_hash(b)
    assert not b.text_id.startswith("﻿")


def _json_doc(**over):
    doc = {"text_id": "fictif-x", "title": "T", "rank": "decree", "label": "legal", "version": "v1",
           "effective_date": "2018-08-01", "language": "fr", "fictitious": True,
           "articles": [{"key": "1", "heading": "H", "text": "t"}]}
    doc.update(over)
    return doc


@pytest.mark.parametrize("bad", ["a\x00b", "\ud800"])
def test_json_escaped_unstorable_refused(tmp_path, bad):
    doc = _json_doc(articles=[{"key": "1", "heading": "H", "text": bad}])
    path = write(tmp_path, json.dumps(doc))
    raw = path.read_bytes()
    assert b"\x00" not in raw
    assert (b"\\u0000" if "\x00" in bad else b"\\ud800") in raw
    with pytest.raises(SourceRefused) as error:
        load_source_file(path)
    assert error.value.reason == "unsupported_character"
    assert "\x00" not in str(error.value)


NUL = '"a\\0b"'


@pytest.mark.parametrize("text", [
    HEADER + f"{NUL}: x\narticles:\n  - {{key: '1', heading: H, text: t}}\n",
    HEADER + f"articles:\n  - {{key: {NUL}, heading: H, text: t}}\n",
    HEADER + f"articles:\n  - {{key: '1', heading: {NUL}, text: t}}\n",
    HEADER + f"body: {NUL}\n",
    HEADER.replace('"Titre (texte fictif)"', NUL) + "articles:\n  - {key: '1', heading: H, text: t}\n",
    HEADER + f"extra: {NUL}\narticles:\n  - {{key: '1', heading: H, text: t}}\n",
])
def test_unstorable_string_anywhere_refused(tmp_path, text):
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert error.value.reason == "unsupported_character" and error.value.key is None


@pytest.mark.parametrize("number", [".nan", ".NaN", ".inf", "-.inf", "+.inf", "1.0e+999"])
@pytest.mark.parametrize("place", ["key", "title", "extra", "list"])
def test_non_finite_numbers_refused(tmp_path, number, place):
    art = "articles:\n  - {key: '1', heading: H, text: t}\n"
    if place == "key":
        text = HEADER + f"articles:\n  - {{key: {number}, heading: H, text: t}}\n"
    elif place == "title":
        text = HEADER.replace('"Titre (texte fictif)"', number) + art
    elif place == "extra":
        text = HEADER + f"extra: {number}\n" + art
    else:
        text = HEADER + f"extra: [1, {number}]\n" + art
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert error.value.reason == "non_finite_number"


@pytest.mark.parametrize("place", ["title", "heading", "text"])
def test_binary_tag_refused(tmp_path, place):
    tag = "!!binary YQBi"
    title = tag if place == "title" else '"T"'
    heading = tag if place == "heading" else "H"
    body = tag if place == "text" else "t"
    text = HEADER.replace('"Titre (texte fictif)"', title) + f"articles:\n  - {{key: '1', heading: {heading}, text: {body}}}\n"
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert (error.value.reason, error.value.key) == ("unsupported_value", None)
    assert "\x00" not in str(error.value)


@pytest.mark.parametrize("value", [
    "!!str x", "! x", "!!set {a}", "!!python/tuple [1]", "!foo x", "!foo {a: 1}", "!foo [1]",
])
def test_every_explicit_tag_refused(tmp_path, value):
    text = HEADER + f"extra: {value}\narticles:\n  - {{key: '1', heading: H, text: t}}\n"
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, text))
    assert error.value.reason == "unsupported_value"


@pytest.mark.parametrize("bad", [b"x", {1, 2}, bytearray(b"x"), object()])
def test_walk_refuses_disallowed_types(bad):
    for value in (bad, {"k": bad}, [bad], {"k": [bad]}):
        with pytest.raises(SourceRefused) as error:
            sources._refuse_unstorable(value)
        assert error.value.reason == "unsupported_value"


def test_walk_accepts_allowed_types():
    sources._refuse_unstorable(
        {"a": ["s", 1, 1.5, True, None, datetime.date(2020, 1, 1), datetime.datetime(2020, 1, 1), {"b": []}]})


@pytest.mark.parametrize("word", ["NaN", "Infinity", "-Infinity"])
def test_nan_word_as_text_loads(tmp_path, word):
    text = HEADER + f"articles:\n  - {{key: '1', heading: H, text: {word}}}\n"
    source, _ = load_source_file(write(tmp_path, text))
    assert source.articles[0].text == word
    doc = _json_doc(articles=[{"key": "1", "heading": "H", "text": word}])
    source, _ = load_source_file(write(tmp_path, json.dumps(doc), "j.yaml"))
    assert source.articles[0].text == word


def test_json_bare_nan_token_is_not_a_number(tmp_path):
    base = json.dumps(_json_doc())
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, base.replace('"2018-08-01"', "NaN")))
    assert error.value.reason == "invalid_source"
    with pytest.raises(SourceRefused) as error:
        load_source_file(write(tmp_path, base.replace('"key": "1"', '"key": NaN'), "k.yaml"))
    assert error.value.reason == "bad_key"


@pytest.mark.parametrize("raw", ["café".encode("latin-1"), b"\xed\xa0\x80", "title: x".encode("utf-16"), b"\xc3"])
def test_non_utf8_bytes_refused(tmp_path, raw):
    path = tmp_path / "b.yaml"
    path.write_bytes(raw)
    with pytest.raises(SourceRefused) as error:
        load_source_file(path)
    assert error.value.reason == "not_utf8"
