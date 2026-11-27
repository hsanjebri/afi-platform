import pytest

from modules.retrieval.chunking import chunk_text

WORDS = " ".join(f"mot{i:03d}" for i in range(300))


def test_text_of_exactly_max_chars_is_one_chunk():
    text = "a" * 1200
    spans = chunk_text(text)
    assert [(s.index, s.start, s.end) for s in spans] == [(0, 0, 1200)]


def test_one_char_over_max_gives_two_chunks():
    assert len(chunk_text("a" * 1201)) == 2


def test_every_chunk_at_most_max_chars():
    assert all(len(s.text) <= 100 for s in chunk_text(WORDS, 100, 20))


def test_chunks_cover_the_whole_text():
    spans = chunk_text(WORDS, 100, 20)
    covered = set()
    for s in spans:
        covered.update(range(s.start, s.end))
    assert covered == set(range(len(WORDS)))
    assert spans[0].start == 0 and spans[-1].end == len(WORDS)


def test_chunk_text_is_a_verbatim_slice():
    for s in chunk_text(WORDS, 100, 20):
        assert s.text == WORDS[s.start:s.end]


def test_overlap_never_exceeds_setting():
    spans = chunk_text(WORDS, 100, 20)
    assert len(spans) > 2
    for a, b in zip(spans, spans[1:]):
        assert b.start > a.start
        assert a.end - b.start <= 20


def test_long_token_is_cut_at_max():
    spans = chunk_text("x" * 250, 100, 10)
    assert spans[0].end == 100
    assert all(len(s.text) <= 100 for s in spans)
    assert spans[-1].end == 250


@pytest.mark.parametrize("overlap", [99, 100, 500])
def test_progress_is_guaranteed(overlap):
    text = "y" * 300
    spans = chunk_text(text, 100, overlap)
    assert spans[-1].end == 300
    assert [s.start for s in spans] == sorted({s.start for s in spans})
    assert len(spans) <= 300


def test_blank_spans_dropped_and_renumbered():
    text = "abc" + " " * 300 + "def"
    spans = chunk_text(text, 100, 0)
    assert all(s.text.strip() for s in spans)
    assert [s.index for s in spans] == list(range(len(spans)))
    assert chunk_text("   ", 100, 0) == []


def test_arabic_text_splits_on_whitespace():
    text = " ".join(["مناقصة"] * 100)
    spans = chunk_text(text, 50, 10)
    assert len(spans) > 1
    for s in spans[:-1]:
        assert text[s.end - 1] == " "
    assert all(s.text.strip().split()[0] == "مناقصة" for s in spans)


def test_same_input_same_spans():
    assert chunk_text(WORDS, 100, 20) == chunk_text(WORDS, 100, 20)
