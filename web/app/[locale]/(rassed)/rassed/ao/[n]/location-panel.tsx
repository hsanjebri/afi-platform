import { getTranslations } from "next-intl/server";
import { newestFirst, type PlanLinkDecision, type TenderLocation } from "@/lib/rassed-tools";
import { LocationForm } from "./location-form";

interface Props {
  n: number;
  locale: "fr" | "ar";
  /** The tender's place as /tenders returns it: validated by a person, else proposed from the object. */
  place: { zone: string | null; governorate: string | null; directorate: string | null; status: string | null };
  history: TenderLocation[] | null;
  planHistory: PlanLinkDecision[] | null;
  mayEdit: boolean;
  justSaved: boolean;
  known: { zone: string[]; governorate: string[]; directorate: string[] };
}

/** Where the tender is (#51) and which plan line it belongs to (#52), with every past decision. */
export async function LocationPanel({ n, locale, place, history, planHistory, mayEdit, justSaved, known }: Props) {
  const t = await getTranslations("location");
  const dateFmt = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-TN", { dateStyle: "medium", timeZone: "UTC" });
  const date = (iso: string) => dateFmt.format(new Date(iso));
  const text = [place.zone, place.governorate, place.directorate].filter(Boolean).join(", ");
  const rows = newestFirst(history ?? []);
  const plans = newestFirst(planHistory ?? []);
  const validated = place.status === "validated" || rows.length > 0;

  return (
    <section id="location" className="panel tfile-side" aria-labelledby="location-title">
      <h3 id="location-title">{t("title")}</h3>
      <p className={validated ? "loc-current" : "loc-proposed"}>
        {text === "" ? t("unknown") : validated ? t("current", { place: text }) : t("proposed", { place: text })}
      </p>
      {justSaved && (
        <p className="tfile-done" role="status">
          {t("done")}
        </p>
      )}
      {mayEdit && (
        <LocationForm
          n={n}
          locale={locale}
          initial={{ zone: place.zone ?? "", governorate: place.governorate ?? "", directorate: place.directorate ?? "" }}
          known={known}
        />
      )}

      <details className="tfile-log">
        <summary>{t("historyTitle", { count: rows.length })}</summary>
        {rows.length === 0 ? (
          <p>{t("historyEmpty")}</p>
        ) : (
          <ol>
            {rows.map((r) => (
              <li key={r.id ?? r.validated_at}>
                <span className="tfile-log-what">{[r.zone, r.governorate, r.directorate].filter(Boolean).join(", ") || "—"}</span>
                <span className="tfile-log-meta">{t("by", { who: r.validated_by, date: date(r.validated_at) })}</span>
                {r.note && <span className="tfile-log-note">{r.note}</span>}
              </li>
            ))}
          </ol>
        )}
      </details>

      <details className="tfile-log">
        <summary>{t("planTitle", { count: plans.length })}</summary>
        {plans.length === 0 ? (
          <p>{t("planEmpty")}</p>
        ) : (
          <ol>
            {plans.map((p) => (
              <li key={p.id ?? p.decided_at}>
                <span className="tfile-log-what">
                  {p.plan_n === null ? t("planNone") : t("planLine", { n: p.plan_n })}
                  {p.proposed_plan_n !== null && p.proposed_plan_n !== p.plan_n && ` (${t("planProposed", { n: p.proposed_plan_n })})`}
                </span>
                <span className="tfile-log-meta">{t("by", { who: p.decided_by, date: date(p.decided_at) })}</span>
                {p.note && <span className="tfile-log-note">{p.note}</span>}
              </li>
            ))}
          </ol>
        )}
      </details>
    </section>
  );
}
