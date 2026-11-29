import { getLocale, getTranslations } from "next-intl/server";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { lotNumber, type Alert } from "@/lib/dashboard";
import { parseTender, riskPercent, riskTone } from "@/lib/save";
import { currentUser } from "@/lib/session";
import {
  canRecord,
  draftTarget,
  lotsOf,
  milestoneRows,
  orderEvents,
  stepRows,
  suggestedStep,
  type EventStep,
  type FileDraft,
  type FileLot,
  type RecordedEvent,
} from "@/lib/tender-file";
import { canReadEvaluation, evaluationPath } from "@/lib/evaluation";
import { canReadRecord, canRecordEntry, type ContractRecord, type RecordedEntry } from "@/lib/contract-record";
import { canEditLocation, knownValues, type PlanLinkDecision, type TenderLocation } from "@/lib/rassed-tools";
import { MascotSignal } from "@/components/RassedMascot";
import { ContractRecordPanel } from "./contract-record";
import { LocationPanel } from "./location-panel";
import { RecordStepForm } from "./record-step-form";

interface LotRisk {
  lot_id: string;
  risk: number | null;
  simulated: boolean;
  current_step: string | null;
  signature_p50: string | null;
}
interface TenderRisk {
  n: number;
  lots: LotRisk[];
}

/** A read that may be refused (403) or fail: the rest of the file still shows. */
async function optional<T>(path: string): Promise<T | null> {
  try {
    return await apiGet<T>(path);
  } catch (error) {
    if (error instanceof ApiUnavailable) return null;
    throw error;
  }
}

/**
 * One tender's file: each lot's steps and dates, its J-milestones, the offer-expiry risk (simulé), the active
 * alerts, the event log and the drafts waiting for validation. A procurement officer or the commission
 * secretariat records a completed step here, with a confirmation; the platform recomputes the deadlines.
 */
