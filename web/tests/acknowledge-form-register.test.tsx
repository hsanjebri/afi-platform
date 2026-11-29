import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  // Render the form already opened: the first boolean state is "open".
  return { ...actual, useState: (init: unknown) => (init === false ? [true, () => {}] : actual.useState(init)) };
});
vi.mock("@/app/[locale]/(rassed)/rassed/alerts/actions", () => ({ acknowledge: async () => ({ error: null }) }));

import { AcknowledgeForm } from "@/app/[locale]/(rassed)/rassed/alerts/acknowledge-form";
import fr from "@/messages/fr.json";

function html(register?: "alerts" | "integrity"): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale="fr" messages={fr as never}>
      <AcknowledgeForm id={5} locale="fr" view="open" level={null} register={register} label="x" />
    </NextIntlClientProvider>,
  );
}

describe("acknowledge form register field", () => {
  it("sends register=integrity as a hidden input when opened", () => {
    expect(html("integrity")).toContain(`<input type="hidden" name="register" value="integrity"/>`);
  });

  it("defaults the register to alerts", () => {
    expect(html()).toContain(`<input type="hidden" name="register" value="alerts"/>`);
  });
});
