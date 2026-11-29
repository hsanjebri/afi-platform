import type { Translate } from "./insights-grid";

/** The text of an unreleased cell. It is never 0: a held cell and an empty one look the same. */
export function NotPublished({ t }: { t: Translate }) {
  return (
    <span className="not-shown" data-testid="not-published">
      {t("phaseTwo.notPublished")}
    </span>
  );
}
