"""Word documents of the trust gate, built by code with python-docx (no template file, no model call).

Until a draft is validated, every page carries « PROJET À VALIDER — ne pas envoyer ». A validated draft carries who
validated it and when, and still says that a person signs and sends it: Rassed sends nothing.
"""
from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from modules.proc_drafts.contract import Draft

NAVY = RGBColor(0x17, 0x59, 0x8B)
CRITICAL = RGBColor(0xE9, 0x4E, 0x1B)
ORGANISATION = "Agence Foncière Industrielle"
BANNER_PENDING = "PROJET À VALIDER — ne pas envoyer"
FIXED_CREATED = datetime(2026, 1, 1)  # core property pinned: the same draft gives the same bytes
BLANK = "………………… (à compléter à la main)"
MINUTES_SCOPE_NOTE = ("Ce procès-verbal consigne le déroulement de la séance d'ouverture ; Rassed ne propose ni "
                      "attribution ni élimination, l'évaluation des offres relève de la commission compétente.")
NATURE_LABEL = {"ordinary": "ordinaire", "simplified": "simplifiée", "framework": "accord-cadre"}
STATUS_LABEL = {"to_confirm": "à confirmer (catalogue non confirmé)", "active": "actif"}
RULE_KIND_LABEL = {"legal": "légal", "contractual": "contractuel", "internal": "interne",
                   "recommendation": "recommandation"}
VERSION_NOT_HELD = "version : non renseignée au catalogue"
HAND_FILLED_HEADING = "À compléter par la commission — information non tenue par Rassed"
HAND_FILLED_LINES = (
    "Composition de la commission et quorum",
    "Nombre de plis reçus par lot",
    "Liste des soumissionnaires",
    "Pièces exigées par le cahier des charges",
    "Garanties prévues par le cahier des charges, le cas échéant",
    "Lieu de la séance",
)


def _date_fr(iso: str | None) -> str:
    return "—" if not iso else date.fromisoformat(iso).strftime("%d/%m/%Y")


def _held_date(iso: str | None) -> str:
    """Like _date_fr, but a date nobody holds is a blank to fill in by hand, never a dash."""
    return BLANK if not iso else date.fromisoformat(iso).strftime("%d/%m/%Y")


def _held(value) -> str:
    return BLANK if value is None or value == "" else str(value)


def _money(value) -> str:
    """Amounts in TND with a narrow no-break space between thousands and 3 decimals (millimes)."""
    return f"{float(value):,.3f}".replace(",", " ").replace(".", ",") + " TND"


def file_name(draft: Draft) -> str:
    state = "valide" if draft.status == "validated" else "projet"
    return f"{draft.kind}-{draft.id}-v{draft.version}-{state}.docx"


def _banner(doc, draft: Draft) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    if draft.status == "validated":
        when = draft.decided_at.strftime("%d/%m/%Y %H:%M") if draft.decided_at else "—"
        run = p.add_run(f"Validé par {draft.decided_by} le {when} — à signer et envoyer par une personne")
        run.font.color.rgb = NAVY
    elif draft.status == "discarded":
        run = p.add_run("PROJET ÉCARTÉ — ne pas utiliser")
        run.font.color.rgb = CRITICAL
    else:
        run = p.add_run(BANNER_PENDING)
        run.font.color.rgb = CRITICAL
    run.bold = True
    run.font.size = Pt(12)


def _header(doc, draft: Draft) -> None:
    head = doc.sections[0].header.paragraphs[0]
    head.text = f"{ORGANISATION} · Rassed · {draft.label if draft.status == 'pending' else draft.status}"
    title = doc.add_paragraph()
    run = title.add_run(ORGANISATION)
    run.bold = True
    run.font.size = Pt(14)
    run.font.color.rgb = NAVY


def _reminder(doc, f: dict) -> None:
    doc.add_paragraph(f"À : {f.get('recipient') or 'Service des marchés'}")
    doc.add_paragraph(f"Objet : {f.get('subject') or 'Relance'}")
    doc.add_paragraph("Madame, Monsieur,")
    days = int(f["days_left"])
    if days > 0:
        timing = f"arrive à échéance le {_date_fr(f['due'])}, dans {days} jour{'s' if days > 1 else ''}"
    elif days == 0:
        timing = f"arrive à échéance aujourd'hui, le {_date_fr(f['due'])}"
    else:
        timing = f"est dépassée depuis le {_date_fr(f['due'])} ({-days} jour{'s' if -days > 1 else ''})"
    doc.add_paragraph(
        f"Pour l'appel d'offres {f['tender_label']}, l'étape « {f['milestone_label']} » {timing}. "
        f"Niveau d'alerte : {f['level_label']}.")
    rule = f"Règle appliquée : {f['rule_kind']} — {f['source']}"
    if f.get("legal_reference"):
        rule += f" ({f['legal_reference']})"
    doc.add_paragraph(rule + ".")
    if f.get("extra_paragraph"):
        doc.add_paragraph(f["extra_paragraph"])
    doc.add_paragraph("Nous vous remercions de bien vouloir faire le nécessaire dans les meilleurs délais.")
    doc.add_paragraph("Veuillez agréer, Madame, Monsieur, l'expression de nos salutations distinguées.")


