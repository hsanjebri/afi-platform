"""Privacy rule of insights: a bus event becomes a CapturedEvent made only of allowlisted codes, ids, counts and dates.

Pure: no database, no settings, no key. A key or value that is not on the allowlist, or that fails its kind, is
dropped. Free text, names and user ids cannot pass. Values are never logged.
"""
import logging
import re
from collections.abc import Iterable
from datetime import date
from typing import Any, get_args

from kernel.events import Event
from modules.audit.contract import ActorKind
from modules.dalila_conversation import contract as dalila
from modules.insights.contract import MIN_SESSIONS, BreakdownRow, CapturedEvent
from modules.proc_contracts.contract import AlertLevel, AlertStatus, Step, TenderStatus

log = logging.getLogger(__name__)

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
OPEN_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")
REF_RE = re.compile(r"^[0-9a-f]{64}$")
FP_RE = re.compile(r"^[0-9a-f]{8}$")
MAX_INT = 10**9

# kinds: "id", "int", "bool", "date", "count", "open_code", or a frozenset (closed code set)
Kind = str | frozenset[str]

STEPS = frozenset(get_args(Step))
STATUSES = frozenset(get_args(TenderStatus))
LEVELS = frozenset(get_args(AlertLevel))
ALERT_STATUSES = frozenset(get_args(AlertStatus))
CHANGES = frozenset({"raised", "level_changed", "seen_again"})
KINDS = frozenset({"legal", "contractual", "internal", "recommendation"})
RULE_STATUSES = frozenset({"active", "to_confirm", "inactive"})
ACTOR_KINDS = frozenset(get_args(ActorKind))
DALILA_STEPS = frozenset(get_args(dalila.Step))
DALILA_OUTCOMES = frozenset(get_args(dalila.Outcome))
DALILA_LANGUAGES = frozenset(dalila.LANGUAGES)
DALILA_CHANNELS = frozenset(get_args(dalila.Channel))
DALILA_AREA_BANDS = frozenset(dalila.AREA_BANDS)
ANALYSIS_PROFILES = frozenset(dalila.ANALYSIS_PROFILE_CODES)
ANALYSIS_INTENTS = frozenset(dalila.ANALYSIS_INTENT_CODES)
ANALYSIS_STAGES = frozenset(dalila.ANALYSIS_STAGE_CODES)
ANALYSIS_SENTIMENTS = frozenset(dalila.ANALYSIS_SENTIMENT_CODES)

# a Dalila search event: where the visitor looked (catalogue codes), a coded band of the surface, and what came back
_DALILA_SEARCH: dict[str, tuple[str, Kind]] = {
    "governorate_id": ("governorate_id", "int"),
    "zone_code": ("zone_code", "int"),
    "area_band": ("area_band", DALILA_AREA_BANDS),
    "outcome": ("outcome", DALILA_OUTCOMES),
    "candidates": ("candidates", "int"),
    "sector": ("sector", "open_code"),
}

# event name -> (target field, target kind, {attr name: (source field, kind)}); target None: the event has no target
# (a visitor conversation has no identifier worth keeping: its keyed session reference is the only link)
ALLOWLIST: dict[str, tuple[str | None, Kind | None, dict[str, tuple[str, Kind]]]] = {
    "proc_contracts.step_recorded": ("lot_id", "id", {
        "step": ("step", STEPS),
        "on": ("on", "date"),
        "previous": ("previous", "date"),
        "correction": ("correction", "bool"),
        "status_before": ("status_before", STATUSES),
        "status_after": ("status_after", STATUSES),
        "n_flags": ("flags", "count"),
    }),
    "proc_contracts.alert_raised": ("id", "int", {
        "lot_id": ("lot_id", "id"),
        "n": ("n", "int"),
        "milestone": ("milestone", "open_code"),
        "level": ("level", LEVELS),
        "change": ("change", CHANGES),
        "due": ("due", "date"),
        "days_left": ("days_left", "int"),
        "kind": ("kind", KINDS),
        "rule_status": ("rule_status", RULE_STATUSES),
        "rule_id": ("rule_id", "open_code"),
        "status": ("status", ALERT_STATUSES),
    }),
    "proc_contracts.alert_acknowledged": ("alert_id", "int", {
        "lot_id": ("lot_id", "id"),
        "milestone": ("milestone", "open_code"),
        "level": ("level", LEVELS),
    }),
    "proc_contracts.alert_resolved": ("alert_id", "int", {
        "lot_id": ("lot_id", "id"),
        "milestone": ("milestone", "open_code"),
        "level": ("level", LEVELS),
    }),
    "proc_importers.import_completed": ("run_id", "id", {
        "as_of": ("as_of", "date"),
        "regenerated_from_raw": ("regenerated_from_raw", "bool"),
        "tender_lots": ("tender_lots", "int"),
        "plan_items": ("plan_items", "int"),
        "reapplied_steps": ("reapplied_steps", "int"),
        "conflicts": ("conflicts", "int"),
        "orphan_events": ("orphan_events", "int"),
    }),
    "dalila_conversation.turn_completed": (None, None, {
        "step": ("step", DALILA_STEPS),
        "outcome": ("outcome", DALILA_OUTCOMES),
        "language": ("language", DALILA_LANGUAGES),
        "channel": ("channel", DALILA_CHANNELS),
    }),
    "dalila_conversation.search_completed": (None, None, dict(_DALILA_SEARCH)),
    "dalila_conversation.search_unmet": (None, None, dict(_DALILA_SEARCH)),
    "dalila_conversation.turn_analysed": (None, None, {      # four closed codes of a typed turn (#43), no text
        "profile": ("profile", ANALYSIS_PROFILES),
        "intent": ("intent", ANALYSIS_INTENTS),
        "stage": ("stage", ANALYSIS_STAGES),
        "sentiment": ("sentiment", ANALYSIS_SENTIMENTS),
    }),
}

