import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { intlLocale } from "@/lib/format";
import { HEADING_KEYS, PLAN_GAP_STEPS } from "@/lib/rassed-dashboard";
import type { AppLocale } from "@/i18n/routing";

type Tree = { [key: string]: string | Tree };

const read = (path: string) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8");
const catalogues: Record<AppLocale, Tree> = { fr: fr as Tree, ar: ar as Tree };
const LOCALES = ["fr", "ar"] as const;

/** The params of each heading key: the table of the response contract. */
const PARAMS: Record<string, string[]> = {
  "timeline.empty": [],
  "timeline.onlyUndated": ["undated"],
  "timeline.expired": ["expired", "total"],
  "timeline.atRisk": ["atRisk", "total"],
  "timeline.allWithin": ["total"],
  "timeline.noneExpired": ["total"],
  "signed.empty": [],
  "signed.noTrackedLots": ["plannedToDate", "atMonth"],
  "signed.noSignatureDates": ["approved", "plannedToDate", "atMonth"],
  "signed.progress": ["signed", "plannedToDate", "atMonth"],
  "durations.empty": [],
  "durations.allThin": ["cases"],
  "durations.slowest": ["step", "median", "cases"],
  "planGap.empty": ["step"],
  "planGap.late": ["late", "total", "step"],
  "planGap.noneLate": ["total", "step"],
  "watchlist.empty": [],
  "watchlist.onlyUndated": ["undated"],
  "watchlist.count": ["total", "shown", "undated"],
  "committeeLoad.empty": [],
  "committeeLoad.full": ["full", "sessions"],
  "committeeLoad.room": ["sessions"],
  "penalties.empty": [],
  "penalties.capped": ["capped", "contracts"],
  "penalties.uncapped": ["contracts"],
  "budget.empty": [],
  "budget.progress": ["paid_pct"],
  "zones.empty": [],
  "zones.progress": ["zones", "signed", "lots"],
};
const TEXT_PARAMS = new Set(["atMonth", "step"]);

function lookup(tree: Tree, path: string): string | undefined {
  let node: string | Tree = tree;
  for (const part of path.split(".")) {
    if (typeof node !== "object") return undefined;
    const next: string | Tree | undefined = node[part];
    if (next === undefined) return undefined;
    node = next;
  }
  return typeof node === "string" ? node : undefined;
}

/** Argument names of an ICU message, at any depth: `{name}` and `{name, plural, ...}`. */
function placeholders(message: string): string[] {
  return [...new Set([...message.matchAll(/\{\s*(\w+)\s*[,}]/g)].map((m) => m[1]))].sort();
}

function translator(locale: AppLocale) {
  return createTranslator({
    locale: intlLocale(locale),
    messages: catalogues[locale] as never,
    namespace: "charts.headings" as never,
  }) as unknown as (key: string, values: Record<string, number | string>) => string;
}

function valuesFor(key: string, count: number): Record<string, number | string> {
  return Object.fromEntries(PARAMS[key].map((p) => [p, TEXT_PARAMS.has(p) ? "texte" : count]));
}

describe("heading keys", () => {
  it("the web list equals HeadingKey in the insights contract", () => {
    const source = read("../../platform/modules/insights/contract.py");
    const literal = /HeadingKey = Literal\[([^\]]*)\]/.exec(source);
    expect(literal, "HeadingKey = Literal[...] not found in contract.py").not.toBeNull();
    const keys = [...literal![1].matchAll(/"([A-Za-z.]+)"/g)].map((m) => m[1]);
    expect([...HEADING_KEYS]).toEqual(keys);
    expect(keys).toHaveLength(29);
    expect(Object.keys(PARAMS).sort()).toEqual([...keys].sort());
  });

  it("every key has a message in both catalogues with exactly its params", () => {
    for (const locale of LOCALES)
      for (const key of HEADING_KEYS) {
        const message = lookup(catalogues[locale], `charts.headings.${key}`);
        expect(message, `${locale}:${key}`).toBeDefined();
        expect(placeholders(message!), `${locale}:${key}`).toEqual([...PARAMS[key]].sort());
      }
  });

  it("rendering each key leaves no brace", () => {
    for (const locale of LOCALES) {
      const t = translator(locale);
      for (const key of HEADING_KEYS) {
        const out = t(key, valuesFor(key, 5));
        expect(out, `${locale}:${key}`).not.toContain("{");
        expect(out, `${locale}:${key}`).not.toContain("}");
        expect(out.trim(), `${locale}:${key}`).not.toBe("");
      }
    }
  });
});

