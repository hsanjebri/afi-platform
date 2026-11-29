"use client";

import { useActionState, useId } from "react";
import { useTranslations } from "next-intl";

import type { AppLocale } from "@/i18n/routing";
import { ASK_MAX } from "@/lib/rassed-ask";

import { askData, type AskDataState } from "./ask-data-actions";
import { AskDataAnswer } from "./ask-data-answer";

const INITIAL: AskDataState = { answer: null, error: null };

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The ask-the-data box: one question, one answer computed by the platform. The question is not kept. */
export function AskDataForm({ locale, initial = INITIAL }: { locale: AppLocale; initial?: AskDataState }) {
  const t = useTranslations() as unknown as Translate;
  const [state, action, pending] = useActionState<AskDataState, FormData>(askData, initial);
  const id = useId();
  return (
    <section className="panel ask-data" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{t("askData.title")}</h2>
      <p>{t("askData.lede")}</p>
      <form action={action} aria-busy={pending}>
        <label htmlFor={`${id}-q`}>{t("askData.label")}</label>
        <textarea id={`${id}-q`} name="question" rows={2} maxLength={ASK_MAX} placeholder={t("askData.placeholder")} />
        <p className="muted">{t("askData.example")}</p>
        <button type="submit" disabled={pending}>
          {pending ? t("askData.pending") : t("askData.submit")}
        </button>
      </form>
      {state.error && (
        <p className="ack-error" role="alert">
          {t(`askData.errors.${state.error}`)}
        </p>
      )}
      {state.answer && <AskDataAnswer answer={state.answer} locale={locale} t={t} />}
    </section>
  );
}
