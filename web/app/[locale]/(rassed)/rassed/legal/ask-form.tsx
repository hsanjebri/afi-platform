"use client";

import { useActionState, useId, useState } from "react";
import { useTranslations } from "next-intl";
import { basisKey, flagKey, labelKey, QUESTION_MAX, type Flag, type Label } from "@/lib/assistant";
import { ask, type AskState } from "./actions";

const INITIAL: AskState = { answer: null, error: null, question: "", conversationId: null };

function Badges({ label, flags }: { label: Label; flags: readonly Flag[] }) {
  const t = useTranslations("assistant");
  return (
    <span className="assistant-badges">
      <span className={`entry-flag assistant-label-${label}`}>{t(labelKey(label))}</span>
      {flags.map((f) => (
        <span key={f} className="entry-flag">
          {t(flagKey(f))}
        </span>
      ))}
    </span>
  );
}

/** The question form and the answer. Fact text is shown exactly as the API wrote it. */
export function AskForm({ locale }: { locale: string }) {
  const t = useTranslations("assistant");
  const [state, action, pending] = useActionState<AskState, FormData>(ask, INITIAL);
  const [count, setCount] = useState(0);
  const questionId = useId();
  const hintId = useId();
  const tenderId = useId();
  const lotId = useId();
  const answer = state.answer;

  return (
    <div className="assistant">
      <form action={action} className="panel" aria-busy={pending}>
        <input type="hidden" name="locale" value={locale} />
        {state.conversationId && <input type="hidden" name="conversation_id" value={state.conversationId} />}
        <label htmlFor={questionId}>{t("question")}</label>
        <textarea
          id={questionId}
          name="question"
          rows={4}
          maxLength={QUESTION_MAX}
          defaultValue={state.question}
          aria-describedby={hintId}
          onChange={(e) => setCount([...e.target.value].length)}
        />
        <p id={hintId}>
          {t("questionHint")} <span>{t("questionCount", { count, max: QUESTION_MAX })}</span>
        </p>
        <label htmlFor={tenderId}>{t("tender")}</label>
        <input id={tenderId} name="tender" inputMode="numeric" pattern="[0-9]*" dir="ltr" />
        <label htmlFor={lotId}>{t("lot")}</label>
        <input id={lotId} name="lot" inputMode="numeric" pattern="[0-9]*" dir="ltr" />
        {state.error && (
          <p className="ack-error" role="alert">
            {t(`errors.${state.error}`)}
          </p>
        )}
        <button type="submit" className="ack-submit" disabled={pending}>
          {t("submit")}
        </button>
        {state.conversationId && (
          <>
            <button type="submit" name="intent" value="new" className="ack-submit" disabled={pending} formNoValidate>
              {t("conversation.new")}
            </button>
            <p role="status">{t("conversation.active")}</p>
          </>
        )}
      </form>

      {answer && answer.outcome === "needs_input" && answer.prompt && (
        <section className="panel" role="status">
          <p>{answer.prompt}</p>
        </section>
      )}

      {answer && answer.outcome === "answered" && (
        <>
          <section className="panel" aria-labelledby={`${questionId}-facts`}>
            <h2 id={`${questionId}-facts`}>{t("facts")}</h2>
            <ul>
              {answer.sentences.map((s, i) => (
                <li key={i}>
                  <span>{s.text}</span> <Badges label={s.label} flags={s.flags} />
                </li>
              ))}
            </ul>
          </section>

          {answer.citations.length > 0 && (
            <section className="panel" aria-labelledby={`${questionId}-sources`}>
              <h2 id={`${questionId}-sources`}>{t("sources")}</h2>
              <ul>
                {answer.citations.map((c, i) => (
                  <li key={i}>
                    {c.title && <strong>{c.title} </strong>}
                    <span dir="ltr">
                      {t("article")} {c.article}
                      {c.version && <>, {t("version")} {c.version}</>}
                    </span>{" "}
                    <span className="entry-flag">{t(basisKey(c.version_basis))}</span>{" "}
                    <span className="entry-flag">{t(`ruleStatus.${c.rule_status}`)}</span>
                    {c.fictitious && <span className="entry-flag">{t(flagKey("fictitious"))}</span>}
                    {c.effective_date && (
                      <span>
                        {" "}
                        {t("effective")} <time dateTime={c.effective_date} dir="ltr">{c.effective_date}</time>
                      </span>
                    )}
                    {c.excerpt && <blockquote lang={c.language}>{c.excerpt}</blockquote>}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {answer.conflicts.length > 0 && (
            <section className="panel" aria-labelledby={`${questionId}-conflicts`}>
              <h2 id={`${questionId}-conflicts`}>{t("conflicts")}</h2>
              <ul>
                {answer.conflicts.map((c, i) => (
                  <li key={i}>
                    {c.caption}
                  </li>
                ))}
              </ul>
            </section>
          )}

          {answer.fictitious_corpus && (
            <p className="dashboard-foot" role="note">
              {t("fictitious")}
            </p>
          )}

          {answer.notes.length > 0 ? (
            <section className="panel" aria-labelledby={`${questionId}-notes`}>
              <h2 id={`${questionId}-notes`}>{t("notes")}</h2>
              <ul>
                {answer.notes.map((n) => (
                  <li key={n.id}>
                    <span>{n.text}</span> <Badges label={n.label} flags={[]} />
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            answer.notes_status === "unavailable" && (
              <p className="dashboard-foot" role="status">
                {t("notesUnavailable")}
              </p>
            )
          )}

          {answer.remarks.length > 0 && (
            <ul>
              {answer.remarks.map((r, i) => (
                <li key={i}>{r}</li>
              ))}
            </ul>
          )}
          <p className="dashboard-foot">{t("humansDecide")}</p>
        </>
      )}
    </div>
  );
}
