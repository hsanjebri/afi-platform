"""The activity vocabulary: loading, fingerprint, and the matcher used for queries and clause patterns.

`normalise` folds case and accents and is for MATCHING only. A quote is never compared through it (see quotes.py).
"""
import hashlib
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import yaml

from modules.dalila_activities.contract import Cues, Vocabulary, VocabularyEntry

MAX_FILE_BYTES = 1_000_000

_ID = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_TOP_KEYS = {"version", "status", "specification_doc_types", "cues", "entries"}
_CUE_KEYS = ("forbidden", "allowed", "conditional", "adjacency")
_ENTRY_KEYS = {"id", "label_fr", "label_ar", "terms"}


# ---------------------------------------------------------------- normalisation

def normalise_with_map(text: str) -> tuple[str, list[int]]:
    """Casefold, strip accents (NFKD, combining marks dropped), `’` to `'`, whitespace runs to one space.

    `map[i]` is the index in `text` of the original character that produced normalised character `i`."""
    out: list[str] = []
    index: list[int] = []
    in_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if not in_space:
                out.append(" ")
                index.append(i)
                in_space = True
            continue
        in_space = False
        if ch == "’":
            ch = "'"
        for piece in unicodedata.normalize("NFKD", ch.casefold()):
            if unicodedata.combining(piece):
                continue
            if piece.isspace():
                # a casefold/NFKD expansion that yields a space: keep a single space
                if not out or out[-1] != " ":
                    out.append(" ")
                    index.append(i)
                continue
            out.append(piece)
            index.append(i)
    return "".join(out), index


def normalise(text: str) -> str:
    return normalise_with_map(text)[0]


# ---------------------------------------------------------------- loading

