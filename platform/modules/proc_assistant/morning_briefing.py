"""The morning briefing for the Director General (#88): facts from the contracts, sentences from code.

No model is called. Every figure comes from `proc_contracts` (the day's alert changes) and `proc_or` (the
critical lots, their risks and the save options). The text is one French template, kept under 900 characters
(about 60 seconds at 15 characters per second), and every numeric display it contains is registered as a
grounding fact so the guards can prove it. Nothing is decided, sent or approved here.
"""
import logging
from datetime import date, timedelta

from modules.proc_assistant.contract import (
    BriefingAlert, BriefingAudio, BriefingLot, BriefingSave, MorningBriefing, MorningBriefingFacts,
    MorningBriefingReport,
)
from modules.proc_assistant import labels

log = logging.getLogger(__name__)

MAX_CHARS = 900                    # about 60 seconds at CHARS_PER_SECOND
CHARS_PER_SECOND = 15
MAX_NAMED = 3                      # alerts and critical lots named in the text; the rest is counted
MIN_AUDIO_MS = 45_000              # accepted spoken length
MAX_AUDIO_MS = 75_000
URGENT_LEVELS = frozenset({"escalation", "overdue"})
BF18 = "Information interne, elle ne décide de rien : les décisions restent à valider."
RISKS_UNAVAILABLE = "Risques non calculés ce matin."
SAVE_UNAVAILABLE = "Recommandation non calculée ce matin."
NO_ALERTS = "Pas de nouvelle alerte ce matin."
NO_TURNED = "Pas de lot devenu critique depuis hier."
MONTHS_FR = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre",
             "octobre", "novembre", "décembre")
FIXED_SAVE_FR = {
    "expired": "Les offres de ce lot sont expirées : plus d'action possible.",
    "missing_dates": "Les dates de ce lot manquent : la recommandation n'est pas calculable.",
    "already_safe": "Ce lot est déjà sous le seuil : pas d'action nécessaire.",
    "not_open": "Ce lot n'est pas ouvert : pas d'action.",
}


def plural(k: int, word: str) -> str:
    """French agreement: 0 and 1 take the singular."""
    return f"{k} {word}{'s' if k > 1 else ''}"


def spoken_date(value: date) -> str:
    """French date: « 1er décembre 2026 », « 2 décembre 2026 »."""
    day = "1er" if value.day == 1 else str(value.day)
    return f"{day} {MONTHS_FR[value.month - 1]} {value.year}"


def spoken_due(days_left: int) -> str:
    """« dépassée depuis 2 jours », « aujourd'hui », « demain », « dans 2 jours »."""
    if days_left < 0:
        return f"dépassée depuis {plural(-days_left, 'jour')}"
    if days_left == 0:
        return "aujourd'hui"
    if days_left == 1:
        return "demain"
    return f"dans {plural(days_left, 'jour')}"


