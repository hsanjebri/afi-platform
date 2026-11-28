from pathlib import Path

import pytest

from modules.proc_legal.contract import LegalSource, SourceRefused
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
    assert error.value.key == "1"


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
    assert error.value.reason == "unreadable"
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
