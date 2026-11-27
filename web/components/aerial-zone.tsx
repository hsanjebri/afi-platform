import type { CSSProperties, ReactNode } from "react";

/**
 * Hero visual of the home page: an aerial view of an industrial zone, drawn in AFI's soft colours.
 * Roads cut the land into blocks and plots; plots hold buildings, solar roofs, trees, or stay beige
 * (land still for sale). Deterministic (seeded) so the server and the browser draw the same image.
 *
 * Motion (CSS, all dropped under reduced motion): a slow camera drift over the zone, a few
 * buildings going up, trucks driving the roads, and two plots under watch with the red-orange
 * boundary of a J120 deadline running around them.
 */
const W = 1600;
const H = 900;
const ROAD = 30;
const V_ROADS = [330, 690, 1010, 1370]; // x of vertical road centres
const H_ROADS = [250, 590]; // y of horizontal road centres

function seeded(seed: number) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };
}

type Lot = { x: number; y: number; w: number; h: number };

/** Blocks are the land between roads; each is cut into one or two rows of plots. */
function lots(): Lot[] {
  const rand = seeded(11);
  const xs = [-ROAD / 2, ...V_ROADS, W + ROAD / 2];
  const ys = [-ROAD / 2, ...H_ROADS, H + ROAD / 2];
  const out: Lot[] = [];
  for (let r = 0; r < ys.length - 1; r++) {
    for (let c = 0; c < xs.length - 1; c++) {
      const x0 = xs[c] + ROAD / 2 + 12;
      const y0 = ys[r] + ROAD / 2 + 12;
      const bw = xs[c + 1] - xs[c] - ROAD - 24;
      const bh = ys[r + 1] - ys[r] - ROAD - 24;
      const rows = bh > 200 ? 2 : 1;
      for (let k = 0; k < rows; k++) {
        const h = bh / rows;
        let x = x0;
        while (x < x0 + bw - 50) {
          const w = Math.min(90 + Math.round(rand() * 90), x0 + bw - x);
          out.push({ x, y: y0 + h * k, w, h });
          x += w;
        }
      }
    }
  }
  return out;
}

const ROOFS = ["#ffffff", "#eef2f6", "#e3e9ee", "#d6dfe6"];

function drawLot(lot: Lot, i: number, rand: () => number): ReactNode {
  const roll = rand();
  const pad = 9;
  const inner = { x: lot.x + pad, y: lot.y + pad, w: lot.w - pad * 2, h: lot.h - pad * 2 };
  const parcel = <rect key="p" x={lot.x} y={lot.y} width={lot.w} height={lot.h} className="az-parcel" />;

  if (roll < 0.14) {
    // Land still for sale
    return (
      <g key={i}>
        <rect x={lot.x} y={lot.y} width={lot.w} height={lot.h} className="az-parcel az-free" />
      </g>
    );
  }
  if (roll < 0.26) {
    // Trees
    const trees = Array.from({ length: 6 + Math.floor(rand() * 6) }, (_, t) => (
      <circle
        key={t}
        cx={inner.x + rand() * inner.w}
        cy={inner.y + rand() * inner.h}
        r={6 + rand() * 7}
        className={t % 2 ? "az-tree" : "az-tree az-tree-dark"}
      />
    ));
    return (
      <g key={i}>
        {parcel}
        {trees}
      </g>
    );
  }
  if (roll < 0.36) {
    // Solar field
    const rows = Math.floor(inner.h / 14);
    return (
      <g key={i}>
        {parcel}
        {Array.from({ length: rows }, (_, s) => (
          <rect key={s} x={inner.x} y={inner.y + s * 14} width={inner.w} height={8} className="az-solar" />
        ))}
      </g>
    );
  }
  // Building with its shadow; a few go up when the page opens
  const bw = inner.w * (0.62 + rand() * 0.3);
  const bh = inner.h * (0.55 + rand() * 0.35);
  const bx = inner.x + (inner.w - bw) * rand();
  const by = inner.y + (inner.h - bh) * rand();
  const rising = i % 9 === 4;
  const roof = ROOFS[Math.floor(rand() * ROOFS.length)];
  const vents = Math.floor(rand() * 3);
  return (
    <g key={i}>
      {parcel}
      <g
        className={rising ? "az-building az-rising" : "az-building"}
        style={{ "--rise": `${1.2 + (i % 5) * 0.5}s`, transformOrigin: `${bx}px ${by + bh}px` } as CSSProperties}
      >
        <rect x={bx + 8} y={by + 8} width={bw} height={bh} className="az-shadow" />
        <rect x={bx} y={by} width={bw} height={bh} fill={roof} className="az-roof" />
        <line x1={bx} y1={by + bh / 2} x2={bx + bw} y2={by + bh / 2} className="az-ridge" />
        {Array.from({ length: vents }, (_, v) => (
          <rect key={v} x={bx + 10 + v * 18} y={by + 8} width={10} height={7} className="az-vent" />
        ))}
      </g>
    </g>
  );
}

