import type { CSSProperties } from "react";
import { deadlineGauge } from "@/lib/dashboard";

/**
 * Small live previews of Rassed's screens for the home page. Every value here is an invented
 * example, marked as such on the tile; no real tender reaches this public page.
 */
type T = (key: string, values?: Record<string, string | number>) => string;

const vars = (v: Record<string, string | number>) => v as CSSProperties;

const WATCH_ROWS = [
  { n: 12, lot: null, days: -3, tone: "critical", level: "escalation" },
  { n: 7, lot: 2, days: 9, tone: "watch", level: "due" },
  { n: 15, lot: null, days: 24, tone: "watch", level: "reminder" },
  { n: 21, lot: null, days: 41, tone: "safe", level: null },
  { n: 4, lot: 1, days: 63, tone: "safe", level: null },
] as const;

/** The nearest deadline still ahead, shown in the countdown ring. */
const NEXT = WATCH_ROWS.find((r) => r.days > 0)!;

export function WatchPreview({ t }: { t: T }) {
  return (
    <div className="pv pv-watch">
      <p className="pv-watch-summary">
        <span className="pv-pulse" />
        {t("landing.previewWatchSummary", { count: 3 })}
      </p>
      <div className="pv-watch-body">
        <ol>
          {WATCH_ROWS.map((r, i) => (
            <li key={r.n} className={`pv-row tone-${r.tone}`} style={vars({ "--i": i })}>
              <span className="pv-lot">
                {r.lot === null ? t("dashboard.tender", { n: r.n }) : t("dashboard.tenderLot", { n: r.n, lot: r.lot })}
              </span>
              <span className="pv-gauge">
                <span style={vars({ "--fill": deadlineGauge(r.days) })} />
              </span>
              <span className="pv-when">
                {r.days < 0 ? t("dashboard.overdueBy", { days: -r.days }) : t("dashboard.dueIn", { days: r.days })}
              </span>
              {r.level && <span className="pv-badge">{t(`level.${r.level}`)}</span>}
            </li>
          ))}
        </ol>
        <div className="pv-ring">
          <svg viewBox="0 0 100 100">
            <circle cx="50" cy="50" r="42" className="pv-ring-track" />
            <circle
              cx="50"
              cy="50"
              r="42"
              pathLength={1}
              className="pv-ring-arc"
              style={vars({ "--fill": deadlineGauge(NEXT.days) })}
            />
          </svg>
          <span className="pv-ring-center">{t("landing.ringDays", { days: NEXT.days })}</span>
          <span className="pv-ring-caption">{t("landing.nextDeadline")}</span>
        </div>
      </div>
    </div>
  );
}

const STEPS = ["Tuneps", "Opening", "Evaluation", "Commission", "Board", "Signature"] as const;
const BLOCKING = 3;

export function TrackerPreview({ t }: { t: T }) {
  return (
    <div className="pv pv-tracker" style={vars({ "--steps": STEPS.length, "--reach": BLOCKING })}>
      <div className="pv-track">
        <span className="pv-track-fill" />
      </div>
      <ol>
        {STEPS.map((s, i) => (
          <li
            key={s}
            className={i < BLOCKING ? "is-done" : i === BLOCKING ? "is-blocking" : undefined}
            style={vars({ "--i": i })}
          >
            <span className="pv-dot" />
            <span className="pv-step">{t(`landing.step${s}`)}</span>
          </li>
        ))}
      </ol>
      <p className="pv-blocking-note">{t("landing.blockingStep")}</p>
    </div>
  );
}

export function LegalPreview({ t }: { t: T }) {
  return (
    <div className="pv pv-legal">
      <p className="pv-bubble pv-question">{t("landing.legalQuestion")}</p>
      <div className="pv-bubble pv-answer">
        <span className="pv-typing" aria-hidden="true">
          <span />
          <span />
          <span />
        </span>
        <p>{t("landing.legalAnswer")}</p>
        <p className="pv-chips">
          <span className="pv-chip">{t("ruleKind.contractual")}</span>
          <span className="pv-chip pv-chip-quiet">{t("landing.legalSource")}</span>
        </p>
      </div>
    </div>
  );
}

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"] as const;
const SESSIONS = [
  { day: 1, kind: "Commission", files: 6, top: 18 },
  { day: 3, kind: "Board", files: 4, top: 48 },
  { day: 4, kind: "Commission", files: 5, top: 10 },
] as const;

export function SchedulePreview({ t }: { t: T }) {
  return (
    <div className="pv pv-schedule">
      {DAYS.map((d, i) => (
        <div key={d} className="pv-day">
          <span className="pv-day-name">{t(`landing.week${d}`)}</span>
          {SESSIONS.filter((s) => s.day === i).map((s) => (
            <span
              key={s.kind + s.day}
              className={`pv-session pv-session-${s.kind.toLowerCase()}`}
              style={vars({ "--top": `${s.top}%`, "--i": i })}
            >
              <strong>{t(`landing.session${s.kind}`)}</strong>
              {t("landing.sessionFiles", { count: s.files })}
            </span>
          ))}
        </div>
      ))}
    </div>
  );
}

export function WhatIfPreview({ t }: { t: T }) {
  return (
    <div className="pv pv-whatif">
      <p className="pv-label">{t("landing.whatifSlider")}</p>
      <div className="pv-slider">
        <span className="pv-slider-track" />
        <span className="pv-slider-knob">
          <span className="pv-from">1</span>
          <span className="pv-to">2</span>
        </span>
      </div>
      <p className="pv-label">{t("landing.whatifExpired")}</p>
      <div className="pv-bars">
        <span className="pv-bar-label">{t("landing.whatifBefore")}</span>
        <span className="pv-bar pv-bar-before" />
        <span className="pv-bar-value">12</span>
        <span className="pv-bar-label">{t("landing.whatifAfter")}</span>
        <span className="pv-bar pv-bar-after" />
        <span className="pv-bar-value">5</span>
      </div>
    </div>
  );
}

export function PenaltyPreview({ t, locale }: { t: T; locale: string }) {
  const amount = new Intl.NumberFormat(locale === "ar" ? "ar-TN" : "fr-TN").format(12500);
  return (
    <div className="pv pv-penalty">
      <dl>
        <div>
          <dt>{t("landing.penaltyDelay")}</dt>
          <dd>{t("landing.penaltyDays", { days: 40 })}</dd>
        </div>
        <div>
          <dt>{t("landing.penaltyAmount")}</dt>
          <dd className="pv-amount">{amount} TND</dd>
        </div>
      </dl>
      <div className="pv-cap">
        <span className="pv-cap-fill" />
        <span className="pv-cap-line" />
      </div>
      <p className="pv-cap-note">{t("landing.penaltyCapReached")}</p>
    </div>
  );
}
