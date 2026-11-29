"""Facts by code: every factual sentence is a fixed fr/ar template filled from tool results.

The label of a sentence is known by construction (LABEL_OF_KIND), never decided by a model. A sentence about a
catalogue rule always takes the rule's CitationState: when the rule is not active the sentence carries the flag
and the status clause. Nothing here reads an amount, an awardee or an estimate of a tender."""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from kernel.results import OBSERVED, SIMULATED
from modules.proc_legal_assistant.models import Citation, ConflictFlag, Flag, Label, Sentence, SentenceKind
from modules.proc_legal_assistant.nature import NatureResult, nature_of_tender_kind
from modules.proc_legal_assistant.ports import Ports
from modules.proc_legal_assistant.targets import Target
from modules.proc_legal_assistant.texts import TEXTS, fmt_amount, fmt_date, text
from modules.proc_legal.contract import SearchUnavailable

COMMITTEE_STAGE = "opening"
ARTICLE_50_RULE = "article_50_thresholds"
INVITATION_RULE = "simplified_commission_invitation"
J120_RULE = "offer_validity_j120"
LEGAL_VALIDITY_RULE = "offer_validity_legal_120"
LEVEL = "confidential"
SEARCH_K = 3
OTHER_LANGUAGE_K = 2  # closest passages added from the other corpus language (the decree is Arabic only)
EXCERPT_MAX = 1200

LABEL_OF_KIND: dict[str, Label] = {
    "amount": "internal", "category": "internal", "procedure": "legal", "committee": "legal",
    "invitation": "legal", "citation": "legal", "article": "legal", "search_hit": "legal",
    "search_unavailable": "internal", "search_empty": "internal", "tender_status": "internal",
    "tender_nature": "internal", "tender_j120": "contractual", "tender_legal_end": "legal",
    "tender_days_left": "internal", "tender_risk": "internal",
}  # search_hit takes the hit's own label; a missing article is said as internal


@dataclass
class Facts:
    sentences: list[Sentence] = field(default_factory=list)
    citations: list[Citation] = field(default_factory=list)
    conflicts: list[ConflictFlag] = field(default_factory=list)
    remarks: list[str] = field(default_factory=list)
    committee_undetermined: bool = False
    boundary: bool = False
    risk_shown: bool = False
    fictitious_corpus: bool = False

    @property
    def flags(self) -> frozenset[str]:
        return frozenset(flag for s in self.sentences for flag in s.flags)

    def extend(self, other: "Facts") -> "Facts":
        self.sentences += other.sentences
        self.citations += [c for c in other.citations if c not in self.citations]
        self.conflicts += [c for c in other.conflicts if c not in self.conflicts]
        self.remarks += [r for r in other.remarks if r not in self.remarks]
        self.committee_undetermined |= other.committee_undetermined
        self.boundary |= other.boundary
        self.risk_shown |= other.risk_shown
        self.fictitious_corpus |= other.fictitious_corpus
        return self


def _remark(facts: Facts, key: str, lang: str) -> None:
    line = text(key, lang)
    if line not in facts.remarks:
        facts.remarks.append(line)


def _word(prefix: str, key: str | None, lang: str, *, unknown: bool = False) -> str:
    """The fr/ar name of a closed identifier; the identifier itself when the catalogue names a new one, or the
    neutral "unknown" name when `unknown` is set."""
    name = f"{prefix}_{key}"
    if name in TEXTS:
        return TEXTS[name][lang]
    return TEXTS[f"{prefix}_unknown"][lang] if unknown else str(key)


