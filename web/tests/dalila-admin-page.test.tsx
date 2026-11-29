import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

const state = vi.hoisted(() => ({
  locale: "fr",
  roles: ["dalila_admin"] as string[],
  down: false,
  calls: [] as string[],
}));

vi.mock("next-intl/server", async () => {
  const { createTranslator } = await import("next-intl");
  const fr = (await import("@/messages/fr.json")).default;
  const ar = (await import("@/messages/ar.json")).default;
  return {
    getLocale: async () => state.locale,
    getTranslations: async (namespace: string) =>
      createTranslator({ locale: state.locale, messages: state.locale === "ar" ? ar : fr, namespace } as never),
  };
});
vi.mock("next-intl", async (original) => {
  const { createTranslator } = await import("next-intl");
  const fr = (await import("@/messages/fr.json")).default;
  return {
    ...(await original<typeof import("next-intl")>()),
    useTranslations: (namespace: string) => createTranslator({ locale: "fr", messages: fr, namespace } as never),
  };
});
vi.mock("@/i18n/navigation", () => ({
  Link: ({ href, children, ...rest }: { href: { query: { tab: string } }; children: unknown }) => (
    <a href={`?tab=${href.query.tab}`} {...rest}>{children as never}</a>
  ),
}));
vi.mock("@/lib/session", () => ({ currentUser: async () => ({ roles: state.roles }) }));
vi.mock("@/app/[locale]/(dalila)/dalila/admin/actions", () => {
  const act = async () => ({ done: false, error: null });
  return { saveKnowledgeEdit: act, undoKnowledgeEdit: act, undoSynonym: act, issueKey: act, revokeKey: act };
});
vi.mock("@/lib/api", () => {
  class ApiUnavailable extends Error {}
  return {
    ApiUnavailable,
    apiGet: async (path: string) => {
      state.calls.push(path);
      if (state.down) throw new ApiUnavailable("down");
      if (path.startsWith("/dalila/learning")) {
        return [{ id: 7, term: "tounes", concept: { kind: "governorate", code: 11 }, status: "published",
          conversations: 5, dates: 3, consistency: 0.9 }];
      }
      if (path.startsWith("/dalila/knowledge/edits")) {
        return [{ edit_id: "e1", entry_id: "12", question: "Q1", answer: "A1", keywords: [], by: "x", at: "2026-11-29T09:00:00Z",
          undone: false }];
      }
      if (path === "/dalila/widget/keys") {
        return [{ key_id: "abcdef123456", site: "afi.tn", allowed_origins: ["https://afi.tn"], rate_limit_per_minute: 60,
          legacy_origin_only: false, issued_at: "2026-11-01T00:00:00Z", issued_by: "a", revoked_at: null, revoked_by: null }];
      }
      if (path === "/inference/engines") return [{ task: "chat", model: "m1", provider: "lunaroute", configured: true }];
      if (path === "/dalila/conversation/languages") return ["fr", "ar"];
      if (path === "/dalila/ontology") return { loaded: true, classes: 4, individuals: 9 };
      return [];
    },
  };
});

import Page from "@/app/[locale]/(dalila)/dalila/admin/page";

async function render(tab: string | undefined, locale = "fr") {
  state.locale = locale;
  return renderToStaticMarkup(await Page({ searchParams: Promise.resolve(tab ? { tab } : {}) } as never));
}

beforeEach(() => {
  state.calls = [];
  state.down = false;
  state.roles = ["dalila_admin"];
});

describe("Dalila admin page", () => {
  it("opens on the learning log with an undo button", async () => {
    const html = await render(undefined);
    expect(html).toContain('data-testid="admin-learning"');
    expect(html).toContain("tounes");
    expect(html).toContain("Annuler ce synonyme");
  });
  it("shows a knowledge correction form and its history", async () => {
    const html = await render("knowledge");
    expect(html).toContain('data-testid="admin-knowledge"');
    expect(html).toContain("Q1");
    expect(html).toContain("Annuler la correction");
  });
  it("marks engines, languages and ontology read-only", async () => {
    const html = await render("engines");
    expect(html).toContain("lecture seule");
    expect(html).toContain("lunaroute");
    expect(html).toContain("4 classes, 9 individus");
  });
  it("shows only the public id of a key and lets an administrator revoke it", async () => {
    const html = await render("channels");
    expect(html).toContain("dlw_abcdef123456_••••••••");
    expect(html).toContain("Révoquer");
  });
  it("hides issue and revoke from an AFI agent", async () => {
    state.roles = ["afi_agent"];
    const html = await render("channels");
    expect(html).not.toContain("Révoquer");
    expect(html).toContain("Seul un administrateur Dalila");
  });
  it("says so when the API is down and never shows an empty list as if it were real", async () => {
    state.down = true;
    const html = await render("learning");
    expect(html).toContain("Cette section n’est pas disponible");
    expect(html).not.toContain('data-testid="admin-learning"');
  });
  it("renders right to left in Arabic", async () => {
    const html = await render("learning", "ar");
    expect(html).toContain('dir="rtl"');
  });
});