def estimated_seconds(text: str) -> int:
    return -(-len(text) // CHARS_PER_SECOND)


class _Displays:
    """The numeric displays the text really carries, in order; they become tool `Fact`s for the grounding check."""

    def __init__(self) -> None:
        self.items: list[tuple[str, str]] = []

    def add(self, display: str, kind: str = "number") -> str:
        if display and all(display != known for known, _ in self.items):
            self.items.append((display, kind))
        return display

    def facts(self) -> list:
        from modules.agent.contract import Fact
        return [Fact(token=f"⟦F{index}⟧", display=display, kind=kind, source="tool", tool="morning_briefing")
                for index, (display, kind) in enumerate(self.items, start=1)]


def _milestone_fr(milestone: str) -> str:
    return labels.MILESTONE.get(milestone, {}).get("fr", milestone)


def _alert_sentence(facts: MorningBriefingFacts, named: int, shown: _Displays) -> str:
    total = len(facts.new_alerts)
    if total == 0:
        return shown.add(NO_ALERTS, "span")
    count = shown.add(f"{total} nouvelle alerte" if total == 1 else f"{total} nouvelles alertes")
    sentence = f"{count} ce matin"
    urgent = sum(1 for a in facts.new_alerts if a.level in URGENT_LEVELS)
    if urgent:
        sentence += f", dont {shown.add(plural(urgent, 'urgente'))}"
    items = []
    for alert in facts.new_alerts[:named]:
        label = shown.add(alert.lot_label, "identifier")
        name = _milestone_fr(alert.milestone) + (" (à confirmer)" if alert.rule_status == "to_confirm" else "")
        milestone = shown.add(name, "identifier")
        due = shown.add(spoken_date(alert.due), "date")
        delay = shown.add(spoken_due(alert.days_left), "span")
        items.append(f"{label}, {milestone}, {due}, {delay}")
    if items:
        sentence += " : " + " ; ".join(items)
    if total > named:
        sentence += f" et {shown.add(plural(total - named, 'autre'))}"
    return sentence + "."


def _turned_sentence(facts: MorningBriefingFacts, named: int, shown: _Displays) -> str:
    total = len(facts.turned_critical)
    if total == 0:
        return NO_TURNED
    count = shown.add(plural(total, "lot"))
    sentence = f"{count} " + ("est devenu critique" if total == 1 else "sont devenus critiques") + " depuis hier"
    items = []
    for lot in facts.turned_critical[:named]:
        label = shown.add(lot.lot_label, "identifier")
        items.append(f"{label}, offre expirée" if lot.expired else f"{label}, risque {shown.add(lot.risk_display)}")
    if items:
        sentence += " : " + " ; ".join(items)
    if total > named:
        sentence += f" et {shown.add(plural(total - named, 'autre'))}"
    return sentence + "."


def _worst_sentence(worst: BriefingLot, shown: _Displays) -> str:
    sentence = f"Le lot le plus exposé est {shown.add(worst.lot_label, 'identifier')} : risque {shown.add(worst.risk_display)}"
    if worst.j120 is not None:
        sentence += f", {shown.add(f'J120 le {spoken_date(worst.j120)}', 'date')}"
    if worst.days_left is not None:
        sentence += f", {shown.add(spoken_due(worst.days_left), 'span')}"
    return sentence + "."


def _save_sentence(save: BriefingSave, shown: _Displays) -> str:
    if save.status == "saved":
        label = shown.add("recommandation simulée", "identifier")
        actions = " ; ".join(shown.add(action, "span") for action in save.actions)
        return f"Pour le sauver, {label} : {actions}."
    if save.status == "cannot_save":
        actions = " ; ".join(shown.add(action, "span") for action in save.actions)
        return ("Les leviers du modèle ne le sauvent pas ; recommandation à confirmer : "
                f"{actions}.")
    return FIXED_SAVE_FR.get(save.status, "Recommandation non calculée ce matin.")


def _render(facts: MorningBriefingFacts, named_alerts: int, named_critical: int) -> tuple[str, _Displays]:
    shown = _Displays()
    parts = [f"Bonjour. Point des marchés du {shown.add(spoken_date(facts.as_of), 'date')}."]
    parts.append(_alert_sentence(facts, named_alerts, shown))
    if not facts.risks_available:
        parts.append(RISKS_UNAVAILABLE)
    else:
        parts.append(_turned_sentence(facts, named_critical, shown))
        if facts.worst is not None:
            parts.append(_worst_sentence(facts.worst, shown))
            if facts.worst_save is not None:
                parts.append(_save_sentence(facts.worst_save, shown))
            elif not facts.save_available:
                parts.append(SAVE_UNAVAILABLE)
    parts.append(BF18)
    return " ".join(parts), shown


def compose_morning_briefing(facts: MorningBriefingFacts) -> MorningBriefing:
    """Render the template, dropping named items from the tail (turned-critical first, then alerts) until the
    text fits MAX_CHARS. Counts, the worst lot, the recommendation and BF18 are never dropped."""
    named_alerts = min(MAX_NAMED, len(facts.new_alerts))
    named_critical = min(MAX_NAMED, len(facts.turned_critical))
    truncated = False
    while True:
        text, shown = _render(facts, named_alerts, named_critical)
        if len(text) <= MAX_CHARS:
            break
        truncated = True
        if named_critical > 0:
            named_critical -= 1
        elif named_alerts > 0:
            named_alerts -= 1
        else:
            break                               # the fixed part alone exceeds the budget: keep it whole
    return MorningBriefing(as_of=facts.as_of, text=text, facts=facts, est_seconds=estimated_seconds(text),
                           truncated=truncated, grounding_facts=shown.facts())


# ---- facts from the contracts -------------------------------------------------------------------------
def _risk_map(lot_ids: list[str], lots: list, as_of: date, settings) -> dict:
    """LotRisk by id, one `proc_or` call per chunk of at most MAX_LOTS_PER_CALL lots."""
    from modules.proc_or import contract as or_contract
    found = {}
    for start in range(0, len(lot_ids), or_contract.MAX_LOTS_PER_CALL):
        chunk = lot_ids[start:start + or_contract.MAX_LOTS_PER_CALL]
        batch = or_contract.lot_risks_and_steps(chunk, settings, lots=lots, as_of=as_of)
        found.update({entry.lot_id: entry.risk for entry in batch.lots})
    return found


def _briefing_lot(risk) -> BriefingLot:
    return BriefingLot(lot_id=risk.lot_id, lot_label=labels.lot_label(risk.n, risk.lot_id, "fr"), risk=risk.risk,
                       risk_display=risk.risk_display, expired="expired" in risk.flags, j120=risk.j120,
                       days_left=risk.days_left, simulated=risk.simulated)


def _alert_of(change) -> BriefingAlert:
    alert = change.alert
    return BriefingAlert(lot_label=labels.lot_label(alert.n, alert.lot_id, "fr"),
                         milestone=_milestone_fr(alert.milestone), level=alert.level, action=change.action,
                         due=alert.due, days_left=alert.days_left, kind=alert.kind, rule_status=alert.rule_status)


def turned_critical(today: list, before: dict) -> list:
    """Today's critical lots (already ranked), kept only when yesterday's risk was not critical or unknown."""
    from modules.proc_or import contract as or_contract
    return [risk for risk in today if or_contract.is_critical(risk)
            and not (risk.lot_id in before and or_contract.is_critical(before[risk.lot_id]))]


def gather_briefing_facts(as_of: date | None = None, *, settings=None) -> MorningBriefingFacts:
    """Read the contracts only. A risk or save failure clears that section; the briefing then says so and
    carries no figure for it."""
    from kernel.config import get_settings
    from modules.proc_contracts import contract as contracts
    from modules.proc_or import contract as or_contract
    as_of = as_of or get_settings().today()
    settings = settings or or_contract.ORSettings()
    new_alerts = [_alert_of(change) for change in contracts.alerts_changed_on(as_of)]
    facts = MorningBriefingFacts(as_of=as_of, new_alerts=new_alerts)
    try:
        tenders = contracts.list_tenders()
        open_ids = sorted({lot.id for lot in tenders if lot.status in or_contract.OPEN_STATUSES},
                          key=or_contract.lot_sort_key)
        today = _risk_map(open_ids, tenders, as_of, settings)
        yesterday = as_of - timedelta(days=1)
        snapshot = contracts.snapshot_as_of(tenders, yesterday)
        before = _risk_map(open_ids, snapshot, yesterday, settings)
    except Exception as e:  # class name only: no data leaves this module
        log.warning("morning briefing risks not computed: %s", type(e).__name__)
        return facts.model_copy(update={"risks_available": False})
    critical = or_contract.rank_critical([today[lot_id] for lot_id in open_ids if lot_id in today])
    turned = turned_critical(critical, before)
    uncomputed = sum(1 for lot_id in open_ids if lot_id not in today or today[lot_id].risk is None)
    facts = facts.model_copy(update={
        "turned_critical": [_briefing_lot(risk) for risk in turned],
        "critical_total": len(critical),
        "worst": _briefing_lot(critical[0]) if critical else None,
        "uncomputed_total": uncomputed,
    })
    if facts.worst is None:
        return facts
    try:
        results = or_contract.save_tender(critical[0].n, or_contract.CRITICAL_THRESHOLD, settings)
        found = next((result for result in results if result.lot_id == critical[0].lot_id), None)
    except Exception as e:  # class name only
        log.warning("morning briefing save not computed: %s", type(e).__name__)
        return facts.model_copy(update={"save_available": False})
    if found is None:
        return facts.model_copy(update={"save_available": False})
    actions: list[str] = []
    if found.status == "saved" and found.options:
        actions = [action.description for action in found.options[0].actions]
    elif found.status == "cannot_save":
        actions = list(found.alternatives)
    return facts.model_copy(update={"worst_save": BriefingSave(status=found.status, actions=actions)})


# ---- speech and delivery ------------------------------------------------------------------------------
def speak_morning_briefing(briefing: MorningBriefing) -> tuple[BriefingAudio | None, str]:
    """Speak at `internal` (the only clearance the TTS models have, D1). Returns the audio and
    spoken | refused | no_voice | failed; never raises, never logs the text."""
    from modules.inference.contract import PolicyBlocked
    from modules.voice import contract as voice
    try:
        synthesis = voice.synthesize(briefing.text, "fr", level="internal", product="rassed")
    except PolicyBlocked:
        log.warning("morning briefing speech refused by the inference policy")
        return None, "refused"
    except Exception as e:  # class name only: messages can carry a URL or a key
        log.warning("morning briefing speech failed: %s", type(e).__name__)
        return None, "failed"
    if synthesis is None:
        log.info("no voice configured for fr: morning briefing sent as text")
        return None, "no_voice"
    try:
        duration = voice.wav_duration_ms(synthesis.audio)
    except Exception as e:
        log.warning("morning briefing audio not readable: %s", type(e).__name__)
        return None, "failed"
    duration_ok = MIN_AUDIO_MS <= duration <= MAX_AUDIO_MS
    if not duration_ok:
        log.warning("morning briefing audio outside 45-75 s: %d ms (still delivered)", duration)
    return BriefingAudio(audio=synthesis.audio, mime_type=synthesis.mime_type, duration_ms=duration,
                         duration_ok=duration_ok), "spoken"


def run_morning_briefing(as_of: date | None = None, *, sender=None, notifier=None) -> MorningBriefingReport:
    """Gather, compose, speak and deliver to `director_general`; text alone when speech is unavailable.
    The report carries no text and no audio."""
    briefing = compose_morning_briefing(gather_briefing_facts(as_of))
    audio, status = speak_morning_briefing(briefing)
    from modules.proc_contracts.contract import send_briefing
    delivery = None
    try:
        delivery = send_briefing(briefing.text, audio=None if audio is None else audio.audio,
                                 mime_type="audio/wav" if audio is None else audio.mime_type,
                                 sender=sender, notifier=notifier)
    except Exception as e:  # the report still says what happened; class name only
        log.warning("morning briefing delivery failed: %s", type(e).__name__)
    return MorningBriefingReport(
        as_of=briefing.as_of, chars=len(briefing.text), est_seconds=briefing.est_seconds,
        truncated=briefing.truncated, audio=status,
        duration_ms=None if audio is None else audio.duration_ms,
        duration_ok=None if audio is None else audio.duration_ok,
        delivery=delivery,
    )
