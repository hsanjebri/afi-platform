"""Facts and citations shared by the tool-route grounding tests (#297)."""
from modules.agent.contract import Fact
from modules.dalila_conversation.contract import AnswerCitation


def fact(display: str, path: str = "lot.area", required: bool = False) -> Fact:
    return Fact(token="⟦F1⟧", display=display, kind="number", source="tool", tool="dalila_tools", path=path,
                required=required)


def citation(document="Décret 2024-12 article 7", page=12, quote="Le plafond est fixé", version="v3") -> AnswerCitation:
    return AnswerCitation(document=document, page=page, quote=quote, rule_kind="legal", version=version)