def _penalty(doc, f: dict) -> None:
    doc.add_paragraph(f"À : {f.get('supplier') or 'Titulaire du marché'}")
    doc.add_paragraph(f"Copie : {f.get('recipient') or 'Service des marchés'}")
    doc.add_paragraph(f"Objet : {f.get('subject') or 'Pénalités de retard'}")
    if f.get("sample"):
        doc.add_paragraph("Données d'exécution d'exemple (simulé) : ce courrier sert de démonstration.")
    doc.add_paragraph("Madame, Monsieur,")
    doc.add_paragraph(
        f"Le marché {f['contract_ref']} ({f['tender_label']}) prévoyait une exécution au plus tard le "
        f"{_date_fr(f['due'])}. Elle a été constatée le {_date_fr(f['delivered'])}, soit "
        f"{int(f['days_late'])} jour{'s' if int(f['days_late']) > 1 else ''} de retard.")
    table = doc.add_table(rows=0, cols=2)
    for label, value in (
        ("Montant hors TVA", _money(f["amount_excl_vat"])),
        ("Taux journalier", str(f["daily_rate"])),
        ("Jours de retard", str(int(f["days_late"]))),
        ("Calcul", str(f["formula"])),
        ("Plafond (5 % du montant)", _money(f["cap"])),
        ("Pénalité retenue", _money(f["penalty"]) + (" (plafonnée)" if f["capped"] else "")),
        *((("Déjà payé", _money(f["paid"])), ("Reste à payer", _money(f["remaining_to_pay"])))
          if "remaining_to_pay" in f else ()),
    ):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, value
    doc.add_paragraph(f"Base : {f['source']}.")
    if f.get("extra_paragraph"):
        doc.add_paragraph(f["extra_paragraph"])
    doc.add_paragraph("Ce montant sera retenu conformément aux clauses du marché.")
    doc.add_paragraph("Veuillez agréer, Madame, Monsieur, l'expression de nos salutations distinguées.")


def _rule_lines(doc, label: str, item: dict, *, no_period: bool = False) -> None:
    """A catalogue rule as Rassed holds it: kind, status and source as held, never a version."""
    doc.add_paragraph(label)
    if item["rule_id"] is None:
        doc.add_paragraph("Procédure non identifiée : la règle de convocation n'est pas déterminée.")
        return
    doc.add_paragraph(f"Nature de la règle : {RULE_KIND_LABEL.get(item['kind'], item['kind'])}")
    doc.add_paragraph(f"Source : {item['source']} ({VERSION_NOT_HELD})")
    doc.add_paragraph(f"Statut : {STATUS_LABEL.get(item['status'], item['status'])}")
    due = f"Date limite : {_held_date(item['due'])}"
    doc.add_paragraph(due + (" — délai fixé par la commission" if no_period else ""))


def _identification(doc, f: dict, *, place: bool) -> None:
    doc.add_paragraph(f"Appel d'offres : {f['tender_label']}")
    doc.add_paragraph(f"Référence : {_held(f['reference'])}")
    doc.add_paragraph(f"Objet : {_held(f['object'])}")
    doc.add_paragraph(f"Procédure : {_held(NATURE_LABEL.get(f['nature'], f['nature']))}")
    varies = " — différentes selon les lots, voir le tableau" if f["opening_varies"] else ""
    doc.add_paragraph(f"Date d'ouverture : {_held_date(f['opening'])}" + (varies if f["opening"] is None else ""))
    doc.add_paragraph(f"Heure : {_held(f['opening_time'])}" + (varies if f["opening_time"] is None else ""))
    if place:
        doc.add_paragraph(f"Lieu de la séance : {BLANK}")


def _lots_table(doc, f: dict, *, minutes: bool) -> None:
    columns = ["Lot", "Libellé", "Date d'ouverture", "Heure"] + (["Plis reçus", "Observations"] if minutes else [])
    table = doc.add_table(rows=1, cols=len(columns))
    for cell, name in zip(table.rows[0].cells, columns):
        cell.text = name
    for lot in f["lots"]:
        values = [lot["id"], _held(lot["label"]), _held_date(lot["opening"]), _held(lot["opening_time"])]
        if minutes:
            values += [BLANK, BLANK]
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value


