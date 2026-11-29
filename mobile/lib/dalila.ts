/**
 * Pure helpers of the Dalila mobile screen: the reply shapes of
 * platform/modules/dalila_conversation/contract.py, the request bodies and the reducer.
 * Facts come from the API and are never parsed, sorted or computed here.
 */

export type Lang = "fr" | "ar";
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
/** The languages the platform's detector can report for a spoken clip (`LanguageCode`). */
export type SpokenLanguage = "fr" | "ar" | "en" | "de" | "tr" | "aeb" | "arq" | "ayl";

const STEPS: readonly Step[] = ["governorate", "sector", "zone", "area", "ranked", "done"];
const OUTCOMES: readonly Outcome[] = [
  "question",
  "ranked",
  "fewer_than_three",
  "none_found",
  "restate",
  "fallback",
  "forgotten",
];
const TAG_KINDS: readonly TagKind[] = ["ZONE", "LOT", "CHOIX", "PDF"];
const SPOKEN_LANGUAGES: readonly SpokenLanguage[] = ["fr", "ar", "en", "de", "tr", "aeb", "arq", "ayl"];

/** As `ChoiceOption`: the key comes back, the label is written by the API in both languages. */
export interface ChoiceOption {
  key: string;
  labels: Record<Lang, string>;
  value: number | null;
}

/** As `Tag`: an opaque marker, its reference is code-owned. */
export interface Tag {
  kind: TagKind;
  ref: number | string;
}

/** As `RankedLotView`: a Decimal arrives as a JSON string, kept as written. */
export interface RankedLot {
  rank: number;
  lot_id: number;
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
  tags: Tag[];
  choices: ChoiceOption[];
  ranked: RankedLot[];
  candidates: number | null;
  outcome: Outcome;
  model_written: boolean;
  grounding_problems: string[];
  simulated: boolean;
}

/** As `SpokenReply`: the turn's reply and the reply spoken in Dalila's voice when it could be. */
export interface SpokenReply {
  reply: Reply;
  matched_choice: string | null;
  audio_b64: string | null;
  audio_mime: string | null;
  spoken: boolean;
}

/** As the voice module's `PushToTalkReply`: the visitor's own words, never stored. */
export interface PushToTalkReply {
  text: string;
  language: SpokenLanguage | null;
  audio_ms: number;
}

export interface ConversationState {
  conversationId: string | null;
  step: Step;
  reply: Reply | null;
}

export interface ConverseBody {
  device_id: string;
  conversation_id?: string;
  text?: string;
  choice?: string;
  language: Lang;
}

/** As `ResumeRequest`: opening a kept conversation, no text and no button. */
export interface ResumeBody {
  device_id: string;
  conversation_id: string;
  language: Lang;
}

/** As `SpokenRequest`: the words the visitor already read on the screen. */
export interface SpokenBody {
  device_id: string;
  conversation_id?: string;
  transcript: string;
  language: Lang;
}

export const DEVICE_ID_PATTERN = /^[A-Za-z0-9_-]{16,64}$/;
export const CONVERSATION_ID_PATTERN = /^[0-9a-f]{32}$/;
export const CHOICE_KEY_PATTERN = /^[a-z_]{1,32}:[0-9a-z_]{1,32}$/;
export const TEXT_MAX = 500;
export const INITIAL: ConversationState = { conversationId: null, step: "governorate", reply: null };

const LANGS: readonly Lang[] = ["fr", "ar"];

/** A new device id of 24 characters drawn from `random`; at least 16, as the API requires. */
export function newDeviceId(random: () => number = Math.random): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-";
  let id = "";
  for (let i = 0; i < 24; i += 1) id += alphabet[Math.floor(random() * alphabet.length)];
  return id;
}

function validLang(lang: unknown): lang is Lang {
  return typeof lang === "string" && (LANGS as readonly string[]).includes(lang);
}

/** The turn to send: exactly one of text and choice, the text trimmed and bounded. `null` when it would be refused. */
export function buildConverse(input: {
  deviceId: string;
  conversationId: string | null;
  lang: Lang;
  text?: string | null;
  choice?: string | null;
}): ConverseBody | null {
  if (!DEVICE_ID_PATTERN.test(input.deviceId) || !validLang(input.lang)) return null;
  if (input.conversationId !== null && !CONVERSATION_ID_PATTERN.test(input.conversationId)) return null;
  const text = (input.text ?? "").trim();
  const choice = (input.choice ?? "").trim();
  if ((text === "") === (choice === "")) return null;
  const body: ConverseBody = { device_id: input.deviceId, language: input.lang };
  if (input.conversationId !== null) body.conversation_id = input.conversationId;
  if (text !== "") {
    if (text.length > TEXT_MAX) return null;
    body.text = text;
  } else {
    if (!CHOICE_KEY_PATTERN.test(choice)) return null;
    body.choice = choice;
  }
  return body;
}

