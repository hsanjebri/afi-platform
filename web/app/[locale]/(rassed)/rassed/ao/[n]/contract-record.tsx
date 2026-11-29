import { getTranslations } from "next-intl/server";
import {
  entryDetails,
  phaseStates,
  releasableGuarantees,
  type ContractRecord,
  type RecordedEntry,
} from "@/lib/contract-record";
import { RecordEntryForm } from "./record-entry-form";

interface Props {
  n: number;
  lotId: string;
  lotName: string;
  locale: "fr" | "ar";
  record: ContractRecord | null;
  entries: RecordedEntry[] | null;
  mayRecord: boolean;
  justRecorded: boolean;
  today: string;
}

/**
 * The lot's contract record (#56): the nine phases as one rail, what is missing at the stage reached, the
 * amounts as the platform computes them (exact strings, never recomputed here) and the recorded facts.
 */
export async function ContractRecordPanel({ n, lotId, lotName, locale, record, entries, mayRecord, justRecorded, today }: Props) {
  const t = await getTranslations("record");
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });
  const date = (iso: string) => dateFmt.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
  const money = (v: string | null) => {
    if (v === null) return t("none");
    const [int, dec = ""] = v.split(".");
    const grouped = int.replace(/\B(?=(\d{3})+(?!\d))/g, " ");
    return `${grouped}${dec ? `,${dec.padEnd(3, "0")}` : ""} TND`;
  };
  const anchor = `record-${lotId}`;

  if (record === null) {
    return (
      <section id={anchor} className="crec" aria-labelledby={`${anchor}-title`}>
        <h4 id={`${anchor}-title`}>{t("title")}</h4>
        <p className="crec-muted">{t("unavailable")}</p>
      </section>
    );
  }

  const states = phaseStates(record);
  const all = entries ?? record.timeline;
  const timeline = [...all].sort((a, b) => a.entry.on.localeCompare(b.entry.on) || (a.id ?? 0) - (b.id ?? 0));
  const days =
    record.current_days === null
      ? t("none")
      : record.contract_days !== null && record.current_days !== record.contract_days
        ? t("daysChanged", { days: record.current_days, initial: record.contract_days })
        : t("daysValue", { days: record.current_days });
  const plan = record.plan_line;

  const detail = (key: string, value: unknown) => {
    if (typeof value === "boolean") return value ? t("yes") : t("no");
    if (key.startsWith("amount")) return money(String(value));
    const choices = t.raw("choice") as Record<string, Record<string, string>>;
    if (choices[key] && typeof value === "string" && choices[key][value]) return choices[key][value];
    return String(value);
  };
  const fieldLabel = (key: string) => {
    const fields = t.raw("field") as Record<string, string>;
    return fields[key] ?? key;
  };

  return (
    <section id={anchor} className="crec" aria-labelledby={`${anchor}-title`}>
      <div className="crec-head">
        <div>
          <h4 id={`${anchor}-title`}>{t("title")}</h4>
          <p className="crec-muted">{t("lede")}</p>
        </div>
        <div className="crec-badges">
          <span className="crec-stage">{t("stage", { stage: t(`stageName.${record.stage}`) })}</span>
          {record.simulated && <span className="sample-tag">{t("simulated")}</span>}
        </div>
      </div>

      <ol className="crec-rail" aria-label={t("railLabel")}>
        {states.map((s, i) => (
          <li key={s.phase} className={`crec-phase is-${s.state}`}>
            <span className="crec-phase-n" aria-hidden="true">
              {i + 1}
            </span>
            <span className="crec-phase-name">{t(`phase.${s.phase}`)}</span>
            <span className="crec-phase-state">
              {t(`state.${s.state}`)}
              {s.entries > 0 && <> · {t("entries", { count: s.entries })}</>}
            </span>
          </li>
        ))}
      </ol>

      <div className="crec-grid">
        <div>
          <h5>{t("missingTitle")}</h5>
          {record.missing_phases.length === 0 ? (
            <p className="crec-muted">{t("missingNone")}</p>
          ) : (
            <ul className="crec-missing">
              {record.missing_phases.map((p) => (
                <li key={p}>{t(`phase.${p}`)}</li>
              ))}
            </ul>
          )}
          <p className="crec-plan">
            {plan.status === "unmatched" || plan.plan_n === null
              ? t("planLine.unmatched")
              : t(`planLine.${plan.status}`, { n: plan.plan_n })}
          </p>
        </div>
        <div>
          <h5>{t("amounts")}</h5>
          <dl className="crec-amounts">
            <div>
              <dt>{t("originalAmount")}</dt>
              <dd dir="ltr">{money(record.original_amount)}</dd>
            </div>
            <div>
              <dt>{t("currentAmount")}</dt>
              <dd dir="ltr">{money(record.current_amount)}</dd>
            </div>
            <div>
              <dt>{t("totalPaid")}</dt>
              <dd dir="ltr">{money(record.total_paid)}</dd>
            </div>
            <div>
              <dt>{t("guarantees")}</dt>
              <dd dir="ltr">{money(record.outstanding_guarantees)}</dd>
            </div>
            <div>
              <dt>{t("days")}</dt>
              <dd>{days}</dd>
            </div>
          </dl>
        </div>
      </div>

      {justRecorded && (
        <p className="tfile-done" role="status">
          {t("done")}
        </p>
      )}

      {mayRecord ? (
        <RecordEntryForm
          n={n}
          lotId={lotId}
          locale={locale}
          label={lotName}
          today={today}
          current={timeline
            .filter((e) => !e.superseded_by && e.id !== null)
            .map((e) => ({ id: e.id as number, kind: e.entry.kind, on: e.entry.on }))}
          releasable={releasableGuarantees(all).map((g) => ({
            id: g.id as number,
            on: g.entry.on,
            what: `${detail("guarantee", g.entry.guarantee)} · ${money(String(g.entry.amount ?? ""))}`,
          }))}
        />
      ) : (
        <p className="tfile-readonly">{t("readOnly")}</p>
      )}

      <details className="crec-timeline" open={justRecorded}>
        <summary>{t("timelineTitle", { count: timeline.length })}</summary>
        {timeline.length === 0 ? (
          <p className="crec-muted">{t("timelineEmpty")}</p>
        ) : (
          <ol>
            {timeline.map((e) => (
              <li key={e.id ?? `${e.entry.kind}-${e.recorded_at}`} className={e.superseded_by ? "is-superseded" : undefined}>
                <span className="crec-entry-what">
                  {e.id !== null && <span className="crec-entry-id">#{e.id} </span>}
                  {t("entryOn", { kind: t(`kind.${e.entry.kind}`), date: date(e.entry.on) })}
                </span>
                <span className="crec-entry-detail">
                  {entryDetails(e.entry)
                    .map(([k, v]) => `${fieldLabel(k === "number" ? "number" : k)} : ${detail(k, v)}`)
                    .join(" · ")}
                </span>
                <span className="crec-entry-meta">
                  {t("recordedMeta", { date: date(e.recorded_at) })}
                  {e.superseded_by ? ` · ${t("corrected", { id: e.superseded_by })}` : ""}
                </span>
                {e.entry.note && <span className="tfile-log-note">{String(e.entry.note)}</span>}
              </li>
            ))}
          </ol>
        )}
      </details>
    </section>
  );
}
