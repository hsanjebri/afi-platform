"""The briefing route `execution_status` (#159): figures read from the question by code, the analysis computed by
proc_execution, the model binding nothing. The jury question: « réalisé à 40 %, 65 % du délai »."""
from decimal import Decimal

import pytest

from modules.agent import contract as agent
from modules.agent.contract import AgentReply
from modules.proc_assistant import briefing, execution_figures, service, tools
from modules.proc_assistant.contract import BriefingRequest
from modules.proc_assistant.tests.test_memory import UNCLEAR, Agent, turn

JURY = "Le marché est réalisé à 40 %, alors que 65 % du délai contractuel est écoulé. Analyse la situation."


# ---- reading the figures -------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("question", "progress", "time", "financial", "ref"), [
    (JURY, "40", "65", None, None),
    ("Et réalisé à 40,5 %, 65 % du délai ?", "40.5", "65", None, None),          # a decimal stays one number
    ("65 % du délai d'exécution, avancement 40 %, payé à 55 %", "40", "65", "55", None),
    ("Taux d'avancement de 40 pour cent pour 65 pour cent du délai consommé", "40", "65", None, None),
    ("الصفقة منجزة بنسبة 40 بالمائة و65 في المائة من الأجل قد انقضى", "40", "65", None, None),
    ("نسبة الإنجاز ٤٠٪ والمدة المستهلكة ٦٥٪", "40", "65", None, None),            # Eastern digits, Arabic sign
    ("نسبة الإنجاز ٤٠٫٥٪ والمدة المستهلكة ٦٥٪", "40.5", "65", None, None),        # Arabic decimal separator
    ("Analyse le marché S-05", None, None, None, "S-05"),
    ("où en est s05 ?", None, None, None, "S-05"),
])
def test_figures_are_read_by_code(question, progress, time, financial, ref):
    f = execution_figures.read(question)
    as_dec = lambda v: None if v is None else Decimal(v)  # noqa: E731
    assert (f.progress, f.time, f.financial, f.ref) == (as_dec(progress), as_dec(time), as_dec(financial), ref)
    assert (f.unclassified, f.ambiguous) == (0, [])


def test_a_percentage_without_keyword_or_named_twice_is_left_out():
    bare = execution_figures.read("40 % et 65 %")
    assert (bare.progress, bare.time, bare.unclassified) == (None, None, 2)
    twice = execution_figures.read("réalisé à 40 % puis réalisé à 50 %")
    assert (twice.progress, twice.ambiguous) == (None, ["progress"])


def test_context_is_strings_and_empty_when_absent():
    assert execution_figures.read(JURY).context() == {"exec_progress": "40", "exec_time": "65",
                                                       "exec_financial": "", "exec_ref": ""}
    assert execution_figures.read(None).context() == {"exec_progress": "", "exec_time": "", "exec_financial": "",
                                                       "exec_ref": ""}


# ---- the tool -----------------------------------------------------------------------------------------------------
def lines(out):
    return [x.line for x in out.items]


def test_jury_question_in_french():
    out = tools.execution_status("fr", "40", "65", "", "")
    assert out.summary == ("Analyse d'exécution : avancement 40 %, délai consommé 65 %, écart 25 points, indice "
                           "d'avancement 0,62. Statut (seuil interne, à valider par l'AFI) : retard significatif.")
    assert lines(out)[0] == "Durée totale projetée : 162,5 % du délai contractuel (+62,5 %)"
    assert "plafonnée à 5 % du montant, montant non calculable" in lines(out)[1]
    assert [x for x in lines(out) if x.startswith("Recommandation : ")] == [
        "Recommandation : Demander au titulaire un planning de rattrapage daté.",
        "Recommandation : Organiser une réunion de chantier avec le titulaire pour comprendre l'écart.",
        "Recommandation : Vérifier au dossier les ordres d'arrêt et de reprise : seules les suspensions validées "
        "prolongent le délai.",
    ]


def test_jury_question_in_arabic():
    out = tools.execution_status("ar", "40", "65", "", "")
    assert "الإنجاز 40 %" in out.summary and "المدة المستهلكة 65 %" in out.summary
    assert "الفارق 25 نقطة" in out.summary and "0.62" in out.summary and "تأخير ملحوظ" in out.summary
    assert "عتبة داخلية" in out.summary
    assert lines(out)[0] == "المدة الجملية المتوقعة : 162.5 % من الأجل التعاقدي (+62.5 %)"
    assert sum(x.startswith("توصية : ") for x in lines(out)) == 3


