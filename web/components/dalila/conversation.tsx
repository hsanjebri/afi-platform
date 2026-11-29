"use client";

import {
  useActionState,
  useCallback,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useTranslations } from "next-intl";
import { ChoiceButtons } from "@/components/dalila/choice-buttons";
import { DalilaMascot } from "@/components/dalila/dalila-mascot";
import { RankedLots } from "@/components/dalila/ranked-lots";
import { resumeKept } from "@/components/dalila/resume";
import { TagChips } from "@/components/dalila/tag-chip";
import "@/components/dalila/dalila-chat.css";
import "@/components/dalila/dalila-conversation.css";
import { ConsoleIcon } from "@/components/console-icons";
import { VoiceMic, type MicPhase } from "@/components/voice-mic";
import type { AppLocale } from "@/i18n/routing";
import { addError, addReply, addYou, latestReplyId, moodFor, showsLots, type ChatEntry } from "@/lib/dalila-chat";
import {
  applyReply,
  conversationLanguage,
  deviceId,
  INITIAL,
  INITIAL_TURN,
  keptConversation,
  rememberConversation,
  TEXT_MAX,
  type ConversationState,
  type Lang,
  type RankedLot,
  type Reply,
} from "@/lib/dalila-conversation";
import { converse, converseSpoken, resume } from "@/app/[locale]/(dalila)/dalila/actions";
import { createVoiceTransport, VISITOR_VOICE_ROUTE } from "@/lib/voice-transport";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** The ids every turn carries: the device, the conversation and the language. */
function TurnFields({ device, conversationId, language }: { device: string; conversationId: string | null; language: Lang }) {
  return (
    <>
      <input type="hidden" name="device_id" value={device} />
      <input type="hidden" name="conversation_id" value={conversationId ?? ""} />
      <input type="hidden" name="language" value={language} />
    </>
  );
}

/** Dalila's small face beside each of her messages. */
function Avatar({ mood = "idle" as const }: { mood?: "idle" | "thinking" }) {
  return (
    <span className="dmsg-avatar" aria-hidden="true">
      <DalilaMascot mood={mood} size={30} />
    </span>
  );
}

/** One reply of Dalila in the thread: text as written, chips, lots when there is a ranking, buttons when it is the latest. */
function DalilaMessage({
  reply,
  latest,
  t,
  locale,
  children,
}: {
  reply: Reply;
  latest: boolean;
  t: Translate;
  locale: AppLocale;
  children?: ReactNode;
}) {
  return (
    <div className="dmsg dmsg-dalila" data-latest={latest || undefined}>
      <Avatar />
      <div className="dmsg-body">
        <p className="reply-text" data-model-written={reply.model_written} lang={reply.language} dir={reply.language === "ar" ? "rtl" : undefined}>
          {reply.text}
        </p>
        <TagChips tags={reply.tags} t={t} />
        {Number.isInteger(reply.requested_area) && (reply.requested_area as number) > 0 && (
          <p className="dalila-requested-area" data-testid="dalila-requested-area">
            {t("requestedArea", { area: String(reply.requested_area) })}
          </p>
        )}
        {showsLots(reply) && (
          <RankedLots ranked={reply.ranked} candidates={reply.candidates} outcome={reply.outcome} t={t} locale={locale} />
        )}
        {latest && reply.step === "area" && <p className="dmsg-note">{t("areaNote")}</p>}
        {children}
        <p className="reply-caption">{reply.model_written ? t("modelWritten") : t("codeWritten")}</p>
      </div>
    </div>
  );
}

