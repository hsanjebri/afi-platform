"""Alert notifications to AFI staff (#47): one short French message per role, for new alerts and level changes.

Internal information only: a message decides nothing and replaces no human step (BF18). It names the tender
and lot by number, the milestone, the level, the due date, the days left and the rule type, plus a link to the
alert screen. It never carries a bidder or awardee name, an amount, an object or a person's data: the text is
built from those fields alone, never from the stored French message.

When to send: the day's sync wrote a `raised` or `level_changed` history row for the alert and no `notified`
row for that role follows it. A rerun on the same day therefore sends nothing new; an alert that is only seen
again (unchanged, or active again after being closed) sends nothing. Each send is written to the alert history
(`notified`, or `notify_failed` after the retries), never blocking the sync that came before.
"""
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Protocol

from modules.proc_contracts.contract import AlertHistoryEntry, NotificationReport, NotifyTestResult, StoredAlert

log = logging.getLogger(__name__)

ATTEMPTS = 3                     # one send and two retries
BACKOFF_S = (1.0, 2.0)           # wait before retry 1 and retry 2
TRIGGERS = ("raised", "level_changed", "evidence_changed")   # the last one only ever on an integrity row
ALERTS_PATH = "/fr/rassed/alerts"
INTEGRITY_PATH = "/fr/rassed/alerts/integrite"
INTEGRITY_ROLES = ("director_general",)

LEVEL_TITLE = {"reminder": "Rappel", "due": "Échéance", "overdue": "Retard", "escalation": "Escalade"}
MILESTONE_FR = {
    "j60": "J60 (point de contrôle)",
    "j120_minus_45": "J120 − 45 (point de contrôle)",
    "j90": "J90 (point de contrôle)",
    "j120": "J120, fin de validité des offres",
    "control_commission_opinion": "avis de la commission de contrôle (art. 72)",
    "works_statement_acceptance": "acceptation du décompte provisoire (art. 101)",
    "supplies_services_acceptance": "réception des fournitures ou services livrés (art. 101)",
    "payment_refusal_notice": "notification d'un refus de paiement (art. 102)",
    "payment_order": "ordonnancement du paiement (art. 103)",
    "payment_by_accountant": "paiement par le comptable public (art. 103)",
    "final_settlement_submission": "établissement du décompte définitif (art. 104)",
    "final_settlement_review": "examen du décompte définitif par la commission (art. 104)",
}
KIND_FR = {"legal": "légale", "contractual": "contractuelle", "internal": "interne",
           "recommendation": "recommandation"}
RULE_STATUS_FR = {"active": "", "to_confirm": ", à confirmer", "inactive": ", inactive"}
FOOTER = "Information interne AFI : ce message ne décide rien."
INTEGRITY_FOOTER = "Information interne AFI : signal à examiner, pas une accusation ; ce message ne décide rien."
INTEGRITY_FR = {
    "integrity_split_min": "fractionnement possible (seuil bas)",
    "integrity_split_max": "fractionnement possible (seuil haut)",
    "integrity_single_offer": "offre unique",
    "integrity_low_offer": "offre anormalement basse",
}


class NotificationFailed(Exception):
    """A send failed. The reason is safe to log: an HTTP status or an exception class, never a token or URL."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class Notifier(Protocol):
    """Port: sends one plain-text message to the chat configured for a role."""
    channel: str

    def roles(self) -> frozenset[str]: ...
    def send(self, role: str, text: str) -> None: ...   # raises NotificationFailed


# ---- text -------------------------------------------------------------------------------
def _plural(k: int, word: str) -> str:
    return f"{k} {word}{'s' if k > 1 else ''}"


def label(alert: StoredAlert) -> str:
    """"AO 11, lot 2" from the lot id ("11.2"); never the tender's object."""
    _, _, index = alert.lot_id.partition(".")
    return f"AO {alert.n}, lot {index}" if index else f"AO {alert.n}"


def days_phrase(days_left: int) -> str:
    if days_left > 0:
        return f"dans {_plural(days_left, 'jour')}"
    if days_left == 0:
        return "aujourd'hui (0 jour restant)"
    return f"dépassée de {_plural(-days_left, 'jour')}"


def integrity_label(alert: StoredAlert) -> str:
    """"AO 11, lot 2" for a lot id ("11.2" or "11"), "Plan, ligne 7" for a plan-line id (it starts with a letter)."""
    return label(alert) if alert.lot_id[:1].isdigit() else f"Plan, ligne {alert.n}"


def integrity_text(alert: StoredAlert, trigger: str | None, base_url: str = "") -> str:
    """The integrity message: tender or plan line number, rule name, label and status, a link. Built from the
    milestone, the number, the lot id and the rule fields only, never from `evidence` or `message`: no amount, no
    estimate, no ratio, no title, no name."""
    title = "Signal d'intégrité à examiner" + (" (mis à jour)" if trigger == "evidence_changed" else "")
    lines = [
        f"Rassed · {title}",
        f"{integrity_label(alert)} : {INTEGRITY_FR.get(alert.milestone, 'signal')}",
        f"Règle {KIND_FR[alert.kind]}{RULE_STATUS_FR[alert.rule_status]}",
    ]
    if base_url:
        lines.append(base_url + INTEGRITY_PATH)
    lines.append(INTEGRITY_FOOTER)
    return "\n".join(lines)


