"use client";

import { useActionState, useEffect, useId, useMemo, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ChoiceButtons } from "@/components/dalila/choice-buttons";
import { RankedLots } from "@/components/dalila/ranked-lots";
import { resumeKept } from "@/components/dalila/resume";
import { TagChips } from "@/components/dalila/tag-chip";
import "@/components/dalila/dalila-conversation.css";
import { VoiceMic } from "@/components/voice-mic";
import type { AppLocale } from "@/i18n/routing";
import {
  applyReply,
  conversationLanguage,
  deviceId,
  INITIAL,
  keptConversation,
  rememberConversation,
  TEXT_MAX,
  type ConversationState,
  type RankedLot,
  type Reply,
  INITIAL_TURN,
} from "@/lib/dalila-conversation";
import { converse, converseSpoken, resume } from "@/app/[locale]/(dalila)/dalila/actions";
import { createVoiceTransport, VISITOR_VOICE_ROUTE } from "@/lib/voice-transport";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * The guided conversation: buttons and one typed surface. Every figure, label and tag comes from the
 * API; the screen shows the reply text as written and draws the cards from `ranked`.
 */
export function Conversation({
  locale,
  initialReply = null,
  onRankedChange,
}: {
  locale: AppLocale;
  /** Only a test sets it; the page leaves it out. */
  initialReply?: Reply | null;
  /** Called with the ranked lots of the current reply (empty without one), as the reply changes. */
  onRankedChange?: (ranked: RankedLot[]) => void;
}) {
  const t = useTranslations("dalila.conversation") as unknown as Translate;
  const [turn, action, pending] = useActionState(converse, INITIAL_TURN);
  const state = turn !== null && typeof turn === "object" ? turn : INITIAL_TURN;
  const [screen, setScreen] = useState<ConversationState>({ ...INITIAL, reply: initialReply });
  const [device, setDevice] = useState("");
  const [resuming, setResuming] = useState(false);
  const areaId = useId();
  const freeTextId = useId();
  const [heard, setHeard] = useState("");
  const [spokenError, setSpokenError] = useState<"invalid" | "unavailable" | null>(null);
  const [speaking, setSpeaking] = useState(false);
  const deviceRef = useRef("");
  deviceRef.current = device;
  // Dalila by voice (#34): the clip goes to the platform with the device id; the words come back first
  const transport = useMemo(
    () =>
      typeof window === "undefined"
        ? null
        : createVoiceTransport(fetch, { route: VISITOR_VOICE_ROUTE, headers: () => ({ "x-device-id": deviceRef.current }) }),
    [],
  );

  useEffect(() => {
    const storage = window.localStorage;
    const known = deviceId(storage);
    setDevice(known);
    if (keptConversation(storage) === null) return;
    // one attempt per mount: a store failure gives a new id, never a retry loop
    let alive = true;
    setResuming(true);
    resumeKept({
      storage,
      deviceId: known,
      language: conversationLanguage(locale),
      action: (form) => resume(INITIAL_TURN, form),
    })
      .then((fresh) => {
        if (alive && fresh !== null) setScreen((current) => applyReply(current, fresh));
      })
      .catch(() => undefined)
      .finally(() => {
        if (alive) setResuming(false);
      });
    return () => {
      alive = false;
    };
  }, [locale]);

  useEffect(() => {
    if (state.reply === null) return;
    const reply = state.reply;
    setScreen((current) => {
      const next = applyReply(current, reply);
      rememberConversation(window.localStorage, next.conversationId);
      return next;
    });
  }, [state.reply]);

  useEffect(() => {
    onRankedChange?.(screen.reply?.ranked ?? []);
  }, [screen.reply, onRankedChange]);

  const reply = screen.reply;
  const language = conversationLanguage(locale);

  async function onSpoken(said: string) {
    setHeard(said);
    setSpokenError(null);
    setSpeaking(true);
    try {
      const result = await converseSpoken({
        deviceId: device,
        conversationId: screen.conversationId,
        language,
        transcript: said,
      });
      if (result.spoken === null) {
        setSpokenError(result.error);
        return;
      }
      const spoken = result.spoken;
      setScreen((current) => {
        const next = applyReply(current, spoken.reply);
        rememberConversation(window.localStorage, next.conversationId);
        return next;
      });
      if (spoken.audio_b64 && spoken.audio_mime) {
        void new Audio(`data:${spoken.audio_mime};base64,${spoken.audio_b64}`).play().catch(() => undefined);
      }
    } catch {
      setSpokenError("unavailable");
    } finally {
      setSpeaking(false);
    }
  }

  return (
    <div className="assistant dalila-conversation" aria-busy={pending}>
      <form action={action} className="panel">
        <input type="hidden" name="device_id" value={device} />
        <input type="hidden" name="conversation_id" value={screen.conversationId ?? ""} />
        <input type="hidden" name="language" value={language} />
        {reply === null ? (
          resuming ? (
            <p className="reply-text" role="status">
              {t("resuming")}
            </p>
          ) : (
            <button type="submit" name="choice" value="flow:restart" className="ack-submit" disabled={!device}>
              {t("start")}
            </button>
          )
        ) : (
          <>
            <p className="reply-text" data-model-written={reply.model_written}>
              {reply.text}
            </p>
            <p className="reply-caption">{reply.model_written ? t("modelWritten") : t("codeWritten")}</p>
            <TagChips tags={reply.tags} t={t} />
            {Number.isInteger(reply.requested_area) && (reply.requested_area as number) > 0 && (
              <p className="dalila-requested-area" data-testid="dalila-requested-area">
                {t("requestedArea", { area: String(reply.requested_area) })}
              </p>
            )}
            <RankedLots ranked={reply.ranked} candidates={reply.candidates} outcome={reply.outcome} t={t} locale={locale} />
            {reply.step === "area" && (
              <p className="field">
                <label htmlFor={areaId}>{t("areaLabel")}</label>
                <input id={areaId} name="text" placeholder={t("areaPlaceholder")} maxLength={TEXT_MAX} defaultValue={state.text} />
                <span className="field-note">{t("areaNote")}</span>
                <button type="submit" className="ack-submit" disabled={pending}>
                  {t("send")}
                </button>
              </p>
            )}
            {(reply.step === "governorate" || reply.step === "zone") && (
              <p className="field" data-testid="dalila-free-text">
                <label htmlFor={freeTextId}>{t("freeTextLabel")}</label>
                <input id={freeTextId} name="text" placeholder={t("freeTextPlaceholder")} maxLength={TEXT_MAX} defaultValue={state.text} />
                <span className="field-note">{t("freeTextNote")}</span>
                <button type="submit" className="ack-submit" disabled={pending}>
                  {t("send")}
                </button>
              </p>
            )}
            <ChoiceButtons choices={reply.choices} language={language} t={t} disabled={pending} />
          </>
        )}
        <p className="dalila-voice">
          <VoiceMic transport={transport} onTranscript={onSpoken} disabled={!device || pending || speaking} />
          {heard && (
            <span className="reply-caption" role="status">
              {t("voiceHeard", { text: heard })}
            </span>
          )}
        </p>
        {spokenError !== null && (
          <p className="ack-error" role="alert">
            {t(`errors.${spokenError}`)}
          </p>
        )}
        {state.error != null && (
          <p className="ack-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
      </form>
      <p className="dashboard-foot">{t("humansDecide")}</p>
    </div>
  );
}
