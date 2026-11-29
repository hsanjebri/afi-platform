import { describe, expect, it } from "vitest";

import { CONVERSATION_ID, DEVICE_ID } from "./reply_helpers";
import { memoryStore } from "./store_helpers";
import {
  clear,
  forgetConsent,
  CONVERSATION_STORAGE_KEY,
  deviceId,
  DEVICE_STORAGE_KEY,
  CONSENT_STORAGE_KEY,
  keptConsent,
  keptConversation,
  keptLanguage,
  LANGUAGE_STORAGE_KEY,
  rememberConsent,
  rememberLanguage,
  rememberConversation,
} from "../lib/storage";

describe("deviceId", () => {
  it("keeps a valid stored value", async () => {
    const store = memoryStore({ [DEVICE_STORAGE_KEY]: DEVICE_ID });
    expect(await deviceId(store)).toBe(DEVICE_ID);
  });

  it("creates and stores one once, then returns the same", async () => {
    const store = memoryStore();
    const first = await deviceId(store);
    expect(first).toHaveLength(24);
    expect(store.data.get(DEVICE_STORAGE_KEY)).toBe(first);
    expect(await deviceId(store)).toBe(first);
  });

  it("replaces a stored value of 15 characters and keeps one of 16", async () => {
    const short = memoryStore({ [DEVICE_STORAGE_KEY]: "a".repeat(15) });
    const replaced = await deviceId(short);
    expect(replaced).not.toBe("a".repeat(15));
    expect(short.data.get(DEVICE_STORAGE_KEY)).toBe(replaced);
    const exact = memoryStore({ [DEVICE_STORAGE_KEY]: "a".repeat(16) });
    expect(await deviceId(exact)).toBe("a".repeat(16));
  });
});

describe("keptConversation", () => {
  it("refuses 31 hex characters and uppercase, accepts 32", async () => {
    expect(await keptConversation(memoryStore({ [CONVERSATION_STORAGE_KEY]: "a".repeat(31) }))).toBeNull();
    expect(await keptConversation(memoryStore({ [CONVERSATION_STORAGE_KEY]: "A".repeat(32) }))).toBeNull();
    expect(await keptConversation(memoryStore({ [CONVERSATION_STORAGE_KEY]: CONVERSATION_ID }))).toBe(CONVERSATION_ID);
    expect(await keptConversation(memoryStore())).toBeNull();
  });
});

describe("rememberConversation and clear", () => {
  it("stores an id and erases it with null", async () => {
    const store = memoryStore();
    await rememberConversation(store, CONVERSATION_ID);
    expect(store.data.get(CONVERSATION_STORAGE_KEY)).toBe(CONVERSATION_ID);
    await rememberConversation(store, null);
    expect(store.data.has(CONVERSATION_STORAGE_KEY)).toBe(false);
  });

  it("clear forgets the conversation but keeps the device id", async () => {
    const store = memoryStore({ [DEVICE_STORAGE_KEY]: DEVICE_ID, [CONVERSATION_STORAGE_KEY]: CONVERSATION_ID });
    await clear(store);
    expect(store.data.has(CONVERSATION_STORAGE_KEY)).toBe(false);
    expect(store.data.get(DEVICE_STORAGE_KEY)).toBe(DEVICE_ID);
  });
});

describe("consent and language", () => {
  it("keeps the accepted notice version and nothing before", async () => {
    const store = memoryStore();
    expect(await keptConsent(store)).toBeNull();
    await rememberConsent(store, "v1");
    expect(store.data.get(CONSENT_STORAGE_KEY)).toBe("v1");
    expect(await keptConsent(store)).toBe("v1");
  });

  it("clear keeps the consent: forgetting a conversation does not withdraw the microphone notice", async () => {
    const store = memoryStore({ [CONSENT_STORAGE_KEY]: "v1", [CONVERSATION_STORAGE_KEY]: CONVERSATION_ID });
    await clear(store);
    expect(await keptConsent(store)).toBe("v1");
  });

  it("forgetConsent asks again at the next recording", async () => {
    const store = memoryStore({ [CONSENT_STORAGE_KEY]: "v1" });
    await forgetConsent(store);
    expect(await keptConsent(store)).toBeNull();
  });

  it("keeps the language only when it is fr or ar", async () => {
    const store = memoryStore({ [LANGUAGE_STORAGE_KEY]: "en" });
    expect(await keptLanguage(store)).toBeNull();
    await rememberLanguage(store, "ar");
    expect(await keptLanguage(store)).toBe("ar");
  });
});
