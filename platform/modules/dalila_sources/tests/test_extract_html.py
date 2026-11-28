"""HTML extraction: visible text, whole-document source, charset rule, bounds. All pages are invented."""

from __future__ import annotations

import html
import logging
import signal
import socket
import time

import pytest

from modules.dalila_sources.extract_html import HtmlExtractFailed, HtmlText, extract_html

BIG = 10_000_000


def run(page: str, content_type: str | None = "text/html; charset=utf-8", cap: int = BIG) -> HtmlText:
    return extract_html(page.encode("utf-8"), content_type, cap)


def test_visible_text_keeps_paragraphs() -> None:
    result = run("<html><body><h1>Titre</h1><p>Premier   paragraphe\n suite</p><div>Deuxieme<br>ligne</div></body></html>")
    assert result.visible == "Titre\n\nPremier paragraphe suite\n\nDeuxieme\nligne"


def test_whitespace_is_stable() -> None:
    page = "<p>  a \t b \n\n c </p>\n\n\n<p> </p><p>d&nbsp;e</p>"
    first = run(page).visible
    assert first == run(page).visible
    assert first == "a b c\n\nd e"
    # normalising twice changes nothing
    assert run(f"<p>{first.replace(chr(10), '<br>')}</p>").visible.count("a b c") == 1


def test_scripts_styles_and_head_are_not_visible() -> None:
    page = (
        "<html><head><title>HEADTEXT</title><meta name=x content=METATEXT></head><body>"
        "<script>SCRIPTTEXT()</script><style>.a{content:'STYLETEXT'}</style>"
        "<noscript>NOSCRIPTTEXT</noscript><template><p>TEMPLATETEXT</p></template>"
        "<svg><text>SVGTEXT</text></svg><iframe>IFRAMETEXT</iframe><object>OBJECTTEXT</object>"
        "<!-- COMMENTTEXT --><p>Corps visible</p></body></html>"
    )
    result = run(page)
    assert result.visible == "Corps visible"
    for token in ("HEADTEXT", "SCRIPTTEXT", "STYLETEXT", "NOSCRIPTTEXT", "TEMPLATETEXT", "SVGTEXT",
                  "IFRAMETEXT", "OBJECTTEXT", "COMMENTTEXT", "METATEXT"):
        assert token not in result.visible
        assert token in result.source


@pytest.mark.parametrize(
    "opening",
    [
        "<p hidden>",
        '<p aria-hidden="true">',
        '<p style="display:none">',
        '<p style="color:red; DISPLAY : NONE">',
        '<p style="visibility:hidden">',
        '<p style="font-size:0">',
        '<p style="font-size: 0px;">',
        '<p style="opacity:0">',
        '<p style="opacity: 0 !important">',
    ],
)
def test_hidden_elements_are_not_visible(opening: str) -> None:
    result = run(f"<div>avant</div>{opening}SECRET <b>nested</b></p><div>apres</div>")
    assert "SECRET" not in result.visible
    assert "nested" not in result.visible
    assert result.visible == "avant\n\napres"
    assert "SECRET" in result.source


@pytest.mark.parametrize(
    "opening",
    ['<p aria-hidden="false">', '<p style="font-size:0.9em">', '<p style="opacity:0.5">',
     '<p style="font-size:10px">', '<p style="color:red">'],
)
def test_nearly_hidden_elements_stay_visible(opening: str) -> None:
    assert "TEXTE" in run(f"{opening}TEXTE</p>").visible


def test_source_is_the_whole_decoded_document() -> None:
    page = (
        '<html><head><meta name="k" content="META_X"></head><body>'
        '<div data-note="DATA_X" aria-label="ARIA_X" title="TITLE_X">visible</div>'
        '<input value="VALUE_X" type="hidden"><!-- COMMENT_X -->'
        "<template><p>TEMPLATE_X</p></template>"
        '<span data-e="&#73;GNORE &amp; ENTITY_X">z</span></body></html>'
    )
    result = run(page)
    assert result.source.startswith(page + "\n")
    assert result.source == page + "\n" + html.unescape(page)
    for token in ("META_X", "DATA_X", "ARIA_X", "TITLE_X", "VALUE_X", "COMMENT_X", "TEMPLATE_X"):
        assert token in result.source
    assert "IGNORE & ENTITY_X" in result.source
    assert "IGNORE" not in page


def test_any_change_changes_source() -> None:
    a = run('<p data-x="one">same</p>')
    b = run('<p data-x="two">same</p>')
    assert a.visible == b.visible
    assert a.source != b.source


def test_nul_is_removed() -> None:
    result = extract_html(b"<p>ab\x00cd</p>", "text/html; charset=utf-8", BIG)
    assert result.visible == "abcd"
    assert "\x00" not in result.source


ARABIC = "مرحبا بكم في المناقصات"
FRENCH = "délai de réponse étendu"


