"""Split a document text into overlapping spans. Pure: standard library only."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    index: int
    start: int
    end: int
    text: str


def _window_end(text: str, start: int, max_chars: int) -> int:
    n = len(text)
    hard_end = start + max_chars
    if hard_end >= n:
        return n
    # last whitespace in the second half of the window, else cut at max_chars
    for i in range(hard_end - 1, start + max_chars // 2 - 1, -1):
        if text[i].isspace():
            return i + 1
    return hard_end


def _next_start(text: str, start: int, end: int, overlap: int) -> int:
    nxt = max(end - overlap, start + 1)
    if nxt > start + 1 and nxt < end and not text[nxt - 1].isspace():
        for j in range(nxt, end):
            if text[j].isspace():
                nxt = j + 1
                break
    return max(nxt, start + 1)


def chunk_text(text: str, max_chars: int = 1200, overlap: int = 150) -> list[Span]:
    if max_chars < 1 or overlap < 0:
        raise ValueError("max_chars must be >= 1 and overlap >= 0")
    n = len(text)
    raw: list[tuple[int, int]] = []
    if n <= max_chars:
        raw.append((0, n))
    else:
        start = 0
        while True:
            end = _window_end(text, start, max_chars)
            raw.append((start, end))
            if end >= n:
                break
            start = _next_start(text, start, end, overlap)
    kept = [(s, e) for s, e in raw if text[s:e].strip()]
    return [Span(i, s, e, text[s:e]) for i, (s, e) in enumerate(kept)]
