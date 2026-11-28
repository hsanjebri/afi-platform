"""Detectors: identifiers, emails, amounts, names and known values, with spans in the original text.

Detection is a best-effort second line (the level gate decides) and prefers over-detection to a miss.
Every detector is anchored on a trigger found by one linear pass (a digit, an `@`, a currency literal,
an honorific, a known-value skeleton found by `str.find`) and looks at a bounded window around it.
No function raises with a text in its message.
"""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from modules.guards.contract import MAX_TEXT_CHARS
from modules.guards.text import (
    DigitRun,
    Normalised,
    TextTooLong,
    digit_runs,
    normalise,
    skeleton,
    to_original,
)

PATTERN_KINDS = frozenset({"cin", "phone", "rne", "email", "amount", "person_name"})
PERSONAL_KINDS = frozenset({"cin", "rne", "phone", "email", "person_name"})
CONFIDENTIAL_KINDS = frozenset({"amount", "bidder_name", "confidential_document_id"})

FINDING_ORDER = (
    "cin", "rne", "phone", "email", "person_name", "confidential_document_id", "bidder_name", "amount",
)
PSEUDONYM_ORDER = ("person", "bidder", "reference", "amount")

_DEFAULT_MAX_CANDIDATES = 20_000
_WINDOW = 320  # most characters examined around one trigger

_SEPARATORS = frozenset(" -./_()")
_AMOUNT_SEPARATORS = frozenset(" -./_():")
_MAX_GAP = 3
# written between two digit groups of one amount (a comma followed by a space is a list separator, not grouping)
_GROUP_SEPARATORS = frozenset(",.\u066b\u066c'\u2019 ")
_AMOUNT_REACH = _WINDOW

# to_confirm: a list of numbers is separated by one comma, semicolon, pipe or Arabic comma, with whitespace around it
_LIST_GAP = re.compile(r" {0,8}[,;|،] {0,8}")
_LIST_GAP_MAX_CHARS = 16  # to_confirm: original characters between two runs of a list, as for digit groups
_LIST_GAP_NEWLINES = 2  # to_confirm: at most one blank line
_LIST_GAP_SPACES = 3  # to_confirm: spaces or tabs on each side of a line break
_LIST_SPAN_MAX = 128  # to_confirm: most original characters of one phone written across a list
_LIST_DIGITS_MAX = 15
_GROUP = re.compile(r"[0-9]+")

_EMAIL_LEFT = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._%+-")
_EMAIL_RIGHT = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.-")
_EMAIL_LEFT_MAX = 64
_EMAIL_RIGHT_MAX = 255
_AT_TAGS = ("[at]", "(at)", "{at}")

# to_confirm
_CURRENCY = (
    "dinars", "dinar", "millimes", "millime", "dt", "tnd", "md", "mdt", "kdt",
    "د.ت", "دينار", "دنانير", "مليم", "مليون",
)  # fmt: skip
_CURRENCY_BEFORE_NUMBER = frozenset({"dt", "tnd"})

# to_confirm: Latin honorifics are matched on the casefolded view and need an uppercase first letter
_LATIN_HONORIFICS = frozenset({"m", "mme", "mlle", "monsieur", "madame", "mademoiselle", "mr", "mrs", "dr", "me", "pr"})
_ARABIC_HONORIFICS = frozenset({"السيد", "السيده", "الانسه", "الدكتور", "الدكتوره", "الاستاذ", "الاستاذه"})
_NAME_WORD_MAX = 40
_HONORIFIC_MAX = max(map(len, _LATIN_HONORIFICS | _ARABIC_HONORIFICS)) + 2  # two Arabic proclitics

# to_confirm
_LEGAL_KEYWORDS = ("decret", "loi", "arrete", "circulaire", "امر", "قانون", "قرار", "منشور")
_KEYWORD_DISTANCE = 24
_KEYWORD_LOOKBACK = _KEYWORD_DISTANCE + 16

_PROCLITICS = {1: frozenset("وفبكل"), 2: frozenset({"ال"})}


@dataclass(frozen=True)
class Detection:
    kind: str
    start: int
    end: int


class TooComplex(Exception):
    """The known-value matching went past its candidate budget."""


