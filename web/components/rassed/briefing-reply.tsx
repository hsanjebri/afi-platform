import type { AppLocale } from "@/i18n/routing";
import { ReplyBlocks } from "@/components/reply-blocks";
import type { ReplyView } from "@/lib/briefing";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type BriefingReplyProps = {
  view: ReplyView;
  /** Translator of the `briefing` namespace. */
  t: Translate;
  locale: AppLocale;
};

/** A briefing reply as final server-rendered text, in the order the API returned it. */
export function BriefingReply({ view, t, locale }: BriefingReplyProps) {
  if (view.kind === "unavailable") {
    return (
      <section role="alert" lang={locale} data-testid="briefing-unavailable">
        <h2>{t("unavailableTitle")}</h2>
        <p>{t("unavailableBody")}</p>
        {view.text !== "" ? <p dir="auto">{view.text}</p> : null}
      </section>
    );
  }
  if (view.kind === "note") {
    return (
      <section lang={locale} data-testid="briefing-note">
        <p dir="auto">{view.text}</p>
      </section>
    );
  }
  return (
    <section lang={locale} data-testid="briefing-answer">
      <ReplyBlocks blocks={view.blocks} splitItems />
      <p data-testid="briefing-caption">{t(`caption.${view.caption}`)}</p>
    </section>
  );
}
