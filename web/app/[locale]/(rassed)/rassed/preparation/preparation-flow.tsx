"use client";

import { useEffect, useId, useRef, useState, useTransition } from "react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";
import { answerItem, createChecklist, start } from "./actions";
import {
  canSkip,
  dateText,
  docKey,
  flagMessage,
  givenItems,
  itemKey,
  labelBadge,
  problemKey,
  reasonKey,
  SKIP_WORD,
  stepLabel,
  type Language,
  type Missing,
  type PrepareError,
  type PreparationAnswer,
} from "@/lib/preparation";
import "./preparation-flow.css";

type Props = { locale: Language; initialQuestion: string; canCreate: boolean };

/**
 * The guided preparation. All state lives in React memory: nothing is written to the browser storage, and the server
 * keeps nothing between turns. The only button that stores anything creates a « projet à valider »; no button here
 * launches, publishes, sends or awards anything (BF18).
 */
export function PreparationFlow({ locale, initialQuestion, canCreate }: Props) {
  const t = useTranslations("preparation");
  const a = useTranslations("assistant");
  const [answer, setAnswer] = useState<PreparationAnswer | null>(null);
  const [error, setError] = useState<PrepareError | null>(null);
  const [editing, setEditing] = useState<Missing | null>(null);
  const [draftId, setDraftId] = useState<number | null>(null);
  const [pending, startTransition] = useTransition();
  const field = useRef<HTMLInputElement>(null);
  const id = useId();
  const began = useRef(false);

  const apply = (result: { ok: true; answer: PreparationAnswer } | { ok: false; error: PrepareError }) => {
    if (result.ok) {
      setAnswer(result.answer);
      setError(null);
      setEditing(null);
      setDraftId(null);
    } else {
      setError(result.error);
    }
  };

  const begin = (text: string) => startTransition(async () => apply(await start(text, locale)));

  useEffect(() => {
    // The legal page hands its question over; it is sent once, on arrival, and only when there is one.
    if (initialQuestion && !began.current) {
      began.current = true;
      begin(initialQuestion);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const send = (item: Missing, text: string) => {
    if (!answer) return;
    startTransition(async () => {
      apply(await answerItem(answer.state, item, text));
      if (field.current) field.current.value = "";
    });
  };

  const label = (key: string) => {
    if (key.startsWith("natures.")) return t(key);
    return key === "yes" || key === "no" ? t(`choice.${key}`) : key;
  };

  const prepared = answer?.outcome === "prepared";
  const question = answer?.question ?? null;
  const active: Missing | null = editing ?? question?.missing ?? null;

  return (
    <div className="prep-flow" dir={locale === "ar" ? "rtl" : "ltr"}>
      {answer === null && (
        <form
          className="panel prep-start"
          onSubmit={(e) => {
            e.preventDefault();
            const text = field.current?.value.trim() ?? "";
            if (text) begin(text);
          }}
        >
          <label htmlFor={`${id}-q`}>{t("startLabel")}</label>
          <input id={`${id}-q`} ref={field} defaultValue={initialQuestion} maxLength={2000} placeholder={t("startPlaceholder")} />
          <button type="submit" disabled={pending}>
            {t("start")}
          </button>
        </form>
      )}

      {error && (
        <p className="ack-error" role="alert">
          {t(`errors.${error}`)}
        </p>
      )}

      {answer && (
        <section className="panel prep-given" aria-label={t("given")}>
          <h3>{t("given")}</h3>
          <ul>
            {givenItems(answer.state).map((g) => (
              <li key={g.item}>
                <span>{t(itemKey(g.item))}</span>
                <strong dir="auto">{label(g.value)}</strong>
                <button type="button" className="link-button" disabled={pending} onClick={() => setEditing(g.item)}>
                  {t("correct")}
                </button>
              </li>
            ))}
          </ul>
          {answer.state.skipped && answer.state.skipped.length > 0 && (
            <p role="note">
              {t("skipped", { items: answer.state.skipped.map((i) => t(itemKey(i))).join(", ") })}
            </p>
          )}
        </section>
      )}

      {answer && active && (!prepared || editing) && (
        <form
          className="panel prep-question"
          aria-busy={pending}
          onSubmit={(e) => {
            e.preventDefault();
            const text = field.current?.value.trim() ?? "";
            if (text) send(active, text);
          }}
        >
          {editing ? (
            <label htmlFor={`${id}-a`}>{t("correcting", { item: t(itemKey(editing)) })}</label>
          ) : (
            <>
              {question?.problem_text && (
                <p className="ack-error" role="alert">
                  {question.problem_text}
                  <span className="visually-hidden"> {t(problemKey(question.problem ?? "unreadable"))}</span>
                </p>
              )}
              <label htmlFor={`${id}-a`}>{question?.prompt}</label>
            </>
          )}
          {!editing && question && question.choices.length > 0 && (
            <div className="prep-choices" role="group" aria-label={question.prompt}>
              {question.choices.map((c) => (
                <button key={c.value} type="button" disabled={pending} onClick={() => send(question.missing, c.value)}>
                  {c.label}
                </button>
              ))}
            </div>
          )}
          <input id={`${id}-a`} ref={field} maxLength={300} dir="auto" autoComplete="off" />
          <div className="prep-actions">
            <button type="submit" disabled={pending}>
              {t("send")}
            </button>
            {!editing && canSkip(active) && (
              <button type="button" disabled={pending} onClick={() => send(active, SKIP_WORD[locale])}>
                {t("skip")}
              </button>
            )}
            {editing && (
              <button type="button" onClick={() => setEditing(null)}>
                {t("cancel")}
              </button>
            )}
          </div>
        </form>
      )}

      {answer && prepared && (
        <>
          <section className="panel" aria-labelledby={`${id}-facts`}>
            <h3 id={`${id}-facts`}>{t("facts")}</h3>
            <ul className="fact-list">
              {answer.sentences.map((s, i) => (
                <li key={i} className={`fact fact-${s.label}`}>
                  <span className="fact-text">{s.text}</span>
                  <span className="assistant-badges">
                    <span className={`entry-flag assistant-label-${s.label}`}>{a(labelBadge(s.label))}</span>
                    {s.flags.map((f) => (
                      <span key={f} className="entry-flag">
                        {a(`flags.${f}`)}
                      </span>
                    ))}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section className="panel" aria-labelledby={`${id}-steps`}>
            <h3 id={`${id}-steps`}>{t("stepsTitle")}</h3>
            <ol className="prep-steps">
              {answer.steps.map((s) => {
                const date = dateText(s.due);
                return (
                  <li key={s.step}>
                    <span className="prep-step-name">{t(stepLabel(s.step))}</span>
                    <span className="prep-step-due" dir="ltr">
                      {date ?? `${t("toConfirm")}${s.reason_if_none ? ` (${t(reasonKey(s.reason_if_none))})` : ""}`}
                    </span>
                    <span className="assistant-badges">
                      <span className={`entry-flag assistant-label-${s.label}`}>{a(labelBadge(s.label))}</span>
                      {s.flags.map((f) => {
                        const key = flagMessage(f);
                        return key ? (
                          <span key={f} className="entry-flag">
                            {t(key)}
                          </span>
                        ) : null;
                      })}
                    </span>
                  </li>
                );
              })}
            </ol>
          </section>

          <section className="panel" aria-labelledby={`${id}-docs`}>
            <h3 id={`${id}-docs`}>{t("docsTitle")}</h3>
            <ul className="fact-list">
              {answer.documents.map((d) => (
                <li key={d.doc} className={`fact fact-${d.label}`}>
                  <span className="fact-text">{d.title || t(docKey(d.doc))}</span>
                  <span className="assistant-badges">
                    <span className={`entry-flag assistant-label-${d.label}`}>{a(labelBadge(d.label))}</span>
                    {d.flags.map((f) => {
                      const key = flagMessage(f);
                      return key ? (
                        <span key={f} className="entry-flag">
                          {t(key)}
                        </span>
                      ) : null;
                    })}
                  </span>
                </li>
              ))}
            </ul>
          </section>

          <section className="panel prep-checklist">
            {draftId !== null ? (
              <p role="status">
                {t("checklistCreated")} <Link href="/rassed/projets">{t("openDrafts")}</Link>
              </p>
            ) : canCreate ? (
              <>
                <p>{t("checklistHint")}</p>
                <button
                  type="button"
                  disabled={pending}
                  onClick={() =>
                    startTransition(async () => {
                      const result = await createChecklist(answer.state);
                      if (result.ok) {
                        setDraftId(result.draftId);
                        setError(null);
                      } else {
                        setError(result.error);
                      }
                    })
                  }
                >
                  {t("createChecklist")}
                </button>
              </>
            ) : (
              <p role="note">{t("checklistNotAllowed")}</p>
            )}
          </section>
        </>
      )}

      {answer && (
        <p className="prep-foot">
          <button type="button" className="link-button" onClick={() => { setAnswer(null); setError(null); setEditing(null); }}>
            {t("restart")}
          </button>
          <span>{t("humansDecide")}</span>
        </p>
      )}
    </div>
  );
}
