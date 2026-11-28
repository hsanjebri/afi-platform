"""The contracts the assistant reads, gathered in one place so tests can replace them."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from modules.proc_contracts import contract as contracts
from modules.proc_legal import contract as legal
from modules.proc_or import contract as operations
from modules.proc_rules import contract as rules


@dataclass(frozen=True)
class Ports:
    select_procedure: Callable[[str, Decimal], Any]
    route_committee: Callable[[Any], Any]
    committee_case: Callable[[str, str | None, Decimal], Any]
    citation_state: Callable[[str], Any]
    corpus_text_id: Callable[[str | None], str | None]
    get_deadline: Callable[[str], Any]
    get_article: Callable[..., Any]
    list_texts: Callable[[], list[Any]]
    search: Callable[..., list[Any]]
    normalize_article_key: Callable[[str], str | None]
    get_tender: Callable[[int], list[Any]]
    tender_risk: Callable[[int], Any]
    j120_milestones: Callable[[date | datetime], Any]
    legal_offer_validity: Callable[[date | datetime], Any]


def _committee_case(stage: str, category: str | None, estimated_ttc: Decimal) -> rules.CommitteeCase:
    return rules.CommitteeCase(stage=stage, category=category, estimated_ttc=estimated_ttc)


def _corpus_text_id(key: str | None) -> str | None:
    return rules.get_catalogue().corpus_text_id(key)


def default_ports() -> Ports:
    return Ports(
        select_procedure=rules.select_procedure, route_committee=rules.route_committee,
        committee_case=_committee_case, citation_state=rules.citation_state, corpus_text_id=_corpus_text_id,
        get_deadline=rules.get_deadline, get_article=legal.get_article, list_texts=legal.list_texts,
        search=legal.search, normalize_article_key=legal.normalize_article_key, get_tender=contracts.get_tender,
        tender_risk=operations.tender_risk, j120_milestones=rules.j120_milestones,
        legal_offer_validity=rules.legal_offer_validity,
    )