def alert_text(alert: StoredAlert, base_url: str = "", trigger: str | None = None) -> str:
    if alert.family == "integrity":
        return integrity_text(alert, trigger, base_url)
    lines = [
        f"Rassed · {LEVEL_TITLE[alert.level]}",
        f"{label(alert)} : {MILESTONE_FR.get(alert.milestone, alert.milestone)}",
        f"Échéance : {alert.due:%d/%m/%Y}, {days_phrase(alert.days_left)}",
        f"Règle {KIND_FR[alert.kind]}{RULE_STATUS_FR[alert.rule_status]}",
    ]
    if base_url:
        lines.append(base_url + ALERTS_PATH)
    lines.append(FOOTER)
    return "\n".join(lines)


def notify_test_text(role: str, base_url: str = "") -> str:
    lines = ["TEST · Rassed", f"Message d'essai pour le rôle {role} : aucune alerte réelle."]
    if base_url:
        lines.append(base_url + ALERTS_PATH)
    lines.append(FOOTER)
    return "\n".join(lines)


# ---- history notes (French; also how a rerun knows what was sent) ---------------------------
def _sent_prefix(role: str) -> str:
    return f"Telegram : message envoyé au rôle {role} "


def sent_note(role: str, level: str) -> str:
    return _sent_prefix(role) + f"(niveau {LEVEL_TITLE[level].lower()})."


def failed_note(role: str, reason: str) -> str:
    return f"Telegram : échec de l'envoi au rôle {role} après {ATTEMPTS} essais ({reason})."


# ---- sending ------------------------------------------------------------------------------
def send_with_retry(notifier: Notifier, role: str, text: str,
                    sleep: Callable[[float], None] = time.sleep) -> str | None:
    """None when sent, else the reason of the last failure (after two retries with backoff)."""
    reason = "unknown"
    for attempt in range(ATTEMPTS):
        try:
            notifier.send(role, text)
            return None
        except NotificationFailed as e:
            reason = e.reason
        except Exception as e:  # an adapter bug must not stop the other sends; class name only
            reason = type(e).__name__
        if attempt < ATTEMPTS - 1:
            log.info("alert notification attempt %d failed (%s), retrying", attempt + 1, reason)
            sleep(BACKOFF_S[attempt])
    return reason


def _default_notifier() -> tuple[Notifier | None, str]:
    from modules.proc_contracts.adapters import telegram
    settings = telegram.TelegramSettings()
    return telegram.from_settings(settings), telegram.web_base_url(settings)


def _trigger(history: list[AlertHistoryEntry], as_of: date) -> AlertHistoryEntry | None:
    """The day's system row that calls for a message, if any (the latest one). One rule, shared with
    `alerts_changed_on`."""
    from modules.proc_contracts.service import trigger_row
    return trigger_row(history, as_of)


def notify_alerts(as_of: date, repo, notifier: Notifier | None = None, base_url: str | None = None,
                  sleep: Callable[[float], None] = time.sleep,
                  now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> NotificationReport:
    if notifier is None:
        notifier, default_url = _default_notifier()
        base_url = default_url if base_url is None else base_url
    if notifier is None:
        log.info("Telegram not configured (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_IDS): no alert notification sent")
        return NotificationReport(as_of=as_of, configured=False)
    base_url = base_url or ""
    report = NotificationReport(as_of=as_of, configured=True)
    missing_roles: set[str] = set()
    from modules.proc_contracts.service import repair_audit_trail
    for alert in repo.list_stored_alerts():
        if alert.status == "resolved":
            continue
        history = repo.alert_history(alert.id)
        trigger = _trigger(history, as_of)
        if trigger is None:
            continue
        later = [h for h in history if (h.id or 0) > (trigger.id or 0) and h.action == "notified"]
        text = alert_text(alert, base_url, trigger.action)
        audience = [r for r in alert.audience if r in INTEGRITY_ROLES] if alert.family == "integrity" \
            else alert.audience
        for role in audience:
            if any((h.note or "").startswith(_sent_prefix(role)) for h in later):
                report.already_sent += 1
                continue
            if role not in notifier.roles():
                missing_roles.add(role)
                report.no_chat += 1
                continue
            reason = send_with_retry(notifier, role, text, sleep)
            if reason is None:
                entry = AlertHistoryEntry(at=now(), action="notified", by=None, note=sent_note(role, alert.level))
                report.sent += 1
            else:
                log.warning("alert notification failed after %d attempts: alert=%s role=%s reason=%s",
                            ATTEMPTS, alert.id, role, reason)
                entry = AlertHistoryEntry(at=now(), action="notify_failed", by=None, note=failed_note(role, reason))
                report.failed += 1
            rows = repo.append_alert_history(alert.id, [entry])
            try:
                repair_audit_trail(repo, alert_ids=[alert.id], event_ids=[],
                                   fresh_history_ids=frozenset(r.id for r in rows))
            except Exception as e:  # the next repair pass writes it; never stop the other sends
                log.warning("audit entry for an alert notification not written: %s", type(e).__name__)
    if missing_roles:
        log.info("no Telegram chat configured for role(s): %s", ", ".join(sorted(missing_roles)))
    return report


def notify_test(role: str, notifier: Notifier | None = None, base_url: str | None = None,
                sleep: Callable[[float], None] = time.sleep) -> NotifyTestResult:
    if notifier is None:
        notifier, default_url = _default_notifier()
        base_url = default_url if base_url is None else base_url
    if notifier is None:
        return NotifyTestResult(role=role, sent=False, reason="not_configured")
    if role not in notifier.roles():
        return NotifyTestResult(role=role, sent=False, reason="no_chat_for_role")
    reason = send_with_retry(notifier, role, notify_test_text(role, base_url or ""), sleep)
    return NotifyTestResult(role=role, sent=reason is None, reason=reason)
