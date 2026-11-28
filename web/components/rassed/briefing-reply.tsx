import type { AppLocale } from "@/i18n/routing";
import type { ReplyView } from "@/lib/briefing";

type Translate = (key: string, values?: Record<string, string | number>) => string;

type BriefingReplyProps = {
  view: ReplyView;
  /** Translator of the `briefing` namespace. */
  t: Translate;
  locale: AppLocale;
};

/** « AO 4, lot 2 : J120, échéance… » as the lot and the rest; a line without a label stays whole. Display only. */
function splitLine(line: string): [string, string | null] {
  const match = /^(.{1,40}?)\s?:\s(.+)$/su.exec(line);
  return match ? [match[1], match[2]] : [line, null];
}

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
  const groups: ({ type: "paragraph"; text: string } | { type: "list"; items: string[] })[] = [];
  for (const block of view.blocks) {
    const last = groups[groups.length - 1];
    if (block.type === "item") {
      if (last && last.type === "list") last.items.push(block.text);
      else groups.push({ type: "list", items: [block.text] });
    } else groups.push({ type: "paragraph", text: block.text });
  }
  return (
    <section lang={locale} data-testid="briefing-answer">
      {groups.map((g, i) =>
        g.type === "paragraph" ? (
          <p key={i} dir="auto">
            {g.text}
          </p>
        ) : (
          <ul key={i}>
            {g.items.map((item, j) => {
              const [head, rest] = splitLine(item);
              return (
                <li key={j} dir="auto">
                  {rest === null ? (
                    item
                  ) : (
                    <>
                      <span className="brief-lot">{head}</span>
                      <span className="brief-line">{rest}</span>
                    </>
                  )}
                </li>
              );
            })}
          </ul>
        ),
      )}
      <p data-testid="briefing-caption">{t(`caption.${view.caption}`)}</p>
    </section>
  );
}