def status_clause(state, lang: str) -> str | None:
    """The sentence saying a rule is not confirmed; None for an active rule."""
    if state.status == "active":
        return None
    if state.status == "inactive":
        return text("status_inactive", lang)
    phrases: list[str] = []
    for reason in state.missing:
        if reason in ("not_confirmed", "confirmation_outdated", "citation_text_unbound"):
            key = "status_missing_confirmation"
        elif reason in ("citation_article_missing", "not_in_corpus"):
            key = "status_missing_article"
        elif reason == "fictitious_version":
            key = "status_missing_fictitious"
        else:
            key = "status_missing_other"
        phrase = TEXTS[key][lang]
        if phrase not in phrases:
            phrases.append(phrase)
    base = text("status_to_confirm", lang)
    extra = [p for p in phrases if p != TEXTS["status_missing_confirmation"][lang]]
    return base + (f" ({', '.join(extra)})" if extra else "")


def _state_flags(state) -> list[Flag]:
    return [] if state.status == "active" else [state.status]


def _rule_sentence(kind: SentenceKind, body: str, state, lang: str, *, extra: tuple[Flag, ...] = (),
                   rule_id: str | None = None) -> Sentence:
    """A sentence about a catalogue rule: its CitationState is required, and speaks when not active."""
    clause = status_clause(state, lang)
    flags: list[Flag] = [*_state_flags(state), *[f for f in extra if f not in _state_flags(state)]]
    return Sentence(kind=kind, text=f"{body} {clause}" if clause else body, label=LABEL_OF_KIND[kind],
                    flags=flags, rule_id=rule_id or state.rule_id)


def _plain(kind: SentenceKind, body: str, *, label: Label | None = None, flags: tuple[Flag, ...] = ()) -> Sentence:
    return Sentence(kind=kind, text=body, label=label or LABEL_OF_KIND[kind], flags=list(flags))


def _cut(value: str, limit: int = EXCERPT_MAX) -> str:
    if len(value) <= limit:
        return value
    head = value[:limit]
    if not value[limit].isspace() and " " in head:
        head = head.rsplit(" ", 1)[0]
    return head.rstrip() + " […]"


_ARABIC = re.compile(r"[ء-ي]")


def _source_order(lang: str) -> tuple[str, str]:
    """The source languages of the corpus, in reading order: the reply language when the corpus has it, and
    French then Arabic for English (the corpus holds no English text)."""
    return ("ar", "fr") if lang == "ar" else ("fr", "ar")


def _excerpt(lookup, lang: str, facts: Facts) -> tuple[str | None, str, str | None]:
    """(excerpt, the source language of the excerpt, title): the first available source text, with a remark when
    its language is not the reply language."""
    order = _source_order(lang)
    for source in order:
        chosen = getattr(lookup, source, None)
        if chosen is not None:
            if source != lang:
                _remark(facts, "remark_excerpt_other_language", lang)
            return _cut(chosen.text), source, chosen.title
    return None, order[0], None


def _decree_text_id(ports: Ports) -> str | None:
    """The corpus text bound to the catalogue's decree, else the single text of rank decree."""
    bound = ports.corpus_text_id("decree")
    if bound:
        return bound
    decrees = [t.text_id for t in ports.list_texts() if t.rank == "decree"]
    return decrees[0] if len(decrees) == 1 else None


def _version_in_force(text_id: str, as_of: date, ports: Ports) -> str | None:
    for found in ports.list_texts():
        if found.text_id == text_id:
            in_force = [v for v in found.versions if v.effective_date <= as_of]
            return in_force[-1].version if in_force else None
    return None


