import type { CSSProperties } from "react";

/**
 * The survey plan behind the home and sign-in pages: an industrial zone cut into plots by roads,
 * drawn the way AFI's subdivision plans are. Deterministic (seeded), so server and client agree.
 *
 * Motion, all CSS and all dropped under reduced motion:
 * - the plots fall into place row by row, top to bottom (a cascade, once);
 * - a few plots fill and empty slowly, like lots being built;
 * - watched plots carry a red boundary with a segment that keeps running around them,
 *   the console's sign for a deadline under watch.
 */
const W = 1600;
const H = 1000;
const ROAD = 26;
const COLS = [0, 300, 640, 920, 1280, W];
const ROWS = [0, 230, 520, 760, H];

function seeded(seed: number) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };
}

type Plot = { x: number; y: number; w: number; h: number; kind: "open" | "tinted" | "built"; pulse: boolean };

function plots(): Plot[] {
  const rand = seeded(7);
  const out: Plot[] = [];
  for (let r = 0; r < ROWS.length - 1; r++) {
    for (let c = 0; c < COLS.length - 1; c++) {
      const x0 = COLS[c] + ROAD / 2;
      const y0 = ROWS[r] + ROAD / 2;
      const bw = COLS[c + 1] - COLS[c] - ROAD;
      const bh = ROWS[r + 1] - ROWS[r] - ROAD;
      // Each block is cut in one or two rows of plots of uneven widths, like a real subdivision
      const split = rand() > 0.35 ? 2 : 1;
      for (let k = 0; k < split; k++) {
        const y = y0 + (bh / split) * k;
        let x = x0;
        while (x < x0 + bw - 40) {
          const w = Math.min(60 + Math.round(rand() * 110), x0 + bw - x);
          const roll = rand();
          const kind = roll < 0.16 ? "built" : roll < 0.4 ? "tinted" : "open";
          out.push({ x, y, w, h: bh / split, kind, pulse: kind === "open" && rand() < 0.09 });
          x += w;
        }
      }
    }
  }
  return out;
}

const PLOTS = plots();

/** Plots under watch: position, size and how long one lap of the red segment takes. */
const WATCHED = [
  { x: COLS[3] + ROAD / 2 + 8, y: ROWS[1] + ROAD / 2 + 8, w: 150, h: 110, lap: 7 },
  { x: COLS[1] + ROAD / 2 + 6, y: ROWS[2] + ROAD / 2 + 6, w: 120, h: 92, lap: 9 },
  { x: COLS[4] + ROAD / 2 + 10, y: ROWS[3] + ROAD / 2 + 10, w: 132, h: 100, lap: 11 },
];

export function ParcelPlan() {
  return (
    <svg className="plan" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <defs>
        <pattern id="built" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="8" className="plan-hatch" />
        </pattern>
      </defs>
      {PLOTS.map((p, i) => (
        <rect
          key={i}
          x={p.x}
          y={p.y}
          width={p.w}
          height={p.h}
          className={`plan-plot plan-${p.kind}${p.pulse ? " plan-pulse" : ""}`}
          fill={p.kind === "built" ? "url(#built)" : undefined}
          // Cascade: rows fall top to bottom, a little later towards the end of each row
          style={{ "--fall": `${Math.round(p.y * 0.9 + p.x * 0.12)}ms`, "--pulse": `${(i % 7) * 1.3}s` } as CSSProperties}
        />
      ))}
      {WATCHED.map((w, i) => (
        <g key={i} style={{ "--lap": `${w.lap}s`, "--fall": `${1300 + i * 350}ms` } as CSSProperties}>
          <rect x={w.x} y={w.y} width={w.w} height={w.h} className="plan-watched" pathLength={1} />
          <rect x={w.x} y={w.y} width={w.w} height={w.h} className="plan-runner" pathLength={1} />
        </g>
      ))}
    </svg>
  );
}
