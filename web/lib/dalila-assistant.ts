/**
 * Pure helpers of the Dalila free-text assistant: the reply shapes of the assistant API, the request body, the
 * strict guards and the kept conversation. Every fact and every string arrives written by the API and is shown
 * as text, never parsed, computed or rendered as HTML.
 */
import {
  CONVERSATION_ID_PATTERN,
  LANGUAGES,
  TEXT_MAX,
  isReply,
  type ChoiceOption,
  type Lang,
  type Reply,
} from "./dalila-conversation";
import { isCitation, isReplyBlock, type ReplyBlock, type ReplyCitationView } from "./reply-blocks";

export const ASSISTANT_STORAGE_KEY = "afr.dalila.assistant";

export type AssistantRoute =
  | "find_land"
  | "guided_choice"
  | "zone_facts"
  | "lot_facts"
  | "compare_lots"
  | "next_lot"
  | "activity"
  | "equipment"
  | "knowledge"
  | "incentives"
  | "study"
  | "unclear";

export type AssistantOutcome =
  | "answered"
  | "code_answer"
  | "guided"
  | "needs_input"
  | "no_written_source"
  | "off_topic"
  | "unavailable";

export type Channel = "web" | "widget" | "mobile" | "unknown";
export type StudyLang = "fr" | "ar" | "en";

export interface AssistantFocus {
  zone_code: number | null;
  lot_ids: number[];
}

export interface AssistantStudy {
  lot_id: number;
  lang: StudyLang;
}

/** As `AssistantReply`. */
export interface AssistantReply {
  conversation_id: string;
  route: AssistantRoute;
  outcome: AssistantOutcome;
  text: string;
  language: Lang;
  script: "latin" | "arabic";
  model_written: boolean;
  grounding_problems: string[];
  blocks: ReplyBlock[];
  citations: ReplyCitationView[];
  guided: Reply | null;
  choices: ChoiceOption[];
  focus: AssistantFocus;
  study: AssistantStudy | null;
  simulated: boolean;
}

/** As the spoken route's answer: the turn's reply, and the same checked text as audio when it could be spoken. */
export interface SpokenAssistantReply {
  reply: AssistantReply;
  audio_b64: string | null;
  audio_mime: string | null;
  spoken: boolean;
}

export interface AssistantRequestBody {
  device_id: string;
  conversation_id: string | null;
  text: string | null;
  choice: string | null;
  language: Lang;
  channel: "web";
}

export const ROUTES: readonly string[] = [
  "find_land",
  "guided_choice",
  "zone_facts",
  "lot_facts",
  "compare_lots",
  "next_lot",
  "activity",
  "equipment",
  "knowledge",
  "incentives",
  "study",
  "off_topic",
  "unclear",
];
export const OUTCOMES: readonly string[] = [
  "answered",
  "code_answer",
  "guided",
  "needs_input",
  "no_written_source",
  "off_topic",
  "unavailable",
];
const STUDY_LANGS: readonly string[] = ["fr", "ar", "en"];
/** A link that may be shown: an absolute http(s) address. `javascript:`, `data:` and the like are refused. */
const SAFE_URL = /^https?:\/\//i;

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((v) => typeof v === "string");
}

function isChoice(value: unknown): value is ChoiceOption {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.key === "string" && typeof v.labels === "object" && v.labels !== null;
}

function isFocus(value: unknown): value is AssistantFocus {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    (v.zone_code === null || typeof v.zone_code === "number") &&
    Array.isArray(v.lot_ids) &&
    v.lot_ids.every((id) => typeof id === "number")
  );
}

function isStudy(value: unknown): value is AssistantStudy {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.lot_id === "number" && typeof v.lang === "string" && STUDY_LANGS.includes(v.lang);
}

/** A citation the screen may show: the shared shape, and a link only when it is an http(s) address. */
function isSafeCitation(value: unknown): value is ReplyCitationView {
  return isCitation(value) && (value.url === null || SAFE_URL.test(value.url));
}

