"""Ingestion on the memory store with a fake directory and PDFs generated in code. Everything is invented."""
import io
from pathlib import Path

import pytest

from modules.dalila_activities import checks, ingest, review
from modules.dalila_activities.contract import (
    Actor, DocumentNotFound, ExtractionRefused, ZoneDocumentRef, ZoneNotFound,
)
from modules.dalila_activities.ingest import extract_zone, final_component, read_bounded
from modules.dalila_activities.settings import DalilaActivitiesSettings
from modules.dalila_activities.store import MemoryStore
from modules.dalila_activities.tests.pdf_factory import make_pdf
from modules.dalila_activities.vocabulary import load_vocabulary

ZONE = 901
PAGE_A = "Les industries chimiques sont interdites dans la zone. Le textile est autorise sans autre formalite."
PAGE_OCR = "Les industries chimiques sont interdites dans la zone.\n\nLe textile est autorise sans autre formalite."
PAGE_B = "La logistique est autorisee sur la parcelle nord de la zone."
JPEG = b"\xff\xd8\xff\xe0" + b"invented image bytes"


class FakeDirectory:
    def __init__(self, refs, zones=(ZONE,)):
        self.refs = list(refs)
        self.zones = set(zones)

    def zone_exists(self, zone_code):
        return zone_code in self.zones

    def zone_documents(self, zone_code):
        return [r for r in self.refs if r.zone_code == zone_code]

    def all_documents(self):
        return list(self.refs)

    def lot_zone(self, lot_id):
        return None


class FakeOcr:
    def __init__(self, text):
        self.text = text
        self.calls = []

    def read_page(self, content, media_type, page_number):
        self.calls.append((media_type, page_number))
        return self.text


class NoOcr:
    def __init__(self):
        self.calls = []

    def read_page(self, content, media_type, page_number):
        self.calls.append((media_type, page_number))
        return None


def ref(doc_id, file_name, zone=ZONE, doc_type="cahier_charges"):
    return ZoneDocumentRef(id=doc_id, zone_code=zone, doc_type=doc_type, file_name=file_name)


@pytest.fixture
def vocab():
    return load_vocabulary(DalilaActivitiesSettings().config_path())


@pytest.fixture
def store():
    return MemoryStore()


def settings(tmp_path, **extra):
    return DalilaActivitiesSettings(documents_dir=tmp_path, **extra)


def run(store, vocab, tmp_path, refs, *, ocr=None, zone=ZONE, cfg=None, **kwargs):
    return extract_zone(store, FakeDirectory(refs), vocab, ocr or NoOcr(), cfg or settings(tmp_path), zone,
                        documents_dir=tmp_path, **kwargs)


def one(report):
    assert len(report.documents) == 1
    return report.documents[0]


def test_text_pdf_proposes_rows_citing_page_numbers(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A, PAGE_B]))
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")]))
    assert outcome.outcome == "read" and outcome.pages == 2 and outcome.rows_proposed == 3
    rows = store.list_rows(ZONE)
    assert {(r.activity_id, r.status, r.page) for r in rows} == {
        ("chemical", "forbidden", 1), ("textile_clothing", "allowed", 1), ("logistics_storage", "allowed", 2)}
    document = store.current_document(1)
    assert [p.source for p in store.pages(document.id)] == ["text_layer", "text_layer"]
    for row in rows:
        assert row.quote in store.get_page(document.id, row.page).text


def test_same_file_twice_adds_nothing(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    run(store, vocab, tmp_path, [ref(1, "cahier.pdf")])
    before = (len(store.list_rows(ZONE)), len(store.list_documents(ZONE)))
    first_read = store.current_document(1).last_read_at
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")]))
    assert outcome.outcome == "already_read" and outcome.rows_proposed == 0
    assert (len(store.list_rows(ZONE)), len(store.list_documents(ZONE))) == before
    assert store.current_document(1).last_read_at == first_read


def test_changed_file_is_a_new_version(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    run(store, vocab, tmp_path, [ref(1, "cahier.pdf")])
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_B]))
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")]))
    assert outcome.outcome == "read"
    documents = store.list_documents(ZONE)
    assert [d.current for d in documents] == [False, True]
    assert {r.activity_id for r in store.list_rows(ZONE) if r.document_id == documents[1].id} == {"logistics_storage"}


