import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
const apiPost = vi.fn();
vi.mock("@/lib/api", () => ({ apiPost: (...args: unknown[]) => apiPost(...args), apiGet: vi.fn() }));

import { invite, type InviteState } from "@/app/[locale]/(admin)/admin/actions";
import { InviteForm, SignInLog } from "@/app/[locale]/(admin)/admin/invite-form";
import { BUSINESS_ROLES, SIGN_IN_OUTCOMES, type SignInEvent } from "@/lib/admin";
import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;
const INITIAL: InviteState = { error: null, result: null };

function form(email: string, roles: string[]): FormData {
  const f = new FormData();
  f.set("email", email);
  for (const r of roles) f.append("roles", r);
  return f;
}

function render(locale: AppLocale, node: React.ReactNode): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
      {node}
    </NextIntlClientProvider>,
  );
}

beforeEach(() => apiPost.mockReset());

describe("invite action", () => {
  it("posts the address and the checked roles, and returns the fallback link when present", async () => {
    apiPost.mockResolvedValue({ ok: true, data: { delivery: "failed", token: "t", link: "https://x.example.test/invitation#t" } });
    const out = await invite(INITIAL, form(" a@example.test ", ["finance", "technical"]));
    expect(apiPost).toHaveBeenCalledWith("/admin/invitations", { email: "a@example.test", roles: ["finance", "technical"] });
    expect(out).toEqual({ error: null, result: { delivery: "failed", link: "https://x.example.test/invitation#t" } });
  });

  it("returns no link when the e-mail was sent", async () => {
    apiPost.mockResolvedValue({ ok: true, data: { delivery: "sent", token: null, link: null } });
    const out = await invite(INITIAL, form("a@example.test", ["finance"]));
    expect(out).toEqual({ error: null, result: { delivery: "sent", link: null } });
  });

  it("keeps not_configured with its link", async () => {
    apiPost.mockResolvedValue({ ok: true, data: { delivery: "not_configured", link: "L" } });
    expect((await invite(INITIAL, form("a@example.test", ["finance"]))).result).toEqual({ delivery: "not_configured", link: "L" });
  });

  it("requires an address and at least one known business role, before any call", async () => {
    expect((await invite(INITIAL, form("", ["finance"]))).error).toBe("invalid");
    expect((await invite(INITIAL, form("a@example.test", []))).error).toBe("invalid");
    expect((await invite(INITIAL, form("a@example.test", ["super_admin", "nope"]))).error).toBe("invalid");
    expect(apiPost).not.toHaveBeenCalled();
  });

  it.each([
    [422, "invalid"],
    [409, "exists"],
    [500, "unavailable"],
    [0, "unavailable"],
  ])("status %i maps to %s", async (status, error) => {
    apiPost.mockResolvedValue({ ok: false, status });
    expect(await invite(INITIAL, form("a@example.test", ["finance"]))).toEqual({ error, result: null });
  });
});

describe("InviteForm", () => {
  it.each(["fr", "ar"] as const)("renders the fields and every business role in %s", (locale) => {
    const html = render(locale, <InviteForm roles={BUSINESS_ROLES} />);
    expect(html).toContain(catalogues[locale].admin.email);
    expect(html).toContain('name="email"');
    expect(html).toContain('dir="ltr"');
    expect(html.match(/name="roles"/g)).toHaveLength(BUSINESS_ROLES.length);
    expect(html).not.toContain('value="super_admin"');
    expect(html).toContain(catalogues[locale].roles.finance);
    expect(html).not.toContain("invite-link");
  });
});

const events: SignInEvent[] = [
  { id: 2, at: "2026-11-29T10:00:00Z", user_id: null, email: null, outcome: "unknown_account", account_locked: false },
  { id: 1, at: "2026-11-29T09:00:00Z", user_id: "u1", email: "a@example.test", outcome: "refused_locked", account_locked: true },
];

describe("SignInLog", () => {
  it.each(["fr", "ar"] as const)("renders outcomes, unknown account and locked badge in %s", (locale) => {
    const m = catalogues[locale].admin;
    const html = render(locale, <SignInLog events={events} />);
    expect(html).toContain(m.outcomes.unknown_account);
    expect(html).toContain(m.outcomes.refused_locked);
    expect(html).toContain(m.unknownAccount);
    expect(html).toContain("a@example.test");
    expect(html.match(/class="exec-badge"/g)).toHaveLength(1);
    expect(html).toContain(`> ${m.locked}</span>`);
  });

  it("shows the empty line", () => {
    expect(render("fr", <SignInLog events={[]} />)).toContain(fr.admin.signInsEmpty);
  });

  it("every outcome has a label in both catalogues", () => {
    for (const o of SIGN_IN_OUTCOMES) {
      expect(fr.admin.outcomes[o]).toBeTruthy();
      expect(ar.admin.outcomes[o]).toBeTruthy();
    }
  });
});
