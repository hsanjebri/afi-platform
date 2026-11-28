import logging
import os
import sys
import time
from pathlib import Path

import pytest

from modules.dalila_activities import extract_pdf as ep
from modules.dalila_activities.extract_pdf import PdfExtractFailed, PdfPages, extract_pdf
from modules.dalila_activities.tests.pdf_factory import flate_bomb_pdf, make_encrypted_pdf, make_pdf

LIMITS = dict(timeout_s=30, max_pages=300, max_text_chars=1_000_000, memory_mb=1024)
MODULE_DIR = Path(ep.__file__).parent


def run(body: bytes, **over) -> PdfPages:
    return extract_pdf(body, **{**LIMITS, **over})


def failure(body: bytes, **over) -> str:
    with pytest.raises(PdfExtractFailed) as info:
        run(body, **over)
    assert str(info.value) == info.value.reason
    return info.value.reason


GOOD = make_pdf(["Zone industrielle : activités autorisées."])


def test_text_pages_come_back_one_string_per_page():
    result = run(make_pdf(["Première page : activités autorisées, à l'étranger.", "Deuxième page\nsur deux lignes"]))
    assert isinstance(result, PdfPages)
    assert len(result.pages) == 2
    assert "Première page : activités autorisées, à l'étranger." in result.pages[0]
    assert "Deuxième page" in result.pages[1] and "sur deux lignes" in result.pages[1]
    assert "Deuxième" not in result.pages[0]


def test_pages_keep_their_order():
    texts = [f"Page numero {n} du cahier" for n in range(5)]
    result = run(make_pdf(texts))
    assert [t.strip() for t in result.pages] == texts


def test_blank_page_comes_back_empty():
    result = run(make_pdf(["Texte de la première page ici.", None, "Texte de la troisième page ici."]))
    assert len(result.pages) == 3
    assert result.pages[1].strip() == ""
    assert "première" in result.pages[0] and "troisième" in result.pages[2]


def test_page_count_at_limit_is_read():
    pdf = make_pdf(["Page text that is long enough."] * 3)
    assert len(run(pdf, max_pages=3).pages) == 3


def test_one_page_over_the_limit_is_too_large():
    pdf = make_pdf(["Page text that is long enough."] * 3)
    assert failure(pdf, max_pages=2) == "too_large"


def test_text_at_the_character_limit_is_read():
    pdf = make_pdf(["a" * 100])
    assert len(run(pdf, max_text_chars=100).pages) == 1


def test_text_over_the_character_limit_is_too_large():
    pdf = make_pdf(["a" * 100])
    assert failure(pdf, max_text_chars=99) == "too_large"


def test_character_limit_is_a_running_total_over_pages():
    pdf = make_pdf(["a" * 60, "b" * 60])
    assert len(run(pdf, max_text_chars=120).pages) == 2
    assert failure(pdf, max_text_chars=119) == "too_large"


@pytest.mark.parametrize("password", ["x", ""], ids=["password", "empty_password"])
def test_encrypted_pdf_is_refused(password):
    assert failure(make_encrypted_pdf("Texte secret du cahier.", password)) == "encrypted"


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
def test_garbage_bytes_fail_without_text_in_the_error(body):
    with pytest.raises(PdfExtractFailed) as info:
        run(body)
    assert info.value.reason in {"extract_failed", "too_large", "encrypted", "extract_timeout"}
    assert str(info.value) == info.value.reason
    assert info.value.args == (info.value.reason,)


def test_bomb_never_raises_in_the_parent():
    pdf = flate_bomb_pdf(300)  # a few hundred KB that inflates to 300 MiB
    assert len(pdf) < 5_000_000
    assert failure(pdf, memory_mb=512, timeout_s=60) in {"extract_failed", "too_large", "extract_timeout"}