/**
 * Dalila's guided conversation as a chat: Dalila at the top, the thread, and a composer with a push-to-talk mic.
 * Buttons, typed words and voice all go to the same API turn; every figure, label and tag comes from the API.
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
  // a constant exported from a "use server" file reaches the browser as a server reference, not as this object
  const state = turn !== null && typeof turn === "object" ? turn : INITIAL_TURN;
  const [screen, setScreen] = useState<ConversationState>({ ...INITIAL, reply: initialReply });
  const [thread, setThread] = useState<ChatEntry[]>(() => (initialReply ? addReply([], initialReply) : []));
  const [device, setDevice] = useState("");
  const [resuming, setResuming] = useState(false);
  const [draft, setDraft] = useState("");
  const [speaking, setSpeaking] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [micPhase, setMicPhase] = useState<MicPhase>("idle");
  const composerId = useId();
  const deviceRef = useRef("");
  deviceRef.current = device;
  const endRef = useRef<HTMLDivElement>(null);
  const seen = useRef(INITIAL_TURN);
  const language = conversationLanguage(locale);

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
        if (alive && fresh !== null) {
          setScreen((current) => applyReply(current, fresh));
          setThread((current) => addReply(current, fresh));
        }
      })
      .catch(() => undefined)
      .finally(() => {
        if (alive) setResuming(false);
      });
    return () => {
      alive = false;
    };
  }, [locale]);

  // Each new action result becomes one entry of the thread: a reply, or an error said in Dalila's voice
  useEffect(() => {
    if (state === seen.current) return;
    seen.current = state;
    if (state.reply !== null) {
      const reply = state.reply;
      setScreen((current) => {
        const next = applyReply(current, reply);
        rememberConversation(window.localStorage, next.conversationId);
        return next;
      });
      setThread((current) => addReply(current, reply));
    } else if (state.error != null) {
      const error = state.error;
      setThread((current) => addError(current, error));
      if (state.text) setDraft(state.text);
    }
  }, [state]);

  // The map beside the chat draws the lots of the reply on screen
  useEffect(() => {
    onRankedChange?.(screen.reply?.ranked ?? []);
  }, [screen.reply, onRankedChange]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [thread.length, pending, speaking]);

  const onMicPhase = useCallback((phase: MicPhase) => setMicPhase(phase), []);

  async function onSpoken(said: string) {
    setThread((current) => addYou(current, said, true));
    setSpeaking(true);
    try {
      const result = await converseSpoken({
        deviceId: device,
        conversationId: screen.conversationId,
        language,
        transcript: said,
      });
      if (result.spoken === null) {
        const error = result.error ?? "unavailable";
        setThread((current) => addError(current, error));
        return;
      }
      const spoken = result.spoken;
      setScreen((current) => {
        const next = applyReply(current, spoken.reply);
        rememberConversation(window.localStorage, next.conversationId);
        return next;
      });
      setThread((current) => addReply(current, spoken.reply));
      if (spoken.audio_b64 && spoken.audio_mime) {
        const audio = new Audio(`data:${spoken.audio_mime};base64,${spoken.audio_b64}`);
        audio.onended = () => setPlaying(false);
        audio.onerror = () => setPlaying(false);
        setPlaying(true);
        void audio.play().catch(() => setPlaying(false));
      }
    } catch {
      setThread((current) => addError(current, "unavailable"));
    } finally {
      setSpeaking(false);
    }
  }

  /** A pressed button is echoed in the thread with the label the person saw. */
  function onChoice(event: FormEvent<HTMLFormElement>) {
    const button = (event.nativeEvent as SubmitEvent).submitter;
    const label = button?.getAttribute("data-echo") === "no" ? "" : (button?.textContent ?? "");
    setThread((current) => addYou(current, label));
  }

  function onCompose(event: FormEvent<HTMLFormElement>) {
    if (!draft.trim()) {
      event.preventDefault();
      return;
    }
    const said = draft;
    setThread((current) => addYou(current, said));
    setDraft("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  const reply = screen.reply;
  const latestId = latestReplyId(thread);
  const waiting = pending || speaking || resuming;
  const mood = moodFor({
    micListening: micPhase === "listening",
    waiting: waiting || micPhase === "thinking",
    playing,
    last: thread.at(-1),
  });
  const started = reply !== null || thread.length > 0;
  const status =
    mood === "listening"
      ? t("statusListening")
      : mood === "thinking"
        ? t("statusThinking")
        : mood === "speaking"
          ? t("statusSpeaking")
          : t("statusReady");

  return (
    <div className={`dchat dalila-conversation${started ? "" : " is-empty"}`} aria-busy={waiting} data-mood={mood}>
      <header className="dchat-head">
        <DalilaMascot mood={mood} size={started ? 64 : 132} label={t("mascotLabel")} />
        <div className="dchat-id">
          <h2 className="dchat-name">{t("name")}</h2>
          <p className="dchat-status" role="status">
            <span className="dchat-status-dot" aria-hidden="true" />
            {status}
          </p>
        </div>
      </header>

      <div className="dchat-thread" aria-live="polite">
        {!started && (
          <section className="dchat-welcome">
            <h3>{t("welcomeTitle")}</h3>
            <p>{t("lede")}</p>
            {resuming ? (
              <p className="reply-caption" role="status">
                {t("resuming")}
              </p>
            ) : (
              <form action={action} onSubmit={onChoice}>
                <TurnFields device={device} conversationId={screen.conversationId} language={language} />
                <button type="submit" name="choice" value="flow:restart" className="dchat-start" data-echo="no" disabled={!device}>
                  {t("start")}
                </button>
              </form>
            )}
          </section>
        )}

        {thread.map((entry) =>
          entry.who === "you" ? (
            <div key={entry.id} className="dmsg dmsg-you" data-spoken={entry.spoken || undefined}>
              <p>
                {entry.spoken && (
                  <span className="dmsg-spoken" title={t("spoken")}>
                    <ConsoleIcon name="mic" size={14} />
                  </span>
                )}
                {entry.text}
              </p>
            </div>
          ) : entry.who === "error" ? (
            <div key={entry.id} className="dmsg dmsg-dalila dmsg-error" role="alert">
              <Avatar />
              <div className="dmsg-body">
                <p className="reply-text">{t(`errors.${entry.error}`)}</p>
              </div>
            </div>
          ) : (
            <DalilaMessage key={entry.id} reply={entry.reply} latest={entry.id === latestId} t={t} locale={locale}>
              {entry.id === latestId && entry.reply.choices.length > 0 && (
                <form action={action} onSubmit={onChoice} className="dmsg-choices">
                  <TurnFields device={device} conversationId={screen.conversationId} language={language} />
                  <ChoiceButtons choices={entry.reply.choices} language={language} t={t} disabled={waiting} />
                </form>
              )}
            </DalilaMessage>
          ),
        )}

        {waiting && started && (
          <div className="dmsg dmsg-dalila dmsg-typing">
            <Avatar mood="thinking" />
            <div className="dmsg-body">
              <span className="dchat-dots" aria-hidden="true">
                <span />
                <span />
                <span />
              </span>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>

      <div className="dchat-dock">
        <form action={action} onSubmit={onCompose} className="dchat-composer">
          <TurnFields device={device} conversationId={screen.conversationId} language={language} />
          <VoiceMic transport={transport} onTranscript={onSpoken} onPhase={onMicPhase} disabled={!device || waiting} />
          <label htmlFor={composerId} className="visually-hidden">
            {t("composerLabel")}
          </label>
          <textarea
            id={composerId}
            name="text"
            rows={1}
            value={draft}
            maxLength={TEXT_MAX}
            placeholder={reply?.step === "area" ? t("areaPlaceholder") : t("placeholder")}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={onKeyDown}
            disabled={!device}
          />
          <button type="submit" className="dchat-send" disabled={!device || waiting || !draft.trim()} aria-label={t("send")} title={t("send")}>
            <ConsoleIcon name="send" size={20} />
          </button>
        </form>
        <p className="dchat-foot">{t("humansDecide")}</p>
      </div>
    </div>
  );
}
