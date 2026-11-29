"use client";

import { useEffect, useRef, useState } from "react";
import { useLocale, useTranslations } from "next-intl";
import { ask } from "@/app/[locale]/(rassed)/rassed/briefing/actions";
import { BriefingReply } from "@/components/rassed/briefing-reply";
import type { AppLocale } from "@/i18n/routing";
import { useRouter } from "@/i18n/navigation";
import type { ReplyView } from "@/lib/briefing";
import {
  VOICE_COMMANDS,
  isArabicScript,
  questionFrom,
  questionTopic,
  routeSpeech,
  type SpeechRoute,
  type VoiceCommand,
} from "@/lib/voice";
import { ConsoleIcon } from "./console-icons";

/**
 * Where the platform's voice module plugs in (#61, then hands-free in #91): `start` opens the microphone turn,
 * `stop` ends it and returns the transcript written by the platform (never by a browser recogniser), or null.
 * Until it is wired the dock says so and the commands work by touch, the text fallback #91 keeps.
 */
export interface VoiceTransport {
  start(): Promise<void>;
  stop(): Promise<string | null>;
  /** True when the last `stop` returned null because the service refused or could not be reached. */
  failed?(): boolean;
  /** The same clip in another recognition language; null when unavailable or nothing was heard. */
  again?(locale: string): Promise<string | null>;
}

/** Tried when the first transcript names no command: French said to the ar-TN model comes back mangled. */
export const SECOND_PASS_LOCALE = "fr-FR";

type Phase =
  | "idle"
  | "listening"
  | "thinking"
  | "heard"
  | "asking"
  | "answered"
  | "no_match"
  | "unavailable"
  | "not_wired"
  | "opening";


const CONSENT_KEY = "afi_voice_consent"; // shared with VoiceMic

