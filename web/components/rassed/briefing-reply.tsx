import type { AppLocale } from "@/i18n/routing";
import { ReplyBlocks } from "@/components/reply-blocks";
import type { ReplyView } from "@/lib/briefing";
import type { ReplyBlock } from "@/lib/reply-blocks";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type BriefingReplyProps = {
  view: ReplyView;
  /** Translator of the `briefing` namespace. */
  t: Translate;
  locale: AppLocale;
};

const ISO_DAY = /\b(\d{4})-(\d{2})-(\d{2})\b/g;

/** ISO days written by the API (« J120 le 2026-09-17 ») shown in the reader's locale; the API text stays the source. */
export function localiseDays(text: string, locale: AppLocale): string {
  const format = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-FR", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
  return text.replace(ISO_DAY, (whole, y: string, m: string, d: string) => {
    const day = new Date(Date.UTC(Number(y), Number(m) - 1, Number(d)));
    return day.getUTCMonth() === Number(m) - 1 && day.getUTCDate() === Number(d) ? format.format(day) : whole;
  });
}

/** The same blocks with their ISO days written in the reader's locale; a table is left as the API returned it. */
function localiseBlocks(blocks: ReplyBlock[], locale: AppLocale): ReplyBlock[] {
  return blocks.map((block) => (block.type === "table" ? block : { ...block, text: localiseDays(block.text, locale) }));
}

/** A briefing reply as final server-rendered text, in the order the API returned it. */
export function BriefingReply({ view, t, locale }: BriefingReplyProps) {
  if (view.kind === "unavailable") {
    return (
      <section role="alert" lang={locale} data-testid="briefing-unavailable">
        <h2>{t("unavailableTitle")}</h2>
        <p>{t("unavailableBody")}</p>
        {view.text !== "" ? <p dir="auto">{localiseDays(view.text, locale)}</p> : null}
      </section>
    );
  }
  if (view.kind === "note") {
    return (
      <section lang={locale} data-testid="briefing-note">
        <p dir="auto">{localiseDays(view.text, locale)}</p>
      </section>
    );
  }
  return (
    <section lang={locale} data-testid="briefing-answer">
      <ReplyBlocks blocks={localiseBlocks(view.blocks, locale)} splitItems />
      <p data-testid="briefing-caption">{t(`caption.${view.caption}`)}</p>
    </section>
  );
}
