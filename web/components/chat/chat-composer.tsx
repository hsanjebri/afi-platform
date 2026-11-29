"use client";

import { useImperativeHandle, useId, useRef, useState, type KeyboardEvent, type ReactNode, type Ref } from "react";
import { ConsoleIcon } from "@/components/console-icons";
import { shouldSendOnEnter } from "@/lib/chat";

const MAX_HEIGHT = 220;

/** What a parent can do to the box: fill it (suggestion, transcript) and read it. */
export type ChatComposerHandle = {
  setText: (text: string) => void;
  getText: () => string;
};

type Props = {
  className?: string;
  /** The field name the text is sent under. */
  name: string;
  maxLength: number;
  placeholder: string;
  defaultValue?: string;
  /** Hidden fields sent with the text, in this order. */
  hidden: Record<string, string>;
  /** Extra fields (before the voice button). */
  tools?: ReactNode;
  /** The voice button. */
  voice?: ReactNode;
  /** Extra buttons placed after the counter, before the send button. */
  actions?: ReactNode;
  labels: { send: string; counter?: string; input: string };
  disabled: boolean;
  action: (formData: FormData) => void;
  /** Called with the trimmed text when the form is submitted. */
  onSubmit?: (text: string) => void;
  composerRef?: Ref<ChatComposerHandle>;
};

/** The composer of a chat: Enter sends, Shift+Enter adds a line, the box grows up to a limit. */
export function ChatComposer({
  className,
  name,
  maxLength,
  placeholder,
  defaultValue,
  hidden,
  tools,
  voice,
  actions,
  labels,
  disabled,
  action,
  onSubmit,
  composerRef,
}: Props) {
  const formRef = useRef<HTMLFormElement>(null);
  const boxRef = useRef<HTMLTextAreaElement>(null);
  const [count, setCount] = useState(0);
  const id = useId();

  const resize = () => {
    const box = boxRef.current;
    if (!box) return;
    box.style.height = "auto";
    box.style.height = `${Math.min(box.scrollHeight, MAX_HEIGHT)}px`;
    box.style.overflowY = box.scrollHeight > MAX_HEIGHT ? "auto" : "hidden";
  };

  useImperativeHandle(composerRef, () => ({
    setText: (text: string) => {
      const box = boxRef.current;
      if (!box) return;
      box.value = text;
      setCount([...text].length);
      resize();
      box.focus();
    },
    getText: () => boxRef.current?.value ?? "",
  }));

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (shouldSendOnEnter({ key: e.key, shiftKey: e.shiftKey, isComposing: e.nativeEvent.isComposing })) {
      e.preventDefault();
      if (!disabled && boxRef.current?.value.trim()) formRef.current?.requestSubmit();
    }
  };

  return (
    <form
      ref={formRef}
      action={action}
      className={className ? `chat-composer ${className}` : "chat-composer"}
      aria-busy={disabled}
      onSubmit={() => {
        onSubmit?.(boxRef.current?.value.trim() ?? "");
        setCount(0);
      }}
    >
      {Object.entries(hidden).map(([key, value]) => (
        <input key={key} type="hidden" name={key} value={value} />
      ))}
      <label htmlFor={`${id}-q`} className="visually-hidden">
        {labels.input}
      </label>
      <textarea
        ref={boxRef}
        id={`${id}-q`}
        name={name}
        rows={1}
        maxLength={maxLength}
        placeholder={placeholder}
        defaultValue={defaultValue}
        onKeyDown={onKeyDown}
        onChange={(e) => {
          setCount([...e.target.value].length);
          resize();
        }}
      />
      <div className="chat-tools">
        {tools}
        {voice}
        <span className="chat-count" aria-hidden="true" title={count > 0 ? labels.counter : undefined}>
          {count > 0 ? `${count} / ${maxLength}` : ""}
        </span>
        {actions}
        <button type="submit" className="chat-send" disabled={disabled} aria-label={labels.send} title={labels.send}>
          <ConsoleIcon name="send" size={20} />
        </button>
      </div>
    </form>
  );
}
