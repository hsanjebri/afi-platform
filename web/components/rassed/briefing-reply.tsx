import type { AppLocale } from "@/i18n/routing";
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
  const groups: ({ type: "paragraph"; text: string } | { type: "list"; items: string[] } | { type: "table"; rows: string[][] })[] = [];
  for (const block of view.blocks) {
    const last = groups[groups.length - 1];
    if (block.type === "item") {
      if (last && last.type === "list") last.items.push(block.text);
      else groups.push({ type: "list", items: [block.text] });
    } else if (block.type === "table") {
      groups.push({ type: "table", rows: block.rows || [] });
    } else {
      groups.push({ type: "paragraph", text: block.text });
    }
  }
  return (
    <section lang={locale} data-testid="briefing-answer">
      {groups.map((g, i) =>
        g.type === "paragraph" ? (
          <p key={i} dir="auto">
            {g.text}
          </p>
        ) : g.type === "list" ? (
          <ul key={i}>
            {g.items.map((item, j) => (
              <li key={j} dir="auto">
                {item}
              </li>
            ))}
          </ul>
        ) : (
          <table key={i} className="briefing-table" data-testid="briefing-table"
                 dir={locale === "ar" ? "rtl" : "ltr"}>
            <thead>
              <tr>
                {g.rows[0]?.map((cell, j) => (
                  <th key={j} style={{ textAlign: locale === "ar" ? "right" : "left" }}>{cell}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {g.rows.slice(1).map((row, i) => (
                <tr key={i}>
                  {row.map((cell, j) => (
                    <td key={j} style={{ textAlign: locale === "ar" ? "right" : "left" }}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ),
      )}
      <p data-testid="briefing-caption">{t(`caption.${view.caption}`)}</p>
    </section>
  );
}
