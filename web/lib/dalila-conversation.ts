/**
 * Pure helpers of the Dalila guided conversation screen: the reply shapes of
 * platform/modules/dalila_conversation/contract.py, the device identity, the request body and the
 * reducer. Facts come from the API and are never parsed, sorted or computed here.
 */

export type Lang = "fr" | "ar" | "en" | "de" | "tr";
/** The languages the API writes a reply in, as `LANGUAGES` of dalila_conversation/contract.py. */
export const LANGUAGES: readonly Lang[] = ["fr", "ar", "en", "de", "tr"];

/**
 * The conversation language of a screen locale: the locale when the API knows it, French otherwise. Total on
 * purpose: a locale added to the site later (#32) reaches the API without any change here.
 */
export function conversationLanguage(locale: string): Lang {
  return (LANGUAGES as readonly string[]).includes(locale) ? (locale as Lang) : "fr";
}
export type Step = "governorate" | "sector" | "zone" | "area" | "ranked" | "done";
export type Outcome =
  | "question"
  | "ranked"
  | "fewer_than_three"
  | "none_found"
  | "restate"
  | "fallback"
  | "forgotten";
export type TagKind = "ZONE" | "LOT" | "CHOIX" | "PDF";

/** As `ChoiceOption`: the key comes back, the label is written by the API in every language. */
export interface ChoiceOption {
  key: string;
  labels: Record<Lang, string>;
  value: number | null;
}

/** As `Tag`: an opaque marker, its reference is code-owned. */
export interface Tag {
  kind: TagKind;
  ref: number | string;
  /** The visitor-facing name of the marker (a lot number); absent on old replies. */
  label?: string | null;
}

/** As `RankedLotView`: a Decimal arrives as a JSON string, kept as written. */
export interface RankedLot {
  rank: number;
  lot_id: number;
  lot_number?: string | null;
  zone_code: number | null;
  zone_name_fr: string | null;
  zone_name_ar: string | null;
  area: number | null;
  score: string;
  max_score: string;
}

/** As `ConverseReply`: no price, no date. */
export interface Reply {
  conversation_id: string;
  step: Step;
  text: string;
  language: Lang;
  tags: Tag[];
  choices: ChoiceOption[];
  ranked: RankedLot[];
  candidates: number | null;
  outcome: Outcome;
  model_written: boolean;
  grounding_problems: string[];
  simulated: boolean;
  /** The area read from the visitor's words (m2), when one is kept. */
  requested_area?: number | null;
}

export interface ConversationState {
  conversationId: string | null;
  step: Step;
  reply: Reply | null;
}

export interface RequestBody {
  device_id: string;
  conversation_id?: string;
  text?: string;
  choice?: string;
  language: Lang;
  /** Closed arrival code (`Channel` in the API); this screen is the web channel. */
  channel: "web";
}

/** As `ResumeRequest`: opening a kept conversation, no text and no button. */
export interface ResumeBody {
  device_id: string;
  conversation_id: string;
  language: Lang;
}

export const DEVICE_ID_PATTERN = /^[A-Za-z0-9_-]{16,64}$/;
export const CONVERSATION_ID_PATTERN = /^[0-9a-f]{32}$/;
export const DEVICE_STORAGE_KEY = "afr.dalila.device";
export const CONVERSATION_STORAGE_KEY = "afr.dalila.conversation";
export const TEXT_MAX = 500;
export const INITIAL: ConversationState = { conversationId: null, step: "governorate", reply: null };

/** A new device id of 24 characters drawn from `random`; at least 16, as the API requires. */
export function newDeviceId(random: () => number = Math.random): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
  let id = "";
  for (let i = 0; i < 24; i += 1) id += alphabet[Math.floor(random() * alphabet.length)];
  return id;
}

/** The device id kept in the browser, created once; a stored value that does not match is replaced. */
export function deviceId(storage: Pick<Storage, "getItem" | "setItem">): string {
  const kept = storage.getItem(DEVICE_STORAGE_KEY);
  if (kept !== null && DEVICE_ID_PATTERN.test(kept)) return kept;
  const created = newDeviceId();
  storage.setItem(DEVICE_STORAGE_KEY, created);
  return created;
}