def cite(rule_id: str, state, *, lang: str, as_of: date, ports: Ports) -> Facts:
    """The citation of one catalogue rule: confirmed version when active, else the corpus version in force."""
    facts = Facts()
    article = state.article
    if not article:
        return facts
    bound = ports.corpus_text_id(state.text)
    active = state.status == "active"
    text_id = bound if active else (bound or _decree_text_id(ports))
    lookup = None
    version = state.version if active else None
    basis = "confirmed" if active else "corpus_unconfirmed"
    if text_id is None:
        basis = "not_loaded"
        _remark(facts, "remark_decree_not_loaded", lang)
    elif active:
        lookup = ports.get_article(text_id, article, version=state.version)
    else:
        lookup = ports.get_article(text_id, article, at=as_of)
    if lookup is not None:
        version = lookup.version
    elif text_id is not None:
        if not active:
            version = _version_in_force(text_id, as_of, ports)
        facts.conflicts.append(ConflictFlag(
            kind="citation_missing", subject=rule_id, source_a=f"{rule_id}: article {article}",
            source_b=f"{text_id}: version {version}" if version else text_id))
        if active:
            basis = "not_loaded"
    excerpt, ex_lang, title = (None, _source_order(lang)[0], None) if lookup is None else _excerpt(lookup, lang, facts)
    fictitious = bool(lookup and lookup.fictitious)
    facts.fictitious_corpus = fictitious
    facts.citations.append(Citation(
        rule_id=rule_id, text_id=text_id if lookup is not None else None, title=title, article=article,
        version=version, version_basis=basis, effective_date=lookup.effective_date if lookup else None,
        label=lookup.label if lookup else "legal", rule_status=state.status, fictitious=fictitious,
        language=ex_lang, excerpt=excerpt))  # type: ignore[arg-type]
    words = TEXTS[f"basis_{basis}"][lang]
    body = (text("citation", lang, article=article, version=version, basis=words) if version
            else text("citation_no_version", lang, article=article, basis=words))
    facts.sentences.append(_rule_sentence("citation", body, state, lang, extra=("fictitious",) if fictitious else (),
                                          rule_id=rule_id))
    return facts


def nature_facts(nature: NatureResult, *, lang: str) -> Facts:
    facts = Facts()
    if nature.source == "tender":
        _remark(facts, "remark_nature_from_tender", lang)
    if nature.tender_nature and nature.question_nature and nature.tender_nature != nature.question_nature:
        facts.conflicts.append(ConflictFlag(
            kind="nature", subject="nature", source_a=f"tracking sheet: {nature.tender_nature}",
            source_b=f"question: {nature.question_nature}"))
    return facts


def _committee(amount: Decimal, category: str, *, lang: str, as_of: date, ports: Ports) -> Facts:
    facts = Facts()
    result = ports.route_committee(ports.committee_case(COMMITTEE_STAGE, category, amount))
    details = result.details
    matched, state = None, None
    if details.get("outcome") == "routed":
        # only specific catalogue rules are looked up; the aggregate result id is never a rule
        for rule_id in details.get("rules", []):
            candidate = ports.citation_state(rule_id)
            if candidate.status == "active" and candidate.article and candidate.article == details.get("article"):
                matched, state = rule_id, candidate
                break
    if matched is None:
        reason = details.get("reason")
        why = _word("committee_reason", reason if reason in ("no_routing_rule_for_stage", "no_matching_route",
                                                              "ambiguous_routes", "routing_rule_not_confirmed")
                    else "unknown", lang)
        facts.sentences.append(_plain("committee", text("committee_to_confirm", lang, reason=why),
                                      flags=("to_confirm",)))
        facts.committee_undetermined = True
        return facts
    name = TEXTS[f"committee_{result.value}"][lang] if f"committee_{result.value}" in TEXTS else str(result.value)
    facts.sentences.append(_rule_sentence("committee", text("committee_routed", lang, committee=name), state, lang,
                                          rule_id=matched))
    facts.extend(cite(matched, state, lang=lang, as_of=as_of, ports=ports))
    return facts


