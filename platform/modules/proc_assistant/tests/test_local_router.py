"""The code router used when no local model can route a briefing question."""
import pytest

from modules.proc_assistant import local_router


@pytest.mark.parametrize(("question", "topic", "expected"), [
    ("Où en est le marché 12 ?", None, ("tender", 12)),
    ("Quel est le statut du marché 12 ?", None, ("tender", 12)),
    ("Quel est le statut de l'AO 7 ?", None, ("tender", 7)),
    ("Que faire pour sauver le marché 3 ?", None, ("save_tender", 3)),
    ("وين وصلت الصفقة 12 ؟", None, ("tender", 12)),
    ("Quelles alertes nécessitent une intervention ?", None, ("alerts", None)),
    ("Quels projets nécessitent une relance ?", None, ("alerts", None)),
    ("Que faire pour sauver les marchés à risque ?", None, ("save_all", None)),
    ("Où en est le portefeuille ouvert ?", None, ("portfolio", None)),
    ("Quand est la prochaine séance de commission ?", None, ("schedule", None)),
    ("Quels sont les marchés les plus risqués ?", None, ("at_risk", None)),
    ("Résume-moi les principaux risques.", None, ("at_risk", None)),
    ("Quel est le montant total des pénalités ?", None, ("execution", None)),
    ("Quels contrats dépassent leur délai contractuel ?", None, ("execution", None)),
    ("Quelles alertes sont en cours ?", None, ("alerts", None)),
    ("", "alerts", ("alerts", None)),
    (None, "portfolio", ("portfolio", None)),
    (None, "save_all", ("save_all", None)),
    (None, "at_risk", ("at_risk", None)),
])
def test_route(question, topic, expected):
    assert local_router.route(question, topic) == expected


def test_a_number_alone_is_not_a_tender():
    assert local_router.route("Les 5 marchés les plus risqués ?", None) == ("at_risk", None)


def test_answer_calls_the_tender_tool(monkeypatch):
    seen = {}

    def fake(tender, language):
        seen["args"] = (tender, language)
        return local_router.BriefingOutput(summary="AO 12", items=[])

    monkeypatch.setattr(local_router.tools, "tender_status", fake)
    route, output = local_router.answer("Où en est le marché 12 ?", None, "fr")
    assert (route, output.summary, seen["args"]) == ("tender", "AO 12", (12, "fr"))
    assert local_router.render(output, "fr").startswith(local_router.HEADER["fr"])


def test_execution_route_reads_proc_execution(monkeypatch):
    from decimal import Decimal
    from types import SimpleNamespace as NS

    from modules.proc_execution import contract as execution

    monkeypatch.setattr(execution, "exposure", lambda: NS(total=Decimal("108540"), contracts=6, late_contracts=4,
                                                          capped_contracts=1))
    monkeypatch.setattr(execution, "penalty_lines", lambda: [
        NS(contract=NS(ref="S-03"), days_late=66, penalty=Decimal("9000"), capped=True),
        NS(contract=NS(ref="S-02"), days_late=0, penalty=Decimal("0"), capped=False)])
    out = local_router.execution_penalties("fr")
    assert out.summary.startswith("Pénalités en cours (simulé) : 108 540,000 TND sur 6 marchés suivis, 4 en retard")
    assert [i.line for i in out.items] == ["S-03 : 66 jours de retard, pénalité 9 000,000 TND (plafonnée à 5 %)"]