def resolve(detections: Iterable[Detection], order: tuple[str, ...]) -> list[Detection]:
    """Merge overlapping or touching spans into their union, labelled with the strictest kind of `order`."""

    def rank(kind: str) -> int:
        return order.index(kind) if kind in order else len(order)

    ordered = sorted(detections, key=lambda d: (d.start, d.end))
    merged: list[Detection] = []
    for d in ordered:
        if merged and d.start <= merged[-1].end:
            last = merged[-1]
            kind = d.kind if rank(d.kind) < rank(last.kind) else last.kind
            merged[-1] = Detection(kind, last.start, max(last.end, d.end))
        else:
            merged.append(d)
    return merged


def detect(
    text: str,
    *,
    known: Mapping[str, Iterable[str]] | None = None,
    pattern_kinds: frozenset[str] = PATTERN_KINDS,
    max_candidates: int = _DEFAULT_MAX_CANDIDATES,
) -> list[Detection]:
    """Every detection in `text`, as original spans; they may overlap.

    Raises TooComplex past the candidate budget, and when the normalised text (which can be much longer than
    the raw one, a ligature expands to many letters) is longer than the size cap.
    """
    found: list[Detection] = []
    try:
        n = normalise(text, max_chars=MAX_TEXT_CHARS)
    except TextTooLong:
        raise TooComplex from None
    s = n.text
    runs = digit_runs(n)
    starts = [bisect_left(n.origin, r.start) for r in runs]
    ends = [starts[i] + len(r.written) for i, r in enumerate(runs)]

    amount_spans, attached = _amounts(s, runs, starts, ends)
    spans: list[tuple[str, int, int]] = [("amount", a, b) for a, b in amount_spans]
    for i, run in enumerate(runs):
        if i in attached:
            continue
        kind = _identifier(s, run, starts[i], ends[i])
        if kind is None:
            continue
        if kind == "rne":
            spans.append(("rne", starts[i], _rne_end(s, ends[i])))
        elif kind == "phone" and run.plus_before:
            plus = s.rfind("+", max(0, starts[i] - _MAX_GAP), starts[i])
            spans.append((kind, plus if plus != -1 else starts[i], ends[i]))
        else:
            spans.append((kind, starts[i], ends[i]))
    spans.extend(("phone", a, b) for a, b in _list_phones(text, n, runs, starts, ends, attached))
    spans.extend(("email", a, b) for a, b in _emails(s))
    spans.extend(("person_name", a, b) for a, b in _persons(n, text))
    for kind, a, b in spans:
        if kind in pattern_kinds:
            o_start, o_end = to_original(n, a, b)
            found.append(Detection(kind, o_start, o_end))
    if known:
        found.extend(_known(text, known, max_candidates))
    found.sort(key=lambda d: (d.start, d.end, d.kind))
    return found


# identifiers on digit runs


def _is_digits(w: str) -> bool:
    return bool(w) and all("0" <= c <= "9" for c in w)


def _is_date(written: str) -> bool:
    # to_confirm: accepted exemption, a run written exactly as a valid calendar date
    if len(written) != 10:
        return False
    for sep in "-/.":
        if written[2] == sep == written[5]:
            parts = (written[0:2], written[3:5], written[6:10])
            if all(map(_is_digits, parts)):
                return _valid_date(int(parts[2]), int(parts[1]), int(parts[0]))
    for sep in "-/":
        if written[4] == sep == written[7]:
            parts = (written[0:4], written[5:7], written[8:10])
            if all(map(_is_digits, parts)):
                return _valid_date(int(parts[0]), int(parts[1]), int(parts[2]))
    return False


def _is_date_run(written: str) -> bool:
    # to_confirm: accepted exemption, one valid date or consecutive valid dates (a range, a list), nothing left over
    size = len(written)
    pos = 0
    while True:
        part = written[pos : pos + 10]
        if len(part) != 10 or not _is_date(part):
            return False
        pos += 10
        if pos == size:
            return True
        gap = pos
        count = 0
        while pos < size and count < _MAX_GAP and written[pos] in _SEPARATORS:
            if written[pos] == " ":  # a run of whitespace of any length is one separator
                while pos < size and written[pos] == " ":
                    pos += 1
            else:
                pos += 1
            count += 1
        if pos == gap or pos >= size:
            return False