def _opening_checklist(doc, f: dict) -> None:
    doc.add_paragraph("Liste de contrôle d'ouverture des plis")
    _identification(doc, f, place=False)
    _lots_table(doc, f, minutes=False)
    for item in f["checks"]:
        _rule_lines(doc, "Convocation de la commission", item)
    _rule_lines(doc, "Période pour les pièces manquantes", f["missing_documents"], no_period=True)
    doc.add_paragraph(HAND_FILLED_HEADING)
    for line in HAND_FILLED_LINES:
        doc.add_paragraph(f"{line} : {BLANK}")
    if f.get("observations"):
        doc.add_paragraph(f["observations"])


def _opening_minutes(doc, f: dict) -> None:
    doc.add_paragraph("Procès-verbal d'ouverture des plis")
    _identification(doc, f, place=True)
    doc.add_paragraph(f"Membres présents : {BLANK}")
    _lots_table(doc, f, minutes=True)
    _rule_lines(doc, "Période pour les pièces manquantes", f["missing_documents"], no_period=True)
    if f.get("observations"):
        doc.add_paragraph(f["observations"])
    doc.add_paragraph(MINUTES_SCOPE_NOTE)
    doc.add_paragraph("Signatures des membres de la commission : à apposer à la main après validation")
    doc.add_paragraph(BLANK)


SYNTHESIS_SCOPE_NOTE = ("Risques simulés par la plateforme (Monte Carlo), ce ne sont pas des mesures. Document "
                        "préparé par Rassed : rien n'est envoyé ni signé sans validation par une personne.")


def _more(k: int) -> str:
    return f"+ {k} autre" + ("s" if k > 1 else "")


def _dg_synthesis(doc, f: dict) -> None:
    doc.add_paragraph(f"Situation au {_date_fr(f['as_of'])}")
    doc.add_paragraph(f"Lots ouverts : {f['open_lots']} ; lots critiques : {f['critical_total']} ; "
                      f"alertes en cours : {f['alerts_total']} dont urgentes : {f['alerts_urgent']}.")
    doc.add_paragraph("Lots critiques")
    if f["critical"]:
        table = doc.add_table(rows=1, cols=4)
        for cell, name in zip(table.rows[0].cells, ("Lot", "Risque", "J120", "Étape bloquante")):
            cell.text = name
        for lot in f["critical"]:
            risk = lot["risk_display"] + (" — offres expirées" if lot["expired"] else "")
            values = (lot["lot"], risk, _date_fr(lot["j120"]), lot["step"])
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
    else:
        doc.add_paragraph("Aucun lot critique.")
    if f["not_listed"]:
        doc.add_paragraph(f"Non listés : {f['not_listed']}")
    if f["uncomputed_total"]:
        shown = f["uncomputed"]
        line = "Risque non calculable (données manquantes) : " + ", ".join(shown)
        if f["uncomputed_total"] > len(shown):
            line += f" {_more(f['uncomputed_total'] - len(shown))}"
        doc.add_paragraph(line)
    doc.add_paragraph("Alertes en cours")
    if not f["alerts"]:
        doc.add_paragraph("Aucune alerte en cours.")
    for alert in f["alerts"]:
        parts = [alert["message"], f"règle : {alert['kind_label']}"]
        parts += alert["qualifications"]
        if alert["article"]:
            parts.append(f"art. {alert['article']}, version {alert['version']}")
        doc.add_paragraph(" — ".join(parts))
    if f["alerts_total"] > len(f["alerts"]):
        doc.add_paragraph(_more(f["alerts_total"] - len(f["alerts"])))
    doc.add_paragraph("Actions recommandées")
    for rec in f["recommendations"]:
        parts = [f"[{rec['label']}] {rec['lot']} : {rec['text']}"]
        if rec["risk_display"]:
            parts.append(rec["risk_display"])
        parts += rec["alternatives"]
        doc.add_paragraph(" — ".join(parts))
    if f["recommendations_note"]:
        doc.add_paragraph(f["recommendations_note"])
    doc.add_paragraph(SYNTHESIS_SCOPE_NOTE)
    if f.get("observations"):
        doc.add_paragraph(f["observations"])


PREPARATION_SCOPE_NOTE = "Ce document ne lance, ne publie ni n'attribue aucun marché."
TO_CONFIRM = "à confirmer"
SIMULATED = "simulé"
NATURE_FR = {"works": "travaux", "supplies": "fournitures", "services": "services", "studies": "études"}
CATEGORY_FR = {"works": "travaux", "it_telecom_studies_and_supplies": "informatique, télécoms, études et fournitures",
               "other_supplies_and_services": "autres fournitures et services", "other_studies": "autres études"}
