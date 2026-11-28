"""The fictitious-scan helpers: no system package needed."""
import io
import logging
import re
import socket

from PIL import Image

from modules.ocr.tests import synthetic
from modules.ocr.tests.netguard import NetworkGuard

MARKER = "MARKER-fictitious-7f3a"


def test_sentences_are_fictitious():
    assert "Document fictif pour les tests" in synthetic.FICTITIOUS_FR
    assert "وثيقة وهمية للاختبار" in synthetic.FICTITIOUS_AR
    for sentence in (synthetic.FICTITIOUS_FR, synthetic.FICTITIOUS_AR):
        assert not re.search(r"[0-9٠-٩]", sentence)


def test_png_carries_the_fictitious_chunk():
    image = Image.open(io.BytesIO(synthetic.as_png(synthetic.pattern_page())))
    assert image.info[synthetic.PNG_CHUNK_KEY] == synthetic.PNG_CHUNK_VALUE == "fictitious"
    assert synthetic.PNG_CHUNK_KEY == "afi-synthetic"


def test_tiff_and_pdf_page_counts():
    pages = [synthetic.pattern_page(seed=s) for s in range(3)]
    tiff = Image.open(io.BytesIO(synthetic.as_tiff(pages)))
    assert tiff.n_frames == 3
    pdf = synthetic.as_pdf(pages)
    assert pdf.startswith(b"%PDF")
    assert len(re.findall(rb"/Type\s*/Page\b", pdf)) == 3
    assert synthetic.as_jpeg(pages[0])[:2] == b"\xff\xd8"


def test_metadata_marker_is_present_in_each_format():
    tiff = Image.open(io.BytesIO(synthetic.with_metadata_marker("tiff", MARKER)))
    assert tiff.tag_v2[315] == MARKER
    assert tiff.tag_v2[270] == MARKER

    png = Image.open(io.BytesIO(synthetic.with_metadata_marker("png", MARKER)))
    assert png.info["Comment"] == MARKER  # tEXt
    assert png.info["Description"] == MARKER  # iTXt
    assert MARKER in png.info["XML:com.adobe.xmp"]  # XMP
    assert png.info[synthetic.PNG_CHUNK_KEY] == "fictitious"

    jpeg = Image.open(io.BytesIO(synthetic.with_metadata_marker("jpeg", MARKER)))
    assert jpeg.getexif()[315] == MARKER
    assert jpeg.info["comment"] == MARKER.encode()

    pdf = synthetic.with_metadata_marker("pdf", MARKER)
    # Pillow writes Info strings as UTF-16BE with a byte-order mark.
    encoded = b"\xfe\xff" + MARKER.encode("utf-16-be")
    for key in (b"/Title", b"/Author", b"/Subject"):
        assert key + b" (" + encoded in pdf, key


def test_tiff_marker_reaches_pillow_debug_log(caplog):
    """Control for the log test of the platform: Pillow does log TIFF tag values at DEBUG.
    If this fails, Pillow stopped logging tags and the control of the R7 test must be revisited."""
    data = synthetic.with_metadata_marker("tiff", MARKER)
    with caplog.at_level(logging.DEBUG):
        Image.open(io.BytesIO(data))
    assert any(MARKER in record.getMessage() for record in caplog.records)


def test_netguard_records_a_connect_attempt():
    # Port 9 on loopback: the attempt is recorded before it is refused; nothing listens, nothing is bound.
    with NetworkGuard() as guard:
        client = socket.socket()
        client.settimeout(1)
        try:
            client.connect_ex(("127.0.0.1", 9))
        finally:
            client.close()
    assert guard.connects_to(9)
    assert guard.on_thread(guard.events[0].thread_id)
    try:
        guard.assert_no_network()
    except AssertionError:
        pass
    else:
        raise AssertionError("assert_no_network must fail after a connect")
    # Inert once the block is left.
    before = len(guard.events)
    client = socket.socket()
    client.settimeout(1)
    client.connect_ex(("127.0.0.1", 9))
    client.close()
    assert len(guard.events) == before
