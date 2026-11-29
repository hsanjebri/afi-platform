import { useCallback, useEffect, useRef, useState } from "react";

import type { DalilaClient } from "../lib/api";
import {
  applyReply,
  buildConverse,
  buildResume,
  buildSpoken,
  forgotten,
  INITIAL,
  type ConversationState,
  type Lang,
  type SpokenReply,
} from "../lib/dalila";
import type { ScreenError } from "../lib/copy";
import { clear, deviceId as keptDeviceId, keptConversation, rememberConversation, type KeyValueStore } from "../lib/storage";

/** The turn of the visitor: what the screen sends and shows. All facts come from the API's replies. */
export function useConversation({ client, store, lang }: { client: DalilaClient | null; store: KeyValueStore; lang: Lang }) {
  const [state, setState] = useState<ConversationState>(INITIAL);
  const [device, setDevice] = useState("");
  const [resuming, setResuming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ScreenError | null>(client === null ? "config" : null);
  const stateRef = useRef(state);
  stateRef.current = state;
  const retryRef = useRef<(() => Promise<void>) | null>(null);

  // opening: the device id, then the kept conversation if there is one (one attempt, never the model)
  useEffect(() => {
    let alive = true;
    (async () => {
      const id = await keptDeviceId(store);
      if (!alive) return;
      setDevice(id);
      if (client === null) return;
      const kept = await keptConversation(store);
      const body = buildResume({ deviceId: id, conversationId: kept, lang });
      if (body === null) return;
      setResuming(true);
      const result = await client.resume(body);
      if (!alive) return;
      setResuming(false);
      if (result.ok) setState((current) => applyReply(current, result.value));
      else if (result.error === "network") setError("network");
    })().catch(() => setResuming(false));
    return () => {
      alive = false;
    };
    // the language of the first screen is the one used to resume; a later change applies to the next turn
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, store]);

  const run = useCallback(async (perform: () => Promise<void>) => {
    retryRef.current = perform;
    setBusy(true);
    setError(null);
    try {
      await perform();
    } finally {
      setBusy(false);
    }
  }, []);

  const turn = useCallback(
    (input: { text?: string; choice?: string }) => {
      if (client === null || device === "") return Promise.resolve();
      return run(async () => {
        const body = buildConverse({ deviceId: device, conversationId: stateRef.current.conversationId, lang, ...input });
        if (body === null) {
          setError("invalid");
          return;
        }
        const result = await client.converse(body);
        if (!result.ok) {
          setError(result.error);
          return;
        }
        const next = applyReply(stateRef.current, result.value);
        setState(next);
        await rememberConversation(store, next.conversationId);
      });
    },
    [client, device, lang, run, store],
  );

  /** A spoken turn: the transcript the visitor read. Returns the answer so the screen can play it. */
  const sendSpoken = useCallback(
    async (transcript: string): Promise<SpokenReply | null> => {
      if (client === null || device === "") return null;
      let answer: SpokenReply | null = null;
      await run(async () => {
        const body = buildSpoken({ deviceId: device, conversationId: stateRef.current.conversationId, lang, transcript });
        if (body === null) {
          setError("invalid");
          return;
        }
        const result = await client.spoken(body);
        if (!result.ok) {
          setError(result.error);
          return;
        }
        answer = result.value;
        const next = applyReply(stateRef.current, result.value.reply);
        setState(next);
        await rememberConversation(store, next.conversationId);
      });
      return answer;
    },
    [client, device, lang, run, store],
  );

  /** Forget: the platform erases the dialogue state first; the phone forgets it only once that succeeded. */
  const forget = useCallback(async () => {
    const id = stateRef.current.conversationId;
    if (id !== null && client !== null) {
      const result = await client.forgotten(id, device);
      if (!result.ok) {
        retryRef.current = forget;
        setError(result.error);
        return;
      }
    }
    await clear(store);
    setState(forgotten());
    setError(null);
  }, [client, device, store]);

  return {
    state,
    deviceId: device,
    resuming,
    busy,
    error,
    start: () => turn({ choice: "flow:restart" }),
    choose: (key: string) => turn({ choice: key }),
    sendText: (text: string) => turn({ text }),
    sendSpoken,
    forget,
    retry: () => void retryRef.current?.(),
    setError,
    dismissError: () => setError(client === null ? "config" : null),
  };
}
