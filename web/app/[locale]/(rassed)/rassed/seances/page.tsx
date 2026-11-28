import type { CSSProperties } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { Counter } from "@/components/counter";
import { SessionCalendar } from "@/components/rassed/session-calendar";
import { Link } from "@/i18n/navigation";
import { calendarEvents, monthOf, parseMonth } from "@/lib/calendar";
import { apiPost } from "@/lib/api";
import { lotNumber } from "@/lib/dashboard";
import {
  axisFor,
  monthTicks,
  planRows,
  position,
  summarizePlans,
  type Assignment,
  type Axis,
  type PlanRow,
  type ScheduleResult,
} from "@/lib/seances";
import { WhatIfPanel } from "./what-if-panel";

/**
 * The session planner: the commission and board plan as it runs today (first come, first served) beside the
 * plan proposed by the optimiser, on one time axis, then a what-if. Proposals only: a person books sessions.
 */
export default async function SessionPlanner({ searchParams }: PageProps<"/[locale]/rassed/seances">) {
  const raw = await searchParams;
  const view = raw.view === "timeline" ? "timeline" : "month";
  const locale = await getLocale();
  const t = await getTranslations();
  const res = await apiPost<ScheduleResult>("/or/schedule", {});
  if (!res.ok) {
    const forbidden = res.status === 403;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{forbidden ? t("seances.forbiddenTitle") : t("dashboard.unavailableTitle")}</h2>
        <p>{forbidden ? t("seances.forbiddenBody") : t("dashboard.unavailableBody")}</p>
      </section>
    );
  }

  const schedule = res.data;
  const month = parseMonth(raw.m) ?? monthOf(schedule.run.as_of);
  const rows = planRows(schedule);
  const s = summarizePlans(schedule, rows);
  const axis = axisFor(schedule.run.as_of, rows);
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { day: "numeric", month: "short", timeZone: "UTC" });
  const monthFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { month: "short", timeZone: "UTC" });
  const day = (iso: string) => dateFmt.format(new Date(`${iso}T00:00:00Z`));
  const lotName = (r: { lot_id: string; n: number }) => {
    const lot = lotNumber(r.lot_id);
    return lot === null ? t("dashboard.tender", { n: r.n }) : t("dashboard.tenderLot", { n: r.n, lot });
  };

  const lane = (kind: "current" | "optimised", a: Assignment | null, row: PlanRow) => {
    const name = t(`seances.lane.${kind}`);
    if (a === null) return <div className={`plan-lane lane-${kind}`} />;
    const start = a.release_date ?? schedule.run.as_of;
    const end = a.board_session ?? a.commission_session;
    const parts = [
      a.commission_session ? t("seances.sr.commission", { date: day(a.commission_session) }) : null,
      a.board_session ? t("seances.sr.board", { date: day(a.board_session) }) : t("seances.sr.noBoard"),
      a.expired ? t("seances.sr.late") : t("seances.sr.onTime"),
    ].filter(Boolean);
    return (
      <div className={`plan-lane lane-${kind}${a.expired ? " lane-late" : ""}`}>
        <span className="plan-sr">
          {name} : {parts.join(", ")}
        </span>
        {end && (
          <span
            className="lane-wait"
            aria-hidden="true"
            style={{ "--from": position(start, axis), "--to": position(end, axis) } as CSSProperties}
          />
        )}
        {a.commission_session && (
          <span
            className="mark mark-commission"
            aria-hidden="true"
            title={t("seances.sr.commission", { date: day(a.commission_session) })}
            style={{ "--x": position(a.commission_session, axis) } as CSSProperties}
          />
        )}
        {a.board_session ? (
          <span
            className="mark mark-board"
            aria-hidden="true"
            title={t("seances.sr.board", { date: day(a.board_session) })}
            style={{ "--x": position(a.board_session, axis) } as CSSProperties}
          />
        ) : (
          <span className="lane-none" aria-hidden="true">
            {t("seances.noSession")}
          </span>
        )}
        {kind === "optimised" && row.moved && <span className="plan-sr">{t("seances.sr.moved")}</span>}
      </div>
    );
  };

  return (
    <div className="planner">
      <section className="ledger" aria-label={t("seances.summary")}>
        <div className="ledger-cell">
          <Counter value={s.lots} locale={locale} />
          <span className="ledger-label">{t("seances.toPlan")}</span>
          <span className="ledger-hint">{t("seances.alreadyExpired", { count: schedule.already_expired.length })}</span>
        </div>
        <div className="ledger-cell">
          <Counter value={s.expiredNow} locale={locale} />
          <span className="ledger-label">{t("seances.expiredNow")}</span>
        </div>
        <div className="ledger-cell">
          <Counter value={s.expiredOptimised} locale={locale} />
          <span className="ledger-label">{t("seances.expiredOptimised")}</span>
        </div>
        <div className={`ledger-cell${s.saved > 0 ? " ledger-cell-good" : ""}`}>
          <Counter value={s.saved} locale={locale} />
          <span className="ledger-label">{t("seances.saved")}</span>
          {s.lost > 0 && <span className="ledger-hint ledger-hint-alert">{t("seances.lost", { count: s.lost })}</span>}
        </div>
      </section>

      {view === "month" && (
        <SessionCalendar
          events={calendarEvents(schedule)}
          month={month}
          today={schedule.run.as_of}
          locale={locale === "ar" ? "ar" : "fr"}
          t={t as unknown as (key: string, values?: Record<string, string | number>) => string}
          lotName={lotName}
        />
      )}

      {view === "timeline" && (
      <section className="panel plan-panel">
        <div className="plan-panel-head">
          <h2>{t("seances.timelineTitle")}</h2>
          <nav className="cal-views" aria-label={t("seances.calendar.views")}>
            <Link href={{ pathname: "/rassed/seances", query: { m: month } }} className="cal-btn">
              {t("seances.calendar.month")}
            </Link>
            <span className="cal-btn is-active" aria-current="page">
              {t("seances.calendar.timeline")}
            </span>
          </nav>
        </div>
        <p className="plan-lede">
          {s.saved > 0
            ? t("seances.ledeSaved", { saved: s.saved, moved: s.moved })
            : s.moved > 0
              ? t("seances.ledeMoved", { moved: s.moved })
              : t("seances.ledeSame")}
        </p>
        <ul className="plan-legend" aria-label={t("seances.legend.label")}>
          <li>
            <span className="mark mark-commission" aria-hidden="true" /> {t("seances.legend.commission")}
          </li>
          <li>
            <span className="mark mark-board" aria-hidden="true" /> {t("seances.legend.board")}
          </li>
          <li>
            <span className="legend-j120" aria-hidden="true" /> {t("seances.legend.j120")}
          </li>
          <li>
            <span className="legend-swatch lane-current" aria-hidden="true" /> {t("seances.lane.current")}
          </li>
          <li>
            <span className="legend-swatch lane-optimised" aria-hidden="true" /> {t("seances.lane.optimised")}
          </li>
        </ul>

        {rows.length === 0 ? (
          <p className="muted">{t("seances.empty")}</p>
        ) : (
          <div className="plan-grid">
            <div className="plan-row plan-axis-row" aria-hidden="true">
              <span />
              <span />
              <div className="plan-axis">
                <span className="axis-tick axis-today" style={{ "--x": 0 } as CSSProperties}>
                  {t("seances.today")}
                </span>
                {monthTicks(axis).map((m) => (
                  <span key={m} className="axis-tick" style={{ "--x": position(m, axis) } as CSSProperties}>
                    {monthFmt.format(new Date(`${m}T00:00:00Z`))}
                  </span>
                ))}
              </div>
            </div>
            <ol className="plan-rows">
              {rows.map((r) => (
                <li key={r.lot_id} className={`plan-row outcome-${r.outcome}`}>
                  <span className="plan-lot">
                    {lotName(r)}
                    {r.outcome !== "same" && <span className={`plan-tag tag-${r.outcome}`}>{t(`seances.outcome.${r.outcome}`)}</span>}
                    {r.j120 && <span className="plan-j120-date">{t("seances.j120On", { date: day(r.j120) })}</span>}
                  </span>
                  <span className="plan-lane-names" aria-hidden="true">
                    <span>{t("seances.lane.current")}</span>
                    <span>{t("seances.lane.optimised")}</span>
                  </span>
                  <div className="plan-track">
                    {lane("current", r.current, r)}
                    {lane("optimised", r.optimised, r)}
                    {r.j120 && <span className="plan-j120" aria-hidden="true" style={{ "--x": position(r.j120, axis) } as CSSProperties} />}
                    <span className="plan-today" aria-hidden="true" />

                  </div>
                </li>
              ))}
            </ol>
          </div>
        )}
        <p className="plan-simulated">{t("seances.simulated")}</p>
      </section>
      )}

      <WhatIfPanel
        asOf={schedule.run.as_of}
        horizonDays={schedule.run.settings.horizon_days}
        commissionCapacity={schedule.run.settings.commission_capacity}
        boardCapacity={schedule.run.settings.board_capacity}
      />

      <details className="plan-assumptions">
        <summary>{t("seances.assumptions")}</summary>
        <ul>
          {schedule.current_practice && <li>{schedule.current_practice.rule}</li>}
          {schedule.run.assumptions.map((a) => (
            <li key={a}>{a}</li>
          ))}
        </ul>
        <p className="muted">{t("seances.assumptionsNote")}</p>
      </details>
    </div>
  );
}