def procedure_facts(amount: Decimal, nature: NatureResult, *, lang: str, as_of: date, ports: Ports) -> Facts:
    """Procedure, committee and invitation for an amount including tax, from the catalogue's rules."""
    if nature.category is None:
        raise ValueError("the category must be known before the procedure is asked")
    facts = nature_facts(nature, lang=lang)
    facts.sentences.append(_plain("amount", text("amount", lang, amount=fmt_amount(amount, lang))))
    facts.sentences.append(_plain("category", text("category", lang, category=_word("category", nature.category,
                                                                                    lang))))
    result = ports.select_procedure(nature.category, amount)
    state = ports.citation_state(result.rule_id)
    outcome = result.details.get("outcome")
    if outcome == "procedure":
        name = _word("procedure", result.value, lang)
        extra: tuple[Flag, ...] = ()
    elif outcome == "to_confirm_by_person":
        name, extra = TEXTS["procedure_on_bound"][lang], ("boundary", "to_confirm")
        facts.boundary = True
    else:
        name, extra = TEXTS["procedure_undetermined"][lang], ("to_confirm",)
    facts.sentences.append(_rule_sentence("procedure", text("procedure", lang, procedure=name), state, lang,
                                          extra=extra))
    facts.extend(cite(result.rule_id, state, lang=lang, as_of=as_of, ports=ports))
    facts.extend(_committee(amount, nature.category, lang=lang, as_of=as_of, ports=ports))
    if outcome == "procedure" and result.value == "simplified":
        rule = ports.get_deadline(INVITATION_RULE)
        if rule.days is not None:
            invitation = ports.citation_state(INVITATION_RULE)
            facts.sentences.append(_rule_sentence(
                "invitation", text("invitation", lang, days=abs(rule.days)), invitation, lang, rule_id=INVITATION_RULE))
            facts.extend(cite(INVITATION_RULE, invitation, lang=lang, as_of=as_of, ports=ports))
    return facts


def article_facts(key: str, *, lang: str, as_of: date, ports: Ports) -> Facts:
    """One article of the decree, in force at `as_of`."""
    facts = Facts()
    text_id = _decree_text_id(ports)
    lookup = ports.get_article(text_id, key, at=as_of) if text_id else None
    if text_id is None:
        _remark(facts, "remark_decree_not_loaded", lang)
    if lookup is None:
        facts.sentences.append(_plain("article", text("article_not_found", lang), label="internal"))
        return facts
    excerpt, ex_lang, title = _excerpt(lookup, lang, facts)
    fictitious = lookup.fictitious
    facts.fictitious_corpus = fictitious
    facts.sentences.append(_plain("article", text("article", lang, article=lookup.article, version=lookup.version),
                                  flags=("fictitious",) if fictitious else ()))
    facts.citations.append(Citation(
        text_id=lookup.text_id, title=title, article=lookup.article, version=lookup.version,
        version_basis="corpus_unconfirmed", effective_date=lookup.effective_date, label=lookup.label,
        rule_status="to_confirm", fictitious=fictitious, language=ex_lang, excerpt=excerpt))  # type: ignore[arg-type]
    return facts


def search_facts(question: str, *, lang: str, ports: Ports) -> Facts:
    """The closest passages; the query is embedded at the confidential level."""
    facts = Facts()
    # The question's own script decides the first corpus language, not the screen: an Arabic question asked on the
    # French screen is searched in the Arabic texts. The other language adds its closest passages, so a French
    # question still reaches the decree, which is loaded in Arabic only.
    first = "ar" if _ARABIC.search(question) else _source_order(lang)[0]
    second = "fr" if first == "ar" else "ar"
    try:
        hits = ports.search(question, k=SEARCH_K, language=first, level=LEVEL)
        seen = {(h.text_id, h.version, h.language, h.article) for h in hits}
        try:
            extra = ports.search(question, k=OTHER_LANGUAGE_K, language=second, level=LEVEL)
        except SearchUnavailable:
            extra = []
        hits = [*hits, *(h for h in extra if (h.text_id, h.version, h.language, h.article) not in seen)]
    except SearchUnavailable:
        facts.sentences.append(_plain("search_unavailable", text("search_unavailable", lang)))
        return facts
    if not hits:
        facts.sentences.append(_plain("search_empty", text("search_empty", lang)))
        return facts
    for hit in hits:
        facts.fictitious_corpus |= hit.fictitious
        facts.sentences.append(_plain("search_hit", text("search_hit", lang, article=hit.article, version=hit.version),
                                      label=hit.label, flags=("fictitious",) if hit.fictitious else ()))
        facts.citations.append(Citation(
            text_id=hit.text_id, title=hit.heading, article=hit.article, version=hit.version,
            version_basis="corpus_unconfirmed", effective_date=hit.effective_date, label=hit.label,
            rule_status="to_confirm", fictitious=hit.fictitious, language=hit.language,
            excerpt=_cut(hit.excerpt)))
    return facts