STEP_FR = {"publication": "Publication", "commission_invitation": "Convocation de la commission",
           "opening": "Ouverture des plis", "evaluation": "Évaluation", "approval": "Approbation",
           "notification": "Notification", "j60": "J60", "j90": "J90", "j120": "J120 (fin de validité des offres)"}
REASON_FR = {
    "no_uniform_period": "aucun délai uniforme fixé par le texte",
    "inactive_until_afi_note": "règle interne inactive dans l'attente de la note de l'AFI",
    "no_rule_in_catalogue": "aucune règle au catalogue",
    "planned_opening_unknown": "date d'ouverture prévue non renseignée",
    "holidays_unknown_for_year": "jours fériés de l'année non connus",
    "procedure_to_confirm": "procédure à confirmer",
}
PLAN_CHECK_FR = {"found": "ligne trouvée au plan annuel", "not_found": "aucune ligne trouvée au plan annuel",
                 "to_decide": "plusieurs lignes proches : à trancher par une personne",
                 "plan_not_loaded": "plan annuel non chargé"}


def _step_due(step: dict) -> str:
    if step.get("due"):
        text = _date_fr(step["due"])
    else:
        reason = REASON_FR.get(step.get("reason_if_none") or "", step.get("reason_if_none") or "")
        text = f"{TO_CONFIRM} ({reason})" if reason else TO_CONFIRM
    flags = step.get("flags") or []
    if step.get("due"):
        if any(f.startswith("holidays_unknown_for_year") for f in flags):
            text += f" ({REASON_FR['holidays_unknown_for_year']})"
        elif "to_confirm" in flags:
            text += f" ({TO_CONFIRM})"  # a date from a rule or calendar nobody has confirmed yet
    return f"{text} — {SIMULATED}" if "simulated" in flags else text


def _preparation_checklist(doc, f: dict) -> None:
    doc.add_paragraph("Liste de préparation d'un marché")
    doc.add_paragraph(f"Situation au {_date_fr(f['as_of'])}")
    doc.add_paragraph(f"Objet : {_held(f['object'])}")
    doc.add_paragraph(f"Nature : {NATURE_FR.get(f['nature'], f['nature'])} ; catégorie : "
                      f"{CATEGORY_FR.get(f['category'], f['category'])}")
    doc.add_paragraph(f"Montant estimé TTC (confidentiel) : "
                      f"{_money(f['estimated_ttc']) if f['estimated_ttc'] is not None else BLANK}")
    doc.add_paragraph(f"Quantité : {_held(f['quantity'])} ; lots : {_held(f['lots'])}")
    doc.add_paragraph(f"Livraison souhaitée : {_held_date(f['delivery_by'])}")
    doc.add_paragraph(f"Ouverture des plis prévue : {_held_date(f['planned_opening'])}")
    doc.add_paragraph(f"Ligne budgétaire : {_held(f['budget_line'])}")
    declared = {True: "oui", False: "non", None: "non renseigné"}[f["in_plan_declared"]]
    check = f["plan_check"]
    verdict = PLAN_CHECK_FR.get(check["status"], check["status"]) if check else TO_CONFIRM
    doc.add_paragraph(f"Inscrit au plan annuel : déclaré {declared} ; vérification : {verdict}")
    doc.add_paragraph(f"Procédure : {f['procedure'] or TO_CONFIRM} ; commission compétente : "
                      f"{f['committee'] or TO_CONFIRM}")
    for citation in f["citations"]:
        parts = [f"art. {citation['article']}" if citation.get("article") else f"article {TO_CONFIRM}"]
        parts.append(f"version {citation['version']}" if citation.get("version") else f"version {TO_CONFIRM}")
        parts.append(RULE_KIND_LABEL.get(citation.get("label", ""), citation.get("label", "")))
        doc.add_paragraph(" — ".join(parts))
    doc.add_paragraph("Plan des étapes")
    table = doc.add_table(rows=1, cols=3)
    for cell, name in zip(table.rows[0].cells, ("Étape", "Échéance", "Nature de la règle")):
        cell.text = name
    for step in f["steps"]:
        values = (STEP_FR.get(step["step"], step["step"]), _step_due(step),
                  RULE_KIND_LABEL.get(step.get("label", ""), step.get("label", "")))
        for cell, value in zip(table.add_row().cells, values):
            cell.text = value
    doc.add_paragraph("Documents à préparer")
    for item in f["documents"]:
        where = (f"art. {item['article']}, version {item['version']}" if item.get("article") and item.get("version")
                 else f"article {TO_CONFIRM}")
        doc.add_paragraph(f"{item['title']} — {where} — {RULE_KIND_LABEL.get(item.get('label', ''), '')}")
    if f["skipped"]:
        doc.add_paragraph("Informations non renseignées : " + ", ".join(f["skipped"]))
    doc.add_paragraph(PREPARATION_SCOPE_NOTE)
    if f.get("observations"):
        doc.add_paragraph(f["observations"])