/** Strict shape check: a body that is not a whole reply is shown as unavailable, never rendered half-way. */
export function isAssistantReply(value: unknown): value is AssistantReply {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.conversation_id === "string" &&
    CONVERSATION_ID_PATTERN.test(v.conversation_id) &&
    typeof v.route === "string" &&
    ROUTES.includes(v.route) &&
    typeof v.outcome === "string" &&
    OUTCOMES.includes(v.outcome) &&
    typeof v.text === "string" &&
    typeof v.language === "string" &&
    (LANGUAGES as readonly string[]).includes(v.language) &&
    (v.script === "latin" || v.script === "arabic") &&
    typeof v.model_written === "boolean" &&
    isStringArray(v.grounding_problems) &&
    Array.isArray(v.blocks) &&
    v.blocks.every(isReplyBlock) &&
    Array.isArray(v.citations) &&
    v.citations.every(isSafeCitation) &&
    (v.guided === null || isReply(v.guided)) &&
    Array.isArray(v.choices) &&
    v.choices.every(isChoice) &&
    isFocus(v.focus) &&
    (v.study === null || isStudy(v.study)) &&
    typeof v.simulated === "boolean"
  );
}

export function isSpokenAssistantReply(value: unknown): value is SpokenAssistantReply {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    isAssistantReply(v.reply) &&
    typeof v.spoken === "boolean" &&
    (v.audio_b64 === null || typeof v.audio_b64 === "string") &&
    (v.audio_mime === null || typeof v.audio_mime === "string")
  );
}

/** The turn to send: exactly one of text and choice, the text trimmed to 1..500 characters. `null` otherwise. */
export function buildAskRequest(input: {
  deviceId: string;
  conversationId: string | null;
  language: Lang;
  text?: string | null;
  choice?: string | null;
}): AssistantRequestBody | null {
  const text = (input.text ?? "").trim();
  const choice = (input.choice ?? "").trim();
  if ((text === "") === (choice === "")) return null;
  if (text !== "" && [...text].length > TEXT_MAX) return null;
  return {
    device_id: input.deviceId,
    conversation_id: input.conversationId,
    text: text !== "" ? text : null,
    choice: choice !== "" ? choice : null,
    language: input.language,
    channel: "web",
  };
}

/** The assistant conversation id kept in the browser, if it matches the API pattern; safe when storage is refused. */
export function keptAssistantConversation(storage: Pick<Storage, "getItem">): string | null {
  try {
    const kept = storage.getItem(ASSISTANT_STORAGE_KEY);
    return kept !== null && CONVERSATION_ID_PATTERN.test(kept) ? kept : null;
  } catch {
    return null;
  }
}

/** Keep the conversation id so a reload continues the dialogue; `null` forgets it. Never throws. */
export function rememberAssistantConversation(
  storage: Pick<Storage, "setItem" | "removeItem">,
  id: string | null,
): void {
  try {
    if (id === null) storage.removeItem(ASSISTANT_STORAGE_KEY);
    else storage.setItem(ASSISTANT_STORAGE_KEY, id);
  } catch {
    // Private mode or quota: the conversation simply does not survive a reload.
  }
}

/** The link to the study PDF of a lot, served by the web route that forwards it from the API. */
export function studyHref(study: AssistantStudy): string {
  return `/api/dalila/study?lot_id=${encodeURIComponent(String(study.lot_id))}&lang=${encodeURIComponent(study.lang)}`;
}

export interface RankedTableLabels {
  rank: string;
  lot: string;
  zone: string;
  area: string;
  score: string;
}

/** The three ranked lots of the guided reply as one table block, or null when there is none. Strings come from the API. */
export function rankedTable(reply: AssistantReply, labels: RankedTableLabels): ReplyBlock | null {
  const ranked = reply.guided?.ranked ?? [];
  if (ranked.length === 0) return null;
  const arabic = reply.language === "ar";
  return {
    type: "table",
    columns: [labels.rank, labels.lot, labels.zone, labels.area, labels.score],
    rows: ranked.map((lot) => {
      const zone = (arabic ? (lot.zone_name_ar ?? lot.zone_name_fr) : (lot.zone_name_fr ?? lot.zone_name_ar)) ?? "";
      return [String(lot.rank), String(lot.lot_id), zone, lot.area === null ? "" : String(lot.area), `${lot.score}/${lot.max_score}`];
    }),
  };
}

/** The empty state of an assistant turn (kept out of the "use server" actions file, which may export only async functions). */
export const INITIAL_ASSISTANT_TURN = { reply: null, error: null, text: "" } as const;