def _pid_gone(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


def test_timeout_is_reported(tmp_path: Path):
    pidfile = tmp_path / "pid"
    script = f"import os,time; open({str(pidfile)!r},'w').write(str(os.getpid())); time.sleep(30)"
    started = time.monotonic()
    assert failure(GOOD, timeout_s=0.5, command=[sys.executable, "-c", script]) == "extract_timeout"
    assert time.monotonic() - started < 2
    assert _pid_gone(int(pidfile.read_text()))  # killed and reaped: no process left behind


def test_memory_cap_fails_closed():
    assert failure(GOOD, memory_mb=1) == "extract_failed"


def test_memory_limit_is_applied_in_the_child():
    bomb = flate_bomb_pdf(70)  # inflates to 70 MiB: fits in 2 GiB, not in 160 MiB
    assert len(run(bomb, memory_mb=2048).pages) == 1
    assert failure(bomb, memory_mb=160) == "extract_failed"


def test_child_failures_are_extract_failed():
    assert failure(GOOD, command=[sys.executable, "-c", "import sys; sys.exit(3)"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('not json')"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('{\"ok\": true}')"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('{\"ok\": true, \"pages\": [1]}')"]) == "extract_failed"
    assert failure(GOOD, command=[sys.executable, "-c", "print('{\"ok\": false, \"reason\": \"oops\"}')"]) == "extract_failed"
    assert failure(GOOD, command=["/nonexistent/binary"]) == "extract_failed"


def test_child_reasons_too_large_and_encrypted_pass_through():
    for reason in ("too_large", "encrypted"):
        script = f"print('{{\"ok\": false, \"reason\": \"{reason}\"}}')"
        assert failure(GOOD, command=[sys.executable, "-c", script]) == reason


def test_nothing_in_the_pdf_is_executed_or_followed():
    objects = {
        100: b"<< /S /JavaScript /JS (app.alert\\(planted-js-zq5\\)) >>",
        101: b"<< /Type /EmbeddedFile /Length 24 >>\nstream\nplanted-embedded-zq6 data\nendstream",
        102: b"<< /Type /Filespec /F (a.txt) /EF << /F 101 0 R >> >>",
        103: b"<< /Type /Annot /Subtype /Link /Rect [0 0 10 10] /A << /S /URI /URI (http://planted-host-zq7.invalid/x) >> >>",
    }
    pdf = make_pdf(["Visible text that is long enough to count."], content_objects=objects)
    pdf = pdf.replace(
        b"/Type /Catalog",
        b"/Type /Catalog /OpenAction 100 0 R /Names << /EmbeddedFiles << /Names [(a.txt) 102 0 R] >> >>",
    )
    text = "".join(run(pdf).pages)
    assert "Visible text" in text
    for marker in ("planted-js-zq5", "planted-embedded-zq6", "planted-host-zq7"):
        assert marker not in text


def test_child_and_parent_have_no_multiprocessing_network_or_execution():
    child = (MODULE_DIR / "pdf_child.py").read_text()
    for banned in ("multiprocessing", "socket", "urllib", "requests", "http.client", "subprocess", "os.system",
                   "eval(", "exec("):
        assert banned not in child


def test_no_multiprocessing_import():
    import ast

    for name in ("extract_pdf.py", "pdf_child.py"):
        tree = ast.parse((MODULE_DIR / name).read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not any(n.split(".")[0] == "multiprocessing" for n in names), name


MARKER = "leakmarker-zq8-do-not-log"


def test_nothing_from_the_pdf_reaches_logs_stdout_or_errors(caplog, capfd):
    caplog.set_level(logging.DEBUG)
    good = make_pdf([f"{MARKER} page text long enough"])
    assert MARKER in run(good).pages[0]
    noisy = f"import sys; sys.stderr.write({MARKER!r}); print({MARKER!r}); sys.exit(1)"
    junk = f"import sys; sys.stderr.write({MARKER!r}); print({MARKER!r})"
    messages = []
    for command in ([sys.executable, "-c", noisy], [sys.executable, "-c", junk]):
        with pytest.raises(PdfExtractFailed) as info:
            run(good, command=command)
        exc = info.value
        messages.append(str(exc) + repr(exc) + str(exc.__cause__) + str(exc.__context__))
    try:
        run(make_pdf([f"{MARKER} text"])[:-60])
    except PdfExtractFailed as exc:
        messages.append(str(exc) + repr(exc) + str(exc.__cause__) + str(exc.__context__))
    out, err = capfd.readouterr()
    assert MARKER not in out + err
    assert not any(MARKER in m for m in messages)
    assert not caplog.records
