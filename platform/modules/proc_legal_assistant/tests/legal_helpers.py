"""Shared fixtures of the legal assistant tests: fake ports, runners, `go` (stateless) and `turn` (with memory)."""
from dataclasses import replace
from datetime import date, datetime

from modules.agent.contract import AgentReply
from modules.proc_contracts.contract import TenderLot
from modules.proc_conversation import contract as conversation
from modules.proc_legal_assistant.models import AskRequest
from modules.proc_legal_assistant.notes import NONE_ROUTE
from modules.proc_legal_assistant.ports import default_ports
from modules.proc_legal_assistant.service import ask

AS_OF = date(2026, 6, 1)
FR_TEXT = "Phrase inventée pour un test."


class Runner:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, spec, request):
        self.calls.append((spec, request))
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class ForbiddenRunner:
    def __call__(self, spec, request):
        raise AssertionError("the model must not be called")


def reply(route=None, outcome="out_of_scope", text="x"):
    return AgentReply(text=text, outcome=outcome, route=route)


def lot(**fields):
    base = dict(id="12.1", n=12, lot_index=1, status="published", kind="works", opening=datetime(2026, 3, 2))
    return TenderLot(**{**base, **fields})


class Risk:
    risk_display = "12 % (simulé)"


def make_ports(**overrides):
    calls = {"risk": [], "search": []}

    def tender_risk(n):
        calls["risk"].append(n)
        return Risk()

    def search(question, **kwargs):
        calls["search"].append((question, kwargs))
        return []

    base = replace(default_ports(), list_texts=lambda: [], get_article=lambda *a, **k: None,
                   get_tender=lambda n: [lot()] if n == 12 else [], tender_risk=tender_risk, search=search)
    return replace(base, **overrides), calls


def request(question, **fields):
    return AskRequest(question=question, **fields)


def go(question, runner=None, can_read_risk=False, ports=None, **fields):
    ports = ports or make_ports()[0]
    return ask(request(question, **fields), can_read_risk=can_read_risk, as_of=AS_OF, ports=ports,
               runner=runner or Runner(reply(NONE_ROUTE)))


OWNER = "user1"


class Always:
    """A runner that always picks no note."""
    def __call__(self, spec, request):
        return reply(NONE_ROUTE)


def ports_with_tenders():
    lots = {12: [lot(), lot(id="12.2", lot_index=2)], 5000: [lot(id="5000.1", n=5000)], 15: [lot(id="15.1", n=15)], 20: [lot(id="20.1", n=20)]}
    base, calls = make_ports()
    return replace(base, get_tender=lambda n: lots.get(n, [])), calls


PORTS = ports_with_tenders()[0]


def turn(question, cid=None, owner=OWNER, runner=None, ports=PORTS, **fields):
    return ask(AskRequest(question=question, conversation_id=cid, **fields), can_read_risk=False, as_of=AS_OF,
               ports=ports, runner=runner or Always(), owner_id=owner)


def state_of(cid, owner=OWNER):
    return conversation.begin("legal", owner, cid).state


def raw_of(cid):
    return state_of(cid).model_dump_json()


def facts_signature(answer) -> tuple:
    """Everything language-neutral in an answer: route, sections, kinds and rules of the sentences, citations, flags.

    The sentence texts differ by language; the amount is asserted separately as the parsed `Decimal`."""
    procedure = next((s for s in answer.sentences if s.kind == "procedure"), None)
    return (answer.outcome, answer.reason, tuple(answer.sections), tuple(s.kind for s in answer.sentences),
            tuple(sorted({s.rule_id for s in answer.sentences if s.rule_id})),
            tuple((c.rule_id, c.article, c.version, c.version_basis) for c in answer.citations),
            tuple(procedure.flags) if procedure else ())
