"use client";

import { useActionState, useId } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon, type ConsoleIconName } from "@/components/console-icons";
import { BriefingReply } from "@/components/rassed/briefing-reply";
import type { AppLocale } from "@/i18n/routing";
import { documentHref, QUESTION_MAX, offersSynthesis, suggestionsIf } from "@/lib/briefing";
import { ask, prepareSynthesis, type AskState, type SynthesisState } from "./actions";

const INITIAL_ASK: AskState = { view: null, error: null, question: "", asked: null };
const INITIAL_SYNTHESIS: SynthesisState = { draft: null, error: null };

const SUGGESTION_ICON: Record<string, ConsoleIconName> = {
  critical: "expired",
  alerts: "alertActive",
  save: "idea",
  portfolio: "inProgress",
};

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The question form, the reply and, for the roles that may, the synthesis draft. Reply text is shown as written by the API. */
export function BriefingForm({
  locale,
  canPrepare,
  canReadRisk,
  initialAsk = INITIAL_ASK,
  initialSynthesis = INITIAL_SYNTHESIS,
}: {
  locale: AppLocale;
  canPrepare: boolean;
  /** False for the roles outside RISK_READERS: the risk suggestions are left out and a note says why (#162). */
  canReadRisk: boolean;
  /** Starting states, only set by tests; the page leaves them out. */
  initialAsk?: AskState;
  initialSynthesis?: SynthesisState;
}) {
  const t = useTranslations("briefing") as unknown as Translate;
  const [state, action, pending] = useActionState<AskState, FormData>(ask, initialAsk);
  const [synthesis, synthesisAction, preparing] = useActionState<SynthesisState, FormData>(
    prepareSynthesis,
    initialSynthesis,
  );
  const questionId = useId();
  const view = state.view;
  const suggestions = suggestionsIf(canReadRisk);
  const showSynthesis = canPrepare && offersSynthesis(view);

  return (
    <div className="brief-body">
      <form action={action} className="brief-ask" aria-busy={pending}>
        <input type="hidden" name="locale" value={locale} />
        <h3 className="brief-section-title">{t("suggestionsTitle")}</h3>
        <div className="brief-suggestions">
          {suggestions.map((s) => (
            <button key={s.key} type="submit" name="topic" value={s.topic} className="brief-card" disabled={pending}>
              <span className="brief-card-icon" aria-hidden="true">
                <ConsoleIcon name={SUGGESTION_ICON[s.key] ?? "dashboard"} size={22} />
              </span>
              <span className="brief-card-text">{t(`suggestions.${s.key}`)}</span>
              <span className="brief-card-hint">{t(`hints.${s.key}`)}</span>
            </button>
          ))}
        </div>
        {!canReadRisk && <p className="muted">{t("riskReserved")}</p>}

        <div className="brief-composer panel">
          <label htmlFor={questionId} className="brief-composer-label">
            {t("askTitle")}
          </label>
          <div className="brief-composer-row">
            <textarea
              id={questionId}
              name="question"
              rows={1}
              maxLength={QUESTION_MAX}
              defaultValue={state.question}
              placeholder={t("placeholder")}
              aria-label={t("questionLabel")}
              onKeyDown={(event) => {
                // Enter sends, Shift + Enter goes to the line, like the legal assistant composer.
                if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
                event.preventDefault();
                if (!pending) event.currentTarget.form?.requestSubmit();
              }}
            />
            <button type="submit" className="ack-submit brief-send" disabled={pending}>
              <ConsoleIcon name="send" size={18} />
              <span>{t("submit")}</span>
            </button>
          </div>
          {state.error && (
            <p className="ack-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
        </div>
      </form>

      {pending && (
        <div className="panel brief-thinking" role="status">
          <span className="thinking-dots" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
        </div>
      )}

      {view && !pending && (
        <section className="panel brief-answer-card" aria-label={t("answerTitle")}>
          <h3 className="brief-section-title">
            <ConsoleIcon name="dashboard" size={18} />
            {t("answerTitle")}
          </h3>
          {state.asked && (
            <p className="brief-asked">
              <span className="muted">{t("askedLabel")}</span> <q>{state.asked.kind === "topic" ? t(`suggestions.${state.asked.key}`) : state.asked.text}</q>
            </p>
          )}
          <BriefingReply view={view} t={t} locale={locale} />
        </section>
      )}

      {showSynthesis && (
        <form action={synthesisAction} className="panel brief-synthesis" aria-busy={preparing}>
          <span className="brief-doc-icon" aria-hidden="true">
            <ConsoleIcon name="contract" size={26} />
          </span>
          <div className="brief-synthesis-body">
            <h3>{t("synthesisTitle")}</h3>
            {!synthesis.draft && <p className="muted">{t("synthesisLede")}</p>}
            {synthesis.error && (
              <p className="ack-error" role="alert">
                {t(`synthesis.${synthesis.error}`)}
              </p>
            )}
            {synthesis.draft && (
              <div role="status" className="brief-draft">
                <p className="brief-draft-ready">
                  <ConsoleIcon name="ok" size={16} />
                  {t("synthesis.ready")}
                </p>
                <p className="brief-draft-title">
                  <strong>{synthesis.draft.title}</strong> <span className="entry-flag">{t("synthesis.label")}</span>
                </p>
                <p className="muted">{t("synthesis.notSent")}</p>
                <a href={documentHref(synthesis.draft.id)} className="brief-download">
                  <ConsoleIcon name="contract" size={18} />
                  {t("synthesis.download")}
                </a>
              </div>
            )}
          </div>
          {!synthesis.draft && (
            <button type="submit" className="ack-submit brief-prepare" disabled={preparing}>
              {preparing ? t("synthesis.preparing") : t("synthesis.prepare")}
            </button>
          )}
        </form>
      )}
    </div>
  );
}