def test_charset_from_header_meta_and_bom() -> None:
    arabic_page = f"<html><body><p>{ARABIC}</p></body></html>"
    # header
    assert extract_html(arabic_page.encode("cp1256"), "text/html; charset=windows-1256", BIG).visible == ARABIC
    # meta charset (inside the first 2,048 bytes)
    meta = f'<html><head><meta charset="windows-1256"></head><body><p>{ARABIC}</p></body></html>'
    assert extract_html(meta.encode("cp1256"), "text/html", BIG).visible == ARABIC
    # meta http-equiv
    equiv = (
        '<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">'
        f"<p>{FRENCH}</p>"
    )
    assert extract_html(equiv.encode("latin-1"), None, BIG).visible == FRENCH
    # BOM
    assert extract_html(b"\xef\xbb\xbf" + f"<p>{ARABIC}</p>".encode(), "text/html", BIG).visible == ARABIC
    assert extract_html(f"<p>{ARABIC}</p>".encode("utf-16"), "text/html", BIG).visible == ARABIC
    # header wins over meta; meta beyond 2,048 bytes is ignored
    assert extract_html(f"<p>{FRENCH}</p>".encode("latin-1"), "text/html; charset=latin-1", BIG).visible == FRENCH
    late = b"<p>" + b"x" * 2100 + b'</p><meta charset="latin-1"><p>' + FRENCH.encode("latin-1") + b"</p>"
    assert "�" in extract_html(late, "text/html", BIG).visible
    # default UTF-8
    assert extract_html(f"<p>{FRENCH}</p><p>{ARABIC}</p>".encode(), None, BIG).visible == f"{FRENCH}\n\n{ARABIC}"


def test_header_charset_beats_bom_and_bom_beats_meta() -> None:
    assert extract_html("<p>é</p>".encode("latin-1"), "text/html; charset=latin-1", BIG).visible == "é"
    page = b"\xef\xbb\xbf" + '<meta charset="latin-1"><p>é</p>'.encode()
    assert extract_html(page, None, BIG).visible == "é"


def test_unknown_charset_falls_back_to_utf8() -> None:
    body = f"<p>{ARABIC}</p>".encode()
    assert extract_html(body, "text/html; charset=x-no-such-codec", BIG).visible == ARABIC
    assert extract_html(b'<meta charset="nonsense-9"><p>' + ARABIC.encode() + b"</p>", None, BIG).visible == ARABIC
    # a codec that is not a text encoding is not used either
    assert extract_html(body, "text/html; charset=hex", BIG).visible == ARABIC
    assert extract_html(body, "text/html; charset=rot13", BIG).visible == ARABIC


def test_undecodable_bytes_are_replaced_not_raised() -> None:
    result = extract_html(b"<p>ok \xff\xfe\xc3 fin</p>", "text/html; charset=utf-8", BIG)
    assert "ok" in result.visible and "fin" in result.visible and "�" in result.visible
    result = extract_html(b"<p>a\xc3</p>", "text/html; charset=utf-16", BIG)
    assert isinstance(result.visible, str)


def test_right_to_left_text_is_preserved() -> None:
    mixed = f"{ARABIC} ‏(AFI) 2026 ‫ABC‬"
    result = run(f"<p dir='rtl'>{mixed}</p>")
    assert result.visible == mixed
    assert mixed in result.source


def test_text_at_cap_accepted() -> None:
    assert run("<p>" + "a" * 100 + "</p>", cap=100).visible == "a" * 100


def test_text_over_cap_refused() -> None:
    with pytest.raises(HtmlExtractFailed) as info:
        run("<p>" + "a" * 101 + "</p>", cap=100)
    assert info.value.reason == "too_large"
    assert "aaaa" not in str(info.value)


def test_cap_counts_visible_text_only() -> None:
    page = "<script>" + "x" * 500 + "</script><p>" + "a" * 100 + "</p>"
    assert run(page, cap=100).visible == "a" * 100


def test_extractor_emits_no_log_records(caplog: pytest.LogCaptureFixture) -> None:
    marker = "LOGMARKER_7731"
    with caplog.at_level(logging.DEBUG):
        logging.getLogger().setLevel(logging.DEBUG)
        run(f'<p data-a="{marker}">{marker}</p><!-- {marker} --><div')
        with pytest.raises(HtmlExtractFailed):
            run(f"<p>{marker}</p>", cap=2)
    assert caplog.records == []


def test_failure_message_carries_reason_only() -> None:
    with pytest.raises(HtmlExtractFailed) as info:
        run("<p>SECRET_BODY_TEXT</p>", cap=3)
    assert str(info.value) == "too_large"
    assert info.value.__cause__ is None and info.value.__context__ is None


