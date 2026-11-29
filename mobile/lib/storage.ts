/**
 * The visitor's identity on the phone: a device id created once and the kept conversation id, under the same
 * keys as the web screen. The store is injected (AsyncStorage in production), so this is tested in Node.
 * Nothing else is kept: no audio, no transcript.
 */
import { CONVERSATION_ID_PATTERN, DEVICE_ID_PATTERN, newDeviceId } from "./dalila";

export const DEVICE_STORAGE_KEY = "afr.dalila.device";
export const CONVERSATION_STORAGE_KEY = "afr.dalila.conversation";

export interface KeyValueStore {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
  removeItem(key: string): Promise<void>;
}

/** The device id kept on the phone, created once; a stored value that does not match is replaced. */
export async function deviceId(store: KeyValueStore, random?: () => number): Promise<string> {
  const kept = await store.getItem(DEVICE_STORAGE_KEY);
  if (kept !== null && DEVICE_ID_PATTERN.test(kept)) return kept;
  const created = newDeviceId(random);
  await store.setItem(DEVICE_STORAGE_KEY, created);
  return created;
}

/** The conversation id kept on the phone, if it still matches the API pattern. */
export async function keptConversation(store: KeyValueStore): Promise<string | null> {
  const kept = await store.getItem(CONVERSATION_STORAGE_KEY);
  return kept !== null && CONVERSATION_ID_PATTERN.test(kept) ? kept : null;
}

/** Keep the conversation id so the next launch continues the dialogue; `null` forgets it. */
export async function rememberConversation(store: KeyValueStore, id: string | null): Promise<void> {
  if (id === null) await store.removeItem(CONVERSATION_STORAGE_KEY);
  else await store.setItem(CONVERSATION_STORAGE_KEY, id);
}

/** Forget the conversation on this phone; the device id stays (it only names the device to the API). */
export async function clear(store: KeyValueStore): Promise<void> {
  await store.removeItem(CONVERSATION_STORAGE_KEY);
}
