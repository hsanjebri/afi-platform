"use client";

import { useActionState, useEffect, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { ChoiceButtons } from "@/components/dalila/choice-buttons";
import { RankedLots } from "@/components/dalila/ranked-lots";
import { TagChips } from "@/components/dalila/tag-chip";
import type { AppLocale } from "@/i18n/routing";
import {
  applyReply,
  deviceId,
  INITIAL,
  keptConversation,
  rememberConversation,
  TEXT_MAX,
  type ConversationState,
  type Reply,
} from "@/lib/dalila-conversation";
import { converse, INITIAL_TURN } from "@/app/[locale]/(dalila)/dalila/actions";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/**
 * The guided conversation: buttons and one typed surface. Every figure, label and tag comes from the
 * API; the screen shows the reply text as written and draws the cards from `ranked`.
 */
export function Conversation({
  locale,
  initialReply = null,
}: {
  locale: AppLocale;
  /** Only a test sets it; the page leaves it out. */
  initialReply?: Reply | null;
}) {
  const t = useTranslations("dalila.conversation") as unknown as Translate;
  const [state, action, pending] = useActionState(converse, INITIAL_TURN);
  const [screen, setScreen] = useState<ConversationState>({ ...INITIAL, reply: initialReply });
  const [device, setDevice] = useState("");
  const areaId = useId();

  useEffect(() => {
    setDevice(deviceId(window.localStorage));
    const kept = keptConversation(window.localStorage);
    if (kept !== null) setScreen((current) => ({ ...current, conversationId: kept }));
  }, []);

  useEffect(() => {
    if (state.reply === null) return;
    const reply = state.reply;
    setScreen((current) => {
      const next = applyReply(current, reply);
      rememberConversation(window.localStorage, next.conversationId);
      return next;
    });
  }, [state.reply]);

  const reply = screen.reply;
  const language = locale === "ar" ? "ar" : "fr";

  return (
    <div className="assistant dalila-conversation" aria-busy={pending}>
      <form action={action} className="panel">
        <input type="hidden" name="device_id" value={device} />
        <input type="hidden" name="conversation_id" value={screen.conversationId ?? ""} />
        {reply === null ? (
          <button type="submit" name="choice" value="flow:restart" className="ack-submit" disabled={!device}>
            {t("start")}
          </button>
        ) : (
          <>
            <p className="reply-text" data-model-written={reply.model_written}>
              {reply.text}
            </p>
            <p className="reply-caption">{reply.model_written ? t("modelWritten") : t("codeWritten")}</p>
            <TagChips tags={reply.tags} t={t} />
            <RankedLots ranked={reply.ranked} candidates={reply.candidates} t={t} locale={locale} />
            {reply.step === "area" && (
              <p className="field">
                <label htmlFor={areaId}>{t("areaLabel")}</label>
                <input id={areaId} name="text" inputMode="numeric" maxLength={TEXT_MAX} defaultValue={state.text} />
                <span className="field-note">{t("areaNote")}</span>
                <button type="submit" className="ack-submit" disabled={pending}>
                  {t("send")}
                </button>
              </p>
            )}
            <ChoiceButtons choices={reply.choices} language={language} t={t} disabled={pending} />
          </>
        )}
        {state.error !== null && (
          <p className="ack-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
      </form>
      <p className="dashboard-foot">{t("humansDecide")}</p>
    </div>
  );
}