FORMAL_NOTICE_BASIS = "Base : clauses du marché (contractuel). Seuils d'analyse internes, à valider par l'AFI."
FORMAL_NOTICE_RECOMMENDED = "L'analyse d'exécution recommande de préparer une mise en demeure."
FORMAL_NOTICE_REQUESTED = ("Ce courrier est préparé à la demande d'une personne ; l'analyse recommande d'abord "
                           "un planning de rattrapage.")
FORMAL_NOTICE_NO_DEDUCTION = "Ce courrier n'opère aucune retenue."
FORMAL_NOTICE_CLOSING = "Ce courrier est un projet : Rassed n'envoie rien ; une personne le signe et l'envoie."
NOT_COMPUTABLE = "non calculable"


def _pct_fr(value) -> str:
    return str(value).replace(".", ",") + " %"


def _days(n: int) -> str:
    return f"{n} jour{'s' if n > 1 else ''}"


def _notice_exposure(exposure: dict) -> list[str]:
    """The indicative penalty, as the analysis computed it. A penalty that cannot be computed is never shown as 0."""
    if exposure.get("penalty") is None:
        return [str(exposure["message"])]
    lines = [f"À titre indicatif, si le retard projeté se confirmait ({_days(int(exposure['days']))}), la pénalité "
             f"serait estimée à {_money(exposure['penalty'])}"
             + (" (plafonnée à 5 %)" if exposure.get("capped") else "") + " (simulé). " + FORMAL_NOTICE_NO_DEDUCTION]
    if exposure.get("formula"):
        lines.append(f"Calcul : {exposure['formula']}")
    return lines


def _formal_notice(doc, f: dict) -> None:
    doc.add_paragraph(f"À : {f.get('supplier') or 'Titulaire du marché'}")
    doc.add_paragraph(f"Copie : {f.get('recipient') or 'Service des marchés'}")
    doc.add_paragraph(f"Objet : {f.get('subject') or 'Mise en demeure'}")
    if f.get("sample"):
        doc.add_paragraph("Données d'exécution d'exemple (simulé) : ce courrier sert de démonstration.")
    doc.add_paragraph(f"Mise en demeure — marché {f['contract_ref']} ({f['tender_label']})")
    doc.add_paragraph("Madame, Monsieur,")
    delay = f["projected_delay_days"]
    past = f["days_past_end"]
    end = _date_fr(f["contractual_end"])
    if past is not None:
        end += f" (dépassée de {_days(int(past))})" if past else " (non dépassée ou échéance aujourd'hui)"
    table = doc.add_table(rows=0, cols=2)
    for label, value in (
        ("Situation au", _date_fr(f["as_of"])),
        ("Délai consommé", _pct_fr(f["time_consumed"])),
        ("Avancement physique", _pct_fr(f["physical_progress"])),
        ("Écart (délai − avancement)", f"{str(f['gap_points']).replace('.', ',')} points"),
        ("Situation", f"{f['status_label']} — {f['status_rule']}"),
        ("Fin contractuelle", end),
        ("Retard projeté", NOT_COMPUTABLE if delay is None else _days(int(delay))),
        ("Fin projetée", NOT_COMPUTABLE if not f["projected_end"] else _date_fr(f["projected_end"])),
    ):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, value
    for line in _notice_exposure(f["exposure"]):
        doc.add_paragraph(line)
    doc.add_paragraph(FORMAL_NOTICE_RECOMMENDED if f["recommended"] else FORMAL_NOTICE_REQUESTED)
    doc.add_paragraph(f"Nous vous demandons de nous remettre un planning de rattrapage daté dans un délai de "
                      f"{BLANK} jours.")
    for rec in f["recommendations"]:
        doc.add_paragraph(f"{rec['text']} (recommandation)")
    doc.add_paragraph(FORMAL_NOTICE_BASIS)
    doc.add_paragraph(str(f["threshold_note"]))
    if f.get("extra_paragraph"):
        doc.add_paragraph(f["extra_paragraph"])
    doc.add_paragraph(FORMAL_NOTICE_CLOSING)
    doc.add_paragraph("Veuillez agréer, Madame, Monsieur, l'expression de nos salutations distinguées.")


