"""Fixtures shared by the morning-briefing tests: invented alerts, lots and save results only."""
from datetime import date

from modules.proc_assistant.contract import BriefingAlert, BriefingLot, BriefingSave, MorningBriefingFacts

AS_OF = date(2026, 12, 1)
AWARDEE = "Société Fictive Alpha SARL"      # present in the fixtures, never in the text
AMOUNT = 1234567.891


def alert(lot_label: str = "AO 11, lot 2", milestone: str = "J120", level: str = "due", action: str = "raised",
          due: date = date(2026, 12, 2), days_left: int = 1, kind: str = "contractual") -> BriefingAlert:
    return BriefingAlert(lot_label=lot_label, milestone=milestone, level=level, action=action, due=due,
                         days_left=days_left, kind=kind)


def lot(lot_id: str = "12", lot_label: str = "AO 12", risk: float | None = 0.9, risk_display: str = "90 % (simulé)",
        expired: bool = False, j120: date | None = date(2026, 12, 8), days_left: int | None = 7,
        simulated: bool = True) -> BriefingLot:
    return BriefingLot(lot_id=lot_id, lot_label=lot_label, risk=risk, risk_display=risk_display, expired=expired,
                       j120=j120, days_left=days_left, simulated=simulated)


def save(status: str = "saved", actions: list[str] | None = None) -> BriefingSave:
    return BriefingSave(status=status, actions=list(actions if actions is not None else [
        "Signer le contrat au plus tard 10 jours après le CA"]))


def facts(**over) -> MorningBriefingFacts:
    base = dict(
        as_of=AS_OF,
        new_alerts=[alert()],
        turned_critical=[lot("11.2", "AO 11, lot 2", 0.8, "80 % (simulé)", j120=date(2026, 12, 10), days_left=9)],
        critical_total=1,
        worst=lot(),
        worst_save=save(),
    )
    base.update(over)
    return MorningBriefingFacts(**base)


FULL_TEXT = (
    "Bonjour. Point des marchés du 1er décembre 2026. "
    "1 nouvelle alerte ce matin : AO 11, lot 2, J120, 2 décembre 2026, demain. "
    "1 lot est devenu critique depuis hier : AO 11, lot 2, risque 80 % (simulé). "
    "Le lot le plus exposé est AO 12 : risque 90 % (simulé), J120 le 8 décembre 2026, dans 7 jours. "
    "Pour le sauver, recommandation simulée : Signer le contrat au plus tard 10 jours après le CA. "
    "Information interne, elle ne décide de rien : les décisions restent à valider."
)
