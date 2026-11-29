"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon } from "@/components/console-icons";
import { sentences, type MorningView } from "@/lib/morning";

type Audio = "idle" | "loading" | "playing" | "paused" | "unavailable";

/**
 * The Director General's morning briefing (#88): the code-built text, its three counts, and a play button. The
 * audio is fetched only when asked, played from memory and released when the card goes away (never stored).
 */
export function MorningCard({ view, audioHref, locale }: { view: MorningView; audioHref: string; locale: string }) {
  const t = useTranslations("morning");
  const [state, setState] = useState<Audio>("idle");
  const [progress, setProgress] = useState(0);
  const player = useRef<HTMLAudioElement | null>(null);
  const url = useRef<string | null>(null);

  useEffect(
    () => () => {
      player.current?.pause();
      if (url.current) URL.revokeObjectURL(url.current);
    },
    [],
  );

  async function toggle() {
    if (state === "playing") {
      player.current?.pause();
      setState("paused");
      return;
    }
    if (player.current) {
      await player.current.play();
      setState("playing");
      return;
    }
    setState("loading");
    try {
      const res = await fetch(audioHref, { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      url.current = URL.createObjectURL(await res.blob());
      const a = new Audio(url.current);
      a.ontimeupdate = () => a.duration && setProgress(a.currentTime / a.duration);
      a.onended = () => {
        setState("paused");
        setProgress(0);
      };
      player.current = a;
      await a.play();
      setState("playing");
    } catch {
      setState("unavailable");
    }
  }

  const date = new Intl.DateTimeFormat(locale === "ar" ? "ar-TN" : "fr-FR", { dateStyle: "long" }).format(
    new Date(`${view.as_of}T12:00:00`),
  );
  const counts = [
    { key: "critical", n: view.facts.critical_total, tone: "red" },
    { key: "turned", n: view.facts.turned_critical.length, tone: "orange" },
    { key: "newAlerts", n: view.facts.new_alerts.length, tone: "navy" },
  ] as const;

  return (
    <section className="morning" aria-labelledby="morning-title">
      <div className="morning-head">
        <span className="morning-sun" aria-hidden="true">
          <ConsoleIcon name="sun" size={24} />
        </span>
        <div className="morning-titles">
          <h3 id="morning-title">{t("title")}</h3>
          <p>{t("subtitle")}</p>
        </div>
        <button
          type="button"
          className={`morning-play is-${state}`}
          onClick={toggle}
          disabled={state === "loading" || state === "unavailable"}
          aria-label={state === "playing" ? t("pause") : t("listen")}
        >
          <ConsoleIcon name={state === "playing" ? "pause" : "play"} size={22} />
          <span>{state === "loading" ? t("loading") : state === "playing" ? t("pause") : t("listen")}</span>
        </button>
      </div>

      <div className="morning-track" aria-hidden="true">
        <span style={{ inlineSize: `${Math.round(progress * 100)}%` }} />
      </div>

      <ul className="morning-counts">
        {counts.map((c) => (
          <li key={c.key} className={`tone-${c.tone}`}>
            <strong>{c.n}</strong>
            <span>{t(c.key)}</span>
          </li>
        ))}
      </ul>

      <div className="morning-text" lang="fr" dir="ltr">
        <p className="morning-meta">
          {t("asOf", { date })} · {t("seconds", { n: view.est_seconds })}
        </p>
        {sentences(view.text).map((s, i) => (
          <p key={i}>{s}</p>
        ))}
      </div>

      {state === "unavailable" && (
        <p className="morning-note" role="status">
          {t("unavailable")}
        </p>
      )}
      <p className="morning-foot">
        {locale === "ar" ? `${t("frenchOnly")} ` : ""}
        {t("simulated")}
      </p>
    </section>
  );
}
