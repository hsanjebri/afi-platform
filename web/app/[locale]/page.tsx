import type { CSSProperties, ReactNode } from "react";
import { getLocale, getTranslations } from "next-intl/server";
import { AerialZone } from "@/components/aerial-zone";
import { AfiLogo } from "@/components/afi-logo";
import { Counter } from "@/components/counter";
import { InView } from "@/components/in-view";
import { OfferDial } from "@/components/landing/offer-dial";
import {
  LegalPreview,
  PenaltyPreview,
  SchedulePreview,
  TrackerPreview,
  WatchPreview,
  WhatIfPreview,
} from "@/components/landing/previews";
import { LocaleSwitcher } from "@/components/locale-switcher";
import { ServiceIcon } from "@/components/service-icon";
import { Wordmark } from "@/components/wordmark";
import { Link, redirect } from "@/i18n/navigation";
import { homeArea } from "@/lib/access";
import { AuthUnavailable } from "@/lib/auth";
import { OFFER_MILESTONES, SHOWN_FACTS } from "@/lib/rule-facts";
import { currentUser } from "@/lib/session";

const STAGES = ["Facts", "Choices", "Words", "Decision"] as const;
const MILESTONE_TONE: Record<string, string> = { j60: "watch", j120_minus_45: "watch", j90: "critical", j120: "critical" };

