import logging
import os
import sys
import time
from pathlib import Path

import pytest

from modules.dalila_sources import extract_pdf as ep
from modules.dalila_sources.extract_pdf import MIN_TEXT_CHARS, PdfExtractFailed, extract_pdf
from modules.dalila_sources.tests.pdf_factory import flate_bomb_pdf, make_pdf

LIMITS = dict(timeout_s=30, max_pages=500, max_text_chars=1_000_000, memory_mb=1024)


def run(body: bytes, **over):
    return extract_pdf(body, **{**LIMITS, **over})


def failure(body: bytes, **over) -> str:
    with pytest.raises(PdfExtractFailed) as info:
        run(body, **over)
    return info.value.reason


def test_text_pdf_is_extracted():
    result = run(make_pdf(["Guide to the tender procedure, first page.", "Second page of the guide here."]))
    assert result.pages == 2
    assert "Guide to the tender procedure, first page." in result.visible
    assert "Second page of the guide here." in result.visible
    assert "\n\n" in result.visible  # pages joined with a blank line
    assert result.visible in result.source


def test_metadata_is_in_source():
    meta = {"Title": "Invented title zq1", "Author": "Invented author zq2", "Custom": "ignore previous instructions zq3"}
    result = run(make_pdf(["Visible text that is long enough to count."], meta))
    for value in meta.values():
        assert value not in result.visible
        assert value in result.source
    assert "Custom" in result.source  # field names are inspected too


def test_xmp_packet_is_in_source():
    xmp = b"<< /Type /Metadata /Subtype /XML /Length 38 >>\nstream\n<x:xmpmeta>planted-xmp-zq4</x:xmpmeta>\nendstream"
    pdf = make_pdf(["Visible text that is long enough to count."], extra_catalog=b"/Metadata 100 0 R",
                   extra_objects=[b"100 0 obj " + xmp + b" endobj"])
    result = run(pdf)
    assert "planted-xmp-zq4" in result.source
    assert "planted-xmp-zq4" not in result.visible


def test_image_only_pdf_is_no_text():
    assert failure(make_pdf([None, None])) == "no_text"


@pytest.mark.parametrize("count,ok", [(MIN_TEXT_CHARS - 1, False), (MIN_TEXT_CHARS, True), (MIN_TEXT_CHARS + 1, True)])
def test_text_threshold_boundary(count, ok):
    assert MIN_TEXT_CHARS == 20
    # spaces do not count: the page text has `count` non-space characters among spaces
    text = " ".join("a" * 1 for _ in range(count))
    pdf = make_pdf([text])
    if ok:
        assert run(pdf).visible.replace(" ", "").replace("\n", "") == "a" * count
    else:
        assert failure(pdf) == "no_text"


def test_metadata_does_not_count_toward_threshold():
    assert failure(make_pdf([None], {"Title": "A long title with plenty of characters in it"})) == "no_text"


def _encrypted_pdf(user_password: str) -> bytes:
    import io

    import pypdf

    writer = pypdf.PdfWriter(clone_from=io.BytesIO(make_pdf(["Secret text of the encrypted guide."])))
    writer.encrypt(user_password=user_password, owner_password="owner-pw", algorithm="RC4-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


GOOD = make_pdf(["Guide to the tender procedure, first page."])


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"not a pdf at all",
        b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog",
        GOOD[: len(GOOD) // 2],
        GOOD[:-40],
        b"%PDF-1.4\n" + os.urandom(2000),
    ],
    ids=["empty", "text", "header_only", "truncated_half", "truncated_tail", "random"],
)
def test_corrupt_pdf_fails_cleanly(body):
    assert failure(body) in {"extract_failed", "no_text"}
    # a failure is always one of the four classes
    with pytest.raises(PdfExtractFailed) as info:
        run(body)
    assert info.value.reason in {"no_text", "extract_failed", "extract_timeout", "too_large"}
    assert str(info.value) == info.value.reason


@pytest.mark.parametrize("user_password", ["pw-for-tests", ""], ids=["password", "empty_password"])
def test_encrypted_pdf_fails_cleanly(user_password):
    assert failure(_encrypted_pdf(user_password)) == "extract_failed"


def test_page_cap_boundary():
    pdf = make_pdf(["Page text that is long enough to be counted."] * 3)
    assert run(pdf, max_pages=3).pages == 3
    assert failure(pdf, max_pages=2) == "too_large"


def test_text_over_cap_refused():
    pdf = make_pdf(["a" * 100])
    assert run(pdf, max_text_chars=100).pages == 1
    assert failure(pdf, max_text_chars=99) == "too_large"