WEEKLY_SCOPE_NOTE = ("Note préparée par code chaque lundi. Les lignes « simulé » reposent sur des contrats d'exemple "
                     "ou sur un calendrier supposé : ce ne sont pas des données de l'AFI. Rien n'est envoyé ni "
                     "signé sans validation par une personne.")
SESSION_KIND_FR = {"commission": "commission", "board": "conseil d'administration"}


def _dash(value) -> str:
    """A figure nobody holds is shown as a dash, never guessed."""
    return "—" if value is None or value == "" else str(value)


def _expiry_lines(doc, title: str, rows: list[dict], total: int, empty: str) -> None:
    doc.add_paragraph(title)
    if not rows:
        doc.add_paragraph(empty)
        return
    table = doc.add_table(rows=1, cols=2)
    for cell, name in zip(table.rows[0].cells, ("Lot", "J120")):
        cell.text = name
    for row in rows:
        for cell, value in zip(table.add_row().cells, (_dash(row.get("lot")), _date_fr(row.get("j120")))):
            cell.text = value
    if total > len(rows):
        doc.add_paragraph(_more(total - len(rows)))


def _weekly_brief(doc, f: dict) -> None:
    sample, simulated = _dash(f.get("sample_label")), _dash(f.get("simulated_label"))
    doc.add_paragraph(f"Semaine {_dash(f.get('iso_week'))} : du {_date_fr(f.get('week_start'))} au "
                      f"{_date_fr(f.get('week_end'))} (situation au {_date_fr(f.get('as_of'))}).")
    _expiry_lines(doc, "Offres qui expirent cette semaine", f.get("expiring_this_week") or [],
                  f.get("expiring_total") or 0, "Aucune offre n'expire cette semaine.")
    _expiry_lines(doc, "Offres expirées la semaine passée", f.get("expired_last_week") or [],
                  f.get("expired_last_week_total") or 0, "Aucune offre n'a expiré la semaine passée.")
    doc.add_paragraph(f"Lots critiques (risque simulé : {simulated})")
    doc.add_paragraph(f"Lots critiques : {_dash(f.get('critical_total'))} ; alertes en cours : "
                      f"{_dash(f.get('alerts_total'))} dont urgentes : {_dash(f.get('alerts_urgent'))}.")
    critical = f.get("critical") or []
    if critical:
        table = doc.add_table(rows=1, cols=4)
        for cell, name in zip(table.rows[0].cells, ("Lot", "Risque", "J120", "Étape bloquante")):
            cell.text = name
        for lot in critical:
            risk = _dash(lot.get("risk_display")) + (" — offres expirées" if lot.get("expired") else "")
            values = (_dash(lot.get("lot")), risk, _date_fr(lot.get("j120")), _dash(lot.get("step")))
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
    elif f.get("critical_total") == 0 and f.get("uncomputed_total") == 0:
        doc.add_paragraph("Aucun lot critique.")
    elif f.get("critical_total") is None or f.get("uncomputed_total") is None:
        doc.add_paragraph("—")
    uncomputed_total = f.get("uncomputed_total")
    if uncomputed_total is None:
        doc.add_paragraph("Risque non calculable (données manquantes) : —")
    elif uncomputed_total:
        shown = f.get("uncomputed") or []
        line = "Risque non calculable (données manquantes) : " + (", ".join(shown) if shown else "—")
        if uncomputed_total > len(shown):
            line += f" {_more(uncomputed_total - len(shown))}"
        doc.add_paragraph(line)
    doc.add_paragraph(f"Séances de la semaine (calendrier supposé, {simulated})")
    sessions = f.get("sessions_this_week") or []
    if f.get("committee_load_status") != "computed":
        doc.add_paragraph("Charge des séances non calculée.")
    elif not sessions:
        doc.add_paragraph("Aucune séance cette semaine dans le calendrier supposé.")
    for session in sessions:
        full = " — complète" if session.get("full") else ""
        doc.add_paragraph(f"{SESSION_KIND_FR.get(session.get('kind'), _dash(session.get('kind')))} le "
                          f"{_date_fr(session.get('date'))} : {_dash(session.get('used'))} dossier(s) pour une "
                          f"capacité de {_dash(session.get('capacity'))}{full}")
    doc.add_paragraph(f"Pénalités et budget (contrats d'exemple, {sample})")
    doc.add_paragraph(f"Pénalités de retard (contrats d'exemple, {sample}) : "
                      f"{_dash(f.get('penalty_late_contracts'))} contrat(s) en retard sur "
                      f"{_dash(f.get('penalty_contracts'))}, dont {_dash(f.get('penalty_capped_contracts'))} "
                      f"au plafond ; {_dash(f.get('penalty_not_computable'))} non calculable(s).")
    committed, paid = f.get("committed_total"), f.get("paid_total")
    doc.add_paragraph(f"Engagé : {'—' if committed is None else _money(committed)} ; payé : "
                      f"{'—' if paid is None else _money(paid)} ; contrats sans date de démarrage : "
                      f"{_dash(f.get('budget_undated'))}.")
    doc.add_paragraph("Observations")
    doc.add_paragraph(f.get("observations") or "—")
    doc.add_paragraph(WEEKLY_SCOPE_NOTE)