def _risk_sentence(display: str, lang: str) -> Sentence:
    """The risk as its source states it: the qualifier is recognised, translated once, and flags only a simulation."""
    for label, key, flags in ((SIMULATED, "qualifier_simulated", ("simulated",)),
                              (OBSERVED, "qualifier_observed", ())):
        suffix = f" ({label})"
        if display.endswith(suffix):
            body = text("tender_risk", lang, risk=display[: -len(suffix)], qualifier=TEXTS[key][lang])
            return _plain("tender_risk", body, flags=flags)
    return _plain("tender_risk", text("tender_risk_unscored", lang))


def tender_facts(target: Target, *, can_read_risk: bool, lang: str, as_of: date, ports: Ports) -> Facts:
    """Status, nature, J120, legal validity gate and days left; risk only when the caller may read it."""
    facts = Facts()
    lot = target.lot
    facts.sentences.append(_plain("tender_status", text("tender_status", lang, status=_word("tender_status", lot.status, lang, unknown=True))))
    nature = nature_of_tender_kind(lot.kind)
    if nature:
        facts.sentences.append(_plain("tender_nature", text("tender_nature", lang, nature=_word("nature", nature,
                                                                                               lang))))
    j120 = None
    legal_end = None
    if lot.opening is not None:
        j120 = ports.j120_milestones(lot.opening).value["j120"]
        facts.sentences.append(_rule_sentence("tender_j120", text("tender_j120", lang, date=fmt_date(j120, lang)),
                                              ports.citation_state(J120_RULE), lang, rule_id=J120_RULE))
        validity = ports.legal_offer_validity(lot.opening)
        if validity.details.get("citable") and validity.value is not None:
            legal_end = validity.value
    validity_state = ports.citation_state(LEGAL_VALIDITY_RULE)
    if legal_end is not None:
        facts.sentences.append(_rule_sentence(
            "tender_legal_end", text("tender_legal_end", lang, date=fmt_date(legal_end, lang),
                                     article=validity.details["article"], version=validity.details["version"]),
            validity_state, lang, rule_id=LEGAL_VALIDITY_RULE))
        if j120 is not None and legal_end != j120:
            facts.conflicts.append(ConflictFlag(
                kind="offer_validity", subject="offer_validity", source_a=f"J120 (AFI): {j120.isoformat()}",
                source_b=f"legal: {legal_end.isoformat()}"))
    else:
        facts.sentences.append(_rule_sentence("tender_legal_end", text("tender_legal_end_to_confirm", lang),
                                              validity_state, lang, extra=("to_confirm",),
                                              rule_id=LEGAL_VALIDITY_RULE))
    if j120 is not None:
        facts.sentences.append(_plain("tender_days_left", text("tender_days_left", lang, days=(j120 - as_of).days)))
    if can_read_risk:
        risk = ports.tender_risk(target.tender)
        if risk is not None:
            facts.sentences.append(_risk_sentence(risk.risk_display, lang))
            facts.risk_shown = True
    return facts


_CAPTION_KEY = {"citation_missing": "conflict_citation_missing", "offer_validity": "conflict_offer_validity",
                "nature": "conflict_nature"}


def caption(conflict: ConflictFlag, lang: str) -> str:
    """The code-written sentence of a conflict; the two sources are named in the flag itself."""
    template = _CAPTION_KEY[conflict.kind]
    return text(template, lang, subject=conflict.subject) if "{subject}" in TEXTS[template][lang] \
        else text(template, lang)
