import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { monthGrid, shiftMonth, upcomingSessions, type CalendarEvent } from "@/lib/calendar";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type SessionCalendarProps = {
  events: CalendarEvent[];
  month: string; // YYYY-MM shown
  today: string; // the platform's reference date
  locale: "fr" | "ar";
  /** Root translator. */
  t: Translate;
  lotName: (lot: { lot_id: string; n: number }) => string;
};

const MAX_CHIPS = 3;

/**
 * The optimised plan as a month calendar: commission and board sessions with their lots, and each lot's
 * J120. Server-rendered; months change through links (?m=YYYY-MM), so it works without JavaScript.
 */
export function SessionCalendar({ events, month, today, locale, t, lotName }: SessionCalendarProps) {
  const tag = locale === "ar" ? "ar-TN" : "fr-FR";
  const weeks = monthGrid(month, events, today);
  const title = new Intl.DateTimeFormat(tag, { month: "long", year: "numeric", timeZone: "UTC" }).format(
    new Date(`${month}-01T00:00:00Z`),
  );
  const weekday = new Intl.DateTimeFormat(tag, { weekday: "short", timeZone: "UTC" });
  const dayLong = new Intl.DateTimeFormat(tag, { weekday: "long", day: "numeric", month: "long", timeZone: "UTC" });
  const tileDay = new Intl.DateTimeFormat(tag, { day: "numeric", timeZone: "UTC" });
  const tileMonth = new Intl.DateTimeFormat(tag, { month: "short", timeZone: "UTC" });
  const asDate = (iso: string) => new Date(`${iso}T00:00:00Z`);
  const href = (m: string) => ({ pathname: "/rassed/seances", query: { m } });
  const upcoming = upcomingSessions(events, today);

  const chipText = (e: CalendarEvent) => {
    const name = t(`seances.calendar.${e.kind}`);
    if (e.kind === "j120" && e.lots.length === 1) return `${name} · ${lotName(e.lots[0])}`;
    if (e.lots.length === 0) return `${name} · ${t("seances.calendar.free")}`;
    return `${name} · ${t("seances.calendar.lots", { count: e.lots.length })}`;
  };
  const chipTitle = (e: CalendarEvent) => e.lots.map(lotName).join(", ");

  return (
    <div className="cal-layout">
      <section className="panel cal" aria-labelledby="cal-title">
        <header className="cal-toolbar">
          <div className="cal-nav">
            <Link href={href(shiftMonth(month, -1))} className="cal-btn cal-arrow" aria-label={t("seances.calendar.prev")}>
              <span aria-hidden="true">‹</span>
            </Link>
            <Link href={href(shiftMonth(month, 1))} className="cal-btn cal-arrow" aria-label={t("seances.calendar.next")}>
              <span aria-hidden="true">›</span>
            </Link>
            <Link href={href(today.slice(0, 7))} className="cal-btn">
              {t("seances.calendar.today")}
            </Link>
          </div>
          <h2 id="cal-title" className="cal-title">
            {title}
          </h2>
          <nav className="cal-views" aria-label={t("seances.calendar.views")}>
            <span className="cal-btn is-active" aria-current="page">
              {t("seances.calendar.month")}
            </span>
            <Link href={{ pathname: "/rassed/seances", query: { m: month, view: "timeline" } }} className="cal-btn">
              {t("seances.calendar.timeline")}
            </Link>
          </nav>
        </header>

        <ul className="cal-legend">
          <li className="ev-commission">{t("seances.calendar.legendCommission")}</li>
          <li className="ev-board">{t("seances.calendar.legendBoard")}</li>
          <li className="ev-j120">{t("seances.calendar.legendJ120")}</li>
        </ul>

        <div className="cal-grid" role="table" aria-label={title}>
          <div className="cal-row cal-head" role="row">
            {weeks[0].map((d) => (
              <span key={d.date} className="cal-weekday" role="columnheader">
                {weekday.format(asDate(d.date))}
              </span>
            ))}
          </div>
          {weeks.map((week) => (
            <div key={week[0].date} className="cal-row" role="row">
              {week.map((d) => {
                const shown = d.events.slice(0, MAX_CHIPS);
                const hidden = d.events.length - shown.length;
                return (
                  <div
                    key={d.date}
                    role="cell"
                    className={`cal-day${d.inMonth ? "" : " is-outside"}${d.today ? " is-today" : ""}`}
                    aria-label={dayLong.format(asDate(d.date))}
                  >
                    <span className="cal-date">{d.day}</span>
                    {shown.map((e) => (
                      <span
                        key={e.kind}
                        className={`cal-chip ev-${e.kind}${e.lots.some((l) => l.expired) ? " has-expired" : ""}`}
                        title={e.lots.length > 0 ? chipTitle(e) : undefined}
                      >
                        <span className="cal-chip-text">{chipText(e)}</span>
                        {e.lots.length > 0 && <span className="visually-hidden"> : {chipTitle(e)}</span>}
                      </span>
                    ))}
                    {hidden > 0 && <span className="cal-more">{t("seances.calendar.more", { count: hidden })}</span>}
                  </div>
                );
              })}
            </div>
          ))}
        </div>
        <p className="cal-foot">{t("seances.calendar.planned")}</p>
      </section>

      <aside className="panel cal-agenda" aria-labelledby="cal-agenda-title">
        <h2 id="cal-agenda-title">
          <ConsoleIcon name="calendar" size={18} />
          {t("seances.calendar.upcoming")}
        </h2>
        {upcoming.length === 0 ? (
          <p className="muted">{t("seances.calendar.upcomingEmpty")}</p>
        ) : (
          <ol className="agenda-list">
            {upcoming.map((e) => (
              <li key={`${e.date}-${e.kind}`} className={`agenda-item ev-${e.kind}`}>
                <span className="agenda-tile" aria-hidden="true">
                  <strong>{tileDay.format(asDate(e.date))}</strong>
                  <span>{tileMonth.format(asDate(e.date))}</span>
                </span>
                <span className="agenda-body">
                  <span className="agenda-name">
                    {t(`seances.calendar.${e.kind === "board" ? "legendBoard" : "legendCommission"}`)}
                  </span>
                  <span className="agenda-when">{dayLong.format(asDate(e.date))}</span>
                  {e.capacity !== undefined && (
                    <span className="agenda-load">
                      {t("seances.calendar.load", { used: e.used ?? e.lots.length, capacity: e.capacity })}
                    </span>
                  )}
                  {e.lots.length > 0 && (
                    <span className="agenda-lots">
                      {e.lots.map((l) => (
                        <span key={l.lot_id} className={`agenda-lot${l.expired ? " is-expired" : ""}`}>
                          {lotName(l)}
                        </span>
                      ))}
                    </span>
                  )}
                </span>
              </li>
            ))}
          </ol>
        )}
      </aside>
    </div>
  );
}
