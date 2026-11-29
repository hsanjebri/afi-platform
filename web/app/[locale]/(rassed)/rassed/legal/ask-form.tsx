"use client";

import { useActionState, useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useTranslations } from "next-intl";
import { ConsoleIcon, type ConsoleIconName } from "@/components/console-icons";
import { Link } from "@/i18n/navigation";
import { useMascot } from "@/components/RassedMascot";
import { VoiceMic } from "@/components/voice-mic";
import { useVoiceTransport } from "@/components/voice-wired";
import {
  basisKey,
  flagKey,
  labelKey,
  QUESTION_MAX,
  type AssistantAnswer,
  type Flag,
  type Label,
} from "@/lib/assistant";
import { preparationHref } from "@/lib/preparation";
import { ask, type AskState } from "./actions";

const INITIAL: AskState = { answer: null, error: null, question: "", conversationId: null };

/** Example questions: clicking one fills the composer; nothing is sent until the person sends it. */
const SUGGESTIONS: ReadonlyArray<{ key: string; hint: string; icon: ConsoleIconName; tender?: number }> = [
  { key: "suggestion1", hint: "suggestionHint1", icon: "sessions", tender: 12 },
  { key: "suggestion2", hint: "suggestionHint2", icon: "money" },
  { key: "suggestion3", hint: "suggestionHint3", icon: "warning", tender: 11 },
  { key: "suggestion4", hint: "suggestionHint4", icon: "legal" },
];

const LEGEND: ReadonlyArray<{ label: Label; key: string }> = [
  { label: "legal", key: "legendLegal" },
  { label: "contractual", key: "legendContractual" },
  { label: "internal", key: "legendInternal" },
  { label: "recommendation", key: "legendRecommendation" },
];

type Turn = { id: number; question: string; answer: AssistantAnswer | null; error: AskState["error"] };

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

function Avatar() {
  return (
    <span className="chat-avatar" aria-hidden="true">
      <ConsoleIcon name="legal" size={18} />
    </span>
  );
}