/** The Director General's voice button and panel: consent first, push to talk, commands that drive the screen. */
export function VoiceDock({ transport = null }: { transport?: VoiceTransport | null }) {
  const t = useTranslations("voice");
  const tb = useTranslations("briefing");
  const locale = useLocale() as AppLocale;
  const router = useRouter();
  const [answer, setAnswer] = useState<{ view: ReplyView; command: VoiceCommand | null } | null>(null);
  const [open, setOpen] = useState(false);
  const [consent, setConsent] = useState(false);
  const [phase, setPhase] = useState<Phase>("idle");
  const [heard, setHeard] = useState("");
  const holding = useRef(false);

  useEffect(() => {
    setConsent(sessionStorage.getItem(CONSENT_KEY) === "granted");
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  function accept() {
    sessionStorage.setItem(CONSENT_KEY, "granted");
    setConsent(true);
  }

  function run(command: VoiceCommand) {
    setPhase("opening");
    router.push(command.href);
    setTimeout(() => {
      setOpen(false);
      setPhase("idle");
    }, 400);
  }

  async function press() {
    if (holding.current) return;
    holding.current = true;
    setHeard("");
    setAnswer(null);
    setPhase("listening");
    if (transport) await transport.start();
  }

  async function release() {
    if (!holding.current) return;
    holding.current = false;
    if (!transport) {
      setPhase("not_wired");
      return;
    }
    setPhase("thinking");
    const said = await transport.stop();
    if (!said) {
      setPhase(transport.failed?.() ? "unavailable" : "no_match");
      return;
    }
    // first pass: the ar-TN model (Tunisian Arabic, and French when it writes it well enough)
    let route: SpeechRoute = routeSpeech(said);
    let shown = said;
    let french: string | null = null;
    if (route.kind !== "open" && isArabicScript(said) && transport.again) {
      // second pass, same clip, in French: the ar-TN model writes French as sounds in Arabic letters
      french = await transport.again(SECOND_PASS_LOCALE);
      const second = french ? routeSpeech(french) : null;
      if (second?.kind === "open") {
        route = second;
        shown = french!;
      }
    }
    if (route.kind === "open") {
      setHeard(shown);
      setPhase("heard");
      run(route.command);
      return;
    }
    const q = questionFrom(said, french, locale);
    const asked = routeSpeech(q.text);
    setHeard(q.text);
    if (asked.kind !== "ask") {
      setPhase("no_match");
      return;
    }
    setPhase("asking");
    const form = new FormData();
    // a code-built topic when the question names one; otherwise the free question (needs the platform's model)
    const topic = questionTopic(asked.question);
    if (topic) form.set("topic", topic);
    else form.set("question", asked.question);
    form.set("locale", q.language);
    const reply = await ask({ view: null, error: null, question: "" }, form);
    if (reply.view) {
      setAnswer({ view: reply.view, command: asked.command });
      setPhase("answered");
    } else setPhase("no_match");
  }

  const status: Record<Phase, string> = {
    idle: t("hold"),
    listening: t("listening"),
    thinking: t("thinking"),
    heard: t("opening"),
    asking: t("asking"),
    answered: t("answerTitle"),
    opening: t("opening"),
    no_match: t("noMatch"),
    unavailable: t("unavailable"),
    not_wired: t("notWired"),
  };

  return (
    <>
      <button
        type="button"
        className={`voice-fab${open ? " is-open" : ""}`}
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        aria-controls="voice-panel"
        aria-label={open ? t("close") : t("open")}
        title={open ? t("close") : t("open")}
      >
        <ConsoleIcon name={open ? "newChat" : "mic"} size={26} />
      </button>

      {open && (
        <section id="voice-panel" className="voice-panel" role="dialog" aria-labelledby="voice-title">
          <header className="voice-head">
            <span className="voice-head-icon" aria-hidden="true">
              <ConsoleIcon name="mic" size={20} />
            </span>
            <div>
              <h2 id="voice-title">{t("title")}</h2>
              <p>{t("subtitle")}</p>
            </div>
          </header>

          <p className="voice-status">
            <span className="voice-status-dot" aria-hidden="true" />
            {transport ? t("hold") : t("status")}
          </p>

          {!consent ? (
            <div className="voice-consent">
              <h3>{t("consentTitle")}</h3>
              <p>{t("consentBody")}</p>
              <button type="button" className="button" onClick={accept}>
                {t("consentAccept")}
              </button>
            </div>
          ) : (
            <div className="voice-stage">
              <button
                type="button"
                className={`voice-mic phase-${phase}`}
                onPointerDown={press}
                onPointerUp={release}
                onPointerLeave={release}
                onKeyDown={(e) => (e.key === " " || e.key === "Enter") && !e.repeat && press()}
                onKeyUp={(e) => (e.key === " " || e.key === "Enter") && release()}
                aria-label={t("hold")}
                aria-pressed={phase === "listening"}
              >
                <span className="voice-ring" aria-hidden="true" />
                <ConsoleIcon name="mic" size={34} />
              </button>
              <div className="voice-wave" aria-hidden="true" data-active={phase === "listening" || phase === "thinking"}>
                {Array.from({ length: 9 }, (_, i) => (
                  <span key={i} style={{ animationDelay: `${i * 0.09}s` }} />
                ))}
              </div>
              <p className="voice-phase" role="status">
                {status[phase]}
              </p>
              {heard && (
                <p className="voice-heard">
                  <span>{t("youSaid")}</span> « {heard} »
                </p>
              )}
              {answer && (
                <div className="voice-answer" aria-live="polite">
                  <BriefingReply view={answer.view} t={tb} locale={locale} />
                  {answer.command && (
                    <button type="button" className="voice-command" onClick={() => run(answer.command!)}>
                      <span className="voice-command-text">{t("openScreen")}</span>
                      <span className="voice-command-hint">{t(`commandHints.${answer.command.id}`)}</span>
                    </button>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="voice-commands">
            <h3>{t("commandsTitle")}</h3>
            <ul>
              {VOICE_COMMANDS.map((c) => (
                <li key={c.id}>
                  <button type="button" className="voice-command" onClick={() => run(c)}>
                    <span className="voice-command-text">{t(`commands.${c.id}`)}</span>
                    <span className="voice-command-hint">{t(`commandHints.${c.id}`)}</span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="voice-note">{t("askHint")}</p>
          </div>
        </section>
      )}
    </>
  );
}