export default async function TenderFile({ params, searchParams }: PageProps<"/[locale]/rassed/ao/[n]">) {
  const locale = await getLocale();
  const t = await getTranslations();
  const n = parseTender((await params).n);
  const query = await searchParams;
  const done = query.done;
  const recorded = typeof query.recorded === "string" ? query.recorded : null;
  const located = query.located === "1";

  const fail = (title: string, body: string) => (
    <div className="tfile">
      <Link href="/rassed" className="save-back">
        {t("tender.back")}
      </Link>
      <section className="panel panel-empty" role="status">
        <h2>{title}</h2>
        <p>{body}</p>
      </section>
    </div>
  );
  if (n === null) return fail(t("save.notFoundTitle"), t("save.notFoundBody"));

  let all: FileLot[];
  try {
    all = await apiGet<FileLot[]>("/tenders");
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    if (error.status === 403) return fail(t("tender.forbiddenTitle"), t("tender.forbiddenBody"));
    return fail(t("dashboard.unavailableTitle"), t("dashboard.unavailableBody"));
  }
  const lots = lotsOf(all, n);
  if (lots.length === 0) return fail(t("save.notFoundTitle"), t("save.notFoundBody"));

  const [risk, alerts, drafts, user, ...events] = await Promise.all([
    optional<TenderRisk>(`/tenders/${n}/risk`),
    optional<Alert[]>(`/tenders/${n}/alerts`),
    optional<FileDraft[]>(`/drafts?target=${encodeURIComponent(draftTarget(n))}`),
    currentUser(),
    ...lots.map((l) => optional<RecordedEvent[]>(`/lots/${encodeURIComponent(l.id)}/events`)),
  ]);
  const roles = user?.roles ?? [];
  const readsRecord = canReadRecord(roles);
  // the nine-phase record (#56) and the location and plan-link histories (#51, #52): each read may be refused
  const [locationHistory, planHistory, records, recordEntries] = await Promise.all([
    optional<TenderLocation[]>(`/tenders/${n}/location/history`),
    optional<PlanLinkDecision[]>(`/tenders/${n}/plan-link/history`),
    readsRecord ? Promise.all(lots.map((l) => optional<ContractRecord>(`/lots/${encodeURIComponent(l.id)}/record`))) : null,
    readsRecord ? Promise.all(lots.map((l) => optional<RecordedEntry[]>(`/lots/${encodeURIComponent(l.id)}/record/entries`))) : null,
  ]);
  // Rassed (the mascot) repeats the record's own count of missing phases; he adds nothing to it.
  const loadedRecords = (records ?? []).filter((r): r is ContractRecord => r !== null);
  const missingPieces = loadedRecords.reduce((sum, r) => sum + r.missing_phases.length, 0);
  const riskByLot = new Map((risk?.lots ?? []).map((r) => [r.lot_id, r]));
  const mayRecord = canRecord(user?.roles ?? []);
  const today = new Date().toISOString().slice(0, 10);

  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });
  const date = (iso: string) => dateFmt.format(new Date(`${iso.slice(0, 10)}T00:00:00Z`));
  const lotName = (l: FileLot) =>
    l.lot_index === null ? t("dashboard.tender", { n: l.n }) : t("dashboard.tenderLot", { n: l.n, lot: l.lot_index });
  const first = lots[0];
  const place = [first.zone, first.governorate, first.directorate].filter(Boolean).join(", ");

  return (
    <div className="tfile">
      {loadedRecords.length > 0 && <MascotSignal state={missingPieces > 0 ? "warning" : "success"} count={missingPieces} />}
      <Link href="/rassed" className="save-back">
        {t("tender.back")}
      </Link>

      <header className="tfile-head">
        <h2>{t("tender.title", { n })}</h2>
        {first.object && (
          <p className="tfile-object" lang={locale === "ar" ? "fr" : undefined}>
            {first.object}
          </p>
        )}
        <p className="tfile-meta">
          {[first.reference, place].filter(Boolean).join(" · ")}
        </p>
        <nav className="tfile-links" aria-label={t("tender.linksLabel")}>
          <Link href={`/rassed/sauver/${n}`}>{t("save.link")}</Link>
          <Link href="/rassed/alerts">{t("tender.allAlerts")}</Link>
          {canReadEvaluation(roles) && <Link href={evaluationPath(n)}>{t("evaluation.link")}</Link>}
        </nav>
      </header>

      {lots.map((lot, i) => {
        const r = riskByLot.get(lot.id);
        const log = orderEvents(events[i] ?? []);
        const recorded: Partial<Record<EventStep, string>> = {};
        for (const row of stepRows(lot)) if (row.on) recorded[row.step] = row.on;
        const justDone = done === lot.id;
        return (
          <section key={lot.id} id={`lot-${lot.id}`} className="panel tfile-lot" aria-labelledby={`lot-title-${lot.id}`}>
            <div className="tfile-lot-head">
              <h3 id={`lot-title-${lot.id}`}>
                {lotName(lot)}
                {lot.lot && (
                  <span className="tfile-lot-label" lang={locale === "ar" ? "fr" : undefined}>
                    {" "}
                    {lot.lot}
                  </span>
                )}
              </h3>
              <span className={`tfile-status status-${lot.status}`}>{t(`status.${lot.status}`)}</span>
              {r ? (
                <span className="tfile-risk">
                  <span
                    className={`risk-chip risk-${riskTone(r.risk)}`}
                    aria-label={t("save.riskAria", { pct: riskPercent(r.risk, r.simulated) })}
                  >
                    <bdi dir="ltr">{riskPercent(r.risk, r.simulated)}</bdi>
                  </span>
                  <span className="risk-basis">{r.simulated ? t("save.basisSimulated") : t("save.basisObserved")}</span>
                  {r.signature_p50 && <span className="tfile-p50">{t("tender.signatureAround", { date: date(r.signature_p50) })}</span>}
                </span>
              ) : null}
            </div>

            {justDone && (
              <p className="tfile-done" role="status">
                {t("tender.done")}
              </p>
            )}

            <div className="tfile-grid">
              <div>
                <h4>{t("tender.stepsTitle")}</h4>
                <ol className="tfile-steps">
                  {stepRows(lot).map((row) => (
                    <li key={row.step} className={row.on ? "is-done" : row.next ? "is-next" : "is-todo"}>
                      <span className="tfile-step-name">{t(`tender.step.${row.step}`)}</span>
                      <span className="tfile-step-date">
                        {row.on ? date(row.on) : row.next ? t("tender.waiting") : "—"}
                      </span>
                    </li>
                  ))}
                </ol>
              </div>
              <div>
                <h4>{t("tender.deadlinesTitle")}</h4>
                <dl className="tfile-deadlines">
                  {milestoneRows(lot, today).map((m) => (
                    <div key={m.key} className={m.daysLeft !== null && m.daysLeft < 0 ? "is-past" : undefined}>
                      <dt>{t(`milestone.${m.key}`)}</dt>
                      <dd>
                        {m.on ? date(m.on) : t("tender.noDate")}
                        {m.daysLeft !== null && (
                          <span className="tfile-left">
                            {m.daysLeft < 0
                              ? t("tender.pastBy", { days: -m.daysLeft })
                              : m.daysLeft === 0
                                ? t("dashboard.dueToday")
                                : t("dashboard.dueIn", { days: m.daysLeft })}
                          </span>
                        )}
                      </dd>
                    </div>
                  ))}
                </dl>
                <p className="tfile-computed">{t("tender.computed")}</p>
              </div>
            </div>

            {mayRecord ? (
              <RecordStepForm
                n={n}
                lotId={lot.id}
                locale={locale}
                label={lotName(lot)}
                suggested={suggestedStep(lot)}
                recorded={recorded}
                today={today}
              />
            ) : (
              <p className="tfile-readonly">{t("tender.readOnly")}</p>
            )}

            <details className="tfile-log" open={justDone}>
              <summary>{t("tender.logTitle", { count: log.length })}</summary>
              {log.length === 0 ? (
                <p>{t("tender.logEmpty")}</p>
              ) : (
                <ol>
                  {log.map((e) => (
                    <li key={`${e.id}-${e.recorded_at}`}>
                      <span className="tfile-log-what">
                        {t(e.correction ? "tender.logCorrection" : "tender.logEntry", {
                          step: t(`tender.step.${e.step}`),
                          date: date(e.on),
                        })}
                      </span>
                      <span className="tfile-log-meta">
                        {t("tender.logMeta", { at: date(e.recorded_at), by: e.recorded_by })}
                        {e.status_before !== e.status_after &&
                          ` · ${t(`status.${e.status_before}`)} → ${t(`status.${e.status_after}`)}`}
                      </span>
                      {e.note && <span className="tfile-log-note">{e.note}</span>}
                    </li>
                  ))}
                </ol>
              )}
            </details>

            {readsRecord && records && (
              <ContractRecordPanel
                n={n}
                lotId={lot.id}
                lotName={lotName(lot)}
                locale={locale === "ar" ? "ar" : "fr"}
                record={records[i]}
                entries={recordEntries?.[i] ?? null}
                mayRecord={canRecordEntry(roles)}
                justRecorded={recorded === lot.id}
                today={today}
              />
            )}
          </section>
        );
      })}

      <LocationPanel
        n={n}
        locale={locale === "ar" ? "ar" : "fr"}
        place={{
          zone: first.zone,
          governorate: first.governorate,
          directorate: first.directorate,
          status: (first as FileLot & { location_status?: string }).location_status ?? null,
        }}
        history={locationHistory}
        planHistory={planHistory}
        mayEdit={canEditLocation(roles)}
        justSaved={located}
        known={{ zone: knownValues(all, "zone"), governorate: knownValues(all, "governorate"), directorate: knownValues(all, "directorate") }}
      />

      <section className="panel tfile-side" aria-labelledby="tfile-alerts">
        <h3 id="tfile-alerts">{t("tender.alertsTitle")}</h3>
        {alerts === null ? (
          <p>{t("tender.alertsUnavailable")}</p>
        ) : alerts.length === 0 ? (
          <p>{t("tender.alertsNone")}</p>
        ) : (
          <ul className="tfile-alerts">
            {alerts.map((a) => (
              <li key={`${a.lot_id}-${a.milestone}-${a.trigger_entry ?? ""}`} className={`level-${a.level}`}>
                <span className="tfile-alert-level">{t(`level.${a.level}`)}</span>
                <span>
                  {lotNumber(a.lot_id) === null ? t("dashboard.tender", { n: a.n }) : t("dashboard.tenderLot", { n: a.n, lot: lotNumber(a.lot_id) ?? 0 })}
                  {" · "}
                  {t(`milestone.${a.milestone}`)} · {date(a.due)}
                  {a.rule_status === "to_confirm" && <span className="entry-flag">{t("alerts.toConfirm")}</span>}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel tfile-side" aria-labelledby="tfile-drafts">
        <h3 id="tfile-drafts">{t("tender.draftsTitle")}</h3>
        {drafts === null ? (
          <p>{t("tender.draftsUnavailable")}</p>
        ) : drafts.length === 0 ? (
          <p>{t("tender.draftsNone")}</p>
        ) : (
          <ul className="tfile-drafts">
            {drafts.map((d) => (
              <li key={d.id}>
                <span lang={locale === "ar" ? "fr" : undefined}>{d.title}</span>
                <span className={`tfile-draft-status draft-${d.status}`}>{t(`tender.draftStatus.${d.status}`)}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="tfile-computed">{t("tender.draftsNote")}</p>
      </section>
    </div>
  );
}
