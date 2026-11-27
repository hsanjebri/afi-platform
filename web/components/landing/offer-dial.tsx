import type { CSSProperties } from "react";
import { OFFER_MILESTONES } from "@/lib/rule-facts";

/**
 * The life of an offer as a dial, drawn with arcs like AFI's logo: from bid opening (day 0) to
 * J120 (day 121). Green until J60, orange until J90, red-orange to J120. A needle sweeps the days
 * once when the dial comes into view. Day values come from lib/rule-facts (tested against the
 * rule catalogue).
 */
const CX = 230;
const CY = 232;
const R = 180;
const END = OFFER_MILESTONES.at(-1)!.day;

function point(day: number, radius: number) {
  const a = Math.PI * (1 - day / END);
  return { x: CX + radius * Math.cos(a), y: CY - radius * Math.sin(a) };
}

function arc(from: number, to: number) {
  const p0 = point(from, R);
  const p1 = point(to, R);
  return `M ${p0.x.toFixed(2)} ${p0.y.toFixed(2)} A ${R} ${R} 0 0 1 ${p1.x.toFixed(2)} ${p1.y.toFixed(2)}`;
}

const day = (key: string) => OFFER_MILESTONES.find((m) => m.key === key)!.day;
const SEGMENTS = [
  { from: 0, to: day("j60"), tone: "safe" },
  { from: day("j60"), to: day("j90"), tone: "watch" },
  { from: day("j90"), to: END, tone: "critical" },
] as const;

const SHORT: Record<string, string> = { j60: "J60", j120_minus_45: "J120−45", j90: "J90", j120: "J120" };

export function OfferDial({ startLabel }: { startLabel: string }) {
  return (
    <svg className="dial" viewBox="0 0 460 260" aria-hidden="true" direction="ltr">
      <path d={arc(0, END)} className="dial-track" />
      {SEGMENTS.map((s, i) => (
        <path
          key={s.tone}
          d={arc(s.from + (i ? 0.6 : 0), s.to - 0.6)}
          className={`dial-seg dial-${s.tone}`}
          pathLength={1}
          style={{ "--i": i } as CSSProperties}
        />
      ))}
      {OFFER_MILESTONES.map((m) => {
        const inner = point(m.day, R - 24);
        const outer = point(m.day, R + 20);
        const label = point(m.day, R + 38);
        return (
          <g key={m.key} className={`dial-tick dial-tick-${m.key}`}>
            <line x1={inner.x} y1={inner.y} x2={outer.x} y2={outer.y} />
            <text x={label.x} y={label.y} textAnchor="middle" dominantBaseline="middle">
              {SHORT[m.key]}
            </text>
          </g>
        );
      })}
      <g className="dial-needle" style={{ transformOrigin: `${CX}px ${CY}px` } as CSSProperties}>
        <line x1={CX} y1={CY} x2={CX - (R - 40)} y2={CY} />
        <circle cx={CX - (R - 40)} cy={CY} r={6} />
      </g>
      <circle cx={CX} cy={CY} r={9} className="dial-hub" />
      <text x={CX - R} y={CY + 24} textAnchor="middle" className="dial-start-label">
        {startLabel}
      </text>
    </svg>
  );
}
