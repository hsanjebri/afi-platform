"""Minimal valid PDFs written by hand for tests. Everything in them is invented."""

import io
import zlib


def _escape(text: str) -> bytes:
    raw = text.encode("cp1252", errors="replace")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def make_pdf(pages: list[str | None], *, content_objects: dict[int, bytes] | None = None) -> bytes:
    """A PDF with one page per item: a string is its text (one `Tj` per line), `None` is an empty page (a scan).

    `content_objects` replaces a page's content object by number (11, 13, ...), for hostile streams.
    """
    objects: dict[int, bytes] = {
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    }
    kids = []
    for index, text in enumerate(pages):
        page_id, content_id = 10 + 2 * index, 11 + 2 * index
        kids.append(b"%d 0 R" % page_id)
        if text is None:
            stream = b""
        else:
            lines = [b"(" + _escape(line) + b") Tj" for line in text.split("\n")]
            stream = b"BT /F1 12 Tf 72 720 Td 14 TL " + b" T* ".join(lines) + b" ET"
        objects[page_id] = (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % content_id
        )
        objects[content_id] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
    objects[2] = b"<< /Type /Pages /Kids [" + b" ".join(kids) + b"] /Count %d >>" % len(pages)
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects.update(content_objects or {})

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
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref_at)
    return bytes(out)


def make_encrypted_pdf(text: str, password: str = "x") -> bytes:
    """The same PDF encrypted with RC4-40; an empty `password` is the empty user password."""
    import pypdf

    writer = pypdf.PdfWriter(clone_from=io.BytesIO(make_pdf([text])))
    writer.encrypt(password, algorithm="RC4-40")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def flate_bomb_pdf(inflated_mb: int) -> bytes:
    """A small PDF whose one content stream inflates to `inflated_mb` MiB of spaces."""
    comp = zlib.compressobj(9)
    chunk = b" " * 2**20
    data = b"".join(comp.compress(chunk) for _ in range(inflated_mb)) + comp.flush()
    stream = b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data + b"\nendstream"
    return make_pdf(["x"], content_objects={11: stream})
