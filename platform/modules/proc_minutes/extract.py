"""Deterministic reading of a commission transcript (#89): cues, dates, steps. No model is called here.

A proposal needs exactly one date and exactly one step in the same cue, and one lot it can be tied to. Anything
else produces no proposal: the person types it. Slash dates are read day first (JJ/MM/AAAA, the French way); an
impossible date (31/02) is dropped, never corrected.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date

MONTHS = {"janvier": 1, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7, "aout": 8,
          "septembre": 9, "octobre": 10, "novembre": 11, "decembre": 12}
# step -> phrases (accent-free, lower case). A cue naming two different steps is ambiguous and gives nothing.
STEP_PHRASES: dict[str, tuple[str, ...]] = {
    "tuneps_insertion": ("tuneps",),
    "opening": ("ouverture des plis", "ouverture"),
    "sent_for_evaluation": ("pour evaluation", "pour l'evaluation"),
    "evaluation_report": ("rapport d'evaluation", "rapport de l'evaluation"),
    "commission_submission": ("a la commission", "saisine de la commission"),
    "commission_file_complete": ("dossier complet",),
    "board_date": ("conseil d'administration", "seance du conseil"),
    "signature_date": ("signature",),
}
# kept as statements: the cue says something about an opinion or a decision of the session
OPINION_WORDS = ("avis", "favorable", "reserve", "decide", "decision", "recommande", "propose", "conclut")

_TIME = re.compile(r"^\[?(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?\]?\s*(.*)$")
_VTT_RANGE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?\s*-->")
_SLASH_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4})(?![\d/])")
_WORD_DATE = re.compile(r"(?<!\d)(\d{1,2}|1er)\s+([A-Za-zÀ-ÿ]+)\s+(\d{4})(?!\d)")
_LOT = re.compile(r"\blot\s+([0-9][0-9A-Za-z._-]*)", re.IGNORECASE)


@dataclass(frozen=True)
class Cue:
    at: str | None      # "HH:MM:SS" when the transcript carries one
    text: str
    start: int          # offset of the text in the transcript


@dataclass(frozen=True)
class Found:
    lot_id: str
    step: str
    on: date
    evidence: str
    span: tuple[int, int]


def normalize(text: str) -> str:
    plain = unicodedata.normalize("NFD", text.lower().replace("’", "'"))
    return "".join(c for c in plain if unicodedata.category(c) != "Mn")


def parse_cues(transcript: str) -> list[Cue]:
    """One cue per text line; a WEBVTT time range or a leading [hh:mm:ss] gives the time of the cue."""
    cues: list[Cue] = []
    at: str | None = None
    offset = 0
    for raw in transcript.splitlines(keepends=True):
        line_start = offset
        offset += len(raw)
        line = raw.strip()
        if not line or line.upper().startswith(("WEBVTT", "NOTE")) or line.isdigit():
            continue
        vtt = _VTT_RANGE.match(line)
        if vtt:
            at = _clock(vtt.group(1))
            continue
        inline = _TIME.match(line)
        text = line
        if inline and inline.group(2):
            at, text = _clock(inline.group(1)), inline.group(2)
        cues.append(Cue(at, text, line_start + raw.index(text)))
    return cues


def _clock(value: str) -> str:
    parts = value.split(":")
    return ":".join(["00"] * (3 - len(parts)) + [p.zfill(2) for p in parts])


def dates_in(text: str) -> tuple[set[date], bool]:
    """(valid dates, whether a date-looking token was impossible). Two readings of one date count once."""
    found: set[date] = set()
    impossible = False
    for d, m, y in _SLASH_DATE.findall(text):
        try:
            found.add(date(int(y), int(m), int(d)))
        except ValueError:
            impossible = True
    for d, month, y in _WORD_DATE.findall(text):
        number = MONTHS.get(normalize(month))
        if number is None:
            continue
        try:
            found.add(date(int(y), number, 1 if d == "1er" else int(d)))
        except ValueError:
            impossible = True
    return found, impossible


def steps_in(text: str) -> set[str]:
    plain = normalize(text)
    return {step for step, phrases in STEP_PHRASES.items() if any(p in plain for p in phrases)}


def is_statement(text: str) -> bool:
    plain = normalize(text)
    return any(word in plain for word in OPINION_WORDS)


def lots_named(text: str, lot_ids: list[str]) -> set[str]:
    return {lot for lot in _LOT.findall(text) if lot in lot_ids}


def propose(cues: list[Cue], lot_ids: list[str], held_on: date, today: date) -> list[Found]:
    """The steps a person may confirm. Dates after the session or after today are not facts yet: dropped."""
    out: dict[tuple[str, str], Found] = {}
    conflicts: set[tuple[str, str]] = set()
    for cue in cues:
        dates, impossible = dates_in(cue.text)
        steps = steps_in(cue.text)
        if impossible or len(dates) != 1 or len(steps) != 1:
            continue
        (on,), (step,) = dates, steps
        if on > held_on or on > today:
            continue
        named = lots_named(cue.text, lot_ids)
        targets = sorted(named) if named else (list(lot_ids) if len(lot_ids) == 1 else [])
        for lot in targets:
            key = (lot, step)
            found = Found(lot, step, on, cue.text, (cue.start, cue.start + len(cue.text)))
            if key in out and out[key].on != on:
                conflicts.add(key)
            out.setdefault(key, found)
    return [f for key, f in out.items() if key not in conflicts]