/** Opening a kept conversation: `null` when either id would be refused by the API. */
export function buildResume(input: {
  deviceId: string;
  conversationId: string | null;
  lang: Lang;
}): ResumeBody | null {
  if (!DEVICE_ID_PATTERN.test(input.deviceId) || !validLang(input.lang)) return null;
  if (input.conversationId === null || !CONVERSATION_ID_PATTERN.test(input.conversationId)) return null;
  return { device_id: input.deviceId, conversation_id: input.conversationId, language: input.lang };
}

/** A spoken turn: the transcript the visitor saw, 1 to 500 characters once trimmed. `null` when it would be refused. */
export function buildSpoken(input: {
  deviceId: string;
  conversationId: string | null;
  lang: Lang;
  transcript: string;
}): SpokenBody | null {
  if (!DEVICE_ID_PATTERN.test(input.deviceId) || !validLang(input.lang)) return null;
  if (input.conversationId !== null && !CONVERSATION_ID_PATTERN.test(input.conversationId)) return null;
  const transcript = input.transcript.trim();
  if (transcript.length < 1 || transcript.length > TEXT_MAX) return null;
  const body: SpokenBody = { device_id: input.deviceId, transcript, language: input.lang };
  if (input.conversationId !== null) body.conversation_id = input.conversationId;
  return body;
}

/** The next state of the screen after a reply: the conversation id is kept, the step and cards replaced. */
export function applyReply(_state: ConversationState, reply: Reply): ConversationState {
  return { conversationId: reply.conversation_id, step: reply.step, reply };
}

/** A conversation the visitor forgot: nothing of it is kept on the screen. */
export function forgotten(): ConversationState {
  return { ...INITIAL, reply: null };
}

/** The button to show in a language: the API writes both, the screen never translates a choice itself. */
export function labelOf(option: ChoiceOption, lang: Lang): string {
  return option.labels[lang] ?? option.labels.fr;
}

/** The recorded name of a lot's zone in the visitor's language, as data; the other language when one is missing. */
export function zoneName(lot: RankedLot, lang: Lang): string {
  const name = lang === "ar" ? (lot.zone_name_ar ?? lot.zone_name_fr) : (lot.zone_name_fr ?? lot.zone_name_ar);
  return name ?? "";
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function nullableNumber(value: unknown): boolean {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

function nullableString(value: unknown): boolean {
  return value === null || typeof value === "string";
}

function isTag(value: unknown): value is Tag {
  return (
    isRecord(value) &&
    typeof value.kind === "string" &&
    (TAG_KINDS as readonly string[]).includes(value.kind) &&
    (typeof value.ref === "number" || typeof value.ref === "string")
  );
}

function isChoice(value: unknown): value is ChoiceOption {
  return (
    isRecord(value) &&
    typeof value.key === "string" &&
    isRecord(value.labels) &&
    typeof value.labels.fr === "string" &&
    typeof value.labels.ar === "string" &&
    nullableNumber(value.value)
  );
}

function isRankedLot(value: unknown): value is RankedLot {
  return (
    isRecord(value) &&
    typeof value.rank === "number" &&
    typeof value.lot_id === "number" &&
    nullableNumber(value.zone_code) &&
    nullableString(value.zone_name_fr) &&
    nullableString(value.zone_name_ar) &&
    nullableNumber(value.area) &&
    typeof value.score === "string" &&
    typeof value.max_score === "string"
  );
}

/** A reply shape check: a body that is not a reply is shown as unavailable, never rendered half-way. */
export function isReply(value: unknown): value is Reply {
  if (!isRecord(value)) return false;
  return (
    typeof value.conversation_id === "string" &&
    CONVERSATION_ID_PATTERN.test(value.conversation_id) &&
    typeof value.step === "string" &&
    (STEPS as readonly string[]).includes(value.step) &&
    typeof value.outcome === "string" &&
    (OUTCOMES as readonly string[]).includes(value.outcome) &&
    typeof value.text === "string" &&
    typeof value.model_written === "boolean" &&
    typeof value.simulated === "boolean" &&
    Array.isArray(value.tags) &&
    value.tags.every(isTag) &&
    Array.isArray(value.choices) &&
    value.choices.every(isChoice) &&
    Array.isArray(value.ranked) &&
    value.ranked.every(isRankedLot) &&
    nullableNumber(value.candidates) &&
    Array.isArray(value.grounding_problems)
  );
}

export function isSpokenReply(value: unknown): value is SpokenReply {
  if (!isRecord(value)) return false;
  return (
    isReply(value.reply) &&
    typeof value.spoken === "boolean" &&
    nullableString(value.matched_choice) &&
    nullableString(value.audio_b64) &&
    (value.audio_mime === null || value.audio_mime === "audio/wav")
  );
}

export function isPushToTalkReply(value: unknown): value is PushToTalkReply {
  if (!isRecord(value)) return false;
  return (
    typeof value.text === "string" &&
    typeof value.audio_ms === "number" &&
    Number.isInteger(value.audio_ms) &&
    value.audio_ms >= 0 &&
    (value.language === null ||
      value.language === undefined ||
      (typeof value.language === "string" && (SPOKEN_LANGUAGES as readonly string[]).includes(value.language)))
  );
}