/** One answer from the API, shown exactly as written: facts, sources, conflicts, notes. */
function Answer({ answer, id, question }: { answer: AssistantAnswer; id: string; question: string }) {
  const t = useTranslations("assistant");
  if (answer.outcome === "needs_input") {
    return <p className="answer-prompt">{answer.prompt}</p>;
  }
  const prepare = answer.suggest === "preparation" && (
    <p className="answer-prepare">
      <Link href={preparationHref(question)}>{t("prepareButton")}</Link>
    </p>
  );
  return (
    <div className="answer-body">
      <h3 id={`${id}-facts`} className="answer-section-title">
        {t("facts")}
      </h3>
      <ul className="fact-list" aria-labelledby={`${id}-facts`}>
        {answer.sentences.map((s, i) => (
          <li key={i} className={`fact fact-${s.label}`}>
            <span className="fact-text">{s.text}</span>
            <Badges label={s.label} flags={s.flags} />
          </li>
        ))}
      </ul>

      {answer.citations.length > 0 && (
        <>
          <h3 className="answer-section-title">{t("sources")}</h3>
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
        </>
      )}

      {answer.conflicts.length > 0 && (
        <div className="answer-conflicts">
          <h3 className="answer-section-title">
            <ConsoleIcon name="warning" size={18} />
            {t("conflicts")}
          </h3>
          <ul>
            {answer.conflicts.map((c, i) => (
              <li key={i}>{c.caption}</li>
            ))}
          </ul>
        </div>
      )}

      {answer.notes.length > 0 && (
        <>
          <h3 className="answer-section-title">{t("notes")}</h3>
          <ul className="fact-list">
            {answer.notes.map((n) => (
              <li key={n.id} className={`fact fact-${n.label}`}>
                <span className="fact-text">{n.text}</span>
                <Badges label={n.label} flags={[]} />
              </li>
            ))}
          </ul>
        </>
      )}

      {prepare}

      <div className="answer-meta">
        {answer.fictitious_corpus && <p role="note">{t("fictitious")}</p>}
        {answer.notes.length === 0 && answer.notes_status === "unavailable" && <p role="status">{t("notesUnavailable")}</p>}
        {answer.remarks.length > 0 && (
          <ul>
            {answer.remarks.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

/**
 * The legal assistant as a chat: every exchange of the conversation stays on screen, the question
 * shows at once with a thinking indicator, and the composer stays at the bottom. The server action
 * and the API are unchanged; answers are code-written and decide nothing.
 */
export function AskForm({ locale }: { locale: string }) {
  const t = useTranslations("assistant");
  const voiceTransport = useVoiceTransport();
  const [state, action, pending] = useActionState<AskState, FormData>(ask, INITIAL);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [asking, setAsking] = useState("");
  const [count, setCount] = useState(0);
  const formRef = useRef<HTMLFormElement>(null);
  const questionRef = useRef<HTMLTextAreaElement>(null);
  const tenderRef = useRef<HTMLInputElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  const seen = useRef<AskState>(INITIAL);
  const baseId = useId();

  // Each new action result becomes one turn of the thread; a reset (new conversation) empties it.
  useEffect(() => {
    if (state === seen.current) return;
    seen.current = state;
    if (!state.question && !state.answer && !state.error) {
      setTurns([]);
      return;
    }
    setTurns((previous) => [
      ...previous,
      { id: previous.length + 1, question: state.question, answer: state.answer, error: state.error },
    ]);
  }, [state]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns.length, pending]);

  const resize = () => {
    const box = questionRef.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, 220)}px`;
    box.style.overflowY = box.scrollHeight > 220 ? "auto" : "hidden";
  };

  const suggest = (text: string, tender?: number) => {
    if (questionRef.current) {
      questionRef.current.value = text;
      setCount([...text].length);
      resize();
      questionRef.current.focus();
    }
    if (tenderRef.current) tenderRef.current.value = tender ? String(tender) : "";
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      if (!pending && questionRef.current?.value.trim()) formRef.current?.requestSubmit();
    }
  };

  const empty = turns.length === 0 && !pending;

  // Rassed (the mascot) follows the exchange: thinking while the request is in flight, explaining once the last
  // answer cites an article, idle otherwise.
  const mascot = useMascot();
  const lastAnswer = turns.at(-1)?.answer ?? null;
  const cites = lastAnswer !== null && lastAnswer.outcome !== "needs_input" && lastAnswer.citations.length > 0;
  useEffect(() => {
    mascot({ state: pending ? "thinking" : cites ? "explaining" : "idle" });
    return () => mascot({ state: "idle" });
  }, [mascot, pending, cites]);

  return (
    <div className={`chat${empty ? " is-empty" : ""}`}>
      <div className="chat-thread" aria-live="polite">
        {empty && (
          <section className="chat-welcome">
            <span className="chat-welcome-icon" aria-hidden="true">
              <ConsoleIcon name="sparkle" size={28} />
            </span>
            <h2>{t("welcomeTitle")}</h2>
            <p>{t("welcomeBody")}</p>
            <ul className="chat-suggestions">
              {SUGGESTIONS.map((s) => (
                <li key={s.key}>
                  <button type="button" className="chat-suggestion" onClick={() => suggest(t(s.key), s.tender)}>
                    <span className="chat-suggestion-icon" aria-hidden="true">
                      <ConsoleIcon name={s.icon} size={18} />
                    </span>
                    <span className="chat-suggestion-hint">
                      {t(s.hint)}
                      {s.tender ? ` · ${t("forTender", { n: s.tender })}` : ""}
                    </span>
                    <span className="chat-suggestion-text">{t(s.key)}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        )}

        {turns.map((turn) => (
          <div key={turn.id} className="chat-turn">
            <div className="chat-msg chat-msg-you">
              <p>{turn.question}</p>
            </div>
            <div className="chat-msg chat-msg-assistant">
              <Avatar />
              <div className="chat-msg-body">
                <span className="chat-msg-who">{t("assistantName")}</span>
                {turn.error ? (
                  <p className="ack-error" role="alert">
                    {t(`errors.${turn.error}`)}
                  </p>
                ) : (
                  turn.answer && <Answer answer={turn.answer} id={`${baseId}-${turn.id}`} question={turn.question} />
                )}
              </div>
            </div>
          </div>
        ))}

        {pending && (
          <div className="chat-turn">
            {asking && (
              <div className="chat-msg chat-msg-you">
                <p>{asking}</p>
              </div>
            )}
            <div className="chat-msg chat-msg-assistant">
              <span className="chat-avatar is-thinking" aria-hidden="true">
                <ConsoleIcon name="legal" size={18} />
              </span>
              <div className="chat-msg-body" role="status">
                <span className="chat-msg-who">{t("assistantName")}</span>
                <span className="thinking">
                  <span className="thinking-label">{t("thinking")}</span>
                  <span className="thinking-dots" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                </span>
                <span className="thinking-steps">{t("thinkingSteps")}</span>
              </div>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="chat-dock">
        <form
          ref={formRef}
          action={action}
          className="chat-composer"
          aria-busy={pending}
          onSubmit={() => {
            setAsking(questionRef.current?.value.trim() ?? "");
            setCount(0);
          }}
        >
          <input type="hidden" name="locale" value={locale} />
          {state.conversationId && <input type="hidden" name="conversation_id" value={state.conversationId} />}
          <label htmlFor={`${baseId}-q`} className="visually-hidden">
            {state.conversationId ? t("composer") : t("question")}
          </label>
          <textarea
            ref={questionRef}
            id={`${baseId}-q`}
            name="question"
            rows={1}
            maxLength={QUESTION_MAX}
            placeholder={t("placeholder")}
            onKeyDown={onKeyDown}
            onChange={(e) => {
              setCount([...e.target.value].length);
              resize();
            }}
          />
          <div className="chat-tools">
            <label className="chat-field" title={t("tender")}>
              <span>{t("chipTender")}</span>
              <input ref={tenderRef} name="tender" aria-label={t("tender")} inputMode="numeric" pattern="[0-9]*" dir="ltr" placeholder="—" />
            </label>
            <label className="chat-field" title={t("lot")}>
              <span>{t("chipLot")}</span>
              <input name="lot" aria-label={t("lot")} inputMode="numeric" pattern="[0-9]*" dir="ltr" placeholder="—" />
            </label>
            <VoiceMic
              transport={voiceTransport}
              disabled={pending}
              onTranscript={(said) => {
                if (!questionRef.current) return;
                questionRef.current.value = said;
                setCount([...said].length);
                resize();
                questionRef.current.focus();
              }}
            />
            <span className="chat-count" aria-hidden="true">
              {count > 0 ? `${count} / ${QUESTION_MAX}` : ""}
            </span>
            {state.conversationId && (
              <button
                type="submit"
                name="intent"
                value="new"
                className="chat-icon-btn"
                disabled={pending}
                formNoValidate
                title={t("newChat")}
              >
                <ConsoleIcon name="newChat" size={18} />
                <span>{t("newChat")}</span>
              </button>
            )}
            <button type="submit" className="chat-send" disabled={pending} aria-label={t("submit")} title={t("submit")}>
              <ConsoleIcon name="send" size={20} />
            </button>
          </div>
        </form>
        <p className="chat-disclaimer">
          <span>{t("enterHint")}</span>
          <span>{t("disclaimer")}</span>
        </p>
        {state.conversationId && (
          <p role="status" className="visually-hidden">
            {t("conversation.active")}
          </p>
        )}
      </div>

      <details className="chat-legend">
        <summary>
          <ConsoleIcon name="info" size={16} />
          {t("legendToggle")}
        </summary>
        <ul>
          {LEGEND.map((l) => (
            <li key={l.label}>
              <span className={`entry-flag assistant-label-${l.label}`}>{t(labelKey(l.label))}</span>
              <span>{t(l.key)}</span>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}
