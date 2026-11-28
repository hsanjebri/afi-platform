"""Console demo of proc_or results for a few tenders (numbers from code only)."""
from datetime import date

from modules.proc_or.contract import (
    ORSettings, ORSettingsChanges, ScheduleRequest, Session, WhatIfRequest, schedule, tender_risk, what_if,
)

STEP_FR = {"tuneps_insertion": "Insertion TUNEPS", "opening": "Ouverture", "sent_for_evaluation": "Envoi évaluation",
           "evaluation_report": "Rapport d'évaluation", "commission_submission": "Commission",
           "board_date": "Conseil d'administration", "signature_date": "Signature"}


def run(tenders: list[int], extra_board: list[date], eval_max: int | None) -> None:
    s = ORSettings()
    sched = schedule(ScheduleRequest(settings=s))
    slots = {a.lot_id: a for a in sched.assignments}
    run_info = None
    for n in tenders:
        tr = tender_risk(n, s)
        if tr is None:
            print(f"\nAO {n} : introuvable")
            continue
        run_info = tr.run
        print(f"\n=== AO n° {n} — risque d'expiration des offres (max des lots) : {tr.risk_display} ===")
        for r in tr.lots:
            print(f"  lot {r.lot_id:<5} {r.status:<27} J120 {r.j120}  J-{r.days_left:<4} risque {r.risk_display:>17}"
                  f"  signature p10/p50/p90 {r.signature_p10} / {r.signature_p50} / {r.signature_p90}"
                  + (f"  [{', '.join(r.flags)}]" if r.flags else ""))
        for cp in tr.critical_paths[:1]:
            print(f"  Chemin critique (lot {cp.lot_id}) : signature projetée {cp.projected_signature}, "
                  f"marge vs J120 {cp.slack_days} j, goulot restant : {STEP_FR.get(cp.remaining_bottleneck_step, '—')}")
            for p in cp.steps:
                latest = f"  au plus tard {p.latest_date} (marge {p.slack_days} j)" if p.latest_date else ""
                dur = "" if p.days_from_previous is None else f"{p.days_from_previous:+d} j"
                print(f"    {STEP_FR[p.step]:<26} {str(p.date or '—'):<11} {dur:<7} {p.source:<9}{latest}")
        for r in tr.lots:
            a = slots.get(r.lot_id)
            if a:
                print(f"  Ordonnanceur lot {a.lot_id}: commission {a.commission_session or 'déjà saisie'}, "
                      f"CA {a.board_session}, signature projetée {a.projected_signature} -> "
                      f"{'OFFRE EXPIRÉE' if a.expired else 'dans les délais'} (poids {a.weight_kdt} kDT, {a.weight_source})")

    print(f"\n=== Ordonnanceur (CP-SAT, {sched.solver_status}) : {sched.expired_count} lots expirés "
          f"({sched.expired_weight_kdt} kDT), déjà expirés avant séance : {sched.already_expired or 'aucun'} ===")

    changes = ORSettingsChanges(evaluation_max_days=eval_max,
                                extra_board_sessions=[Session(date=d, capacity=s.board_capacity) for d in extra_board])
    wi = what_if(WhatIfRequest(base=s, changes=changes))
    desc = ", ".join(filter(None, [f"CA supplémentaire {', '.join(map(str, extra_board))}" if extra_board else "",
                                   f"évaluation plafonnée à {eval_max} j" if eval_max is not None else ""]))
    print(f"\n=== Et si : {desc or 'aucun changement'} [simulé] ===")
    for d in wi.lots:
        if d.n in tenders or d.saved:
            print(f"  lot {d.lot_id:<5} {d.old_display:>17} -> {d.new_display:>17}" + ("  SAUVÉ" if d.saved else ""))
    print(f"  Expirations attendues (lots ouverts) : {wi.expected_expirations_old} -> {wi.expected_expirations_new}")
    print(f"  Sauvés (risque < {wi.risk_threshold:.0%}) : {wi.saved_by_risk or 'aucun'} ; "
          f"sauvés par l'ordonnanceur : {wi.saved_by_schedule or 'aucun'}")
    print(f"  Lots expirés dans le planning : {wi.old_schedule.expired_count} -> {wi.new_schedule.expired_count}")

    if run_info:
        print(f"\nCalcul au {run_info.as_of}, {run_info.n_runs} tirages, graine {run_info.seed}. Hypothèses :")
        for a in run_info.assumptions:
            print(f"  - {a}")
        for an in run_info.data_anomalies:
            print(f"  ! Données AO {an.n} : {an.note}")


OUTCOME_FR = {"expired": "offres expirées", "on_time": "signé à temps", "unsuccessful": "infructueux",
              "open": "en cours", "unknown": "inconnu (J120 manquant)"}


def backtest_report(tenders: list[int], as_of: date, truth_date: date | None,
                    board_sessions: list[date] | None) -> None:
    from modules.proc_or.contract import backtest
    s = ORSettings()
    if board_sessions:
        s = ORSettings(board_sessions=[Session(date=d, capacity=s.board_capacity) for d in board_sessions])
    res = backtest(tenders, as_of, truth_date, s)
    cal = "calendrier CA fourni : " + ", ".join(map(str, board_sessions)) if board_sessions else \
        "calendrier CA par défaut (hypothèse)"
    print(f"=== Rejeu au {res.as_of} des AO {', '.join(map(str, tenders))}, issue connue au {res.truth_date} "
          f"[{res.label}] — {cal} ===")
    for r in res.rows:
        print(f"  lot {r.lot_id:<5} {r.status_at_as_of:<27} J120 {r.j120}  risque prédit {r.risk_display:>17}"
              f"  signature p50 {r.predicted_signature_p50}  -> {OUTCOME_FR[r.outcome]}")
    for lot_id in res.not_open:
        print(f"  lot {lot_id:<5} pas ouvert au {res.as_of} : hors rejeu")
    c = res.confusion
    found = {r.n for r in res.rows} | {int(x.split('.')[0]) for x in res.not_open}
    for n in sorted(set(tenders) - found):
        print(f"  AO {n} : introuvable")
    print(f"\n  Score de Brier : {res.brier_score if res.brier_score is not None else '—'} "
          "(0 = parfait, 1 = toujours faux)")
    print(f"  Seuil {c.threshold:.0%} : alertés et expirés {c.warned_expired}, fausses alertes {c.warned_on_time}, "
          f"expirés manqués {c.missed_expired}, calmes et à temps {c.quiet_on_time}")
    print(f"  Étapes à données minces : {', '.join(res.run.thin_steps) or 'aucune'}")