def _valid_date(year: int, month: int, day: int) -> bool:
    if not 1900 <= year <= 2099:
        return False
    try:
        date(year, month, day)
    except ValueError:
        return False
    return True


def _legal_keyword_before(s: str, start: int) -> bool:
    window = s[max(0, start - _KEYWORD_LOOKBACK) : start]
    size = len(window)
    for keyword in _LEGAL_KEYWORDS:
        pos = window.find(keyword)
        while pos != -1:
            end = pos + len(keyword)
            before = pos
            if window[max(0, pos - 2) : pos] == "ال":
                before = pos - 2
            word_start = before == 0 or not window[before - 1].isalpha()
            word_end = end == size or not window[end].isalpha()
            if word_start and word_end and size - end <= _KEYWORD_DISTANCE:
                return True
            pos = window.find(keyword, pos + 1)
    return False


def _is_text_number(s: str, run: DigitRun, start: int) -> bool:
    # to_confirm: accepted exemption, `YYYY-N` to `YYYY-NNNN` shortly after a legal keyword
    w = run.written
    if not 6 <= len(w) <= 9 or w[4] != "-" or not _is_digits(w[:4]) or not _is_digits(w[5:]):
        return False
    if not 1900 <= int(w[:4]) <= 2099:
        return False
    return _legal_keyword_before(s, start)


def _identifier(s: str, run: DigitRun, start: int, end: int) -> str | None:
    if _is_date_run(run.written) or _is_text_number(s, run, start):
        return None
    d = run.digits
    size = len(d)
    # to_confirm: phone shapes (international prefix, 00, Tunisian 216, 8 digits in groups 2-3-3)
    if (run.plus_before or d.startswith("00")) and 10 <= size <= 15:
        return "phone"
    if size == 11 and d.startswith("216"):
        return "phone"
    if size == 8 and d[0] in "23456789" and run.groups == (2, 3, 3):
        return "phone"
    # to_confirm: rne is 7 digits and a letter
    if size == 7:
        return "rne" if _rne_letter(s, end) is not None else None
    if size >= 8:
        return "cin"  # to_confirm: national-ID-like, any run of 8 or more digits
    return None


def _list_phones(
    text: str, n: Normalised, runs: list[DigitRun], starts: list[int], ends: list[int], attached: set[int]
) -> list[tuple[int, int]]:
    """Normalised spans of phones written across a list of numbers (`25, 555, 777`).

    A window of consecutive digit groups of one list is a phone exactly when the same groups joined by single
    spaces are a phone for `_identifier`, so the list form never accepts or refuses more than the spaced one.
    """
    s = n.text
    out: list[tuple[int, int]] = []
    i = 0
    count = len(runs)
    while i < count:
        j = i
        while j + 1 < count and _joined_by_list_gap(n, text, runs, starts, ends, j):
            j += 1
        if j > i:
            _list_windows(n, runs, starts, ends, attached, i, j, out)
        i = j + 1
    return out


def _joined_by_list_gap(
    n: Normalised, text: str, runs: list[DigitRun], starts: list[int], ends: list[int], i: int
) -> bool:
    s = n.text
    if not _LIST_GAP.fullmatch(s, ends[i], starts[i + 1]):
        return False
    gap = text[runs[i].end : runs[i + 1].start]
    if len(gap) > _LIST_GAP_MAX_CHARS or gap.count("\n") > _LIST_GAP_NEWLINES:
        return False
    run = 0  # spaces or tabs in a row, counted separately on each side of a line break
    for k in range(ends[i], starts[i + 1]):
        if s[k] != " ":
            run = 0
        elif text[n.origin[k]] == "\n":
            run = 0
        else:
            run += 1
            if run > _LIST_GAP_SPACES:
                return False
    return True