class _Loader(yaml.SafeLoader):
    """Safe loader that also refuses a duplicate key."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if key in seen:
                raise ValueError("duplicate_key")
            seen.add(key)
        return super().construct_mapping(node, deep)


def _refuse(problem: str) -> ValueError:
    return ValueError(f"vocabulary refused: {problem}")


def _status(raw) -> str:
    if raw == "active":
        return "active"
    if isinstance(raw, str) and raw.startswith("inactive"):
        return "inactive"
    return "to_confirm"


def _string_list(value, name: str, *, allow_empty: bool) -> list[str]:
    if not isinstance(value, list) or (not value and not allow_empty):
        raise _refuse(f"{name} must be a list" + ("" if allow_empty else " with at least one item"))
    for item in value:
        if not isinstance(item, str) or not normalise(item).strip():
            raise _refuse(f"{name} holds an empty or non-text item")
    return list(value)


def load_vocabulary(path: Path) -> Vocabulary:
    """Read the vocabulary file. The whole file is refused (ValueError naming the problem) on any error.

    At most `MAX_FILE_BYTES + 1` bytes are requested from one descriptor: a file that grew after `stat`, or whose
    metadata lies, is still refused. A valid file of exactly `MAX_FILE_BYTES` is accepted."""
    try:
        with open(path, "rb") as stream:
            raw_bytes = stream.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise _refuse("file unreadable") from None
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise _refuse("file too large")
    try:
        text = raw_bytes.decode("utf-8")
        if any(isinstance(e, yaml.AliasEvent) for e in yaml.parse(text, Loader=yaml.SafeLoader)):
            raise _refuse("aliases are not allowed")
        parsed = yaml.load(text, Loader=_Loader)  # noqa: S506 - SafeLoader subclass
    except ValueError as exc:
        if str(exc).startswith("vocabulary refused"):
            raise
        raise _refuse("duplicate key or invalid text") from None
    except yaml.YAMLError:
        raise _refuse("invalid YAML") from None
    return _build(parsed)


def _build(parsed) -> Vocabulary:
    if not isinstance(parsed, dict):
        raise _refuse("the file must be a mapping")
    unknown = set(parsed) - _TOP_KEYS
    if unknown:
        raise _refuse(f"unknown key {sorted(map(str, unknown))[0]}")
    missing = _TOP_KEYS - set(parsed)
    if missing:
        raise _refuse(f"missing key {sorted(missing)[0]}")

    version = parsed["version"]
    if isinstance(version, bool) or not isinstance(version, int):
        raise _refuse("version must be an integer")
    doc_types = _string_list(parsed["specification_doc_types"], "specification_doc_types", allow_empty=False)

    cues_raw = parsed["cues"]
    if not isinstance(cues_raw, dict):
        raise _refuse("cues must be a mapping")
    if set(cues_raw) != set(_CUE_KEYS):
        raise _refuse("cues must hold exactly forbidden, allowed, conditional, adjacency")
    cues = Cues(**{k: _string_list(cues_raw[k], f"cues.{k}", allow_empty=True) for k in _CUE_KEYS})

    entries_raw = parsed["entries"]
    if not isinstance(entries_raw, list) or not entries_raw:
        raise _refuse("entries must be a non-empty list")
    entries: list[VocabularyEntry] = []
    seen_ids: set[str] = set()
    owner: dict[str, str] = {}
    for item in entries_raw:
        if not isinstance(item, dict) or set(item) - _ENTRY_KEYS or _ENTRY_KEYS - set(item):
            raise _refuse("an entry must hold exactly id, label_fr, label_ar, terms")
        entry_id = item["id"]
        if not isinstance(entry_id, str) or not _ID.match(entry_id):
            raise _refuse("bad activity id")
        if entry_id in seen_ids:
            raise _refuse(f"duplicate id {entry_id}")
        seen_ids.add(entry_id)
        for label in ("label_fr", "label_ar"):
            if not isinstance(item[label], str) or not item[label].strip():
                raise _refuse(f"{entry_id}: empty {label}")
        terms = _string_list(item["terms"], f"{entry_id}.terms", allow_empty=False)
        for term in terms:
            key = normalise(term).strip()
            if owner.setdefault(key, entry_id) != entry_id:
                raise _refuse(f"a term is shared by {owner[key]} and {entry_id}")
        entries.append(VocabularyEntry(id=entry_id, label_fr=item["label_fr"], label_ar=item["label_ar"], terms=terms))

    canonical = json.dumps(parsed, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return Vocabulary(
        status=_status(parsed["status"]), version=version,
        fingerprint=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        specification_doc_types=doc_types, cues=cues, entries=entries,
    )


# ---------------------------------------------------------------- matching

@lru_cache(maxsize=32)
def _term_patterns(pairs: tuple[tuple[str, str], ...]) -> tuple[tuple[str, re.Pattern], ...]:
    seen: set[tuple[str, str]] = set()
    out = []
    for activity_id, term in pairs:
        key = normalise(term).strip()
        if key and (activity_id, key) not in seen:
            seen.add((activity_id, key))
            out.append((activity_id, re.compile(r"(?<!\w)" + re.escape(key) + r"(?!\w)")))
    return tuple(out)


def find_activities(vocab: Vocabulary, normalised_text: str) -> list[tuple[str, int, int]]:
    """Whole-word term matches, longest first, overlaps dropped; returned ordered by position as (id, start, end)."""
    pairs = tuple((e.id, t) for e in vocab.entries for t in e.terms)
    found = [(m.end() - m.start(), m.start(), m.end(), activity_id)
             for activity_id, pattern in _term_patterns(pairs)
             for m in pattern.finditer(normalised_text)]
    found.sort(key=lambda f: (-f[0], f[1]))
    taken: list[tuple[int, int, str]] = []
    for _, start, end, activity_id in found:
        if all(end <= s or start >= e for s, e, _ in taken):
            taken.append((start, end, activity_id))
    taken.sort()
    return [(activity_id, start, end) for start, end, activity_id in taken]


def resolve(vocab: Vocabulary, query: str) -> tuple[str | None, list[str]]:
    """Resolve a query to an entry id. (id, []) when found; (None, candidates) when ambiguous (two or more);
    (None, []) when no entry matches."""
    q = normalise(query).strip()
    for entry in vocab.entries:
        if q == entry.id or q in {normalise(t).strip() for t in entry.terms}:
            return entry.id, []
    ids = sorted({activity_id for activity_id, _, _ in find_activities(vocab, q)})
    if len(ids) == 1:
        return ids[0], []
    return None, ids
