"use client";

import { useActionState, useEffect, useMemo, useRef, useState, type ClipboardEvent, type FormEvent } from "react";
import { ChatComposer, type ChatComposerHandle } from "@/components/chat/chat-composer";
import { ChatThread } from "@/components/chat/chat-thread";
import { ChoiceButtons } from "@/components/dalila/choice-buttons";
import { ReplyBlocks, ReplyCitations } from "@/components/reply-blocks";
import { INITIAL_ASSISTANT_TURN } from "@/lib/dalila-assistant";
import { VoiceMic } from "@/components/voice-mic";
import {
  askAssistant,
  askAssistantSpoken,
  forgetAssistant,
} from "@/app/[locale]/(dalila)/dalila/assistant-actions";
import { appendTurn, type ChatTurn } from "@/lib/chat";
import {
  keptAssistantConversation,
  rankedTable,
  rememberAssistantConversation,
  studyHref,
  type AssistantReply,
  type RankedTableLabels,
} from "@/lib/dalila-assistant";
import { rankedForMap, runSpokenTurn, startNewConversation } from "@/lib/dalila-assistant-turn";
import { conversationLanguage, deviceId, TEXT_MAX, type RankedLot } from "@/lib/dalila-conversation";
import type { CitationLabel, ReplyBlock } from "@/lib/reply-blocks";
import { hasVoiceConsent } from "@/lib/voice-consent";
import { playReplyAudio } from "@/lib/voice-playback";
import { createVoiceTransport, VISITOR_VOICE_ROUTE, type VoiceTransport } from "@/lib/voice-transport";

import "./dalila-assistant.css";

export type DalilaAssistantError =
  | "invalid"
  | "unavailable"
  | "rate_limited"
  | "consent"
  | "voice"
  | "length"
  | "mic_unavailable"
  | "voice_unavailable";

/** A failure kept in the thread, in the place of an answer: errors never vanish from the history. */
type ErrorEntry = { error: DalilaAssistantError };
type Entry = AssistantReply | ErrorEntry;

function isErrorEntry(entry: Entry): entry is ErrorEntry {
  return "error" in entry;
}

/** Every word the chat shows, translated by the host (the `dalila.assistant` messages); the chat reads no catalogue. */
export interface DalilaAssistantLabels {
  title: string;
  placeholder: string;
  send: string;
  counter: string;
  /** The accessible name of the text box. */
  input: string;
  you: string;
  assistant: string;
  thinking: string;
  welcome: string;
  /** Up to three example questions; a click puts one in the box, nothing is sent by itself. */
  suggestions: string[];
  caption: { model: string; code: string };
  ranked: RankedTableLabels;
  citations: { title: string; label: Record<CitationLabel, string>; page?: string };
  /** The study PDF link text. */
  study: string;
  /** The button that forgets the conversation and starts a new one. */
  newConversation: string;
  /** Shown before the words the platform heard, in the visitor's bubble. */
  heard: string;
  humansDecide: string;
  /** The accessible name of the shortcut buttons. */
  choices: string;
  /** The badge of a reply built on labelled sample data. */
  simulated: string;
  errors: Record<DalilaAssistantError, string>;
  /** Shown while the box holds the 500 characters it accepts. */
  lengthLimit: string;
}

export interface DalilaAssistantChatProps {
  /** The screen locale; the conversation language is derived from it (French when the API does not know it). */
  locale: string;
  labels: DalilaAssistantLabels;
  /** Only tests and a resumed screen set it. */
  initialTurns?: ChatTurn<AssistantReply>[];
  /** The last ranked lots of the guided flow, for the map. */
  onRankedChange?: (ranked: RankedLot[]) => void;
  /** False hides the push-to-talk button (a host without the `voice` messages). */
  voice?: boolean;
}

/**
 * The ranked table a person reads: AFI's lot number in the lot column, never the database id. When the API gives
 * no lot number for every lot, the lot column is left out rather than filled with ids.
 */