def _list_windows(
    n: Normalised,
    runs: list[DigitRun],
    starts: list[int],
    ends: list[int],
    attached: set[int],
    first: int,
    last: int,
    out: list[tuple[int, int]],
) -> None:
    s = n.text
    origin = n.origin
    begin: list[int] = []
    finish: list[int] = []
    sizes: list[int] = []
    owner: list[int] = []
    blocked: list[bool] = []
    for i in range(first, last + 1):
        run = runs[i]
        # a date or a legal text number is at least 6 characters written
        bad = i in attached or (
            len(run.written) >= 6 and (_is_date_run(run.written) or _is_text_number(s, run, starts[i]))
        )
        if len(run.groups) == 1:
            pieces = ((starts[i], ends[i]),)
        else:
            pieces = [m.span() for m in _GROUP.finditer(s, starts[i], ends[i])]
        for a, b in pieces:
            begin.append(a)
            finish.append(b)
            sizes.append(b - a)
            owner.append(i)
            blocked.append(bad)
    digits = "".join(s[a:b] for a, b in zip(begin, finish))
    offset = [0]
    for size in sizes:
        offset.append(offset[-1] + size)
    total_groups = len(sizes)
    # first blocked group at or after each index: a window never holds a blocked group
    barrier = [total_groups] * (total_groups + 1)
    for k in range(total_groups - 1, -1, -1):
        barrier[k] = k if blocked[k] else barrier[k + 1]
    verdicts: dict[tuple[bool, int, str, tuple[int, ...] | None], bool] = {}
    for t in range(total_groups):
        if blocked[t]:
            continue
        a = begin[t]
        plus = "+" in s[max(0, a - _MAX_GAP) : a]
        lead = digits[offset[t] : offset[t] + 3]
        shape = tuple(sizes[t : t + 3]) if sizes[t] == 2 else None
        # no phone shape can start here: skip before building any window
        if not (plus or lead[:2] == "00" or lead == "216" or shape == (2, 3, 3)):
            continue
        start = a
        if plus:
            at = s.rfind("+", max(0, a - _MAX_GAP), a)
            start = at if at != -1 else a
        origin_start = origin[start]
        # a phone has 8 digits (2-3-3) or 10 to 15; windows of fewer than 8 or more than 15 digits are never one
        low = max(t + 1, bisect_left(offset, offset[t] + 8))
        high = min(barrier[t], bisect_right(offset, offset[t] + _LIST_DIGITS_MAX) - 1)
        best = -1
        for g in range(low - 1, high):
            if origin[finish[g] - 1] + 1 - origin_start > _LIST_SPAN_MAX:
                break
            if owner[t] == owner[g]:
                continue
            size = offset[g + 1] - offset[t]
            # `_identifier` reads only these features of a window, so its verdict is shared by equal keys
            key = (plus, size, lead, tuple(sizes[t : g + 1]) if size == 8 else None)
            verdict = verdicts.get(key)
            if verdict is None:
                window = digits[offset[t] : offset[g + 1]]
                groups = tuple(sizes[t : g + 1])
                spaced = DigitRun(window, groups, plus, " ".join(_split(window, groups)), 0, 0)
                verdict = verdicts[key] = _identifier(s, spaced, a, finish[g]) == "phone"
            if verdict:
                best = g
        if best != -1:
            out.append((start, finish[best]))


def _split(window: str, groups: tuple[int, ...]) -> list[str]:
    pieces: list[str] = []
    pos = 0
    for size in groups:
        pieces.append(window[pos : pos + size])
        pos += size
    return pieces


def _rne_letter(s: str, end: int) -> int | None:
    p = end
    limit = min(len(s), end + _MAX_GAP)
    while p < limit and s[p] in _SEPARATORS:
        p += 1
    if p < len(s) and "a" <= s[p] <= "z" and not (p + 1 < len(s) and s[p + 1].isalpha()):
        return p
    return None


def _rne_end(s: str, end: int) -> int:
    p = _rne_letter(s, end)
    if p is None:
        return end
    tail = s[p + 1 : p + 9]  # optional `/X/X/000`
    if (
        len(tail) == 8
        and tail[0] == "/" == tail[2] == tail[4]
        and "a" <= tail[1] <= "z"
        and "a" <= tail[3] <= "z"
        and _is_digits(tail[5:])
    ):
        return p + 9
    return p + 1


# emails