def test_revisions_a_b_a_restore_a(store, vocab, tmp_path):
    refs = [ref(1, "cahier.pdf")]
    path = tmp_path / "cahier.pdf"
    path.write_bytes(make_pdf([PAGE_A]))
    assert one(run(store, vocab, tmp_path, refs)).outcome == "read"
    path.write_bytes(make_pdf([PAGE_B]))
    assert one(run(store, vocab, tmp_path, refs)).outcome == "read"
    rows_before = len(store.list_rows(ZONE))
    version_a = store.list_documents(ZONE)[0]
    assert not version_a.current
    path.write_bytes(make_pdf([PAGE_A]))
    outcome = one(run(store, vocab, tmp_path, refs))
    assert outcome.outcome == "restored" and outcome.rows_proposed == 0
    documents = store.list_documents(ZONE)
    assert len(documents) == 2 and len(store.list_rows(ZONE)) == rows_before
    assert [d.id for d in documents if d.current] == [version_a.id]
    assert store.current_document(1).last_read_at > version_a.last_read_at


def test_stored_name_with_folders_resolves_its_final_component(store, vocab, tmp_path):
    (tmp_path / "x.pdf").write_bytes(make_pdf([PAGE_A]))
    assert one(run(store, vocab, tmp_path, [ref(1, "some/sub/dir/x.pdf")])).outcome == "read"


@pytest.mark.parametrize("name", ["../x.pdf", "a/../x.pdf", "/abs/x.pdf", "a\\x.pdf", "a/", "a/..", "a/.", "", "x\x00.pdf"])
def test_unsafe_names_are_refused(store, vocab, tmp_path, name):
    (tmp_path / "x.pdf").write_bytes(make_pdf([PAGE_A]))
    assert one(run(store, vocab, tmp_path, [ref(1, name)])).outcome == "unsafe_file_name"
    assert store.list_documents(ZONE) == []


def test_final_component_rules():
    assert final_component("a/b/c.pdf") == "c.pdf"
    assert final_component("c.pdf") == "c.pdf"
    assert final_component("a//c.pdf") == "c.pdf"
    assert final_component("..") is None and final_component("/c.pdf") is None


def test_symlink_out_of_the_folder_is_refused(store, vocab, tmp_path):
    folder = tmp_path / "docs"
    folder.mkdir()
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(make_pdf([PAGE_A]))
    (folder / "x.pdf").symlink_to(outside)
    assert one(run(store, vocab, folder, [ref(1, "x.pdf")])).outcome == "unsafe_file_name"
    assert store.list_documents(ZONE) == []


def test_symlink_inside_the_folder_is_followed(store, vocab, tmp_path):
    (tmp_path / "real.pdf").write_bytes(make_pdf([PAGE_A]))
    (tmp_path / "x.pdf").symlink_to(tmp_path / "real.pdf")
    assert one(run(store, vocab, tmp_path, [ref(1, "x.pdf")])).outcome == "read"


def test_directory_with_the_name_is_refused(store, vocab, tmp_path):
    (tmp_path / "x.pdf").mkdir()
    assert one(run(store, vocab, tmp_path, [ref(1, "x.pdf")])).outcome == "unsafe_file_name"


def test_same_final_component_twice_is_ambiguous(store, vocab, tmp_path):
    (tmp_path / "spec.pdf").write_bytes(make_pdf([PAGE_A]))
    report = run(store, vocab, tmp_path, [ref(1, "a/spec.pdf"), ref(2, "b/spec.pdf"), ref(3, "other.pdf")])
    assert [d.outcome for d in report.documents] == ["ambiguous_file_name", "ambiguous_file_name", "file_missing"]
    assert store.list_documents(ZONE) == []


def test_same_final_component_in_two_zones_is_ambiguous(store, vocab, tmp_path):
    (tmp_path / "spec.pdf").write_bytes(make_pdf([PAGE_A]))
    refs = [ref(1, "a/spec.pdf", zone=901), ref(2, "b/spec.pdf", zone=902)]
    directory = FakeDirectory(refs, zones=(901, 902))
    for zone, expected_id in ((901, 1), (902, 2)):
        report = extract_zone(store, directory, vocab, NoOcr(), settings(tmp_path), zone, documents_dir=tmp_path)
        assert [(d.zone_document_id, d.outcome) for d in report.documents] == [(expected_id, "ambiguous_file_name")]
    assert store.list_documents(901) == [] and store.list_documents(902) == []