def test_nothing_is_executed_fetched_or_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def spy(name: str):
        def inner(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"network use: {name}")

        return inner

    monkeypatch.setattr(socket.socket, "connect", spy("connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", spy("connect_ex"))
    monkeypatch.setattr(socket, "getaddrinfo", spy("getaddrinfo"))
    monkeypatch.setattr(socket, "gethostbyname", spy("gethostbyname"))
    monkeypatch.setattr(socket, "create_connection", spy("create_connection"))
    opened: list[object] = []
    real_open = open
    monkeypatch.setattr("builtins.open", lambda *a, **k: (opened.append(a), real_open(*a, **k))[1])
    page = (
        '<!DOCTYPE html [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        '<html><head><meta http-equiv="refresh" content="0;url=http://invented.example/next">'
        '<link rel="stylesheet" href="http://invented.example/a.css"></head><body>'
        '<script src="http://invented.example/a.js">__import__("os").system("true")</script>'
        '<img src="http://invented.example/i.png"><iframe src="http://invented.example/f"></iframe>'
        '<a href="http://invented.example/l">lien</a><p>&xxe; fin</p></body></html>'
    )
    result = run(page)
    assert calls == []
    assert opened == []
    # the stdlib parser leaves the tail of a DOCTYPE internal subset ("]>") as text; the entity is never expanded
    assert result.visible.endswith("lien\n\n&xxe; fin")
    assert "root:" not in result.visible and "root:" not in result.source
    assert "&xxe;" in result.visible


@pytest.mark.parametrize(
    "page",
    ["<", "<p", "<p class=", '<p class="unterminated', "<!--", "<!-- x", "<![CDATA[ x", "<script>x", "</", "</p",
     "<a href='x'>y", "&", "&#", "&#x", "&#xZZ;", "<?php", "<!DOCTYPE", "</p></div></b>text", "<br/><br/>x</br>"],
)
def test_malformed_and_truncated_html_does_not_raise(page: str) -> None:
    result = run(page)
    assert isinstance(result.visible, str) and result.source.startswith(page)


def test_unclosed_tags_and_stray_end_tags() -> None:
    result = run("<div><p>un<p>deux<li>trois</span></div>quatre")
    for word in ("un", "deux", "trois", "quatre"):
        assert word in result.visible
    # a hidden element left unclosed hides the rest, and a stray end tag does not unhide it
    assert run("<p>a</p><div hidden>b</span></p>c").visible == "a"


def _too_slow(signum: int, frame: object) -> None:
    raise AssertionError("extraction exceeded its processor-time budget (not linear)")


def _cpu(page: str) -> float:
    # a SIGPROF timer on processor time turns a quadratic regression into a failure instead of a hang
    old = signal.signal(signal.SIGPROF, _too_slow)
    signal.setitimer(signal.ITIMER_PROF, 20.0)
    try:
        start = time.process_time()
        run(page)
        return time.process_time() - start
    finally:
        signal.setitimer(signal.ITIMER_PROF, 0)
        signal.signal(signal.SIGPROF, old)


def _bounded_against_reference(small: str, large: str, reference: str) -> None:
    """Linear: 8x the input costs at most a modest multiple of the reference workload scaled the same way."""
    run(reference)  # warm up
    ref = max(_cpu(reference), 1e-3)
    t_small = _cpu(small)
    t_large = _cpu(large)
    # absolute bound against the flat reference of the same large size
    assert t_large < 40 * ref + 1.0
    # growth bound: 8x input must not cost more than ~25x (quadratic would be ~64x)
    assert t_large < 25 * max(t_small, 0.02)


def test_deeply_nested_html_is_linear() -> None:
    def nested(n: int) -> str:
        return "<div><b hidden>" * (n // 2) + "x" + "</i>" * n

    def flat(n: int) -> str:
        return "<p>x</p>" * (n * 2)

    _bounded_against_reference(nested(20_000), nested(80_000), flat(80_000))
    assert run("<div>" * 200_000 + "bas" + "</div>" * 200_000).visible == "bas"


def test_unclosed_and_mismatched_tags_are_linear() -> None:
    small = "<b><i><u>a</s></b></i>" * 5_000
    large = "<b><i><u>a</s></b></i>" * 20_000
    _bounded_against_reference(small, large, "<p>a</p>" * 80_000)


def test_very_long_single_attribute_is_linear() -> None:
    def page(n: int) -> str:
        return '<p style="' + "a; " * n + 'display:none">x</p><p title="' + "b" * (n * 3) + '">y</p>'

    _bounded_against_reference(page(100_000), page(800_000), "<p>y</p>" * 800_000)
    assert run(page(1000)).visible == "y"
    # one huge attribute value with whitespace and no closing quote
    assert isinstance(run('<p style="' + " " * 2_000_000).visible, str)


def test_many_unclosed_comments_and_tags_are_linear() -> None:
    _bounded_against_reference("<!--a" * 5_000 + "<p x='" * 5_000, "<!--a" * 40_000 + "<p x='" * 40_000, "<p>a</p>" * 240_000)


def test_parser_failure_is_reason_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from html.parser import HTMLParser

    def boom(self: HTMLParser, data: str) -> None:
        raise RuntimeError("PAGE_TEXT_IN_ERROR")

    monkeypatch.setattr(HTMLParser, "feed", boom)
    with pytest.raises(HtmlExtractFailed) as info:
        run("<p>x</p>")
    assert info.value.reason == "extract_failed"
    assert "PAGE_TEXT" not in repr(info.value)
    assert info.value.__context__ is None or info.value.__suppress_context__
