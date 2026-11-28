"""Child process that reads one PDF from stdin and prints one JSON object.

Run as `python -m modules.dalila_sources.pdf_child <max_pages> <max_text_chars> <memory_mb>`.
It writes nothing to stderr and logs nothing: whatever the PDF holds only leaves through the JSON
on stdout, which the parent reads as data. Nothing in the PDF is executed or followed.
"""

import io
import json
import resource
import sys

XMP_KEY = "/XMP"


def _fail(reason: str) -> None:
    sys.stdout.write(json.dumps({"ok": False, "reason": reason}))
    sys.stdout.flush()


def _extract(data: bytes, max_pages: int, max_text_chars: int) -> dict:
    import pypdf  # imported after the memory limit is set, so the limit covers it

    reader = pypdf.PdfReader(io.BytesIO(data), strict=False)
    if reader.is_encrypted:
        return {"ok": False, "reason": "extract_failed"}
    if len(reader.pages) > max_pages:
        return {"ok": False, "reason": "too_large"}

    total = 0
    pages_text: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        total += len(text)
        if total > max_text_chars:
            return {"ok": False, "reason": "too_large"}
        pages_text.append(text)

    metadata: dict[str, str] = {}
    info = reader.metadata
    if info is not None:
        for key, value in info.items():
            metadata[str(key)] = str(value)
    root = reader.trailer["/Root"]
    if "/Metadata" in root:
        packet = root["/Metadata"].get_object().get_data()
        metadata[XMP_KEY] = packet.decode("utf-8", errors="replace")
    total += sum(len(k) + len(v) for k, v in metadata.items())
    if total > max_text_chars:
        return {"ok": False, "reason": "too_large"}
    return {"ok": True, "pages_text": pages_text, "metadata": metadata}


def main(argv: list[str]) -> int:
    try:
        max_pages, max_text_chars, memory_mb = (int(a) for a in argv[1:4])
        limit = memory_mb * 2**20
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        data = sys.stdin.buffer.read()
        result = _extract(data, max_pages, max_text_chars)
        sys.stdout.write(json.dumps(result))
        sys.stdout.flush()
        return 0
    except BaseException:  # noqa: BLE001 - MemoryError and anything else is a plain failure class
        try:
            _fail("extract_failed")
        except BaseException:  # noqa: BLE001
            return 1
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