DALILA_SCOPE_NOTE = ("Note préparée par code chaque lundi à partir des cellules publiées des résumés nocturnes : un "
                     "groupe de moins de {k} sessions n'est pas publié et n'est jamais affiché comme zéro. Aucun mot "
                     "de visiteur n'y figure. Rien n'est envoyé sans validation par une personne.")
CHANNEL_FR = {"web": "site web", "widget": "widget", "mobile": "mobile", "unknown": "canal inconnu"}
DALILA_STEP_FR = {"governorate": "gouvernorat", "zone": "zone", "area": "surface", "ranked": "résultats", "done": "terminé"}
LANGUAGE_FR = {"fr": "français", "ar": "arabe"}


def _rate_pct(value) -> str:
    return "—" if value is None else f"{value * 100:.0f} %"


def _dalila_weekly_brief(doc, f: dict) -> None:
    doc.add_paragraph(f"Semaine {_dash(f.get('iso_week'))} : données du {_date_fr(f.get('window_from'))} au "
                      f"{_date_fr(f.get('window_to'))} (situation au {_date_fr(f.get('as_of'))}).")
    if f.get("no_data"):
        doc.add_paragraph("Aucune donnée publiable cette semaine : aucun groupe n'atteint le seuil de "
                          f"{_dash(f.get('min_sessions'))} sessions.")
    doc.add_paragraph("Parcours du visiteur (sessions par étape et par jour)")
    journey = f.get("journey") or []
    if journey:
        table = doc.add_table(rows=1, cols=4)
        for cell, name in zip(table.rows[0].cells, ("Jour", "Étape", "Sessions", "Poursuite")):
            cell.text = name
        for row in journey:
            values = (_date_fr(row.get("day")), DALILA_STEP_FR.get(row.get("step"), _dash(row.get("step"))),
                      _dash(row.get("n_sessions")), _rate_pct(row.get("continuation")))
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
    else:
        doc.add_paragraph("Non publié.")
    doc.add_paragraph("Langue")
    for row in f.get("language") or []:
        doc.add_paragraph(f"{_date_fr(row.get('day'))} : {LANGUAGE_FR.get(row.get('language'), _dash(row.get('language')))}"
                          f", {_dash(row.get('n_sessions'))} sessions")
    if not f.get("language"):
        doc.add_paragraph("Non publié.")
    doc.add_paragraph("Canal d'arrivée")
    if f.get("channel_status") == "not_collected":
        doc.add_paragraph("Non collecté.")
    for row in f.get("channel") or []:
        doc.add_paragraph(f"{_date_fr(row.get('day'))} : {CHANNEL_FR.get(row.get('channel'), _dash(row.get('channel')))}"
                          f", {_dash(row.get('n_sessions'))} sessions")
    if f.get("channel_status") != "not_collected" and not f.get("channel"):
        doc.add_paragraph("Non publié.")
    doc.add_paragraph("Connaissance des aides")
    doc.add_paragraph("Non collecté." if f.get("incentives_status") == "not_collected" else "Voir le tableau de bord.")
    doc.add_paragraph("Demande par zone (recherches publiées)")
    zones = f.get("demand_zones") or []
    for zone in zones:
        doc.add_paragraph(f"Zone {_dash(zone.get('zone_code'))} {_dash(zone.get('zone_name_fr'))} : "
                          f"{_dash(zone.get('demand_searches'))} recherches, {_dash(zone.get('supply_lots'))} lots")
    if not zones:
        doc.add_paragraph("Non publié.")
    doc.add_paragraph("Questions sans réponse")
    for day in f.get("unanswered_days") or []:
        doc.add_paragraph(f"{_date_fr(day.get('day'))} : {_dash(day.get('unanswered'))} sur {_dash(day.get('turns'))} "
                          f"tours ({_rate_pct(day.get('rate'))})")
    if not f.get("unanswered_days"):
        doc.add_paragraph("Non publié.")
    doc.add_paragraph("Observations")
    doc.add_paragraph(f.get("observations") or "—")
    doc.add_paragraph(DALILA_SCOPE_NOTE.format(k=_dash(f.get("min_sessions"))))