def test_ambiguity_ignores_unsafe_names(store, vocab, tmp_path):
    (tmp_path / "spec.pdf").write_bytes(make_pdf([PAGE_A]))
    refs = [ref(1, "spec.pdf"), ref(2, "../spec.pdf")]
    assert [d.outcome for d in run(store, vocab, tmp_path, refs).documents] == ["read", "unsafe_file_name"]


def test_file_growing_after_stat_is_too_large(store, vocab, tmp_path, monkeypatch):
    (tmp_path / "cahier.pdf").write_bytes(b"%PDF-small")
    limit = 100
    opened = []

    def growing_opener(path, mode):
        opened.append(path)
        return io.BytesIO(b"%PDF-" + b"x" * limit)  # limit + 5 bytes, though stat saw a small file

    monkeypatch.setattr(ingest, "_open", growing_opener)
    cfg = settings(tmp_path, max_pdf_bytes=limit)
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], cfg=cfg))
    assert outcome.outcome == "too_large" and len(opened) == 1
    assert store.list_documents(ZONE) == []


def test_size_at_limit_read_one_byte_over_refused(tmp_path):
    path = tmp_path / "f.bin"
    path.write_bytes(b"x" * 10)
    assert read_bounded(path, 10) == b"x" * 10
    assert read_bounded(path, 9) is None
    reads = []

    class Spy(io.BytesIO):
        def read(self, size=-1):
            reads.append(size)
            return super().read(size)

    assert read_bounded(path, 10, opener=lambda p, m: Spy(b"y" * 11)) is None
    assert reads == [11]


def test_pdf_at_the_limit_is_read_and_one_byte_less_limit_refuses(store, vocab, tmp_path):
    body = make_pdf([PAGE_A])
    (tmp_path / "cahier.pdf").write_bytes(body)
    exact = settings(tmp_path, max_pdf_bytes=len(body))
    assert one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], cfg=exact)).outcome == "read"
    under = settings(tmp_path, max_pdf_bytes=len(body) - 1)
    assert one(run(MemoryStore(), vocab, tmp_path, [ref(1, "cahier.pdf")], cfg=under)).outcome == "too_large"


def test_missing_file_is_reported_and_the_next_is_read(store, vocab, tmp_path):
    (tmp_path / "second.pdf").write_bytes(make_pdf([PAGE_A]))
    report = run(store, vocab, tmp_path, [ref(1, "first.pdf"), ref(2, "second.pdf")])
    assert [d.outcome for d in report.documents] == ["file_missing", "read"]


def test_pdf_extension_with_other_bytes_is_a_mismatch(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(JPEG)
    (tmp_path / "photo.jpg").write_bytes(make_pdf([PAGE_A]))
    report = run(store, vocab, tmp_path, [ref(1, "cahier.pdf"), ref(2, "photo.jpg")])
    assert [d.outcome for d in report.documents] == ["content_mismatch", "content_mismatch"]
    assert store.list_documents(ZONE) == []


def test_doc_is_refused_as_unsupported_format_without_reading(store, vocab, tmp_path, monkeypatch):
    (tmp_path / "old.doc").write_bytes(b"\xd0\xcf\x11\xe0 invented")

    def refuse(path, mode):
        raise AssertionError("must not be opened")

    monkeypatch.setattr(ingest, "_open", refuse)
    assert one(run(store, vocab, tmp_path, [ref(1, "old.doc")])).outcome == "unsupported_format"
    assert store.list_documents(ZONE) == []


def test_extension_case_is_ignored(store, vocab, tmp_path):
    (tmp_path / "A.PDF").write_bytes(make_pdf([PAGE_A]))
    (tmp_path / "B.JpEg").write_bytes(JPEG)
    report = run(store, vocab, tmp_path, [ref(1, "A.PDF"), ref(2, "B.JpEg")])
    assert [d.outcome for d in report.documents] == ["read", "read"]


def test_jpg_goes_to_ocr_and_is_unread_without_engine(store, vocab, tmp_path):
    (tmp_path / "scan.jpg").write_bytes(JPEG)
    ocr = NoOcr()
    outcome = one(run(store, vocab, tmp_path, [ref(1, "scan.jpg")], ocr=ocr))
    assert ocr.calls == [("image/jpeg", 1)]
    assert (outcome.outcome, outcome.pages, outcome.unread_pages, outcome.rows_proposed) == ("read", 1, 1, 0)
    page = store.pages(store.current_document(1).id)[0]
    assert (page.source, page.text) == ("unread", "")


def test_jpg_with_fake_engine_is_ocr_and_proposes(store, vocab, tmp_path):
    (tmp_path / "scan.jpeg").write_bytes(JPEG)
    outcome = one(run(store, vocab, tmp_path, [ref(1, "scan.jpeg")], ocr=FakeOcr(PAGE_OCR)))
    assert (outcome.pages, outcome.ocr_pages, outcome.unread_pages, outcome.rows_proposed) == (1, 1, 0, 2)
    assert store.pages(store.current_document(1).id)[0].source == "ocr"
    assert {r.activity_id for r in store.list_rows(ZONE)} == {"chemical", "textile_clothing"}


def test_page_with_19_chars_goes_to_ocr_20_does_not(store, vocab, tmp_path):
    nineteen, twenty = "a" * 9 + " " + "b" * 10, "a" * 10 + " " + "b" * 10  # spaces are not counted
    assert len(nineteen.replace(" ", "")) == 19 and len(twenty.replace(" ", "")) == 20
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([nineteen, twenty]))
    ocr = NoOcr()
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], ocr=ocr))
    assert ocr.calls == [("application/pdf", 1)]
    assert [p.source for p in store.pages(store.current_document(1).id)] == ["unread", "text_layer"]
    assert outcome.unread_pages == 1


