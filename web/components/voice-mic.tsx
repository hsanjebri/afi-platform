"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon } from "./console-icons";
import type { VoiceTransport } from "@/lib/voice-transport";
import { VOICE_CONSENT_KEY, grantVoiceConsent, hasVoiceConsent } from "@/lib/voice-consent";

export { VOICE_CONSENT_KEY };

export type MicPhase = Phase;
type Phase = "idle" | "consent" | "listening" | "thinking" | "not_wired" | "empty";

/**
 * Push-to-talk for a text box: hold to speak, the platform's transcript is handed back to fill the box so the
 * person reads it before sending (nothing is sent by voice alone). Consent is asked once per session, shared with
 * the Director General's voice panel. Without a transport the button says the service is being prepared.
 */
export function VoiceMic({
  onTranscript,
  transport = null,
  disabled = false,
  onPhase,
}: {
  onTranscript: (text: string) => void;
  transport?: VoiceTransport | null;
  disabled?: boolean;
  /** Told each time the mic changes phase (listening, thinking…), for a screen that reacts to it. */
  onPhase?: (phase: MicPhase) => void;
}) {
  const t = useTranslations("voice");
  const [phase, setPhase] = useState<Phase>("idle");
  const [consent, setConsent] = useState(false);
  const holding = useRef(false);

  useEffect(() => {
    setConsent(hasVoiceConsent(sessionStorage));
  }, []);

  useEffect(() => {
    onPhase?.(phase);
  }, [phase, onPhase]);

  useEffect(() => {
    if (phase !== "not_wired" && phase !== "empty") return;
    const timer = setTimeout(() => setPhase("idle"), 4500);
    return () => clearTimeout(timer);
  }, [phase]);

  function accept() {
    grantVoiceConsent(sessionStorage);
    setConsent(true);
    setPhase("idle");
  }

  async function press() {
    if (disabled || holding.current) return;
    if (!consent) {
      setPhase("consent");
      return;
    }
    holding.current = true;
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
    if (said && said.trim()) {
      onTranscript(said.trim());
      setPhase("idle");
    } else setPhase("empty");
  }

  const label = phase === "listening" ? t("listening") : t("holdQuestion");

  return (
    <span className="vmic">
      <button
        type="button"
        className={`vmic-btn phase-${phase}`}
        onPointerDown={press}
        onPointerUp={release}
        onPointerLeave={release}
        onKeyDown={(e) => (e.key === " " || e.key === "Enter") && !e.repeat && (e.preventDefault(), press())}
        onKeyUp={(e) => (e.key === " " || e.key === "Enter") && release()}
        disabled={disabled}
        aria-label={label}
        title={label}
        aria-pressed={phase === "listening"}
      >
        <ConsoleIcon name="mic" size={20} />
        {phase === "listening" && (
          <span className="vmic-bars" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
        )}
      </button>

      {phase === "consent" && (
        <span className="vmic-pop" role="dialog" aria-label={t("consentTitle")}>
          <strong>{t("consentTitle")}</strong>
          <span>{t("consentBody")}</span>
          <span className="vmic-pop-actions">
            <button type="button" className="vmic-accept" onClick={accept}>
              {t("consentAccept")}
            </button>
            <button type="button" className="vmic-cancel" onClick={() => setPhase("idle")}>
              {t("close")}
            </button>
          </span>
        </span>
      )}

      {(phase === "not_wired" || phase === "empty" || phase === "thinking") && (
        <span className="vmic-pop vmic-note" role="status">
          {phase === "not_wired" ? t("notWiredQuestion") : phase === "empty" ? t("emptyTurn") : t("thinking")}
        </span>
      )}
    </span>
  );
}
