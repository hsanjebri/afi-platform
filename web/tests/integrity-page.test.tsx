import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "fr",
  payload: null as unknown,
  failStatus: null as number | null,
  roles: ["director_general"] as string[],
  posts: [] as string[],
  redirected: "",
}));

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock("next/navigation", () => ({
  redirect: (to: string) => {
    state.redirected = to;
    throw new Error("NEXT_REDIRECT");
  },
}));
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children }: { href: string; children: React.ReactNode }) => <a href={href}>{children}</a>,
}));
vi.mock("@/lib/session", () => ({ currentUser: async () => ({ id: 1, roles: state.roles }) }));
vi.mock("next-intl/server", async () => {
  const { createTranslator } = await import("next-intl");
  const fr = (await import("@/messages/fr.json")).default;
  const ar = (await import("@/messages/ar.json")).default;
  return {
    getLocale: async () => state.locale,
    getTranslations: async (namespace?: string) =>
      createTranslator({ locale: state.locale, messages: state.locale === "ar" ? ar : fr, namespace } as never),
  };
});
vi.mock("@/lib/api", () => {
  class ApiUnavailable extends Error {
    constructor(
      message: string,
      readonly status = 0,
    ) {
      super(message);
    }
  }
  return {
    ApiUnavailable,
    apiGet: async () => {
      if (state.failStatus !== null) throw new ApiUnavailable("x", state.failStatus);
      return state.payload;
    },
    apiPost: async (path: string) => {
      state.posts.push(path);
      return { ok: true, data: {} };
    },
  };
});
vi.mock("@/app/[locale]/(rassed)/rassed/alerts/acknowledge-form", () => ({
  AcknowledgeForm: ({ id, register, label }: { id: number; register?: string; label?: string }) => (
    <span data-testid="ack" data-id={id} data-register={register ?? "alerts"} data-label={label} />
  ),
}));

import { acknowledge } from "@/app/[locale]/(rassed)/rassed/alerts/actions";
import IntegrityPage from "@/app/[locale]/(rassed)/rassed/alerts/integrite/page";
import AlertsPage from "@/app/[locale]/(rassed)/rassed/alerts/page";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import type { IntegrityView } from "@/lib/integrity";
import type { StoredAlert } from "@/lib/alerts";

const base = {
  alert_key: "k",
  level: "reminder",
  due: "2030-01-10",
  days_left: 5,
  kind: "recommendation",
  rule_status: "to_confirm",
  source: "internal",
  message: "m",
  audience: ["director_general"] as string[],
  legal_reference: null,
  family: "integrity",
  status: "new",
  first_raised_at: "2030-01-01T00:00:00Z",
  last_seen_at: "2030-01-01T00:00:00Z",
  resolved_at: null,
} as const;

const split: StoredAlert = {
  ...base,
  id: 11,
  lot_id: "SYN-1",
  n: 1,
  milestone: "integrity_split_max",
  rule_id: "integrity_split_purchase",
  flags: ["to_confirm", "category_from_title"],
  evidence: {
    signal: "split_purchase",
    threshold_name: "article_50_max",
    threshold_value: "1234567.89",
    compared_value: "1200000.50",
    category: "works",
    members: [
      { ref: "PL-7", ref_kind: "plan_line", n: 7, amount: "600000.25" },
      { ref: "SYN-2.3", ref_kind: "lot", n: 2, amount: "600000.25" },
    ],
    estimate: null,
    offer_source: null,
    threshold_rule_id: null,
    article: null,
    version: null,
    formula: "sum < threshold",
  },
};

const low: StoredAlert = {
  ...base,
  id: 12,
  lot_id: "SYN-3.1",
  n: 3,
  milestone: "integrity_low_offer",
  rule_id: "integrity_abnormally_low_offer",
  flags: ["estimate_basis_to_confirm"],
  evidence: {
    signal: "abnormally_low_offer",
    threshold_name: "min_ratio_to_estimate",
    threshold_value: "0.70",
    compared_value: "0.41",
    category: null,
    members: [{ ref: "SYN-3.1", ref_kind: "lot", n: 3, amount: "410.00" }],
    estimate: "1000.00",
    offer_source: "retained_amount",
    threshold_rule_id: null,
    article: null,
    version: null,
    formula: "amount / estimate < ratio",
  },
};

const view: IntegrityView = {
  alerts: [split, low],
  coverage: [
    {
      rule_id: "integrity_single_offer",
      kind: "recommendation",
      status: "to_confirm",
      evaluated: 0,
      signals: 0,
      not_evaluated: { offer_count_unknown: 4 },
    },
  ],
  as_of: "2030-01-05",
};

const dict = { fr, ar } as const;

async function render(locale: "fr" | "ar"): Promise<string> {
  state.locale = locale;
  const el = await IntegrityPage({ searchParams: Promise.resolve({}) } as never);
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={dict[locale] as never}>
      {el}
    </NextIntlClientProvider>,
  );
}

beforeEach(() => {
  state.payload = view;
  state.failStatus = null;
  state.roles = ["director_general"];
  state.posts = [];
  state.redirected = "";
});

