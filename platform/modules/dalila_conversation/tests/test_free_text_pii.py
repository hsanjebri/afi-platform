"""What a model sees of a knowledge question: no personal data, public passages only (#297)."""
from modules.dalila_conversation import answers, service
from modules.dalila_conversation.tests.free_text_helpers import STEPS, ask, passage
from modules.dalila_semantic import contract as semantic
from modules.inference.contract import CallUsage, GenerateResult

QUESTION = "quels documents faut-il pour un lot ? mon email est jean.dupont@example.com"


def _setup(monkeypatch, passages, reply_text="Voici ce que disent les textes."):
    monkeypatch.setattr(answers.semantic, "search_knowledge",
                        lambda q, *, k=5: semantic.KnowledgeResult(status="ok", passages=passages, reasons=[]))
    seen = []

    def generate(request):
        seen.append(request)
        return GenerateResult(task=request.task, text=reply_text,
                              usage=CallUsage(provider="fake", model="fake", latency_ms=1, trace_id="t"))

    monkeypatch.setattr(service, "_generate_port", lambda: generate)
    return seen


def test_the_model_never_sees_the_email(monkeypatch):
    seen = _setup(monkeypatch, [passage()])
    ask(QUESTION, state=STEPS["zone"], language="fr")
    assert seen
    sent = " ".join(m.content for m in seen[0].messages)
    assert "jean.dupont" not in sent and "example.com" not in sent
    assert all(m.level == "public" for m in seen[0].messages)


def test_only_public_passages_reach_the_model(monkeypatch):
    seen = _setup(monkeypatch, [passage(excerpt="Texte public ici."),
                                passage(excerpt="SECRET interne", level="confidential", document_id="k/2")])
    ask(QUESTION, state=STEPS["zone"], language="fr")
    sent = " ".join(m.content for m in seen[0].messages)
    assert "Texte public ici." in sent and "SECRET" not in sent


def test_no_public_passage_means_no_model_call(monkeypatch):
    seen = _setup(monkeypatch, [passage(excerpt="SECRET", level="confidential")])
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert seen == [] and reply.model_written is False


def test_a_grounded_lead_is_put_before_the_code_text(monkeypatch):
    _setup(monkeypatch, [passage()])
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.model_written is True
    assert reply.text.startswith("Voici ce que disent les textes.")
    assert "Le dossier comprend la demande et le plan." in reply.text


def test_an_invented_figure_in_the_lead_falls_back_to_the_code_text(monkeypatch):
    _setup(monkeypatch, [passage()], reply_text="Il faut 12 documents.")
    reply, _ = ask(QUESTION, state=STEPS["zone"], language="fr")
    assert reply.model_written is False and "unmatched_digit" in reply.grounding_problems
    assert "12 documents" not in reply.text
