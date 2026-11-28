"""`rassed import-legal`: one report per file, fictitious texts need the flag, one bad file never stops the others.

Only invented texts, on the memory store (conftest forces LEGAL_STORE=memory).
"""
import json
from pathlib import Path

import pytest

from app.cli import main
from modules.proc_legal import contract as legal
from modules.proc_legal import service

FIXTURES = Path(__file__).resolve().parents[2] / "modules" / "proc_legal" / "tests" / "fixtures"
V1_FR = str(FIXTURES / "fictif_decret_v1_fr.yaml")
V1_AR = str(FIXTURES / "fictif_decret_v1_ar.yaml")
GUIDE = str(FIXTURES / "fictif_guide_fr.yaml")


@pytest.fixture(autouse=True)
def fresh_memory():
    service._reset_memory()
    yield
    service._reset_memory()


def reports(out: str) -> list[dict]:
    return [json.loads(line) for line in out.strip().splitlines()]


def test_import_prints_one_report_per_file(capsys):
    assert main(["import-legal", "--fictitious", V1_FR, V1_AR, GUIDE]) == 0
    out = capsys.readouterr()
    got = reports(out.out)
    assert [(r["text_id"], r["language"], r["status"]) for r in got] == [
        ("fictif-decret-achats", "fr", "imported"),
        ("fictif-decret-achats", "ar", "imported"),
        ("fictif-guide-achats", "fr", "imported"),
    ]
    assert [r["articles"] for r in got] == [4, 4, 2]
    assert all(r["indexed"] is True for r in got)
    assert out.err == ""
    assert service.get_article("fictif-decret-achats", "50 bis") is not None


def test_fictitious_source_needs_flag(capsys):
    assert main(["import-legal", V1_FR]) == 2
    out = capsys.readouterr()
    assert f"{V1_FR} : Refusé : texte fictif, ajouter --fictitious" in out.err
    assert out.out == ""
    assert service.list_texts() == []
    assert main(["import-legal", "--fictitious", V1_FR]) == 0


def test_refused_file_exit_code_2_others_imported(tmp_path, capsys):
    missing = str(tmp_path / "absent.yaml")
    assert main(["import-legal", "--fictitious", missing, V1_FR]) == 2
    out = capsys.readouterr()
    assert f"{missing} : Refusé : unreadable" in out.err
    assert reports(out.out)[0]["status"] == "imported"
    assert service.get_article("fictif-decret-achats", "1") is not None


def test_version_conflict_is_a_refusal(tmp_path, capsys):
    assert main(["import-legal", "--fictitious", V1_FR]) == 0
    capsys.readouterr()
    changed = tmp_path / "changed.yaml"
    changed.write_text(Path(V1_FR).read_text(encoding="utf-8").replace("zorbilon", "zorbilon modifié"),
                       encoding="utf-8")
    assert main(["import-legal", "--fictitious", str(changed)]) == 2
    out = capsys.readouterr()
    assert f"{changed} : Refusé : content_differs" in out.err
    assert out.out == ""


def test_one_bad_file_does_not_stop_the_others(tmp_path, monkeypatch, capsys):
    bad = tmp_path / "bad.yaml"
    bad.write_text(Path(V1_FR).read_text(encoding="utf-8").replace("Décret fictif", "Décret\\0fictif"),
                   encoding="utf-8")
    real = legal.import_source

    def failing(source, preamble_chars=0, **_kwargs):
        if source.text_id == "fictif-guide-achats":
            raise RuntimeError("secret text")
        return real(source, preamble_chars, **_kwargs)

    monkeypatch.setattr(legal, "import_source", failing)
    assert main(["import-legal", "--fictitious", str(bad), GUIDE, V1_FR]) == 2
    out = capsys.readouterr()
    assert f"{bad} : Refusé : unsupported_character" in out.err
    assert f"{GUIDE} : Échec : RuntimeError" in out.err
    assert V1_FR not in out.err  # the file that worked is not named in the errors
    assert "secret text" not in out.err + out.out
    got = reports(out.out)
    assert [r["text_id"] for r in got] == ["fictif-decret-achats"]
    assert service.get_article("fictif-decret-achats", "2") is not None
    assert service.get_article("fictif-guide-achats", "1") is None


def test_second_run_reports_unchanged(capsys):
    assert main(["import-legal", "--fictitious", V1_FR]) == 0
    capsys.readouterr()
    assert main(["import-legal", "--fictitious", V1_FR]) == 0
    got = reports(capsys.readouterr().out)
    assert got[0]["status"] == "unchanged"
    assert got[0]["indexed"] is True