# value of the residual cell of a dimension: the sessions that have no value for it. Stored for coverage, never shown.
RESIDUAL_VALUE = "__none__"

# event name -> the attr names a summary breaks down by (besides the total group)
DIMENSIONS: dict[str, tuple[str, ...]] = {
    "proc_contracts.step_recorded": ("step", "status_after"),
    "proc_contracts.alert_raised": ("change", "milestone", "level"),
    "proc_contracts.alert_acknowledged": ("milestone", "level"),
    "proc_contracts.alert_resolved": ("milestone",),
    "proc_importers.import_completed": (),
    "dalila_conversation.turn_completed": ("step", "outcome", "language", "channel"),
    "dalila_conversation.search_completed": ("governorate_id", "zone_code", "area_band", "outcome", "sector"),
    "dalila_conversation.search_unmet": ("governorate_id", "zone_code", "area_band", "outcome"),
    "dalila_conversation.turn_analysed": ("profile", "intent", "stage", "sentiment"),
}

# the one summary dimension that never leaves through `visible`; only `release_sector` lets it out
SECTOR_BREAKDOWN = ("dalila_conversation.search_completed", "sector")
# the events whose summary rows feed every other Dalila Insights view
SECTOR_GATE_EVENTS = ("dalila_conversation.search_completed", "dalila_conversation.search_unmet",
                      "dalila_conversation.turn_completed")

_DROP: Any = object()


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and abs(value) <= MAX_INT


def _clean(value: Any, kind: Kind) -> Any:
    """The value to keep for this kind, or _DROP."""
    if isinstance(kind, frozenset):
        return value if isinstance(value, str) and value in kind else _DROP
    if kind == "id":
        return value if isinstance(value, str) and ID_RE.fullmatch(value) else _DROP
    if kind == "open_code":
        return value if isinstance(value, str) and OPEN_CODE_RE.fullmatch(value) else _DROP
    if kind == "int":
        return value if _is_int(value) else _DROP
    if kind == "bool":
        return value if isinstance(value, bool) else _DROP
    if kind == "date":
        if isinstance(value, str) and len(value) == 10:
            try:
                date.fromisoformat(value)
            except ValueError:
                return _DROP
            return value
        return _DROP
    if kind == "count":
        return len(value) if isinstance(value, list) else _DROP
    return _DROP