COMMISSION_SCOPE_NOTE = ("Ce procès-verbal est un projet tiré d'un enregistrement : les propos sont cités tels quels, sans "
                         "interprétation. Rassed ne déduit aucun avis et ne propose ni attribution ni élimination. Les "
                         "dates proposées ne sont enregistrées qu'après confirmation d'une personne.")
LIFECYCLE_STEP_FR = {"tuneps_insertion": "insertion sur TUNEPS", "opening": "ouverture des plis",
           "sent_for_evaluation": "envoi pour évaluation", "evaluation_report": "rapport d'évaluation",
           "commission_submission": "soumission à la commission",
           "commission_file_complete": "dossier complet reçu par la commission", "board_date": "séance du conseil",
           "signature_date": "signature"}
PROPOSAL_STATUS_FR = {"proposed": "proposée, en attente d'une personne", "confirmed": "confirmée",
                      "rejected": "rejetée"}


def _commission_minutes(doc, f: dict) -> None:
    doc.add_paragraph("Procès-verbal de séance de commission")
    doc.add_paragraph(f"Instance : {_held(f.get('session_body'))}")
    doc.add_paragraph(f"Date de la séance : {_held_date(f.get('held_on'))}")
    doc.add_paragraph("Lots examinés : " + (", ".join(f.get("lot_ids") or []) or BLANK))
    doc.add_paragraph(f"Membres présents : {BLANK}")
    doc.add_paragraph("Propos relevés (cités tels quels)")
    statements = f.get("statements") or []
    for item in statements:
        stamp = f"[{item['at']}] " if item.get("at") else ""
        doc.add_paragraph(f"{stamp}« {item['text']} »")
    if not statements:
        doc.add_paragraph(f"Aucun propos relevé : {BLANK}")
    doc.add_paragraph("Dates proposées pour le suivi des étapes")
    steps = f.get("proposed_steps") or []
    if steps:
        table = doc.add_table(rows=1, cols=4)
        for cell, name in zip(table.rows[0].cells, ("Lot", "Étape", "Date", "État")):
            cell.text = name
        for item in steps:
            values = (item["lot_id"], LIFECYCLE_STEP_FR.get(item["step"], item["step"]), _date_fr(item["on"]),
                      PROPOSAL_STATUS_FR.get(item["status"], item["status"]))
            for cell, value in zip(table.add_row().cells, values):
                cell.text = value
    else:
        doc.add_paragraph("Aucune date proposée.")
    if f.get("observations"):
        doc.add_paragraph(f["observations"])
    doc.add_paragraph(COMMISSION_SCOPE_NOTE)
    doc.add_paragraph("Signatures des membres de la commission : à apposer à la main après validation")
    doc.add_paragraph(BLANK)


def build_docx(draft: Draft) -> bytes:
    doc = Document()
    doc.core_properties.author = "Rassed"
    doc.core_properties.created = FIXED_CREATED
    doc.core_properties.modified = FIXED_CREATED
    doc.core_properties.last_modified_by = "Rassed"
    doc.core_properties.title = draft.title
    _header(doc, draft)
    _banner(doc, draft)
    {"reminder_letter": _reminder, "penalty_letter": _penalty, "opening_checklist": _opening_checklist,
     "opening_minutes": _opening_minutes, "dg_synthesis": _dg_synthesis,
     "preparation_checklist": _preparation_checklist, "weekly_brief": _weekly_brief,
     "formal_notice": _formal_notice, "dalila_weekly_brief": _dalila_weekly_brief,
     "commission_minutes": _commission_minutes}[draft.kind](doc, draft.fields)
    _banner(doc, draft)
    out = io.BytesIO()
    doc.save(out)
    return _fixed_zip_times(out.getvalue())


def _fixed_zip_times(data: bytes) -> bytes:
    """The same .docx with every zip entry dated 1980-01-01: python-docx stamps entries with the current time,
    so two builds of one draft would differ across a second boundary. Entry order and content are kept."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            fixed = zipfile.ZipInfo(info.filename, date_time=(1980, 1, 1, 0, 0, 0))
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.external_attr = info.external_attr
            dst.writestr(fixed, src.read(info.filename))
    return out.getvalue()


def docx_text(data: bytes) -> str:
    """All paragraph and table text of a .docx, for tests and checks."""
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.sections[0].header.paragraphs]
    parts += [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts += [c.text for c in row.cells]
    return "\n".join(parts)
