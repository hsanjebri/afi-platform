import { createTranslator } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { FilterBar } from "@/components/rassed/filter-bar";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import type { AppliedFilters, FilterOptions } from "@/lib/rassed-dashboard";

const options: FilterOptions = {
  zones: [
    { value: "Nord", count: 4 },
    { value: "Sud", count: 7 },
    { value: "unset", count: 10 },
  ],
  procedures: [{ value: "ordinary", count: 21 }],
  directorates: [{ value: "unset", count: 21 }],
};

const base: AppliedFilters = {
  start: null,
  end: null,
  zone: null,
  procedure: null,
  directorate: null,
  lots_total: 21,
  lots_selected: 21,
  undated_excluded: 0,
};

function render(locale: "fr" | "ar", filters: AppliedFilters = base, invalid: string[] = []) {
  const messages = locale === "fr" ? fr : ar;
  const t = createTranslator({ locale, messages, namespace: "charts" }) as unknown as (
    key: string,
    values?: Record<string, number | string>,
  ) => string;
  return renderToStaticMarkup(
    <FilterBar filters={filters} options={options} step="open_offers" invalid={invalid} locale={locale} t={t} />,
  );
}

describe("FilterBar", () => {
  it("renders a GET form to the locale page with every field", () => {
    const html = render("fr");
    expect(html).toContain('method="get"');
    expect(html).toContain('action="/fr/rassed"');
    expect(html).toContain('name="start"');
    expect(html).toContain('name="end"');
    expect(html.match(/<select/g)).toHaveLength(3);
    expect(html).toContain("Appliquer");
    expect(html).toContain('href="/fr/rassed?step=open_offers"');
  });

  it("renders option counts with unset last, labelled", () => {
    const html = render("fr");
    expect(html).toContain("Nord (4)");
    expect(html).toContain("Sud (7)");
    expect(html).toContain("Non renseigné (10)");
    expect(html.indexOf("Sud (7)")).toBeLessThan(html.indexOf("Non renseigné (10)"));
    expect(html).toContain(">Tous</option>");
  });

  it("pre-selects the applied values", () => {
    const html = render("fr", { ...base, start: "2026-02", end: "2026-05", zone: "Sud", directorate: "unset" });
    expect(html).toContain('value="2026-02"');
    expect(html).toContain('value="2026-05"');
    expect(html).toMatch(/<option value="Sud" selected=""/);
    expect(html).toMatch(/<option value="unset" selected=""[^>]*>Non renseigné \(21\)/);
    expect(html).not.toMatch(/<option value="Nord" selected/);
  });

  it("keeps the step in a hidden input", () => {
    expect(render("fr")).toMatch(/<input type="hidden" name="step" value="open_offers"\/>/);
  });

  it("shows the selected count and the undated note only when lots are excluded", () => {
    expect(render("fr", { ...base, lots_selected: 5 })).toContain("5 lots sur 21");
    expect(render("fr")).not.toContain("filter-undated");
    const html = render("fr", { ...base, undated_excluded: 3 });
    expect(html).toContain("3 lots sans dates exclus des graphiques");
  });

  it("lists the dropped values in the invalid notice", () => {
    expect(render("fr")).not.toContain("filter-invalid");
    const html = render("fr", base, ["start", "zone"]);
    expect(html).toContain('role="alert"');
    expect(html).toContain("Filtre ignoré, valeur non valide");
    expect(html).toContain("Du mois, Zone");
  });

  it("labels an invalid step instead of printing the raw word", () => {
    const fr = render("fr", base, ["step"]);
    expect(fr).toContain("Filtre ignoré, valeur non valide : Étape");
    const ar = render("ar", base, ["step"]);
    expect(ar).toContain("المرحلة");
    expect(ar).not.toMatch(/: step</);
  });

  it("renders in Arabic with the Arabic labels and a locale action", () => {
    const html = render("ar", { ...base, undated_excluded: 1 });
    expect(html).toContain('action="/ar/rassed"');
    expect(html).toContain("تطبيق");
    expect(html).toContain("غير محدد (10)");
    expect(html).toContain("حصة بلا تواريخ مستبعدة من الرسوم");
  });
});
