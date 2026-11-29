import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { EvaluationTableView } from "@/components/rassed/evaluation-table";
import type { AppLocale } from "@/i18n/routing";
import {
  FLAG_CODES,
  canReadEvaluation,
  evaluationPath,
  flagMessageKey,
  ruleBasisKey,
  type EvaluationFlag,
  type EvaluationTable,
  type OfferRow,
} from "@/lib/evaluation";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } satisfies Partial<Record<AppLocale, typeof fr>>;

function translator(locale: "fr" | "ar") {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale].evaluation as never,
  }) as unknown as (key: string, values?: Record<string, number | string>) => string;
}

const flag = (over: Partial<EvaluationFlag> = {}): EvaluationFlag => ({
  code: "abnormally_low_screen",
  kind: "recommendation",
  rule_id: "evaluation_screening",
  status: "to_confirm",
  article: null,
  version: null,
  flags: ["to_confirm"],
  ...over,
});

const offer = (position: number, bidder: string, amount: string, flags: EvaluationFlag[] = []): OfferRow => ({
  position,
  entry_id: position,
  bidder,
  received_on: "2026-03-01",
  amount_excl_vat: amount,
  deviation_from_others_pct: null,
  label: "recorded",
  flags,
});

const table = (offers: OfferRow[], over: Partial<EvaluationTable> = {}): EvaluationTable => ({
  lot_id: "11.1",
  n: 11,
  lot_label: null,
  as_of: "2026-03-10",
  opening: "2026-03-01",
  j120: "2026-07-01",
  days_to_j120: 113,
  evaluation_days: null,
  offers,
  sessions: [],
  statistics: null,
  flags: [],
  simulated: false,
  label: "recorded",
  level: "confidential",
  ...over,
});

const render = (t: EvaluationTable, locale: "fr" | "ar" = "fr") =>
  renderToStaticMarkup(<EvaluationTableView table={t} t={translator(locale)} />);

const NOTICE = fr.evaluation.notice.replace(/'/g, "&#x27;");

describe("evaluation lib", () => {
  it("is readable by the four committee-side roles only", () => {
    for (const r of ["procurement_officer", "committee_secretariat", "director_general", "evaluation_member"])
      expect(canReadEvaluation([r])).toBe(true);
    for (const r of ["technical", "finance", "super_admin"]) expect(canReadEvaluation([r])).toBe(false);
    expect(canReadEvaluation([])).toBe(false);
  });

  it("builds the absolute, locale-less path", () => {
    expect(evaluationPath("11")).toBe("/rassed/ao/11/evaluation");
    expect(evaluationPath(11)).toBe("/rassed/ao/11/evaluation");
  });

  it("has a message in both languages for every flag code", () => {
    for (const code of FLAG_CODES) {
      expect(flagMessageKey(code)).toBe(`evaluation.flag.${code}`);
      expect((fr.evaluation.flag as Record<string, string>)[code], `fr:${code}`).toBeTruthy();
      expect((ar.evaluation.flag as Record<string, string>)[code], `ar:${code}`).toBeTruthy();
    }
  });

  it("names the basis of a flag", () => {
    expect(ruleBasisKey(flag())).toBe("evaluation.basis.to_confirm");
    expect(ruleBasisKey(flag({ status: "inactive" }))).toBe("evaluation.basis.inactive");
    expect(ruleBasisKey(flag({ status: "active", article: "12", version: "2026" }))).toBe("evaluation.basis.cited");
    expect(ruleBasisKey(flag({ status: "active" }))).toBe("evaluation.basis.to_confirm");
    expect(ruleBasisKey(flag({ status: null }))).toBeNull();
  });
});

describe("EvaluationTableView", () => {
  it("renders rows in the order received, descending or ascending amounts alike", () => {
    const desc = render(table([offer(1, "Zeta SARL", "300.000"), offer(2, "Alpha SA", "200.000"), offer(3, "Mu Co", "100.000")]));
    expect(desc.indexOf("Zeta SARL")).toBeLessThan(desc.indexOf("Alpha SA"));
    expect(desc.indexOf("Alpha SA")).toBeLessThan(desc.indexOf("Mu Co"));
    const asc = render(table([offer(1, "Zeta SARL", "100.000"), offer(2, "Alpha SA", "200.000"), offer(3, "Mu Co", "300.000")]));
    expect(asc.indexOf("Zeta SARL")).toBeLessThan(asc.indexOf("Alpha SA"));
    expect(asc.indexOf("Alpha SA")).toBeLessThan(asc.indexOf("Mu Co"));
  });

  it("shows a flag with its label and its basis", () => {
    const html = render(table([offer(1, "Zeta SARL", "100.000", [flag()])]));
    expect(html).toContain(fr.evaluation.flag.abnormally_low_screen);
    expect(html).toContain("seuil à confirmer");
  });

  it("always shows the committee notice", () => {
    expect(render(table([offer(1, "Zeta SARL", "100.000")]))).toContain(NOTICE);
    expect(render(table([]))).toContain(NOTICE);
    expect(render(table([offer(1, "Zeta SARL", "100.000")], { simulated: true, label: "simulé" }))).toContain(NOTICE);
    expect(render(table([]), "ar")).toContain(ar.evaluation.notice);
  });

  it("shows the empty state with no offer", () => {
    const html = render(table([]));
    expect(html).toContain("Aucune offre enregistrée");
    expect(html).not.toContain("<table");
  });

  it("singles out no row", () => {
    const html = render(table([offer(1, "A", "300.000", [flag()]), offer(2, "B", "100.000"), offer(3, "C", "200.000")]));
    const body = html.slice(html.indexOf("<tbody>"), html.indexOf("</tbody>"));
    const classes = [...body.matchAll(/<tr([^>]*)>/g)].map((m) => m[1]);
    expect(classes).toHaveLength(3);
    expect(new Set(classes).size).toBe(1);
  });

  it("renders the simulated badge", () => {
    expect(render(table([offer(1, "A", "1.000")], { simulated: true, label: "simulé" }))).toContain(">simulé<");
    expect(render(table([offer(1, "A", "1.000")]))).not.toContain(">simulé<");
  });
});
