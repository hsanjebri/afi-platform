"""Word documents of the trust gate, built by code with python-docx (no template file, no model call).

Until a draft is validated, every page carries « PROJET À VALIDER — ne pas envoyer ». A validated draft carries who
validated it and when, and still says that a person signs and sends it: Rassed sends nothing.
"""
from __future__ import annotations

import io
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


def _date_fr(iso: str | None) -> str:
    return "—" if not iso else date.fromisoformat(iso).strftime("%d/%m/%Y")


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
    ):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = label, value
    doc.add_paragraph(f"Base : {f['source']}.")
    if f.get("extra_paragraph"):
        doc.add_paragraph(f["extra_paragraph"])
    doc.add_paragraph("Ce montant sera retenu conformément aux clauses du marché.")
    doc.add_paragraph("Veuillez agréer, Madame, Monsieur, l'expression de nos salutations distinguées.")


def build_docx(draft: Draft) -> bytes:
    doc = Document()
    doc.core_properties.author = "Rassed"
    doc.core_properties.created = FIXED_CREATED
    doc.core_properties.modified = FIXED_CREATED
    doc.core_properties.last_modified_by = "Rassed"
    doc.core_properties.title = draft.title
    _header(doc, draft)
    _banner(doc, draft)
    {"reminder_letter": _reminder, "penalty_letter": _penalty}[draft.kind](doc, draft.fields)
    _banner(doc, draft)
    out = io.BytesIO()
    doc.save(out)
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