def _emails(s: str) -> list[tuple[int, int]]:
    size = len(s)
    triggers: list[tuple[int, int]] = []
    pos = s.find("@")
    while pos != -1:
        triggers.append((pos, pos + 1))
        pos = s.find("@", pos + 1)
    for tag in _AT_TAGS:
        pos = s.find(tag)
        while pos != -1:
            triggers.append((pos, pos + len(tag)))
            pos = s.find(tag, pos + 1)
    out: list[tuple[int, int]] = []
    for a, b in triggers:
        left = a
        while left > 0 and a - left < _EMAIL_LEFT_MAX and s[left - 1] in _EMAIL_LEFT:
            left -= 1
        if left == a:
            continue
        right = b
        while right < size and right - b < _EMAIL_RIGHT_MAX and s[right] in _EMAIL_RIGHT:
            right += 1
        while right > b and s[right - 1] in ".-":
            right -= 1
        if s.find(".", b + 1, right - 1) == -1:
            continue
        out.append((left, right))
    return out


# amounts


def _gap_ok(s: str, a: int, b: int) -> bool:
    return b - a <= _MAX_GAP and all(s[k] in _AMOUNT_SEPARATORS for k in range(a, b))


def _digit(s: str, k: int) -> bool:
    return 0 <= k < len(s) and "0" <= s[k] <= "9"


def _grow_back(s: str, starts: list[int], ends: list[int], pos: int) -> int:
    """Start of the written number ending at `pos`: digit groups joined by a separator with no space after a comma."""
    floor = max(0, pos - _AMOUNT_REACH)
    while pos - 2 >= floor and s[pos - 1] in _GROUP_SEPARATORS and _digit(s, pos - 2) and _digit(s, pos):
        pos -= 1
        while pos > floor and _digit(s, pos - 1):
            pos -= 1
        k = bisect_right(starts, pos) - 1
        if k >= 0 and starts[k] < pos < ends[k]:
            pos = starts[k]
    return pos


def _grow_forward(s: str, starts: list[int], ends: list[int], pos: int) -> int:
    """End of the written number starting before `pos`, the mirror of `_grow_back`."""
    ceiling = min(len(s), pos + _AMOUNT_REACH)
    while pos + 1 < ceiling and s[pos] in _GROUP_SEPARATORS and _digit(s, pos - 1) and _digit(s, pos + 1):
        pos += 1
        while pos < ceiling and _digit(s, pos):
            pos += 1
        k = bisect_right(starts, pos - 1) - 1
        if k >= 0 and starts[k] < pos < ends[k]:
            pos = ends[k]
    return pos


def _amounts(
    s: str, runs: list[DigitRun], starts: list[int], ends: list[int]
) -> tuple[list[tuple[int, int]], set[int]]:
    hits: list[tuple[int, int, str]] = []
    size = len(s)
    for literal in _CURRENCY:
        pos = s.find(literal)
        while pos != -1:
            end = pos + len(literal)
            if (pos == 0 or not s[pos - 1].isalpha()) and (end == size or not s[end].isalpha()):
                hits.append((pos, end, literal))
            pos = s.find(literal, pos + 1)
    hits.sort()
    spans: list[tuple[int, int]] = []
    attached: set[int] = set()
    for pos, end, literal in hits:
        i = bisect_right(ends, pos) - 1
        if i >= 0 and _gap_ok(s, ends[i], pos):
            first = starts[i]
            attached.add(i)
            # to_confirm: a French decimal comma directly before the run belongs to the amount
            if i > 0 and first > 0 and s[first - 1] == "," and ends[i - 1] == first - 1:
                first = starts[i - 1]
            first = _grow_back(s, starts, ends, first)
            attached.update(range(bisect_left(starts, first), i + 1))
            spans.append((first, end))
            continue
        if literal in _CURRENCY_BEFORE_NUMBER:
            j = bisect_left(starts, end)
            if j < len(runs) and _gap_ok(s, end, starts[j]):
                last = ends[j]
                attached.add(j)
                if j + 1 < len(runs) and last < size and s[last] == "," and starts[j + 1] == last + 1:
                    last = ends[j + 1]
                last = _grow_forward(s, starts, ends, last)
                attached.update(range(j, bisect_left(starts, last)))
                spans.append((pos, last))
    return spans, attached