const LOTS = lots();
const DRAWN = (() => {
  const rand = seeded(23);
  return LOTS.map((lot, i) => drawLot(lot, i, rand));
})();

/** Two plots under watch, on the open side of the image (away from the headline and its shade). */
const WATCHED = [
  LOTS.find((l) => l.x > 1040 && l.y > 280 && l.y < 560)!,
  LOTS.find((l) => l.x > 720 && l.x < 990 && l.y > 620)!,
];

/** Trucks: which road, which lane, which way, how long one crossing takes. */
const TRUCKS = [
  { axis: "h", at: H_ROADS[0] - 7, dir: 1, dur: 22, delay: 0 },
  { axis: "h", at: H_ROADS[0] + 7, dir: -1, dur: 27, delay: 6 },
  { axis: "h", at: H_ROADS[1] + 7, dir: -1, dur: 25, delay: 2 },
  { axis: "v", at: V_ROADS[1] + 7, dir: 1, dur: 19, delay: 4 },
  { axis: "v", at: V_ROADS[3] - 7, dir: -1, dur: 23, delay: 9 },
] as const;

export function AerialZone() {
  return (
    <svg className="aerial" viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <rect width={W} height={H} className="az-ground" />
      {DRAWN}
      {V_ROADS.map((x) => (
        <g key={`v${x}`}>
          <rect x={x - ROAD / 2} y={0} width={ROAD} height={H} className="az-road" />
          <line x1={x} y1={0} x2={x} y2={H} className="az-lane" />
        </g>
      ))}
      {H_ROADS.map((y) => (
        <g key={`h${y}`}>
          <rect x={0} y={y - ROAD / 2} width={W} height={ROAD} className="az-road" />
          <line x1={0} y1={y} x2={W} y2={y} className="az-lane" />
        </g>
      ))}
      {TRUCKS.map((t, i) => (
        <g
          key={i}
          className={`az-truck az-truck-${t.axis}${t.dir < 0 ? " az-truck-back" : ""}`}
          style={{ "--dur": `${t.dur}s`, "--delay": `-${t.delay}s`, "--at": `${t.at}px` } as CSSProperties}
        >
          <rect x={-15} y={-4.5} width={22} height={9} className="az-trailer" />
          <rect x={8} y={-4.5} width={8} height={9} className="az-cab" />
        </g>
      ))}
      {WATCHED.map((lot, i) => (
        <g key={i} style={{ "--lap": `${8 + i * 3}s`, "--fall": `${1.6 + i * 0.5}s` } as CSSProperties}>
          <rect x={lot.x} y={lot.y} width={lot.w} height={lot.h} className="plan-watched" pathLength={1} />
          <rect x={lot.x} y={lot.y} width={lot.w} height={lot.h} className="plan-runner" pathLength={1} />
        </g>
      ))}
    </svg>
  );
}