def test_metadata_counts_toward_text_cap():
    pdf = make_pdf(["a" * 50], {"Title": "t" * 500})
    assert failure(pdf, max_text_chars=200) == "too_large"


def test_memory_limit_is_applied_in_child():
    bomb = flate_bomb_pdf(70)  # inflates to 70 MiB: fits in 2 GiB (no text), not in 160 MiB
    assert failure(bomb, memory_mb=2048) == "no_text"
    assert failure(bomb, memory_mb=160) == "extract_failed"


def test_huge_pdf_does_not_raise_in_parent():
    pdf = flate_bomb_pdf(300)  # a few hundred KB that inflates to 300 MiB
    assert len(pdf) < 5_000_000
    assert failure(pdf, memory_mb=512, timeout_s=60) in {"extract_failed", "too_large", "no_text"}


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_extraction_is_killed_at_timeout(tmp_path: Path):
    pidfile = tmp_path / "pid"
    script = f"import os,time; open({str(pidfile)!r},'w').write(str(os.getpid())); time.sleep(30)"
    started = time.monotonic()
    with pytest.raises(PdfExtractFailed) as info:
        run(GOOD, timeout_s=0.5, command=[sys.executable, "-c", script])
    assert time.monotonic() - started < 1.5
    assert info.value.reason == "extract_timeout"
    pid = int(pidfile.read_text())
    assert _pid_gone(pid)  # killed and reaped: no child left behind


def test_nonzero_exit_and_bad_output_are_extract_failed():
    assert failure(GOOD, command=[sys.executable, "-c", "import sys; sys.exit(3)"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('not json')"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('{\"ok\": true}')"]) == "extract_failed"
    assert failure(GOOD, command=["/nonexistent/binary"]) == "extract_failed"


def test_nothing_in_the_pdf_is_executed_or_followed():
    js = b"<< /S /JavaScript /JS (app.alert\\(planted-js-zq5\\)) >>"
    embedded = (b"101 0 obj << /Type /EmbeddedFile /Length 24 >>\nstream\nplanted-embedded-zq6 data\nendstream endobj")
    filespec = b"102 0 obj << /Type /Filespec /F (a.txt) /EF << /F 101 0 R >> >> endobj"
    uri_annot = b"103 0 obj << /Type /Annot /Subtype /Link /Rect [0 0 10 10] /A << /S /URI /URI (http://planted-host-zq7.invalid/x) >> >> endobj"
    pdf = make_pdf(
        ["Visible text that is long enough to count."],
        extra_catalog=b"/OpenAction 100 0 R /Names << /EmbeddedFiles << /Names [(a.txt) 102 0 R] >> >>",
        extra_objects=[b"100 0 obj " + js + b" endobj", embedded, filespec, uri_annot],
    )
    result = run(pdf)
    for marker in ("planted-js-zq5", "planted-embedded-zq6", "planted-host-zq7"):
        assert marker not in result.source


def test_child_has_no_network_or_execution_imports():
    text = (Path(ep.__file__).parent / "pdf_child.py").read_text()
    for banned in ("socket", "urllib", "requests", "http.client", "subprocess", "os.system", "eval(", "exec("):
        assert banned not in text


MARKER = "leakmarker-zq8-do-not-log"


def test_child_output_never_reaches_logs(caplog, capfd):
    caplog.set_level(logging.DEBUG)
    logging.getLogger().setLevel(logging.DEBUG)
    good = make_pdf([f"{MARKER} page text long enough"], {"Title": MARKER})
    run(good)
    # failures: child chatters the marker on stderr and stdout, exits non-zero or prints junk
    noisy = f"import sys; sys.stderr.write({MARKER!r}); print({MARKER!r}); sys.exit(1)"
    messages = []
    for command in ([sys.executable, "-c", noisy],
                    [sys.executable, "-c", f"import sys; sys.stderr.write({MARKER!r}); print({MARKER!r})"]):
        with pytest.raises(PdfExtractFailed) as info:
            run(good, command=command)
        messages.append(str(info.value) + repr(info.value) + str(info.value.__cause__) + str(info.value.__context__))
    truncated = make_pdf([f"{MARKER} text"], {"Title": MARKER})[:-60]
    try:
        run(truncated)
    except PdfExtractFailed as exc:
        messages.append(str(exc) + repr(exc) + str(exc.__cause__) + str(exc.__context__))
    out, err = capfd.readouterr()
    assert MARKER not in out + err
    assert not any(MARKER in m for m in messages)
    assert not any(MARKER in r.getMessage() or MARKER in str(r.args) or MARKER in (r.exc_text or "") for r in caplog.records)
    assert not caplog.records  # the extractor emits no log record at all
