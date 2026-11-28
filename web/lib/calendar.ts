/**
 * Month calendar for the session planner: places the optimised plan's commission and board sessions and
 * each lot's J120 on a Monday-first month grid. Dates come from the API (ISO days); this file only lays
 * them out. No time zone is involved: every date is a calendar day.
 */
import type { ScheduleResult } from "./seances";

export type CalendarEventKind = "commission" | "board" | "j120";

export interface CalendarEvent {
  date: string; // YYYY-MM-DD
  kind: CalendarEventKind;
  /** Lots concerned: assigned to the session, or whose offers end that day. */
  lots: { lot_id: string; n: number; expired: boolean }[];
  /** Sessions only: places used and offered. */
  used?: number;
  capacity?: number;
}

export interface CalendarDay {
  date: string;
  day: number;
  inMonth: boolean;
  today: boolean;
  events: CalendarEvent[];
}

const MONTH = /^(\d{4})-(0[1-9]|1[0-2])$/;
const KIND_ORDER: Record<CalendarEventKind, number> = { commission: 0, board: 1, j120: 2 };

/** "2026-12" from a query value, or null when it is missing or malformed. */
export function parseMonth(value: string | string[] | undefined): string | null {
  const v = Array.isArray(value) ? value[0] : value;
  return v && MONTH.test(v) ? v : null;
}

export function monthOf(iso: string): string {
  return iso.slice(0, 7);
}

/** The month `delta` months after `month` ("2026-12", 1 → "2027-01"). */
export function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const index = y * 12 + (m - 1) + delta;
  return `${Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`;
}

function iso(date: Date): string {
  return date.toISOString().slice(0, 10);
}

/** Every event of the optimised plan: one per session (with its lots) and one per J120 day. */
export function calendarEvents(schedule: ScheduleResult): CalendarEvent[] {
  const events = new Map<string, CalendarEvent>();
  const add = (date: string, kind: CalendarEventKind) => {
    const key = `${date}|${kind}`;
    let event = events.get(key);
    if (!event) {
      event = { date, kind, lots: [] };
      events.set(key, event);
    }
    return event;
  };
  for (const load of schedule.session_load) {
    const event = add(load.date, load.kind);
    event.used = load.used;
    event.capacity = load.capacity;
  }
  for (const a of schedule.assignments) {
    const lot = { lot_id: a.lot_id, n: a.n, expired: a.expired };
    if (a.commission_session) add(a.commission_session, "commission").lots.push(lot);
    if (a.board_session) add(a.board_session, "board").lots.push(lot);
    if (a.j120) add(a.j120, "j120").lots.push(lot);
  }
  return [...events.values()].sort(
    (a, b) => a.date.localeCompare(b.date) || KIND_ORDER[a.kind] - KIND_ORDER[b.kind],
  );
}

/** The weeks (Monday first) covering `month`, each day with its events; `today` is marked. */
export function monthGrid(month: string, events: readonly CalendarEvent[], today: string): CalendarDay[][] {
  const [y, m] = month.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const offset = (first.getUTCDay() + 6) % 7; // Monday = 0
  const start = new Date(Date.UTC(y, m - 1, 1 - offset));
  const daysInMonth = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const weeks = Math.ceil((offset + daysInMonth) / 7);
  const byDate = new Map<string, CalendarEvent[]>();
  for (const e of events) byDate.set(e.date, [...(byDate.get(e.date) ?? []), e]);

  const grid: CalendarDay[][] = [];
  for (let w = 0; w < weeks; w += 1) {
    const week: CalendarDay[] = [];
    for (let d = 0; d < 7; d += 1) {
      const date = new Date(start);
      date.setUTCDate(start.getUTCDate() + w * 7 + d);
      const key = iso(date);
      week.push({
        date: key,
        day: date.getUTCDate(),
        inMonth: date.getUTCMonth() === m - 1,
        today: key === today,
        events: byDate.get(key) ?? [],
      });
    }
    grid.push(week);
  }
  return grid;
}

/** Sessions on or after `from`, soonest first, at most `limit`. */
export function upcomingSessions(events: readonly CalendarEvent[], from: string, limit = 6): CalendarEvent[] {
  return events.filter((e) => e.kind !== "j120" && e.date >= from).slice(0, limit);
}
