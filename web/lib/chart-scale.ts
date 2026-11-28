// Pure geometry for the server-rendered dashboard charts and the dial.
export type Dir = "ltr" | "rtl";

const DAY_MS = 86_400_000;

export function dayNumber(iso: string): number {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return Math.round(Date.UTC(y, m - 1, d) / DAY_MS);
}

export function isoFromDayNumber(n: number): string {
  return new Date(n * DAY_MS).toISOString().slice(0, 10);
}

export function addDays(iso: string, days: number): string {
  return isoFromDayNumber(dayNumber(iso) + days);
}

function build(min: number, max: number, x0: number, x1: number, dir: Dir) {
  const [a, b] = dir === "rtl" ? [x1, x0] : [x0, x1];
  const span = max - min;
  return (value: number): number => (span <= 0 ? (a + b) / 2 : a + ((value - min) / span) * (b - a));
}

export function linearScale(min: number, max: number, x0: number, x1: number, dir: Dir): (value: number) => number {
  return build(min, max, x0, x1, dir);
}

// Maps an ISO date to x. The domain end is inclusive, so the range covers end + 1 day.
export function dayScale(
  domainStart: string,
  domainEnd: string,
  x0: number,
  x1: number,
  dir: Dir,
): (iso: string) => number {
  const s = dayNumber(domainStart);
  const e = dayNumber(domainEnd) + 1;
  const x = build(s, e, x0, x1, dir);
  return (iso: string) => x(dayNumber(iso));
}

export function spanRect(
  span: { start: string; end: string },
  scale: (iso: string) => number,
): { x: number; width: number } {
  const a = scale(span.start);
  const b = scale(addDays(span.end, 1));
  return { x: Math.min(a, b), width: Math.max(1, Math.abs(b - a)) };
}

// First day of every month that falls inside [start, end].
export function monthTicks(start: string, end: string): string[] {
  const out: string[] = [];
  let [y, m] = start.split("-").map(Number);
  const last = dayNumber(end);
  const first = dayNumber(start);
  for (;;) {
    const iso = `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-01`;
    const n = dayNumber(iso);
    if (n > last) break;
    if (n >= first) out.push(iso);
    m += 1;
    if (m > 12) {
      m = 1;
      y += 1;
    }
  }
  return out;
}

export function niceMax(n: number): number {
  if (!Number.isFinite(n) || n <= 0) return 1;
  const pow = 10 ** Math.floor(Math.log10(n));
  const r = n / pow;
  const step = r <= 1 ? 1 : r <= 2 ? 2 : r <= 5 ? 5 : 10;
  return step * pow;
}

export function textAnchor(dir: Dir, logical: "start" | "end"): "start" | "end" {
  if (dir === "ltr") return logical;
  return logical === "start" ? "end" : "start";
}

const round = (v: number) => Math.round(v * 1000) / 1000;

function clamp01(f: number): number {
  return Number.isFinite(f) ? Math.min(1, Math.max(0, f)) : 0;
}

// Point on the half-circle dial: fraction 0 is on the reading-start side (left in ltr, right in rtl).
export function dialPoint(
  fraction: number,
  dir: Dir,
  cx: number,
  cy: number,
  r: number,
): { x: number; y: number } {
  const f = clamp01(fraction);
  const angle = Math.PI * (dir === "rtl" ? f : 1 - f);
  return { x: round(cx + r * Math.cos(angle)), y: round(cy - r * Math.sin(angle)) };
}

// SVG path of the arc from the reading-start side to the fraction (clockwise in ltr, counter-clockwise in rtl).
export function dialArc(fraction: number, dir: Dir, cx: number, cy: number, r: number): string {
  const f = clamp01(fraction);
  const start = dialPoint(0, dir, cx, cy, r);
  const end = dialPoint(f, dir, cx, cy, r);
  const large = f > 0.5 ? 1 : 0;
  const sweep = dir === "rtl" ? 0 : 1;
  return `M ${start.x} ${start.y} A ${r} ${r} 0 ${large} ${sweep} ${end.x} ${end.y}`;
}
