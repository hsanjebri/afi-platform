"use client";

import { useActionState, useId, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon } from "@/components/console-icons";
import { basisKey, flagKey, labelKey, QUESTION_MAX, type Flag, type Label } from "@/lib/assistant";
import { ask, type AskState } from "./actions";

const INITIAL: AskState = { answer: null, error: null, question: "", conversationId: null };

/** Example questions: clicking one fills the form; nothing is sent until the person presses the button. */
const SUGGESTIONS: ReadonlyArray<{ key: string; tender?: number }> = [
  { key: "suggestion1", tender: 12 },
  { key: "suggestion2" },
  { key: "suggestion3", tender: 11 },
  { key: "suggestion4" },
];

const LEGEND: ReadonlyArray<{ label: Label; key: string }> = [
  { label: "legal", key: "legendLegal" },
  { label: "contractual", key: "legendContractual" },
  { label: "internal", key: "legendInternal" },
  { label: "recommendation", key: "legendRecommendation" },
];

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

/**
 * The legal assistant as a conversation: the question, then the code-written answer (facts with their
 * label, sources, conflicts, notes), then the composer. Fact text is shown exactly as the API wrote it.
 */
export function AskForm({ locale }: { locale: string }) {
  const t = useTranslations("assistant");
  const [state, action, pending] = useActionState<AskState, FormData>(ask, INITIAL);
  const [count, setCount] = useState(0);
  const questionRef = useRef<HTMLTextAreaElement>(null);
  const tenderRef = useRef<HTMLInputElement>(null);
  const questionId = useId();
  const hintId = useId();
  const tenderId = useId();
  const lotId = useId();
  const answer = state.answer;
  const asked = state.question.trim() !== "" && (answer !== null || state.error !== null);

  const suggest = (text: string, tender?: number) => {
    if (questionRef.current) {
      questionRef.current.value = text;
      setCount([...text].length);
      questionRef.current.focus();
    }
    if (tenderRef.current) tenderRef.current.value = tender ? String(tender) : "";
  };

  const avatar = (
    <span className="assistant-avatar" aria-hidden="true">
      <ConsoleIcon name="legal" size={18} />
    </span>
  );

  return (
    <div className="assistant legal-layout">
      <div className="legal-main">
        <div className="legal-thread" aria-live="polite">
          {!asked && !pending && (
            <section className="panel legal-welcome">
              <span className="legal-welcome-icon" aria-hidden="true">
                <ConsoleIcon name="legal" size={30} />
              </span>
              <h2>{t("welcomeTitle")}</h2>
              <p>{t("welcomeBody")}</p>
            </section>
          )}

          {asked && !pending && (
            <div className="bubble-row bubble-you">
              <div className="bubble">
                <span className="bubble-who">{t("you")}</span>
                <p>{state.question}</p>
              </div>
            </div>
          )}

          {pending && (
            <div className="bubble-row bubble-assistant">
              {avatar}
              <div className="panel answer-card answer-pending" role="status">
                <span className="typing" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
                {t("pending")}
              </div>
            </div>
          )}

          {!pending && answer && answer.outcome === "needs_input" && answer.prompt && (
            <div className="bubble-row bubble-assistant">
              {avatar}
              <section className="panel answer-card" role="status">
                <p className="answer-prompt">{answer.prompt}</p>
              </section>
            </div>
          )}

          {!pending && answer && answer.outcome === "answered" && (
            <div className="bubble-row bubble-assistant">
              {avatar}
              <div className="answer-stack">
                <section className="panel answer-card" aria-labelledby={`${questionId}-facts`}>
                  <header className="answer-head">
                    <span className="bubble-who">{t("assistantName")}</span>
                    <h2 id={`${questionId}-facts`}>{t("facts")}</h2>
                  </header>
                  <ul className="fact-list">
                    {answer.sentences.map((s, i) => (
                      <li key={i} className={`fact fact-${s.label}`}>
                        <span className="fact-text">{s.text}</span>
                        <Badges label={s.label} flags={s.flags} />
                      </li>
                    ))}
                  </ul>
                </section>

                {answer.citations.length > 0 && (
                  <section className="panel answer-card" aria-labelledby={`${questionId}-sources`}>
                    <h2 id={`${questionId}-sources`} className="answer-section-title">
                      {t("sources")}
                    </h2>
                    <ul className="citation-list">
                      {answer.citations.map((c, i) => (
                        <li key={i} className="citation">
                          <div className="citation-head">
                            <span className="citation-article" dir="ltr">
                              {t("article")} {c.article}
                            </span>
                            <span className="citation-title">
                              {c.title && <strong>{c.title}</strong>}
                              {c.version && (
                                <span dir="ltr">
                                  {t("version")} {c.version}
                                </span>
                              )}
                            </span>
                          </div>
                          <div className="citation-badges">
                            <span className="entry-flag">{t(basisKey(c.version_basis))}</span>
                            <span className="entry-flag">{t(`ruleStatus.${c.rule_status}`)}</span>
                            {c.fictitious && <span className="entry-flag">{t(flagKey("fictitious"))}</span>}
                            {c.effective_date && (
                              <span className="citation-date">
                                {t("effective")} <time dateTime={c.effective_date} dir="ltr">{c.effective_date}</time>
                              </span>
                            )}
                          </div>
                          {c.excerpt && <blockquote lang={c.language}>{c.excerpt}</blockquote>}
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                {answer.conflicts.length > 0 && (
                  <section className="panel answer-card answer-conflicts" aria-labelledby={`${questionId}-conflicts`}>
                    <h2 id={`${questionId}-conflicts`} className="answer-section-title">
                      <ConsoleIcon name="warning" size={18} />
                      {t("conflicts")}
                    </h2>
                    <ul>
                      {answer.conflicts.map((c, i) => (
                        <li key={i}>{c.caption}</li>
                      ))}
                    </ul>
                  </section>
                )}

                {answer.notes.length > 0 && (
                  <section className="panel answer-card" aria-labelledby={`${questionId}-notes`}>
                    <h2 id={`${questionId}-notes`} className="answer-section-title">
                      {t("notes")}
                    </h2>
                    <ul className="fact-list">
                      {answer.notes.map((n) => (
                        <li key={n.id} className={`fact fact-${n.label}`}>
                          <span className="fact-text">{n.text}</span>
                          <Badges label={n.label} flags={[]} />
                        </li>
                      ))}
                    </ul>
                  </section>
                )}

                <div className="answer-meta">
                  {answer.fictitious_corpus && <p role="note">{t("fictitious")}</p>}
                  {answer.notes.length === 0 && answer.notes_status === "unavailable" && (
                    <p role="status">{t("notesUnavailable")}</p>
                  )}
                  {answer.remarks.length > 0 && (
                    <ul>
                      {answer.remarks.map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  )}
                  <p className="answer-humans">
                    <ConsoleIcon name="ok" size={16} />
                    {t("humansDecide")}
                  </p>
                </div>
              </div>
            </div>
          )}
        </div>

        <form action={action} className="panel legal-composer" aria-busy={pending}>
          <input type="hidden" name="locale" value={locale} />
          {state.conversationId && <input type="hidden" name="conversation_id" value={state.conversationId} />}
          <label htmlFor={questionId} className="composer-label">
            {state.conversationId ? t("composer") : t("question")}
          </label>
          <div className="composer-box">
            <textarea
              ref={questionRef}
              id={questionId}
              name="question"
              rows={3}
              maxLength={QUESTION_MAX}
              defaultValue={state.question}
              aria-describedby={hintId}
              onChange={(e) => setCount([...e.target.value].length)}
            />
            <span className="composer-count" aria-hidden="true">
              {count} / {QUESTION_MAX}
            </span>
          </div>
          <p id={hintId} className="composer-hint">
            {t("questionHint")}{" "}
            <span className="visually-hidden">{t("questionCount", { count, max: QUESTION_MAX })}</span>
          </p>
          <div className="composer-row">
            <label htmlFor={tenderId} className="composer-field">
              <span>{t("tender")}</span>
              <input ref={tenderRef} id={tenderId} name="tender" inputMode="numeric" pattern="[0-9]*" dir="ltr" />
            </label>
            <label htmlFor={lotId} className="composer-field">
              <span>{t("lot")}</span>
              <input id={lotId} name="lot" inputMode="numeric" pattern="[0-9]*" dir="ltr" />
            </label>
            <div className="composer-actions">
              {state.conversationId && (
                <button type="submit" name="intent" value="new" className="ack-submit" disabled={pending} formNoValidate>
                  {t("conversation.new")}
                </button>
              )}
              <button type="submit" className="ack-submit composer-send" disabled={pending}>
                {t("submit")}
              </button>
            </div>
          </div>
          {state.error && (
            <p className="ack-error" role="alert">
              {t(`errors.${state.error}`)}
            </p>
          )}
          {state.conversationId && (
            <p role="status" className="composer-status">
              {t("conversation.active")}
            </p>
          )}
        </form>
      </div>

      <aside className="legal-side">
        <section className="panel">
          <h2 className="side-title">{t("suggestionsTitle")}</h2>
          <ul className="suggestion-list">
            {SUGGESTIONS.map((s) => (
              <li key={s.key}>
                <button type="button" className="suggestion" onClick={() => suggest(t(s.key), s.tender)}>
                  <span>{t(s.key)}</span>
                  {s.tender && <span className="suggestion-tender">{t("forTender", { n: s.tender })}</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
        <section className="panel">
          <h2 className="side-title">{t("legendTitle")}</h2>
          <ul className="legend-list">
            {LEGEND.map((l) => (
              <li key={l.label}>
                <span className={`entry-flag assistant-label-${l.label}`}>{t(labelKey(l.label))}</span>
                <span>{t(l.key)}</span>
              </li>
            ))}
          </ul>
        </section>
      </aside>
    </div>
  );
}
