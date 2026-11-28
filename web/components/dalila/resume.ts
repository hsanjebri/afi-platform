/**
 * Opening a kept conversation when the screen mounts: one attempt, never a retry and never a restart.
 *
 * The device and the conversation come from the browser; the action is the server action of the screen, passed
 * in so this helper stays free of Next.js. A missing, expired or failed conversation returns null and the screen
 * shows its Start button, which is the only path that sends `flow:restart`.
 */
import {
  buildResume,
  keptConversation,
  rememberConversation,
  type Lang,
  type Reply,
} from "@/lib/dalila-conversation";

export type ResumeAction = (form: FormData) => Promise<{ reply: Reply | null }>;

export async function resumeKept(input: {
  storage: Pick<Storage, "getItem" | "setItem" | "removeItem">;
  deviceId: string;
  language: Lang;
  action: ResumeAction;
}): Promise<Reply | null> {
  const body = buildResume({
    deviceId: input.deviceId,
    conversationId: keptConversation(input.storage),
    language: input.language,
  });
  if (body === null) return null;
  const form = new FormData();
  form.set("device_id", body.device_id);
  form.set("conversation_id", body.conversation_id);
  form.set("language", body.language);
  const turn = await input.action(form);
  if (turn.reply === null) return null;
  // the API may have replaced an expired id: keep the one it just gave
  rememberConversation(input.storage, turn.reply.conversation_id);
  return turn.reply;
}