describe("plural categories and digits", () => {
  const COUNTS = [0, 1, 2, 3, 11, 100, 101, 1000, 1234];
  const REFERENCE: Record<string, number> = { zero: 0, one: 1, two: 2, few: 3, many: 11, other: 100 };

  it("test_plural_category_and_digits", () => {
    for (const locale of LOCALES) {
      const intl = intlLocale(locale);
      const format = (n: number) => new Intl.NumberFormat(intl).format(n);
      const rules = new Intl.PluralRules(intl);
      // The number as a whole token: "J120" must not match 0 or 12.
      const standalone = (digits: string) => new RegExp(`(?<![\\d\\p{Nd}])${digits}(?![\\d\\p{Nd}])`, "gu");
      const t = translator(locale);
      for (const key of HEADING_KEYS)
        for (const param of PARAMS[key].filter((p) => !TEXT_PARAMS.has(p)))
          for (const n of COUNTS) {
            const render = (value: number) =>
              t(key, { ...valuesFor(key, 7), [param]: value }).replace(standalone(format(value)), "#");
            const label = `${locale}:${key}:${param}=${n}`;
            const out = t(key, { ...valuesFor(key, 7), [param]: n });
            expect(out, label).toContain(format(n));
            const reference = REFERENCE[rules.select(n)];
            expect(reference, label).toBeDefined();
            expect(render(n), label).toBe(render(reference));
          }
    }
  });

  it("Arabic gives every count a branch for its category, none falling back by accident", () => {
    for (const key of HEADING_KEYS)
      for (const param of PARAMS[key].filter((p) => !TEXT_PARAMS.has(p))) {
        const message = lookup(catalogues.ar, `charts.headings.${key}`)!;
        const plural = new RegExp(`\\{\\s*${param}\\s*,\\s*plural\\s*,([^]*)`).exec(message);
        expect(plural, `${key}:${param} has no plural`).not.toBeNull();
        for (const category of ["zero", "one", "two", "few", "many", "other"])
          expect(plural![1], `${key}:${param}:${category}`).toContain(`${category} {`);
      }
  });
});

describe("step labels", () => {
  const DURATION_STEPS = [
    "opening",
    "sent_for_evaluation",
    "evaluation_report",
    "commission_submission",
    "board_date",
    "signature_date",
  ];

  it("cover the six duration steps and the four plan-gap steps in both locales", () => {
    for (const locale of LOCALES)
      for (const step of [...DURATION_STEPS, ...PLAN_GAP_STEPS])
        expect(lookup(catalogues[locale], `charts.steps.${step}`), `${locale}:${step}`).toBeDefined();
  });

  it("the duration steps are the ones proc_or returns", () => {
    // durations.py measures each transition of STEPS: one duration per step after the first.
    const source = read("../../platform/modules/proc_contracts/contract.py");
    const literal = /^STEPS = \(([^)]*)\)/m.exec(source);
    expect(literal, "STEPS = (...) not found in contract.py").not.toBeNull();
    const steps = [...literal![1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    expect(DURATION_STEPS).toEqual(steps.slice(1));
  });
});

describe("chart labels", () => {
  it("carry the simulated label and the relation caption", () => {
    expect(lookup(fr as Tree, "charts.simulated")).toBe("simulé");
    expect(lookup(ar as Tree, "charts.simulated")).toBe("محاكاة");
    expect(lookup(fr as Tree, "charts.timeline.caption")).toContain("l’un des deux est toujours nul");
  });

  it("keep the keys the smoke reads", () => {
    for (const locale of LOCALES)
      for (const key of ["dashboard.inProgress", "dashboard.ofTotal"])
        expect(lookup(catalogues[locale], key), `${locale}:${key}`).toBeDefined();
  });
});