describe("integrity page", () => {
  it.each(["fr", "ar"] as const)("shows thresholds, compared values, members, the sentence and coverage in %s", async (locale) => {
    const m = dict[locale].integrity;
    const html = await render(locale);
    const group = locale === "ar" ? "," : "\u202f";
    const dec = locale === "ar" ? "." : ",";
    expect(html).toContain(m.threshold.article_50_max);
    expect(html).toContain(m.threshold.min_ratio_to_estimate);
    expect(html).toContain(`1${group}234${group}567${dec}89`);
    expect(html).toContain(`1${group}200${group}000${dec}50`);
    expect(html).toContain(`0${dec}41`);
    expect(html).toContain(m.signal.integrity_split_max);
    expect(html).toContain(m.signal.integrity_low_offer);
    expect(html).toContain(m.planLine.replace("{n}", "7"));
    expect(html).toContain(m.lot.replace("{n}", "2").replace("{ref}", "SYN-2.3"));
    expect(html).toContain(m.notAccusation);
    expect(html).toContain(m.coverage.title);
    expect(html).toContain(m.reason.offer_count_unknown);
    expect(html).toContain(m.flag.category_from_title);
    expect(html).not.toContain(`dir="ltr"`);
  });

  it("the French coverage block says the offer count was not provided", async () => {
    expect(await render("fr")).toContain("nombre d’offres non fourni : 4");
  });

  it("renders no fixture object, awardee or title value", async () => {
    const withExtras = {
      ...view,
      alerts: view.alerts.map((a) => ({
        ...a,
        evidence: { ...a.evidence!, object: "OBJET-SECRET", awardee: "TITULAIRE-SECRET", title: "TITRE-SECRET" },
      })),
    };
    state.payload = withExtras;
    for (const locale of ["fr", "ar"] as const) {
      const html = await render(locale);
      for (const secret of ["OBJET-SECRET", "TITULAIRE-SECRET", "TITRE-SECRET"]) expect(html).not.toContain(secret);
    }
  });

  it("the acknowledge form on this page posts register=integrity", async () => {
    const html = await render("fr");
    expect(html.match(/data-register="integrity"/g)).toHaveLength(2);
    expect(html).not.toContain(`data-register="alerts"`);
  });

  it("a 403 shows the restricted text and no signal", async () => {
    state.failStatus = 403;
    const html = await render("fr");
    expect(html).toContain(fr.integrity.restricted);
    expect(html).not.toContain(fr.integrity.notAccusation);
  });

  it("a 404 shows the restricted text and no signal", async () => {
    state.failStatus = 404;
    const html = await render("fr");
    expect(html).toContain(fr.integrity.restricted);
    expect(html).not.toContain(fr.integrity.notAccusation);
  });

  it("a 503 shows the unavailable panel, not the restricted text", async () => {
    state.failStatus = 503;
    const html = await render("fr");
    expect(html).toContain(fr.dashboard.unavailableTitle);
    expect(html).not.toContain(fr.integrity.restricted);
  });

  it("labels a plan-line row 'Plan, ligne n' and a tender lot row 'AO n, lot m'", async () => {
    state.payload = {
      ...view,
      alerts: [
        { ...split, id: 21, lot_id: "consultation-12", n: 12 },
        { ...split, id: 22, lot_id: "tender-3", n: 3 },
        { ...low, id: 23, lot_id: "SYN-4.2", n: 4 },
      ].map((a) => ({ ...a, lot_id: a.lot_id.replace("SYN-", "") })),
    };
    const html = await render("fr");
    const labels = [...html.matchAll(/data-label="([^"]*)"/g)].map((m) => m[1]);
    expect(labels.map((l) => l.split(", ").slice(1).join(", "))).toEqual(["Plan, ligne 12", "Plan, ligne 3", "AO 4, lot 2"]);
    const arHtml = await render("ar");
    expect(arHtml).toContain(`data-label="`);
    expect(arHtml.match(/data-label="[^"]*المخطط، السطر 12"/g)).toHaveLength(1);
  });

  it("an unreachable API shows the unavailable panel", async () => {
    state.failStatus = 0;
    expect(await render("fr")).toContain(fr.dashboard.unavailableTitle);
  });

  it("the alerts register links to the integrity page", async () => {
    state.payload = [];
    state.locale = "fr";
    const el = await AlertsPage({ searchParams: Promise.resolve({}) } as never);
    const html = renderToStaticMarkup(
      <NextIntlClientProvider locale="fr" messages={fr as never}>
        {el}
      </NextIntlClientProvider>,
    );
    expect(html).toContain(`href="/rassed/alerts/integrite"`);
    expect(html).toContain(fr.alerts.integrityLink);
  });
});

describe("acknowledge action return target", () => {
  async function run(register: string | null): Promise<string> {
    const form = new FormData();
    form.set("id", "11");
    form.set("locale", "fr");
    form.set("view", "open");
    if (register !== null) form.set("register", register);
    await expect(acknowledge({ error: null }, form)).rejects.toThrow("NEXT_REDIRECT");
    return state.redirected;
  }

  it("register=integrity returns to the integrity page", async () => {
    expect(await run("integrity")).toBe("/fr/rassed/alerts/integrite?done=11");
  });

  it("an absent or hostile register returns to the deadline register", async () => {
    expect(await run(null)).toBe("/fr/rassed/alerts?done=11");
    expect(await run("//evil")).toBe("/fr/rassed/alerts?done=11");
  });
});