/** Home: a signed-in user goes straight to their first area; anyone else sees the product. */
export default async function Home() {
  const locale = await getLocale();
  const user = await currentUser().catch((error: unknown) => {
    if (error instanceof AuthUnavailable) return null;
    throw error;
  });
  if (user) {
    const home = homeArea(user.roles);
    if (home) return redirect({ href: `/${home}`, locale });
  }

  const t = await getTranslations();
  const signIn = { pathname: "/sign-in", query: { next: `/${locale}/rassed` } };

  const tools: Array<{ key: string; preview: ReactNode; simulated?: boolean }> = [
    { key: "watch", preview: <WatchPreview t={t} /> },
    { key: "tender", preview: <TrackerPreview t={t} /> },
    { key: "legal", preview: <LegalPreview t={t} /> },
    { key: "schedule", preview: <SchedulePreview t={t} /> },
    { key: "whatif", preview: <WhatIfPreview t={t} />, simulated: true },
    { key: "penalty", preview: <PenaltyPreview t={t} locale={locale} /> },
  ];

  return (
    <div className="landing" id="top">
      <div className="utility-bar">
        <span>{t("landing.utility")}</span>
        <LocaleSwitcher label={t("shell.language")} />
      </div>

      <header className="site-header">
        <a href="#top" className="site-logo">
          <AfiLogo alt={t("landing.logoAlt")} />
        </a>
        <nav className="site-nav" aria-label={t("shell.nav")}>
          <a href="#services">{t("landing.navServices")}</a>
          <a href="#offer">{t("landing.navRules")}</a>
          <a href="#method">{t("landing.navMethod")}</a>
        </nav>
        <Link href={signIn} className="button">
          {t("landing.signIn")}
        </Link>
      </header>

      <section className="hero">
        <AerialZone />
        <div className="hero-shade" aria-hidden="true" />
        <div className="hero-content">
          <Wordmark locale={locale} size="small" />
          <h1>{t("landing.headline")}</h1>
          <p className="hero-lead">{t("landing.lead")}</p>
          <div className="hero-actions">
            <Link href={signIn} className="button button-light">
              {t("landing.signIn")}
            </Link>
            <a href="#services" className="button button-ghost">
              {t("landing.explore")}
            </a>
          </div>
        </div>
        <ul className="hero-legend">
          <li>
            <span className="legend-swatch legend-free" aria-hidden="true" />
            {t("landing.legendFree")}
          </li>
          <li>
            <span className="legend-swatch legend-watched" aria-hidden="true" />
            {t("landing.legendWatched")}
          </li>
        </ul>
      </section>

      <main>
        <section id="services" className="section section-tools">
          <div className="section-head">
            <h2>{t("landing.servicesTitle")}</h2>
            <p>{t("landing.servicesLead")}</p>
          </div>
          <InView className="tools" threshold={0.15}>
            {tools.map((tool) => (
              <Link key={tool.key} href={signIn} className={`tool tool-${tool.key}`}>
                <span className="tool-tag">{tool.simulated ? t("landing.simulated") : t("landing.example")}</span>
                <div className="tool-preview" aria-hidden="true">
                  {tool.preview}
                </div>
                <div className="tool-text">
                  <span className="tool-title">
                    <ServiceIcon name={tool.key} />
                    {t(`landing.${tool.key}Title`)}
                  </span>
                  <span className="tool-body">{t(`landing.${tool.key}Body`)}</span>
                  <span className="tool-open">{t("landing.openTool")}</span>
                </div>
              </Link>
            ))}
          </InView>
        </section>

        <section id="offer" className="section section-offer">
          <div className="section-head">
            <h2>{t("landing.offerTitle")}</h2>
            <p>{t("landing.offerLead")}</p>
          </div>
          <InView className="offer" threshold={0.35}>
            <div className="offer-dial">
              <OfferDial startLabel={t("landing.dialStart")} />
              <div className="dial-readout">
                <span className="dial-day">
                  J+
                  <Counter value={OFFER_MILESTONES.at(-1)!.day} locale={locale} duration={4200} threshold={0.35} />
                </span>
                <span className="dial-unit">{t("landing.dialUnit")}</span>
              </div>
            </div>
            <div className="offer-side">
              <ol className="milestones">
                {OFFER_MILESTONES.map((m, i) => (
                  <li key={m.key} className={`milestone tone-${MILESTONE_TONE[m.key]}`} style={{ "--i": i } as CSSProperties}>
                    <span className="milestone-dot" aria-hidden="true" />
                    <span className="milestone-name">{t(`milestone.${m.key}`)}</span>
                    <span className="milestone-day">{t("landing.milestoneDay", { days: m.day })}</span>
                  </li>
                ))}
              </ol>
              <p className="offer-source">{t("landing.ruleSource")}</p>
              <h3 className="offer-other">{t("landing.otherFacts")}</h3>
              <dl className="mini-facts">
                {SHOWN_FACTS.filter((f) => f.key !== "j120").map((f) => (
                  <div key={f.key}>
                    <dt>
                      <Counter value={f.value} locale={locale} />
                      <span>{t(`facts.${f.unit}`)}</span>
                    </dt>
                    <dd>{t(`facts.${f.key}`)}</dd>
                  </div>
                ))}
              </dl>
            </div>
          </InView>
        </section>

        <section id="method" className="section section-method">
          <div className="section-head">
            <h2>{t("landing.methodTitle")}</h2>
            <p>{t("landing.methodLead")}</p>
          </div>
          <InView className="flow-wrap" threshold={0.3}>
            <ol className="flow">
              {STAGES.map((s, i) => (
                <li key={s} className={`stage stage-${s.toLowerCase()}`} style={{ "--i": i } as CSSProperties}>
                  <svg className="stage-mark" viewBox="0 0 48 48" aria-hidden="true">
                    <path d="M8 44 A36 36 0 0 1 44 8" className="stage-arc" pathLength={1} />
                    <path d="M18 44 A26 26 0 0 1 44 18" className="stage-arc stage-arc-inner" pathLength={1} />
                  </svg>
                  <h3>{t(`landing.stage${s}Title`)}</h3>
                  <span className="stage-by">{t(`landing.stage${s}By`)}</span>
                  <p>{t(`landing.stage${s}Body`)}</p>
                </li>
              ))}
            </ol>
            <ul className="guarantees">
              {["guaranteeData", "guaranteeLaw"].map((g) => (
                <li key={g}>
                  <svg viewBox="0 0 24 24" aria-hidden="true">
                    <path d="M5 12.5l4.5 4.5L19 7.5" />
                  </svg>
                  {t(`landing.${g}`)}
                </li>
              ))}
            </ul>
          </InView>
        </section>
      </main>

      <InView className="cta-band" threshold={0.4}>
        <svg className="cta-arcs" viewBox="0 0 400 400" aria-hidden="true">
          {["#17598b", "#2c89aa", "#04b4e3", "#008d36", "#ce651b", "#ffed00"].map((c, i) => (
            <path
              key={c}
              d={`M ${40 + i * 26} 400 A ${360 - i * 26} ${360 - i * 26} 0 0 1 400 ${40 + i * 26}`}
              stroke={c}
              className="cta-arc"
              pathLength={1}
              style={{ "--i": i } as CSSProperties}
            />
          ))}
        </svg>
        <div className="cta-text">
          <h2>{t("landing.ctaTitle")}</h2>
          <p>{t("landing.ctaBody")}</p>
        </div>
        <Link href={signIn} className="button button-light">
          {t("landing.signIn")}
        </Link>
      </InView>

      <footer className="site-footer">
        <div className="footer-top">
          <div className="footer-brand">
            <span className="logo-chip">
              <AfiLogo alt={t("landing.logoAlt")} />
            </span>
            <p>{t("landing.footAbout")}</p>
          </div>
          <div className="footer-col">
            <h2>{t("landing.footRassed")}</h2>
            <ul>
              <li>
                <a href="#services">{t("landing.navServices")}</a>
              </li>
              <li>
                <a href="#offer">{t("landing.navRules")}</a>
              </li>
              <li>
                <a href="#method">{t("landing.navMethod")}</a>
              </li>
            </ul>
          </div>
          <div className="footer-col">
            <h2>{t("landing.footPlatform")}</h2>
            <ul>
              <li>
                <Link href={signIn}>{t("landing.signIn")}</Link>
              </li>
              <li>
                <Link href="/dalila">{t("landing.footDalila")}</Link>
              </li>
              <li>
                <Link href="/admin">{t("landing.footAdmin")}</Link>
              </li>
            </ul>
          </div>
          <div className="footer-col">
            <h2>{t("landing.footHelp")}</h2>
            <p>{t("landing.footAccess")}</p>
            <LocaleSwitcher label={t("shell.language")} />
          </div>
        </div>
        <div className="footer-bottom">
          <span>{t("landing.copyright")}</span>
          <span>{t("landing.internal")}</span>
          <a href="#top" className="to-top">
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M6 14l6-6 6 6" />
            </svg>
            {t("landing.backToTop")}
          </a>
        </div>
      </footer>
    </div>
  );
}