def project(event: Event) -> CapturedEvent | None:
    """The allowlisted projection of an event, or None when its name is unknown or its source is wrong."""
    spec = ALLOWLIST.get(event.name)
    if spec is None or event.source != event.name.split(".", 1)[0]:
        log.warning("insights rejected event %s (%s)", event.name, event.id)
        return None
    target_field, target_kind, attr_specs = spec
    payload = event.payload if isinstance(event.payload, dict) else {}

    target: Any = _DROP
    if target_field is not None and target_kind is not None:
        target = _clean(payload.get(target_field), target_kind)
    target_id = None if target is _DROP else str(target)

    attrs: dict[str, str | int | bool] = {}
    for name, (source, kind) in attr_specs.items():
        value = _clean(payload.get(source), kind)
        if value is not _DROP:
            attrs[name] = value

    ref, fp = payload.get("session_ref"), payload.get("session_key_fp")
    if (isinstance(ref, str) and REF_RE.fullmatch(ref) and isinstance(fp, str) and FP_RE.fullmatch(fp)):
        session_ref: str | None = ref
        session_key_fp: str | None = fp
    else:
        session_ref = session_key_fp = None

    actor = payload.get("actor_kind")
    if isinstance(actor, str) and actor in ACTOR_KINDS:
        actor_kind = actor
    else:
        actor_kind = "user" if session_ref is not None else "system"

    return CapturedEvent(
        event_id=event.id, name=event.name, module=event.source, at=event.at, target_id=target_id,
        session_ref=session_ref, session_key_fp=session_key_fp, actor_kind=actor_kind, attrs=attrs)


def visible(rows: Iterable[BreakdownRow], min_sessions: int = MIN_SESSIONS) -> list[BreakdownRow]:
    """Whole-or-nothing release. A group is every row of one (day, event, dimension): it is released only when each
    of its cells holds at least `min_sessions` distinct sessions and so does its residual cell (sessions with no
    value for the dimension; absent, or with no session at all, counts as covered). One small cell withholds the
    whole group, so no released cell, total or overlap lets a reader work a hidden cell out. `n_sessions` is only
    compared with the threshold, never added or subtracted. The `all` row is a group of its own and keeps its own
    threshold. Residual rows are never returned.

    Sector rows are never returned, whatever their counts: they leave only through `release_sector`.
    """
    kept = [r for r in rows if (r.event_name, r.dimension) != SECTOR_BREAKDOWN]
    withheld: set[tuple[object, str, str]] = set()
    for r in kept:
        if r.dimension == "all":
            continue
        small = r.n_sessions < min_sessions
        if r.value == RESIDUAL_VALUE and r.n_sessions == 0:
            small = False
        if small:
            withheld.add((r.day, r.event_name, r.dimension))
    return [r for r in kept
            if r.value != RESIDUAL_VALUE and r.n_sessions >= min_sessions and r.n_sessions > 0
            and (r.dimension == "all" or (r.day, r.event_name, r.dimension) not in withheld)]


def release_sector(rows: Iterable[BreakdownRow], min_sessions: int = MIN_SESSIONS) -> list[BreakdownRow]:
    """The sector rows of each day whose whole breakdown may be shown, sorted by (day, value).

    Takes raw summary rows (any events, any days). A day's sector rows are released only if, on that day:
    (a) the `all` row of search_completed exists and the sector cells' n_events add up to its n_events (every
        search carries a code, `not_asked` included, so the partition is complete);
    (b) every sector cell has at least `min_sessions` distinct sessions;
    (c) every other summary row of search_completed, search_unmet and turn_completed, in every dimension including
        `all`, has at least `min_sessions` sessions: nothing of the day is withheld in any other view.
    Otherwise every sector row of that day is dropped; a missing `all` row fails closed.

    Why not release part of a breakdown: any partial release can be attacked through a known total and the order
    of suppression, and released sector cells (events against sessions) bound any hidden cell of the same searches.
    Whole, on a day where nothing is hidden anywhere, leaves nothing to recover. Each day is judged alone: a held
    cell on another day does not withhold this one.
    """
    sector_event, sector_dim = SECTOR_BREAKDOWN
    by_day: dict[Any, list[BreakdownRow]] = {}
    for row in rows:
        if row.event_name in SECTOR_GATE_EVENTS:
            by_day.setdefault(row.day, []).append(row)
    released: list[BreakdownRow] = []
    for day_rows in by_day.values():
        cells = [r for r in day_rows if (r.event_name, r.dimension) == SECTOR_BREAKDOWN]
        if not cells:
            continue
        totals = [r for r in day_rows if r.event_name == sector_event and r.dimension == "all"]
        if len(totals) != 1 or sum(c.n_events for c in cells) != totals[0].n_events:
            continue
        if any(c.n_sessions < min_sessions or c.n_sessions <= 0 for c in cells):
            continue
        others = [r for r in day_rows if (r.event_name, r.dimension) != SECTOR_BREAKDOWN]
        if any(r.n_sessions < min_sessions or r.n_sessions <= 0 for r in others):
            continue
        released.extend(cells)
    return sorted(released, key=lambda r: (r.day, r.value))