def test_scanned_page_without_engine_is_unread(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A, None]))
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")]))
    pages = store.pages(store.current_document(1).id)
    assert [(p.source, p.text == "") for p in pages] == [("text_layer", False), ("unread", True)]
    assert (outcome.pages, outcome.unread_pages, outcome.ocr_pages) == (2, 1, 0)


def test_scanned_page_with_fake_engine_is_ocr_and_proposes(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([None]))
    ocr = FakeOcr(PAGE_B)
    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], ocr=ocr))
    assert ocr.calls == [("application/pdf", 1)]
    assert (outcome.ocr_pages, outcome.rows_proposed) == (1, 1)
    assert store.pages(store.current_document(1).id)[0].source == "ocr"
    assert store.list_rows(ZONE)[0].activity_id == "logistics_storage"


def test_ocr_failure_is_extract_failed_and_leaks_nothing(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([None]))

    class Broken:
        def read_page(self, content, media_type, page_number):
            raise ValueError("SECRET document text")

    outcome = one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], ocr=Broken()))
    assert outcome.outcome == "extract_failed" and store.list_documents(ZONE) == []


def test_corrupt_pdf_is_extract_failed(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(b"%PDF-1.4\nnot really a pdf")
    assert one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")])).outcome == "extract_failed"


def test_page_limit_maps_to_too_large(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A, PAGE_B]))
    cfg = settings(tmp_path, max_pdf_pages=1)
    assert one(run(store, vocab, tmp_path, [ref(1, "cahier.pdf")], cfg=cfg)).outcome == "too_large"


def test_documents_dir_unset_is_refused(store, vocab, tmp_path):
    cfg = DalilaActivitiesSettings(documents_dir=None)
    with pytest.raises(ExtractionRefused) as refused:
        extract_zone(store, FakeDirectory([ref(1, "x.pdf")]), vocab, NoOcr(), cfg, ZONE)
    assert refused.value.reason == "documents_dir_unset"


