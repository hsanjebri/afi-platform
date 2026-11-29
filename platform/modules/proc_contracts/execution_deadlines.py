"""Deadlines of articles 101 to 104 started by recorded entries. Pure, no I/O, nothing stored.

Every due date comes from `proc_rules.deadline_for`; status, article and version are read from `proc_rules` at
each computation. Which entry closes which deadline is the one table below (to_confirm: the readings are
assumptions until the decree's text is loaded). Nothing here orders, pays or notifies: it states where a
deadline stands on `as_of`."""
from dataclasses import dataclass
from datetime import date

from modules.proc_contracts.contract import ExecutionDeadline, ExecutionEvent, RecordedEntry, TenderLot
from modules.proc_contracts.contract_record import current_entries, resolve_entry_id, subkind_of, trigger_of
from modules.proc_rules import contract as rules

_STATEMENT_KEYS = (("payment_statement", "interim"), ("payment_statement", "final"))


@dataclass(frozen=True)
class Closer:
    obligation: str                           # "act": a deadline to meet; "window": a period that may simply lapse
    closed_by: tuple[tuple[str, str | None], ...]   # (kind, subkind) of the entries that answer it
    scope: str                                # "root": same statement/acceptance; "lot": any of the lot, on >= start


CLOSERS: dict[str, Closer] = {   # to_confirm
    "works_statement_acceptance": Closer("act", (("execution_event", "statement_accepted"),
                                                 ("execution_event", "payment_refused")), "root"),
    "supplies_services_acceptance": Closer("act", (("acceptance", "provisional"), ("acceptance", "final")), "lot"),
    "payment_refusal_notice": Closer("window", (("execution_event", "payment_refused"),), "root"),
    "payment_order": Closer("act", (("execution_event", "payment_ordered"),), "root"),
    "payment_by_accountant": Closer("act", (("execution_event", "payment_made"),), "root"),
    "final_settlement_submission": Closer("act", (("payment_statement", "final"),), "lot"),
    "final_settlement_review": Closer("act", (("execution_event", "settlement_reviewed"),), "lot"),
}


def _key(rec: RecordedEntry) -> tuple[str, str | None]:
    return rec.entry.kind, subkind_of(rec.entry)


def execution_deadlines(lot: TenderLot, entries: list[RecordedEntry], as_of: date, cat=None,
                        holidays=None) -> list[ExecutionDeadline]:
    """Deadlines started by the lot's current entries as known on `as_of` (entries dated later do not exist)."""
    known = [r for r in entries if r.entry.on <= as_of and r.id is not None]
    current = current_entries(known)

    def root_of(rec: RecordedEntry) -> int:
        entry = rec.entry
        if isinstance(entry, ExecutionEvent) and entry.of_entry is not None:
            return resolve_entry_id(known, entry.of_entry)
        return rec.id

    roots = {r.id: root_of(r) for r in current}

    # (trigger name, starting entry, root, extra flags)
    starts: list[tuple[str, RecordedEntry, int, list[str]]] = []
    for rec in current:
        trigger = trigger_of(rec.entry)
        if trigger:
            starts.append((trigger, rec, roots[rec.id], []))
    received = {roots[r.id] for r in current if _key(r) == ("execution_event", "payment_order_received")}
    ordered: dict[int, RecordedEntry] = {}
    for rec in current:                       # current is by (on, id): the first one seen is the earliest
        if _key(rec) == ("execution_event", "payment_ordered"):
            ordered.setdefault(roots[rec.id], rec)
    for root, rec in ordered.items():
        if root not in received:
            starts.append(("payment_order_received", rec, root, ["trigger_is_payment_order_date"]))

    out: list[ExecutionDeadline] = []
    for trigger, rec, root, extra in starts:
        started_on = rec.entry.on
        for rule in rules.rules_for_trigger(trigger, cat):
            result = rules.deadline_for(rule.id, started_on, cat=cat, holidays=holidays)
            due = result.value
            closer = CLOSERS.get(rule.id)
            flags = {rule.status, *result.flags, *extra}
            if closer is None:
                obligation = "window"
                flags.add("no_closing_event_known")
            else:
                obligation = closer.obligation
            if (cat or rules.get_catalogue()).deadline(rule.id).get("special_case_days") is not None:
                flags.add("special_case_days_not_applied")
            answer = None
            if closer is not None:
                matching = [c for c in current if c.id != rec.id and _key(c) in closer.closed_by
                            and (roots[c.id] == root if closer.scope == "root" else c.entry.on >= started_on)]
                answer = min(matching, key=lambda c: (c.entry.on, c.id), default=None)
            closed_on = answer.entry.on if answer else None
            if answer is not None and answer.entry.on < started_on:
                flags.add("answered_before_trigger")
            if answer is not None:
                state = "met" if due is None or closed_on <= due else "met_late"
            elif due is not None and as_of > due:
                state = "overdue" if obligation == "act" else "lapsed"
            else:
                state = "open"
            simulated = rec.entry.label == "simulé" or (answer is not None and answer.entry.label == "simulé")
            if simulated:
                flags.add("simulated_entry")
            out.append(ExecutionDeadline(
                rule_id=rule.id, trigger=trigger, trigger_entry=rec.id, about_entry=root, started_on=started_on,
                due=due, days_left=None if answer is not None or due is None else (due - as_of).days, state=state,
                closed_by=answer.id if answer else None, closed_on=closed_on, obligation=obligation,
                kind=rule.kind, rule_status=rule.status, source=rule.source, article=rule.article,
                version=rule.version, flags=sorted(flags), simulated=simulated))
    out.sort(key=lambda d: (d.due is None, d.due or date.min, d.rule_id, d.trigger_entry))
    return out