function rankedForPeople(reply: AssistantReply, labels: RankedTableLabels): ReplyBlock | null {
  const table = rankedTable(reply, labels);
  const ranked = reply.guided?.ranked ?? [];
  if (table === null || table.type !== "table") return null;
  const numbers = ranked.map((lot) => (lot as RankedLot & { lot_number?: unknown }).lot_number);
  const known = numbers.every((n): n is string => typeof n === "string" && n.trim() !== "");
  const LOT = 1;
  return {
    type: "table",
    columns: known ? table.columns : table.columns.filter((_, i) => i !== LOT),
    rows: table.rows.map((row, r) =>
      known ? row.map((cell, i) => (i === LOT ? (numbers[r] as string) : cell)) : row.filter((_, i) => i !== LOT),
    ),
  };
}

/** The blocks of one reply: the API's blocks, then the ranked table when the API sent no table of its own. */
function replyBlocks(reply: AssistantReply, labels: RankedTableLabels): ReplyBlock[] {
  const blocks = reply.blocks.filter((b) => b.type !== "table" || reply.guided === null || reply.guided.ranked.length === 0);
  const ranked = rankedForPeople(reply, labels);
  return ranked === null ? blocks : [...blocks, ranked];
}

/** One assistant answer: text, caption, blocks, sources, study link and the guided shortcuts. */
export function AssistantAnswer({
  reply,
  labels,
  hidden,
  pending,
  action,
  onChoice,
}: {
  reply: AssistantReply;
  labels: DalilaAssistantLabels;
  hidden: Record<string, string>;
  pending: boolean;
  action: (form: FormData) => void;
  onChoice: (label: string) => void;
}) {
  const blocks = replyBlocks(reply, labels.ranked);
  const choices = reply.choices.length > 0 ? reply.choices : (reply.guided?.choices ?? []);
  const translate = () => labels.choices;
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    const submitter = (e.nativeEvent as SubmitEvent).submitter;
    onChoice(submitter?.textContent?.trim() ?? "");
  };
  return (
    <div className="dalila-chat-answer">
      <p className="dalila-chat-text" dir="auto">
        {reply.text}
      </p>
      <p className="dalila-chat-caption">
        <span>{reply.model_written ? labels.caption.model : labels.caption.code}</span>
        {reply.simulated ? <span className="dalila-chat-simulated">{labels.simulated}</span> : null}
      </p>
      {blocks.length > 0 ? <ReplyBlocks blocks={blocks} className="dalila-chat-blocks" /> : null}
      {reply.citations.length > 0 ? (
        <div className="dalila-chat-sources">
          <p className="dalila-chat-sources-title">{labels.citations.title}</p>
          <ReplyCitations citations={reply.citations} labels={labels.citations.label} pageLabel={labels.citations.page} />
        </div>
      ) : null}
      {reply.study !== null ? (
        <p className="dalila-chat-study">
          <a href={studyHref(reply.study)} download>
            {labels.study}
          </a>
        </p>
      ) : null}
      {choices.length > 0 ? (
        <form action={action} className="dalila-chat-choices" onSubmit={onSubmit}>
          {Object.entries(hidden).map(([key, value]) => (
            <input key={key} type="hidden" name={key} value={value} />
          ))}
          <ChoiceButtons choices={choices} language={reply.language} t={translate} disabled={pending} />
        </form>
      ) : null}
    </div>
  );
}

/**
 * Dalila's free-text assistant: one thread, typed or spoken questions, every answer written or checked by the
 * platform. Self-contained: the host passes the translated labels and may listen to the ranked lots.
 */
