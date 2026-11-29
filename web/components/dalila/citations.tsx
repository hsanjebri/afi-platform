import type { Citation } from "@/lib/dalila-conversation";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * The sources of a free-text answer, as the API copied them from its tools: the document, the page and version,
 * the quote, and the kind of rule (legal, contractual, internal, recommendation). Nothing is written here.
 */
export function Citations({ citations, t }: { citations: Citation[]; t: Translate }) {
  if (citations.length === 0) return null;
  return (
    <section className="dalila-citations" aria-label={t("citationsLabel")}>
      <h3>{t("citationsLabel")}</h3>
      <ul>
        {citations.map((citation, index) => (
          <li key={`${citation.document}-${citation.page ?? "x"}-${index}`} data-rule-kind={citation.rule_kind}>
            <span className="rule-kind">{t(`ruleKinds.${citation.rule_kind}`)}</span>{" "}
            <strong>{citation.document}</strong>
            {citation.page !== null && <span> · {t("citationPage", { page: citation.page })}</span>}
            {citation.version && <span> · {t("citationVersion", { version: citation.version })}</span>}
            {citation.stale && <span className="rule-stale"> · {t("citationStale")}</span>}
            {citation.quote && <blockquote>{citation.quote}</blockquote>}
          </li>
        ))}
      </ul>
    </section>
  );
}