def test_documents_dir_from_settings_is_used(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    report = extract_zone(store, FakeDirectory([ref(1, "cahier.pdf")]), vocab, NoOcr(), settings(tmp_path), ZONE)
    assert one(report).outcome == "read"


def test_empty_type_list_requires_a_document_id(store, vocab, tmp_path):
    empty = vocab.model_copy(update={"specification_doc_types": []})
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    refs = [ref(1, "cahier.pdf", doc_type="plan_lotissement")]
    with pytest.raises(ExtractionRefused) as refused:
        run(store, empty, tmp_path, refs)
    assert refused.value.reason == "no_specification_types"
    assert one(run(store, empty, tmp_path, refs, document_id=1)).outcome == "read"


def test_type_match_ignores_case_and_accents(store, vocab, tmp_path):
    accented = vocab.model_copy(update={"specification_doc_types": ["Cahier_Chargés"]})
    (tmp_path / "a.pdf").write_bytes(make_pdf([PAGE_A]))
    (tmp_path / "b.pdf").write_bytes(make_pdf([PAGE_B]))
    refs = [ref(1, "a.pdf", doc_type=" CAHIER_CHARGES "), ref(2, "b.pdf", doc_type="plan_lotissement")]
    report = run(store, accented, tmp_path, refs)
    assert [d.zone_document_id for d in report.documents] == [1]


def test_only_specification_types_are_read_unless_a_document_id_names_one(store, vocab, tmp_path):
    (tmp_path / "a.pdf").write_bytes(make_pdf([PAGE_A]))
    (tmp_path / "plan.pdf").write_bytes(make_pdf([PAGE_B]))
    refs = [ref(1, "a.pdf"), ref(2, "plan.pdf", doc_type="plan_lotissement")]
    assert [d.zone_document_id for d in run(store, vocab, tmp_path, refs).documents] == [1]
    assert [d.zone_document_id for d in run(store, vocab, tmp_path, refs, document_id=2).documents] == [2]


def test_unknown_zone_and_unknown_document(store, vocab, tmp_path):
    with pytest.raises(ZoneNotFound):
        run(store, vocab, tmp_path, [], zone=555)
    with pytest.raises(DocumentNotFound):
        run(store, vocab, tmp_path, [ref(1, "a.pdf")], document_id=99)
    other_zone = [ref(7, "a.pdf", zone=902)]
    with pytest.raises(DocumentNotFound):
        extract_zone(store, FakeDirectory(other_zone, zones=(901, 902)), vocab, NoOcr(), settings(tmp_path), 901,
                     documents_dir=tmp_path, document_id=7)


def test_outcomes_hold_no_page_text(store, vocab, tmp_path):
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    report = run(store, vocab, tmp_path, [ref(1, "cahier.pdf")])
    assert "industries" not in report.model_dump_json()


def confirm_now(store, vocab):
    fingerprint_of = review.current_fingerprint_for(vocab)
    fp = fingerprint_of(store.list_rows(ZONE), store.list_documents(ZONE))
    attempt = store.begin_confirmation(ZONE, fp, fingerprint_of, vocab.fingerprint, vocab.status,
                                       Actor(id="reviewer", name="Reviewer One"), False, 0, 0, "n")
    result, active = store.activate_confirmation(attempt.id, fingerprint_of)
    assert result == "activated"
    return active


def test_rereading_the_current_version_keeps_a_confirmation_fresh(store, vocab, tmp_path):
    refs = [ref(1, "cahier.pdf")]
    (tmp_path / "cahier.pdf").write_bytes(make_pdf([PAGE_A]))
    run(store, vocab, tmp_path, refs)
    confirmation = confirm_now(store, vocab)
    read_at = store.current_document(1).last_read_at
    assert one(run(store, vocab, tmp_path, refs)).outcome == "already_read"
    assert store.current_document(1).last_read_at == read_at
    assert checks.staleness(store, vocab, confirmation) is None
    answer = checks.check_activity(store, vocab, ZONE, "textile")
    assert answer.answer != "not_confirmed" and answer.citations


def test_restoring_an_older_version_after_confirmation_makes_it_stale(store, vocab, tmp_path):
    refs = [ref(1, "cahier.pdf")]
    path = tmp_path / "cahier.pdf"
    path.write_bytes(make_pdf([PAGE_A]))
    run(store, vocab, tmp_path, refs)
    path.write_bytes(make_pdf(["Ce texte decrit seulement la parcelle et son acces par la route."]))
    run(store, vocab, tmp_path, refs)
    actor = Actor(id="reviewer", name="Reviewer One")
    for row in store.list_rows(ZONE):
        review.reject_row(store, row.id, row.version, actor)
    confirmation = confirm_now(store, vocab)
    assert checks.staleness(store, vocab, confirmation) is None
    path.write_bytes(make_pdf([PAGE_A]))
    assert one(run(store, vocab, tmp_path, refs)).outcome == "restored"
    assert checks.staleness(store, vocab, confirmation) == "document_changed"


def test_reading_a_new_version_after_confirmation_makes_it_stale(store, vocab, tmp_path):
    refs = [ref(1, "cahier.pdf")]
    path = tmp_path / "cahier.pdf"
    path.write_bytes(make_pdf([PAGE_A]))
    run(store, vocab, tmp_path, refs)
    confirmation = confirm_now(store, vocab)
    path.write_bytes(make_pdf([PAGE_B]))
    assert one(run(store, vocab, tmp_path, refs)).outcome == "read"
    assert checks.staleness(store, vocab, confirmation) == "document_changed"
    assert checks.check_activity(store, vocab, ZONE, "textile").answer == "not_confirmed"
