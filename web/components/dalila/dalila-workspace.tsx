"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { DalilaAssistantChat, type DalilaAssistantLabels } from "@/components/dalila/assistant-chat";
import { Conversation } from "@/components/dalila/conversation";
import { DalilaMap, type DalilaMapProps } from "@/components/dalila/dalila-map";
import type { AppLocale } from "@/i18n/routing";
import type { RankedLot, Reply } from "@/lib/dalila-conversation";

/**
 * The conversation and the zone map side by side: the map draws the ranked lots the conversation
 * reports, in the order it gave them. The free-text assistant is the default; a switch gives the guided flow.
 */
export function DalilaWorkspace({
  locale,
  zones,
  basemap,
  initialReply = null,
  initialMode = "assistant",
  initialZoneLots,
  loadLots,
  loadMapLib,
}: Pick<DalilaMapProps, "zones" | "basemap" | "initialZoneLots" | "loadLots" | "loadMapLib"> & {
  locale: AppLocale;
  /** Only a test sets it; the page leaves it out. */
  initialReply?: Reply | null;
  /** Only a test sets it; the page leaves it out. */
  initialMode?: "assistant" | "guided";
}) {
  const t = useTranslations("dalila.assistant");
  const [mode, setMode] = useState<"assistant" | "guided">(initialMode);
  const labels: DalilaAssistantLabels = {
    title: t("title"),
    placeholder: t("placeholder"),
    send: t("send"),
    newConversation: t("newConversation"),
    counter: t("counter"),
    input: t("input"),
    you: t("you"),
    assistant: t("assistant"),
    thinking: t("thinking"),
    welcome: t("welcome"),
    suggestions: [t("suggestion1"), t("suggestion2"), t("suggestion3")],
    caption: { model: t("caption.model"), code: t("caption.code") },
    ranked: {
      rank: t("ranked.rank"),
      lot: t("ranked.lot"),
      zone: t("ranked.zone"),
      area: t("ranked.area"),
      score: t("ranked.score"),
    },
    citations: {
      title: t("citations.title"),
      page: t("citations.page"),
      label: {
        legal: t("citations.label.legal"),
        contractual: t("citations.label.contractual"),
        internal: t("citations.label.internal"),
        recommendation: t("citations.label.recommendation"),
      },
    },
    study: t("study"),
    heard: t("heard"),
    humansDecide: t("humansDecide"),
    choices: t("choices"),
    simulated: t("simulated"),
    errors: {
      invalid: t("errors.invalid"),
      unavailable: t("errors.unavailable"),
      rate_limited: t("errors.rate_limited"),
      consent: t("errors.consent"),
      voice: t("errors.voice"),
    },
  };
  const [ranked, setRanked] = useState<RankedLot[]>(initialReply?.ranked ?? []);

  return (
    <div className="dalila-workspace">
      <div className="dalila-workspace-chat">
        <div className="dalila-workspace-modes" role="group" aria-label={t("modeLabel")}>
          {(["assistant", "guided"] as const).map((m) => (
            <button
              key={m}
              type="button"
              className="button"
              aria-pressed={mode === m}
              onClick={() => setMode(m)}
            >
              {t(m === "assistant" ? "modeAssistant" : "modeGuided")}
            </button>
          ))}
        </div>
        {mode === "assistant" ? (
          <DalilaAssistantChat locale={locale} labels={labels} onRankedChange={setRanked} />
        ) : (
          <Conversation locale={locale} initialReply={initialReply} onRankedChange={setRanked} />
        )}
      </div>
      <div className="dalila-workspace-map">
        <DalilaMap
          locale={locale}
          zones={zones}
          ranked={ranked}
          basemap={basemap}
          initialZoneLots={initialZoneLots}
          loadLots={loadLots}
          loadMapLib={loadMapLib}
        />
      </div>
    </div>
  );
}
