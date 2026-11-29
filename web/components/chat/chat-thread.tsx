"use client";

import { useEffect, useRef, type ReactNode } from "react";
import type { ChatTurn } from "@/lib/chat";

/** The pending exchange: the question already sent (if any) and an optional line of steps. */
export type ChatThinking = boolean | { you?: string; steps?: string };

type Props<T> = {
  className?: string;
  turns: readonly ChatTurn<T>[];
  /** What goes in the assistant bubble of one turn; the thread adds the avatar and the name. */
  renderAssistant: (turn: ChatTurn<T>) => ReactNode;
  thinking: ChatThinking;
  /** Shown only while there are no turns and nothing is pending. */
  welcome?: ReactNode;
  /** The content of the avatar circle (an icon). */
  avatar?: ReactNode;
  labels: { you: string; assistant: string; thinking: string };
};

/** The thread of a chat: every exchange stays on screen, then the thinking indicator. */
export function ChatThread<T>({ className, turns, renderAssistant, thinking, welcome, avatar, labels }: Props<T>) {
  const endRef = useRef<HTMLDivElement>(null);
  const pending = thinking !== false;
  const asking = typeof thinking === "object" ? thinking.you : undefined;
  const steps = typeof thinking === "object" ? thinking.steps : undefined;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, [turns.length, pending]);

  return (
    <div className={className ? `chat-thread ${className}` : "chat-thread"} aria-live="polite">
      {turns.length === 0 && !pending && welcome}

      {turns.map((turn) => (
        <div key={turn.id} className="chat-turn">
          {turn.you && (
            <div className="chat-msg chat-msg-you">
              <p>{turn.you}</p>
            </div>
          )}
          <div className="chat-msg chat-msg-assistant">
            <span className="chat-avatar" aria-hidden="true">
              {avatar}
            </span>
            <div className="chat-msg-body">
              <span className="chat-msg-who">{labels.assistant}</span>
              {renderAssistant(turn)}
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
              {avatar}
            </span>
            <div className="chat-msg-body" role="status">
              <span className="chat-msg-who">{labels.assistant}</span>
              <span className="thinking">
                <span className="thinking-label">{labels.thinking}</span>
                <span className="thinking-dots" aria-hidden="true">
                  <span />
                  <span />
                  <span />
                </span>
              </span>
              {steps && <span className="thinking-steps">{steps}</span>}
            </div>
          </div>
        </div>
      )}
      <div ref={endRef} />
    </div>
  );
}