# names after an honorific


def _is_arabic_letter(c: str) -> bool:
    return "؀" <= c <= "ۿ" and c.isalpha()


def _arabic_honorific(token: str) -> bool:
    # an honorific with up to two prefixed proclitics; `للسيد` is `ل` + `السيد` with the alif dropped
    rest = token
    for _ in range(3):
        if rest in _ARABIC_HONORIFICS or (rest[:1] == "ل" and "ا" + rest in _ARABIC_HONORIFICS):
            return True
        if rest[:1] not in _PROCLITICS[1]:
            return False
        rest = rest[1:]
    return False


def _persons(n: Normalised, text: str) -> list[tuple[int, int]]:
    s = n.text
    size = len(s)
    out: list[tuple[int, int]] = []
    i = 0
    while i < size:
        if not s[i].isalpha():
            i += 1
            continue
        j = i + 1
        while j < size and s[j].isalpha():
            j += 1
        if j - i <= _HONORIFIC_MAX:
            token = s[i:j]
            honorific = _arabic_honorific(token) or (
                token in _LATIN_HONORIFICS
                and text[n.origin[i]].isupper()
                and (token != "m" or s[j : j + 1] == ".")
            )
            if honorific:
                found = _name_after(n, text, j)
                if found is not None:
                    out.append(found)
        i = j
    return out


def _name_after(n: Normalised, text: str, after: int) -> tuple[int, int] | None:
    s = n.text
    size = len(s)
    limit = min(size, after + _WINDOW)
    p = after
    skipped = 0
    while p < limit and s[p] in " .:" and skipped < _MAX_GAP:
        p += 1
        skipped += 1
    if p >= limit:
        return None
    arabic = _is_arabic_letter(s[p])
    if arabic:
        max_words = 2
    elif "a" <= s[p] <= "z" and text[n.origin[p]].isupper():
        max_words = 3
    else:
        return None
    words = 0
    q = p
    last_end = p
    while words < max_words:
        cap = min(limit, q + _NAME_WORD_MAX)
        e = q
        while e < cap:
            c = s[e]
            if arabic:
                ok = _is_arabic_letter(c)
            else:
                ok = "a" <= c <= "z" or (c == "-" and e + 1 < size and "a" <= s[e + 1] <= "z")
            if not ok:
                break
            e += 1
        last_end = e
        words += 1
        k = e
        while k < limit and s[k] == " " and k - e < _MAX_GAP:
            k += 1
        if k == e or k >= limit:
            break
        if arabic:
            if not _is_arabic_letter(s[k]):
                break
        elif not ("a" <= s[k] <= "z" and text[n.origin[k]].isupper()):
            break
        q = k
    return (p, last_end) if last_end > p else None


# known values


def _start_ok(s: str, boundary: tuple[bool, ...], pos: int) -> bool:
    if pos == 0 or boundary[pos]:
        return True
    frontier = {pos}
    for _ in range(2):
        nxt: set[int] = set()
        for p in frontier:
            for length, letters in _PROCLITICS.items():
                q = p - length
                if q >= 0 and s[q:p] in letters:
                    if q == 0 or boundary[q]:
                        return True
                    nxt.add(q)
        frontier = nxt
    return False


def _known(text: str, known: Mapping[str, Iterable[str]], max_candidates: int) -> list[Detection]:
    sk = skeleton(text)
    s = sk.text
    size = len(s)
    out: list[Detection] = []
    budget = 0
    for kind, values in known.items():
        seen: set[str] = set()
        for value in values:
            needle = skeleton(value).text
            if len(needle) < 2 or needle in seen:
                continue
            seen.add(needle)
            pos = s.find(needle)
            while pos != -1:
                budget += 1
                if budget > max_candidates:
                    raise TooComplex
                end = pos + len(needle)
                if (end == size or sk.boundary[end]) and _start_ok(s, sk.boundary, pos):
                    out.append(Detection(kind, sk.origin[pos], sk.origin[end - 1] + 1))
                    pos = s.find(needle, end)
                else:
                    pos = s.find(needle, pos + 1)
    return out
