import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

const initial = vi.hoisted(() => ({ error: null as string | null }));
vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return { ...actual, useActionState: (_a: unknown, _s: unknown) => [{ error: initial.error }, vi.fn(), false] };
});

vi.mock("@/app/[locale]/sign-in/actions", () => ({
  signIn: vi.fn(),
  verifyCode: vi.fn(),
  confirmEnrolment: vi.fn(),
}));

import { CodeForm } from "@/app/[locale]/sign-in/code-form";
import type { AppLocale } from "@/i18n/routing";
import { intlLocale } from "@/lib/format";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const catalogues = { fr, ar } as const;

function render(locale: AppLocale, next = "/fr/rassed"): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={intlLocale(locale)} messages={catalogues[locale] as never}>
      <CodeForm locale={locale} next={next} action={vi.fn()} submitLabel={catalogues[locale].signIn.codeSubmit} />
    </NextIntlClientProvider>,
  );
}

describe("CodeForm", () => {
  for (const locale of ["fr", "ar"] as const) {
    it(`renders the code input and hidden fields (${locale})`, () => {
      const html = render(locale);
      expect(html).toContain('name="code"');
      expect(html).toContain('inputMode="numeric"');
      expect(html).toContain('autoComplete="one-time-code"');
      expect(html).toContain('maxLength="7"');
      expect(html).toContain('dir="ltr"');
      expect(html).toContain(`name="locale" value="${locale}"`);
      expect(html).toContain('name="next" value="/fr/rassed"');
      expect(html).toContain('class="form"');
      expect(html).toContain('class="button"');
      expect(html).toContain(catalogues[locale].signIn.code);
      expect(html).toContain(catalogues[locale].signIn.codeSubmit);
      expect(html).not.toContain('class="error"');
    });
  }

  for (const locale of ["fr", "ar"] as const) {
    it(`shows the codeInvalid error line (${locale})`, () => {
      initial.error = "codeInvalid";
      try {
        const html = render(locale);
        expect(html).toContain('class="error"');
        expect(html).toContain('role="alert"');
        expect(html).toContain(catalogues[locale].signIn.codeInvalid.replace(/'/g, "&#x27;"));
      } finally {
        initial.error = null;
      }
    });
  }
});
