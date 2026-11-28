"use client";

import { useActionState, useId } from "react";
import { useTranslations } from "next-intl";
import { BriefingReply } from "@/components/rassed/briefing-reply";
import type { AppLocale } from "@/i18n/routing";
import { documentHref, QUESTION_MAX, offersSynthesis, SUGGESTIONS } from "@/lib/briefing";
import { ask, prepareSynthesis, type AskState, type SynthesisState } from "./actions";

const INITIAL_ASK: AskState = { view: null, error: null, question: "" };
const INITIAL_SYNTHESIS: SynthesisState = { draft: null, error: null };

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The question form, the reply and, for the roles that may, the synthesis draft. Reply text is shown as written by the API. */
export function BriefingForm({
  locale,
  canPrepare,
  initialAsk = INITIAL_ASK,
  initialSynthesis = INITIAL_SYNTHESIS,
}: {
  locale: AppLocale;
  canPrepare: boolean;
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
  const showSynthesis = canPrepare && offersSynthesis(view);

  return (
    <div className="assistant">
      <form action={action} className="panel" aria-busy={pending}>
        <input type="hidden" name="locale" value={locale} />
        <h2>{t("suggestionsTitle")}</h2>
        <p>
          {SUGGESTIONS.map((s) => (
            <button key={s.key} type="submit" name="topic" value={s.topic} className="ack-submit" disabled={pending}>
              {t(`suggestions.${s.key}`)}
            </button>
          ))}
        </p>
        <label htmlFor={questionId}>{t("questionLabel")}</label>
        <textarea id={questionId} name="question" rows={4} maxLength={QUESTION_MAX} defaultValue={state.question} />
        {state.error && (
          <p className="ack-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
        <button type="submit" className="ack-submit" disabled={pending}>
          {t("submit")}
        </button>
      </form>

      {view && <BriefingReply view={view} t={t} locale={locale} />}

      {showSynthesis && (
        <form action={synthesisAction} className="panel" aria-busy={preparing}>
          <button type="submit" className="ack-submit" disabled={preparing}>
            {preparing ? t("synthesis.preparing") : t("synthesis.prepare")}
          </button>
          {synthesis.error && (
            <p className="ack-error" role="alert">
              {t(`synthesis.${synthesis.error}`)}
            </p>
          )}
          {synthesis.draft && (
            <div role="status">
              <p>{t("synthesis.ready")}</p>
              <p>
                <strong>{synthesis.draft.title}</strong> <span className="entry-flag">{t("synthesis.label")}</span>
              </p>
              <p>{t("synthesis.notSent")}</p>
              <a href={documentHref(synthesis.draft.id)}>{t("synthesis.download")}</a>
            </div>
          )}
        </form>
      )}
    </div>
  );
}