export function DalilaAssistantChat({
  locale,
  labels,
  initialTurns = [],
  onRankedChange,
  voice = true,
}: DalilaAssistantChatProps) {
  const language = conversationLanguage(locale);
  const [state, action, pending] = useActionState(askAssistant, INITIAL_ASSISTANT_TURN);
  const [turns, setTurns] = useState<ChatTurn<Entry>[]>(initialTurns);
  const [conversationId, setConversationId] = useState<string | null>(
    initialTurns.length > 0 ? (initialTurns[initialTurns.length - 1].reply?.conversation_id ?? null) : null,
  );
  const [device, setDevice] = useState("");
  const [asked, setAsked] = useState("");
  const [speaking, setSpeaking] = useState<string | null>(null);
  const [atLimit, setAtLimit] = useState(false);
  const composer = useRef<ChatComposerHandle>(null);
  const deviceRef = useRef("");
  deviceRef.current = device;
  const askedRef = useRef("");
  askedRef.current = asked;
  // A turn is in flight from the submit until its answer: a second submit meanwhile keeps its text in the box.
  const inFlight = useRef(false);
  const busyRef = useRef(false);
  const failRef = useRef<(error: DalilaAssistantError, you?: string) => void>(() => {});
  const voiceDown = useRef(false);

  const transport = useMemo((): VoiceTransport | null => {
    if (typeof window === "undefined") return null;
    // The platform's refusals and a network failure are told apart from "nothing heard" here, on the way through.
    const watched: typeof fetch = async (...args) => {
      try {
        const res = await fetch(...args);
        if (!res.ok) voiceDown.current = true;
        return res;
      } catch (e) {
        voiceDown.current = true;
        throw e;
      }
    };
    const inner = createVoiceTransport(watched, {
      route: VISITOR_VOICE_ROUTE,
      headers: () => ({ "x-device-id": deviceRef.current }),
    });
    return {
      async start() {
        voiceDown.current = false;
        try {
          await inner.start();
        } catch {
          // No input device, permission refused, device busy: typing keeps working.
          failRef.current("mic_unavailable");
        }
      },
      async stop() {
        const said = await inner.stop();
        if (voiceDown.current) {
          voiceDown.current = false;
          failRef.current("voice_unavailable");
        }
        return said;
      },
    };
  }, []);

  useEffect(() => {
    try {
      const storage = window.localStorage;
      setDevice(deviceId(storage));
      const kept = keptAssistantConversation(storage);
      if (kept !== null) setConversationId((current) => current ?? kept);
    } catch {
      // Storage refused: the conversation lives for this page only.
    }
  }, []);

  function fail(error: DalilaAssistantError, you = "") {
    setTurns((current) => appendTurn<Entry>(current, you, { error }));
  }
  failRef.current = fail;

  /** Puts a text back in the box and keeps the limit message in step with it. */
  function restore(text: string) {
    composer.current?.setText(text);
    setAtLimit([...text].length >= TEXT_MAX);
  }

  function received(you: string, reply: AssistantReply) {
    setTurns((current) => appendTurn(current, you, reply));
    setConversationId(reply.conversation_id);
    try {
      rememberAssistantConversation(window.localStorage, reply.conversation_id);
    } catch {
      // Storage refused: nothing to keep.
    }
    const ranked = rankedForMap(reply);
    if (ranked !== null) onRankedChange?.(ranked);
  }

  useEffect(() => {
    inFlight.current = false;
    if (state.reply !== null) {
      received(askedRef.current, state.reply);
    } else if (state.error !== null) {
      const tooLong = state.error === "invalid" && [...state.text].length > TEXT_MAX;
      fail(tooLong ? "length" : state.error, askedRef.current);
      restore(state.text);
    }
    setAsked("");
    // `received` reads refs and setters only; the action state is the one trigger
  }, [state]);

  async function onTranscript(said: string) {
    setSpeaking(said);
    const outcome = await runSpokenTurn(
      { said, deviceId: deviceRef.current, conversationId, language, heard: labels.heard },
      { ask: askAssistantSpoken, hasConsent: () => hasVoiceConsent(window.sessionStorage), play: playReplyAudio },
    );
    if (outcome.ok) received(outcome.you, outcome.reply);
    else {
      fail(outcome.error, `${labels.heard} ${said}`);
      restore(outcome.restore);
    }
    setSpeaking(null);
  }

  async function onNewConversation() {
    let storage: Pick<Storage, "setItem" | "removeItem"> = { setItem() {}, removeItem() {} };
    try {
      storage = window.localStorage;
    } catch {
      // Storage refused: nothing kept to forget.
    }
    const fresh = await startNewConversation({
      deviceId: deviceRef.current,
      conversationId,
      forget: forgetAssistant,
      storage,
    });
    setTurns(fresh.turns);
    setConversationId(fresh.conversationId);
    restore("");
  }

  const busy = pending || speaking !== null;
  busyRef.current = busy;
  // The composer's own form goes through here: while a turn is pending the typed text is put back, never dropped.
  const submit = (form: FormData) => {
    if (inFlight.current || busyRef.current) {
      const typed = form.get("text");
      if (typeof typed === "string" && typed !== "") setTimeout(() => restore(typed), 0);
      return;
    }
    inFlight.current = true;
    action(form);
  };
  const onPaste = (e: ClipboardEvent<HTMLDivElement>) => {
    const box = e.target as HTMLTextAreaElement;
    const pasted = e.clipboardData?.getData("text") ?? "";
    if ([...(box.value ?? "")].length + [...pasted].length >= TEXT_MAX) setAtLimit(true);
  };
  const hidden = { device_id: device, conversation_id: conversationId ?? "", language };
  const thinking = speaking !== null ? { you: `${labels.heard} ${speaking}` } : pending ? { you: asked } : false;

  const welcome = (
    <div className="dalila-chat-welcome">
      <p dir="auto">{labels.welcome}</p>
      {labels.suggestions.length > 0 ? (
        <ul className="dalila-chat-suggestions">
          {labels.suggestions.slice(0, 3).map((s) => (
            <li key={s}>
              <button type="button" onClick={() => composer.current?.setText(s)} dir="auto">
                {s}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );

  return (
    <section className="dalila-chat" aria-busy={busy} aria-label={labels.title}>
      <header className="dalila-chat-head">
        <h2>{labels.title}</h2>
        <p className="dalila-chat-decide">{labels.humansDecide}</p>
      </header>
      <ChatThread<Entry>
        className="dalila-chat-thread"
        turns={turns}
        thinking={thinking}
        welcome={welcome}
        labels={{ you: labels.you, assistant: labels.assistant, thinking: labels.thinking }}
        renderAssistant={(turn) =>
          turn.reply === null ? null : isErrorEntry(turn.reply) ? (
            <p className="dalila-chat-error" role="alert">
              {labels.errors[turn.reply.error]}
            </p>
          ) : (
            <AssistantAnswer
              reply={turn.reply}
              labels={labels}
              hidden={hidden}
              pending={busy}
              action={action}
              onChoice={(label) => {
                inFlight.current = true;
                setAsked(label);
              }}
            />
          )
        }
      />
      {atLimit ? (
        <p className="dalila-chat-limit" role="status">
          {labels.lengthLimit}
        </p>
      ) : null}
      <div
        className="dalila-chat-composer-wrap"
        onInput={(e) => setAtLimit([...(e.target as HTMLTextAreaElement).value].length >= TEXT_MAX)}
        onPaste={onPaste}
      >
      <ChatComposer
        className="dalila-chat-composer"
        name="text"
        maxLength={TEXT_MAX}
        placeholder={labels.placeholder}
        hidden={hidden}
        voice={voice ? <VoiceMic onTranscript={onTranscript} transport={transport} disabled={busy} /> : undefined}
        labels={{ send: labels.send, counter: labels.counter, input: labels.input }}
        disabled={busy}
        actions={
          <button type="button" className="dalila-chat-new" onClick={onNewConversation} disabled={busy}>
            {labels.newConversation}
          </button>
        }
        action={submit}
        onSubmit={(text) => {
          if (!inFlight.current) setAsked(text);
          setAtLimit(false);
        }}
        composerRef={composer}
      />
      </div>
    </section>
  );
}
