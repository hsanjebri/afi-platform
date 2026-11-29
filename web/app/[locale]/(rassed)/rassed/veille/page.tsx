import { getLocale, getTranslations } from "next-intl/server";
import { ConsoleIcon } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { ApiUnavailable, apiGet } from "@/lib/api";
import { formatDate } from "@/lib/format";
import { currentUser } from "@/lib/session";
import {
  WATCH_FILTERS,
  canDecideWatch,
  isWatchListing,
  parseWatchFilter,
  safeLink,
  watchPath,
  type WatchItem,
  type WatchListing,
} from "@/lib/watch";
import { WatchDecideForm } from "./decide-form";

/**
 * Regulatory watch (#54): notices the watch read on the official portal, held for the legal administrator. Nothing
 * here is applied to the corpus or the rules; a summary written by a model is labelled and waits for review.
 */
export default async function Veille({ searchParams }: PageProps<"/[locale]/rassed/veille">) {
  const locale = (await getLocale()) as "fr" | "ar";
  const t = await getTranslations("watch");
  const params = await searchParams;
  const filter = parseWatchFilter(params.status);
  const done = params.done === "accepted" || params.done === "rejected" ? params.done : null;
  const user = await currentUser();
  const canDecide = user !== null && canDecideWatch(user.roles);

  let listing: WatchListing;
  try {
    const data = await apiGet<unknown>(watchPath(filter));
    if (!isWatchListing(data)) throw new ApiUnavailable("bad watch listing");
    listing = data;
  } catch (error) {
    if (!(error instanceof ApiUnavailable)) throw error;
    const forbidden = error.status === 403;
    return (
      <section className="panel panel-empty" role="status">
        <h2>{forbidden ? t("forbiddenTitle") : t("unavailableTitle")}</h2>
        <p>{forbidden ? t("forbiddenBody") : t("unavailableBody")}</p>
      </section>
    );
  }

  const day = (iso: string) => formatDate(iso.slice(0, 10), locale);

  return (
    <div className="watch">
      <header className="watch-head">
        <span className="watch-head-icon" aria-hidden="true">
          <ConsoleIcon name="legal" size={26} />
        </span>
        <div>
          <h2>{t("title")}</h2>
          <p>{t("lede")}</p>
        </div>
        {listing.digest && (
          <p className="watch-digest">
            {t("digest", { date: day(listing.digest.finished_at), n: listing.digest.new_count })}
          </p>
        )}
      </header>

      {done && (
        <p className="rec-done" role="status">
          <ConsoleIcon name="ok" size={18} /> {t(done === "accepted" ? "doneAccepted" : "doneRejected")}
        </p>
      )}

      <nav className="drafts-filter watch-filter" aria-label={t("filterLabel")}>
        {WATCH_FILTERS.map((f) => (
          <Link key={f} href={{ pathname: "/rassed/veille", query: f === "pending" ? {} : { status: f } }} aria-current={f === filter ? "page" : undefined}>
            {t(`filter.${f}`)}
          </Link>
        ))}
      </nav>

      {listing.items.length === 0 ? (
        <section className="panel watch-empty" role="status">
          <span className="exec-empty-icon" aria-hidden="true">
            <ConsoleIcon name="legal" size={32} />
          </span>
          <h3>{t(filter === "pending" ? "emptyPending" : "empty")}</h3>
          <p>{t("emptyBody")}</p>
        </section>
      ) : (
        <ol className="watch-list">
          {listing.items.map((item) => (
            <Item key={item.id} item={item} t={t} day={day} locale={locale} canDecide={canDecide} />
          ))}
        </ol>
      )}

      <p className="watch-foot">
        <ConsoleIcon name="info" size={16} /> {t("foot")}
      </p>
    </div>
  );
}

type T = Awaited<ReturnType<typeof getTranslations<"watch">>>;

function Item({
  item,
  t,
  day,
  locale,
  canDecide,
}: {
  item: WatchItem;
  t: T;
  day: (iso: string) => string;
  locale: string;
  canDecide: boolean;
}) {
  const href = safeLink(item.link);
  return (
    <li id={`watch-${item.id}`} className={`panel watch-item status-${item.status}`}>
      <div className="watch-item-head">
        <span className={`watch-status status-${item.status}`}>{t(`status.${item.status}`)}</span>
        {item.reference && (
          <bdi className="watch-ref" lang="fr">
            {item.reference}
          </bdi>
        )}
        <span className="watch-date">
          {item.published_on ? day(item.published_on) : (item.published_on_text ?? t("noDate"))}
        </span>
      </div>
      <h3 lang="fr" dir="auto">
        {item.title}
      </h3>
      {item.excerpt && (
        <p className="watch-excerpt" lang="fr" dir="auto">
          {item.excerpt}
        </p>
      )}

      {item.summary && (
        <div className="watch-summary">
          <span className="watch-summary-label">
            <ConsoleIcon name="sparkle" size={16} /> {t("summaryLabel")}
          </span>
          <p dir="auto">{item.summary.text}</p>
        </div>
      )}

      {item.changes.length > 0 && (
        <details className="rec-history">
          <summary>{t("changes", { n: item.changes.length })}</summary>
          <ol>
            {item.changes.map((c, i) => (
              <li key={i}>
                <strong>{t(`changeField.${c.field}`)}</strong> : <span dir="auto">{c.value ?? "—"}</span> · {day(c.seen_at)}
              </li>
            ))}
          </ol>
        </details>
      )}

      <div className="watch-item-foot">
        <span className="watch-seen">{t("seen", { date: day(item.first_seen_at) })}</span>
        {href && (
          <a href={href} target="_blank" rel="noopener noreferrer nofollow" className="watch-source">
            {t("source")}
          </a>
        )}
      </div>

      {item.status === "pending" ? (
        canDecide ? (
          <WatchDecideForm id={item.id} title={item.title} locale={locale} />
        ) : (
          <p className="muted watch-wait">{t("waitsForLegal")}</p>
        )
      ) : (
        <p className="watch-decided">
          {t("decided", { who: item.decided_by ?? "—", date: item.decided_at ? day(item.decided_at) : "—" })}
          {item.decision_note && (
            <span className="rec-note" dir="auto">
              {" "}
              « {item.decision_note} »
            </span>
          )}
        </p>
      )}
    </li>
  );
}
