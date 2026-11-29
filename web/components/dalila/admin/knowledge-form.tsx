"use client";

import { useActionState, useId, useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";
import { saveKnowledgeEdit } from "@/app/[locale]/(dalila)/dalila/admin/actions";
import { INITIAL } from "@/lib/dalila-admin";
import { ANSWER_MAX, KEYWORDS_MAX, QUESTION_MAX, parseKeywords, remaining } from "@/lib/dalila-admin";

/** Plain form: no model writes or suggests the text. The API refuses personal data and says why. */
export function KnowledgeForm(): ReactNode {
  const t = useTranslations("dalilaAdmin");
  const [state, action, pending] = useActionState(saveKnowledgeEdit, INITIAL);
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState("");
  const [keywords, setKeywords] = useState("");
  const ids = { entry: useId(), q: useId(), a: useId(), k: useId() };
  return (
    <form action={action} className="admin-form" aria-busy={pending}>
      <label htmlFor={ids.entry}>{t("knowledge.entryId")}</label>
      <input id={ids.entry} name="entry_id" inputMode="numeric" pattern="[0-9]+" required />
      <label htmlFor={ids.q}>{t("knowledge.question")}</label>
      <textarea id={ids.q} name="question" rows={2} required value={question} onChange={(e) => setQuestion(e.target.value)} />
      <small>{t("knowledge.remaining", { count: remaining(question, QUESTION_MAX) })}</small>
      <label htmlFor={ids.a}>{t("knowledge.answer")}</label>
      <textarea id={ids.a} name="answer" rows={5} required value={answer} onChange={(e) => setAnswer(e.target.value)} />
      <small>{t("knowledge.remaining", { count: remaining(answer, ANSWER_MAX) })}</small>
      <label htmlFor={ids.k}>{t("knowledge.keywords")}</label>
      <textarea id={ids.k} name="keywords" rows={2} value={keywords} onChange={(e) => setKeywords(e.target.value)} />
      <small>{t("knowledge.keywordsHint", { max: KEYWORDS_MAX, count: parseKeywords(keywords).length })}</small>
      <p className="admin-note">{t("knowledge.noSend")}</p>
      {state.error && <p role="alert" data-testid="knowledge-error">{t(`errors.${state.error}`)}</p>}
      {state.done && <p role="status">{t("knowledge.saved")}</p>}
      <button type="submit" disabled={pending}>{t("knowledge.save")}</button>
    </form>
  );
}
