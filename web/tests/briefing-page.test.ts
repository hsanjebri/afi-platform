import { readFileSync } from "node:fs";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));

const session = vi.hoisted(() => ({ user: null as unknown }));
vi.mock("@/lib/session", () => ({ currentUser: async () => session.user }));
vi.mock("next-intl/server", () => ({
  getTranslations: async () => (key: string) => key,
}));

// the form is a client component that needs the intl context: the page test only reads the props it receives
vi.mock("@/app/[locale]/(rassed)/rassed/briefing/briefing-form", () => ({
  BriefingForm: (props: { canReadRisk: boolean; canPrepare: boolean }) =>
    createElement("div", { "data-risk": String(props.canReadRisk), "data-prepare": String(props.canPrepare) }),
}));

import Page from "@/app/[locale]/(rassed)/rassed/briefing/page";

const read = (rel: string) => readFileSync(new URL(rel, import.meta.url), "utf8");
const dir = "../app/[locale]/(rassed)/rassed/briefing/";
const page = read(`${dir}page.tsx`);
const form = read(`${dir}briefing-form.tsx`);
const actions = read(`${dir}actions.ts`);

async function render(): Promise<string> {
  const element = await Page({ params: Promise.resolve({ locale: "fr" }) });
  return renderToStaticMarkup(createElement(() => element));
}

describe("briefing page role gate", () => {
  beforeEach(() => {
    session.user = null;
  });

  it("shows notAllowed and no form for a legal_admin", async () => {
    session.user = { id: 1, roles: ["legal_admin"] };
    const html = await render();
    expect(html).toContain("notAllowed");
    expect(html).not.toContain("<form");
    expect(html).not.toContain("<textarea");
  });

  it("shows notAllowed and no form without a user", async () => {
    const html = await render();
    expect(html).toContain("notAllowed");
    expect(html).not.toContain("<form");
  });
});

describe("briefing page lede by role (#162)", () => {
  it("a role outside RISK_READERS reads the lede without risk", async () => {
    session.user = { id: 2, roles: ["finance"] };
    const html = await render();
    expect(html).toContain("ledeNoRisk");
    expect(html).not.toMatch(/>lede</);
    expect(html).toContain('data-risk="false"');
  });

  it("a RISK_READERS role reads the full lede", async () => {
    session.user = { id: 3, roles: ["director_general"] };
    const html = await render();
    expect(html).toMatch(/>lede</);
    expect(html).not.toContain("ledeNoRisk");
    expect(html).toContain('data-risk="true"');
  });

  it("a mixed account reads the full lede", async () => {
    session.user = { id: 4, roles: ["finance", "director_general"] };
    const html = await render();
    expect(html).not.toContain("ledeNoRisk");
    expect(html).toContain('data-risk="true"');
  });
});

describe("briefing sources", () => {
  it("the page gates on canBrief and renders notAllowed", () => {
    expect(page).toContain("canBrief(user.roles)");
    expect(page).toContain('t("notAllowed")');
    expect(page).toContain("canPrepare={canPrepareSynthesis(user.roles)}");
    expect(page).toContain("canReadRisk={readsRisk}");
    expect(page).toContain('t("humansDecide")');
  });

  it("the form takes canPrepare and shows the synthesis only with it", () => {
    expect(form).toMatch(/^"use client";/);
    expect(form).toContain("canPrepare");
    expect(form).toMatch(/showSynthesis = canPrepare &&/);
    expect(form).toContain("documentHref(");
  });

  it("the actions post to the briefing and synthesis routes only, the synthesis with {}", () => {
    expect(actions).toMatch(/^"use server";/);
    const paths = [...actions.matchAll(/apiPost<[^>]*>\(\s*"([^"]+)"/g)].map((m) => m[1]);
    expect(paths.sort()).toEqual(["/assistant/briefing", "/drafts/dg-syntheses"]);
    expect(actions).toContain('apiPost<unknown>("/drafts/dg-syntheses", {})');
  });

  it("the page does not link to a tender file screen", () => {
    for (const src of [page, form]) {
      expect(src).not.toContain("/rassed/tenders");
      expect(src).not.toContain("/rassed/marches");
    }
  });

  it("the tab list holds the briefing", () => {
    expect(read("../components/rassed-tabs.tsx")).toContain('{ href: "/rassed/briefing", key: "briefing", icon: "sparkle" }');
  });

  it("access.py lets DRAFT_EDITORS create the synthesis", () => {
    expect(read("../../platform/app/access.py")).toContain('("POST", "/drafts/dg-syntheses"): DRAFT_EDITORS');
  });
});
