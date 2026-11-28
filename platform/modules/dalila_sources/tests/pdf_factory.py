"""Minimal valid PDFs written by hand for tests. Everything in them is invented."""

import zlib


def _escape(text: str) -> bytes:
    raw = text.encode("latin-1", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def make_pdf(
    pages: list[str | None],
    metadata: dict[str, str] | None = None,
    *,
    extra_catalog: bytes = b"",
    extra_objects: list[bytes] | None = None,
    content_objects: dict[int, bytes] | None = None,
) -> bytes:
    """A PDF with one page per item: a string is its text, `None` is an image-only page (a scan).

    `metadata` becomes the /Info dictionary. `extra_catalog` is appended inside the /Catalog
    dictionary and `extra_objects` are added after the pages, for tests of hostile features;
    the extra objects are numbered from 100 (the caller writes them as `b"100 0 obj ... endobj"`).
    """
    objects: dict[int, bytes] = {}
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    kids = []
    for index, text in enumerate(pages):
        page_id, content_id = 10 + 2 * index, 11 + 2 * index
        kids.append(b"%d 0 R" % page_id)
        if text is None:
            stream = b"q 10 0 0 10 72 700 cm 0 0 1 rg 0 0 1 1 re f Q"  # a drawn box, no text
        else:
            stream = b"BT /F1 12 Tf 72 700 Td (" + _escape(text) + b") Tj ET"
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % content_id
        )
        objects[content_id] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
    objects[2] = b"<< /Type /Pages /Kids [" + b" ".join(kids) + b"] /Count %d >>" % len(pages)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R " + extra_catalog + b" >>"
    trailer_extra = b""
    if metadata:
        body = b"".join(b"/" + k.encode("ascii") + b" (" + _escape(v) + b") " for k, v in metadata.items())
        objects[4] = b"<< " + body + b">>"
        trailer_extra = b" /Info 4 0 R"
    objects.update(content_objects or {})  # replaces a page's content object, by number (11, 13, ...)
    for extra in extra_objects or []:
        number = int(extra.split(b" ", 1)[0])
        objects[number] = extra.split(b" obj", 1)[1].rsplit(b"endobj", 1)[0].strip()

    out = bytearray(b"%PDF-1.4\n")
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    size = max(objects) + 1
    xref_at = len(out)
    out += b"xref\n0 %d\n" % size
    out += b"0000000000 65535 f \n"
    for number in range(1, size):
        if number in offsets:
            out += b"%010d 00000 n \n" % offsets[number]
        else:
            out += b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n" % (size, trailer_extra, xref_at)
    return bytes(out)


def flate_bomb_pdf(inflated_mb: int) -> bytes:
    """A small PDF whose one content stream inflates to `inflated_mb` MiB of spaces."""
    comp = zlib.compressobj(9)
    chunk = b" " * 2**20
    data = b"".join(comp.compress(chunk) for _ in range(inflated_mb)) + comp.flush()
    stream = b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream"
    return make_pdf(["x"], content_objects={11: stream})
