/** One exchange of a chat: what the person wrote and what came back (null while waiting). */
export type ChatTurn<T> = { id: number; you: string; reply: T | null };

/** Adds an exchange at the end; ids count from 1 and never repeat within a thread. */
export function appendTurn<T>(turns: readonly ChatTurn<T>[], you: string, reply: T | null): ChatTurn<T>[] {
  return [...turns, { id: turns.length + 1, you, reply }];
}

/** A new conversation: the thread is emptied. */
export function resetTurns<T>(): ChatTurn<T>[] {
  return [];
}

/** Enter sends; Shift+Enter adds a line; Enter while an input method is composing is left alone. */
export function shouldSendOnEnter(e: { key: string; shiftKey: boolean; isComposing?: boolean }): boolean {
  return e.key === "Enter" && !e.shiftKey && !e.isComposing;
}
