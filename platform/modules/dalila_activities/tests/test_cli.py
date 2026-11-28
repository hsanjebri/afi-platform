"""The command line on the memory store, a fake directory and PDFs generated in code. Everything is invented."""
import json

import pytest

from modules.dalila_activities import service
from modules.dalila_activities.__main__ import main
from modules.dalila_activities.contract import ZoneDocumentRef
from modules.dalila_activities.tests.pdf_factory import make_pdf

ZONE = 901
PAGE = "Les industries chimiques sont interdites dans la zone. Le textile est autorise sans autre formalite."


class FakeDirectory:
    def __init__(self, refs):
        self.refs = refs

    def zone_exists(self, zone_code):
        return zone_code == ZONE

    def zone_documents(self, zone_code):
        return [r for r in self.refs if r.zone_code == zone_code]

    def all_documents(self):
        return list(self.refs)

    def lot_zone(self, lot_id):
        return None


def ref(doc_id, name, doc_type="cahier_charges"):
    return ZoneDocumentRef(id=doc_id, zone_code=ZONE, doc_type=doc_type, file_name=name)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DALILA_ACTIVITIES_STORE", "memory")
    monkeypatch.setenv("DALILA_ACTIVITIES_DOCUMENTS_DIR", str(tmp_path))
    refs = []
    monkeypatch.setattr(service, "zone_directory", lambda: FakeDirectory(refs))
    return tmp_path, refs


def test_extract_exit_codes(env, capsys):
    folder, refs = env
    (folder / "a.pdf").write_bytes(make_pdf([PAGE]))
    refs.append(ref(1, "a.pdf"))
    assert main(["extract", "--zone", str(ZONE)]) == 0
    assert main(["extract", "--zone", str(ZONE)]) == 0  # already_read
    refs.append(ref(2, "missing.pdf"))
    assert main(["extract", "--zone", str(ZONE)]) == 1
    assert main(["extract"]) == 2  # usage
    assert main(["extract", "--zone", "abc"]) == 2
    assert main(["extract", "--zone", "555"]) == 2  # unknown zone
    assert main(["extract", "--zone", str(ZONE), "--document-id", "99"]) == 2  # unknown document
    assert main([]) == 2
    capsys.readouterr()


def test_refused_extraction_is_exit_2(env, monkeypatch, capsys):
    monkeypatch.delenv("DALILA_ACTIVITIES_DOCUMENTS_DIR")
    service._reset_for_tests()
    assert main(["extract", "--zone", str(ZONE)]) == 2
    assert "documents_dir_unset" in capsys.readouterr().err


def test_documents_dir_option(env, tmp_path_factory, capsys):
    _, refs = env
    other = tmp_path_factory.mktemp("other")
    (other / "a.pdf").write_bytes(make_pdf([PAGE]))
    refs.append(ref(1, "a.pdf"))
    assert main(["extract", "--zone", str(ZONE), "--documents-dir", str(other)]) == 0


def test_output_has_no_page_text(env, capsys):
    folder, refs = env
    (folder / "a.pdf").write_bytes(make_pdf([PAGE]))
    (folder / "old.doc").write_bytes(b"invented")
    refs.extend([ref(1, "a.pdf"), ref(2, "old.doc")])
    assert main(["extract", "--zone", str(ZONE)]) == 1
    main(["status", "--zone", str(ZONE)])
    captured = capsys.readouterr()
    for text in (captured.out, captured.err):
        assert "industries" not in text and "textile" not in text and "interdites" not in text
        assert "a.pdf" not in text and "old.doc" not in text
    lines = [json.loads(line) for line in captured.out.splitlines()][:2]
    assert [(d["zone_document_id"], d["outcome"]) for d in lines] == [(1, "read"), (2, "unsupported_format")]
    assert lines[0]["rows_proposed"] == 2 and lines[0]["pages"] == 1


def test_status_summary(env, capsys):
    folder, refs = env
    (folder / "a.pdf").write_bytes(make_pdf([PAGE, None]))
    refs.append(ref(1, "a.pdf"))
    main(["extract", "--zone", str(ZONE)])
    capsys.readouterr()
    assert main(["status", "--zone", str(ZONE)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["zone_code"] == ZONE and summary["documents"] == 1
    assert summary["rows"] == {"pending": 2}
    assert len(summary["fingerprint"]) == 64
    assert summary["confirmation_id"] is None and summary["confirmation_current"] is False
    assert summary["unread_pages"] == 1 and summary["unread_documents"] == 0
    assert main(["status", "--zone", "555"]) == 2


def test_unexpected_error_prints_the_type_only(env, monkeypatch, capsys):
    def boom(*args, **kwargs):
        raise RuntimeError("SECRET page text")

    monkeypatch.setattr(service, "extract_zone", boom)
    assert main(["extract", "--zone", str(ZONE)]) == 1
    err = capsys.readouterr().err
    assert "RuntimeError" in err and "SECRET" not in err