/** The conversation id kept in the browser, if it still matches the API pattern. */
export function keptConversation(storage: Pick<Storage, "getItem">): string | null {
  const kept = storage.getItem(CONVERSATION_STORAGE_KEY);
  return kept !== null && CONVERSATION_ID_PATTERN.test(kept) ? kept : null;
}

/** Keep the conversation id so a reload continues the dialogue. */
export function rememberConversation(storage: Pick<Storage, "setItem" | "removeItem">, id: string | null): void {
  if (id === null) storage.removeItem(CONVERSATION_STORAGE_KEY);
  else storage.setItem(CONVERSATION_STORAGE_KEY, id);
}

/** The turn to send: exactly one of text and choice, the text trimmed and bounded. `null` when the form is empty. */
export function buildRequest(input: {
  deviceId: string;
  conversationId: string | null;
  language: Lang;
  text?: string | null;
  choice?: string | null;
}): RequestBody | null {
  const text = (input.text ?? "").trim();
  const choice = (input.choice ?? "").trim();
  if ((text === "") === (choice === "")) return null;
  const body: RequestBody = { device_id: input.deviceId, language: input.language, channel: "web" };
  if (input.conversationId !== null) body.conversation_id = input.conversationId;
  if (text !== "") {
    if (text.length > TEXT_MAX) return null;
    body.text = text;
  } else {
    body.choice = choice;
  }
  return body;
}

/** Opening a kept conversation: `null` when either id would be refused by the API. */
export function buildResume(input: {
  deviceId: string;
  conversationId: string | null;
  language: Lang;
}): ResumeBody | null {
  if (!DEVICE_ID_PATTERN.test(input.deviceId)) return null;
  if (input.conversationId === null || !CONVERSATION_ID_PATTERN.test(input.conversationId)) return null;
  return { device_id: input.deviceId, conversation_id: input.conversationId, language: input.language };
}

/** The next state of the screen after a reply: the conversation id is kept, the step and cards replaced. */
export function applyReply(state: ConversationState, reply: Reply): ConversationState {
  return { conversationId: reply.conversation_id, step: reply.step, reply };
}

/** A conversation the visitor forgot: nothing of it is kept on the screen. */
export function forgotten(): ConversationState {
  return { ...INITIAL, reply: null };
}

/** A reply shape check: a body that is not a reply is shown as unavailable, never rendered half-way. */
export function isReply(value: unknown): value is Reply {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Partial<Reply>;
  return (
    typeof candidate.conversation_id === "string" &&
    CONVERSATION_ID_PATTERN.test(candidate.conversation_id) &&
    typeof candidate.text === "string" &&
    typeof candidate.model_written === "boolean" &&
    Array.isArray(candidate.tags) &&
    Array.isArray(candidate.choices) &&
    Array.isArray(candidate.ranked)
  );
}

/**
 * The button to show in a language: the API writes every language, the screen never translates a choice itself.
 * A missing or blank label falls back to French, then Arabic, then the first label there is.
 */
export function labelOf(option: ChoiceOption, language: Lang): string {
  const labels: Partial<Record<Lang, string>> = option.labels;
  const chain = [labels[language], labels.fr, labels.ar, ...Object.values(labels)];
  return chain.find((label) => typeof label === "string" && label.trim() !== "") ?? "";
}

/** The spoken turn's answer (#34): the turn's reply, and the reply spoken in Dalila's voice when it could be. */
export type SpokenReply = {
  reply: Reply;
  matched_choice: string | null;
  audio_b64: string | null;
  audio_mime: string | null;
  spoken: boolean;
};

export function isSpokenReply(value: unknown): value is SpokenReply {
  if (typeof value !== "object" || value === null) return false;
  const candidate = value as Partial<SpokenReply>;
  return (
    isReply(candidate.reply) &&
    typeof candidate.spoken === "boolean" &&
    (candidate.audio_b64 === null || typeof candidate.audio_b64 === "string") &&
    (candidate.audio_mime === null || candidate.audio_mime === "audio/wav")
  );
}

export type TurnState = {
  /** The reply the API gave, or null before the first turn and after a forget. */
  reply: Reply | null;
  /** A failure the screen tells apart: a refused body or an unreachable API. */
  error: "invalid" | "unavailable" | null;
  /** The text the visitor typed, kept so a refusal does not empty the field. */
  text: string;
};

export const INITIAL_TURN: TurnState = { reply: null, error: null, text: "" };