def test_a_sample_contract_is_simulated_and_its_dates_win():
    out = tools.execution_status("fr", "", "90", "", "S-05")
    assert out.summary.startswith("Analyse d'exécution (simulé, marché d'exemple S-05) : avancement 40 %")
    assert "délai consommé 90" not in out.summary
    assert lines(out)[0].startswith("Le délai consommé vient des dates du marché d'exemple")
    assert any(x.startswith("Pénalité pour le retard projeté : 4 750,000 TND (plafonnée à 5 %)") for x in lines(out))


@pytest.mark.parametrize(("args", "fr", "ar"), [
    (("", "", "", ""), "indiquez l'avancement réalisé", "اذكروا نسبة الإنجاز"),     # nothing read
    (("40", "", "", ""), "indiquez l'avancement réalisé", "اذكروا نسبة الإنجاز"),   # time missing
    (("140", "65", "", ""), "compris entre 0 et 100", "بين 0 و100"),              # out of range
    (("", "", "", "S-09"), "n'existe pas", "غير موجودة"),                          # unknown sample
])
def test_a_question_back_instead_of_a_guess(args, fr, ar):
    out_fr = tools.execution_status("fr", *args)
    out_ar = tools.execution_status("ar", *args)
    assert fr in out_fr.summary and ar in out_ar.summary
    assert out_fr.items == [] and out_ar.items == [] and "?" in out_fr.summary


def test_the_model_binds_no_figure():
    spec = {t.name: t for t in briefing.build_spec("fr").tools}["execution_status"]
    assert set(spec.input_model.model_fields) == set(spec.context_params) == set(briefing.EXECUTION_CONTEXT)
    assert spec.opaque_fields == ["summary", "items.line"]  # every figure is a code-written line


def test_service_passes_the_figures_as_context(monkeypatch):
    seen = []

    def run(spec, request):
        seen.append(request)
        return AgentReply(text="t", outcome="unavailable", route="execution_status", facts=[])
    monkeypatch.setattr(agent, "run", run)
    service.brief(BriefingRequest(question=JURY), actor_id="u1", actor_roles=frozenset({"finance"}))
    assert seen[0].context == {"language": "fr", "exec_progress": "40", "exec_time": "65", "exec_financial": "",
                               "exec_ref": ""}


# ---- conversation memory: a follow-up with percentages reaches the analysis ------------------------------------
def test_a_follow_up_with_percentages_is_not_an_unclear_number():
    agent_stub = Agent("execution_status")
    reply = turn(agent_stub, "Et s'il est réalisé à 40 %, avec 65 % du délai ?")
    assert reply.text != UNCLEAR and agent_stub.requests, "the turn reached the agent"
    assert agent_stub.question == "Et s'il est réalisé à 40 %, avec 65 % du délai ?"


def test_a_follow_up_with_a_bare_number_is_still_asked_back():
    reply = turn(Agent("execution_status"), "Et pour 40 ?")
    assert reply.text == UNCLEAR



# ---- English ------------------------------------------------------------------------------------------------------
def test_jury_question_in_english_has_the_same_figures_and_no_french():
    out = tools.execution_status("en", "40", "65", "", "")
    assert out.summary == ("Execution analysis: progress 40 %, time consumed 65 %, gap 25 points, progress index "
                           "0.62. Status (internal threshold, to be approved by AFI): significant delay.")
    assert lines(out)[0] == "Projected total duration: 162.5 % of the contractual time (+62.5 %)"
    assert "capped at 5 % of the amount, the amount cannot be computed" in lines(out)[1]
    assert sum(x.startswith("Recommendation: ") for x in lines(out)) == 3
    text = " ".join([out.summary, *lines(out)])
    assert not any(w in text for w in ("Analyse", "marché", "délai", "Recommandation", "إنجاز"))


def test_a_sample_contract_is_simulated_in_english():
    out = tools.execution_status("en", "", "90", "", "S-05")
    assert out.summary.startswith("Execution analysis (simulated, sample contract S-05): progress 40 %")
    assert lines(out)[0].startswith("The time consumed comes from the dates of the sample contract")
    assert any(x.startswith("Penalty for the projected delay: 4 750.000 TND (capped at 5 %)")
               for x in lines(out))


@pytest.mark.parametrize(("args", "expected"), [
    (("", "", "", ""), "give the progress achieved"),
    (("140", "65", "", ""), "between 0 and 100"),
    (("", "", "", "S-09"), "does not exist"),
])
def test_a_question_back_in_english(args, expected):
    out = tools.execution_status("en", *args)
    assert expected in out.summary and out.items == [] and "?" in out.summary
