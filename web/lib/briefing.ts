/**
 * Shapes for the DG briefing screen (proc_assistant briefing route, proc_drafts synthesis): types, role
 * gates, the question check, the error mapping and the reply view. Pure: lines, figures and labels come
 * from the API and are never parsed, sorted or computed here.
 */
import type { Role } from "./roles";

export type BriefingOutcome =
  | "answered"
  | "code_answer"
  | "needs_input"
  | "out_of_scope"
  | "refused"
  | "unavailable"
  | "tool_failed"
  | "draft_prepared";

/** As `BriefingReply` in platform/modules/proc_assistant/contract.py (the fields the screen reads). */
export interface BriefingReply {
  text: string;
  outcome: BriefingOutcome;
  language: string;
  route: string | null;
  model_written: boolean;
}

/** The fields of a `Draft` (proc_drafts) the screen shows. */
export interface DraftSummary {
  id: number;
  kind: string;
  title: string;
  label: string;
  status: string;
}

/** The longest question the API accepts (BriefingRequest.question in proc_assistant/contract.py). */
export const QUESTION_MAX = 4000;

export type SuggestionTopic = "at_risk" | "alerts" | "save_all" | "portfolio";
export type SuggestionKey = "critical" | "alerts" | "save" | "portfolio";

/** The suggested questions: each sends a topic, answered by code without a model. */
export const SUGGESTIONS: readonly { key: SuggestionKey; topic: SuggestionTopic }[] = [
  { key: "critical", topic: "at_risk" },
  { key: "alerts", topic: "alerts" },
  { key: "save", topic: "save_all" },
  { key: "portfolio", topic: "portfolio" },
];

/** Who may ask: the roles of READ_TENDERS in platform/app/access.py. */
export const BRIEFING_ROLES: readonly Role[] = [
  "procurement_officer",
  "committee_secretariat",
  "evaluation_member",
  "technical",
  "finance",
  "director_general",
];

/** Who may prepare the synthesis: the roles of DRAFT_EDITORS in platform/app/access.py. */
export const SYNTHESIS_ROLES: readonly Role[] = ["procurement_officer", "committee_secretariat", "director_general"];

export function canBrief(roles: readonly Role[]): boolean {
  return roles.some((r) => BRIEFING_ROLES.includes(r));
}

export function canPrepareSynthesis(roles: readonly Role[]): boolean {
  return roles.some((r) => SYNTHESIS_ROLES.includes(r));
}

/** The question to send (trimmed), or why it cannot be sent. Length is counted in characters, as the API does. */
export function cleanQuestion(raw: unknown): string | "empty" | "too_long" {
  if (typeof raw !== "string") return "empty";
  const q = raw.trim();
  if (q === "") return "empty";
  if ([...q].length > QUESTION_MAX) return "too_long";
  return q;
}

export function isSuggestionTopic(x: unknown): x is SuggestionTopic {
  return typeof x === "string" && SUGGESTIONS.some((s) => s.topic === x);
}

const OUTCOMES: readonly string[] = [
  "answered",
  "code_answer",
  "needs_input",
  "out_of_scope",
  "refused",
  "unavailable",
  "tool_failed",
  "draft_prepared",
];

/** True when a parsed response has the shape of a briefing reply (checked before the screen renders it). */
export function isBriefingReply(x: unknown): x is BriefingReply {
  if (typeof x !== "object" || x === null) return false;
  const v = x as Record<string, unknown>;
  return (
    typeof v.text === "string" &&
    typeof v.outcome === "string" &&
    OUTCOMES.includes(v.outcome) &&
    typeof v.model_written === "boolean"
  );
}

export function isDraftSummary(x: unknown): x is DraftSummary {
  if (typeof x !== "object" || x === null) return false;
  const v = x as Record<string, unknown>;
  return (
    typeof v.id === "number" &&
    Number.isInteger(v.id) &&
    typeof v.kind === "string" &&
    typeof v.title === "string" &&
    typeof v.label === "string" &&
    typeof v.status === "string"
  );
}

export type BriefingError = "invalid" | "forbidden" | "unavailable";

/** What a refused question means to the screen; status 0 means the API could not be reached. */
export function briefingError(status: number): BriefingError {
  if (status === 400 || status === 422) return "invalid";
  if (status === 401 || status === 403) return "forbidden";
  return "unavailable";
}

export type SynthesisError = "noData" | "forbidden" | "unavailable";

/** What a refused synthesis means to the screen: 409 is « no data to build it from ». */
export function synthesisError(status: number): SynthesisError {
  if (status === 409) return "noData";
  if (status === 401 || status === 403) return "forbidden";
  return "unavailable";
}

export interface Block {
  type: "paragraph" | "item" | "table";
  text: string;
  rows?: string[][]; // for table blocks: tab-separated cells parsed into 2D array
}

export type ReplyView =
  | { kind: "answer"; caption: "model" | "code"; blocks: Block[] }
  | { kind: "unavailable"; text: string }
  | { kind: "note"; text: string };

const BULLET = "• ";
const TABLE_MARKER = "§TABLE§";

/** Lines starting with a bullet become items, lines starting with §TABLE§ start a table block.
 * Other non-empty lines are paragraphs, in the order returned. */
function toBlocks(text: string): Block[] {
  const blocks: Block[] = [];
  const lines = text.split("\n");
  let i = 0;

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trim();

    if (line === "") {
      i++;
      continue;
    }

    // Check for table marker
    if (line === TABLE_MARKER && i + 1 < lines.length) {
      // Collect table rows until we hit an empty line or end.
      // Do NOT trim row lines before splitting: trimming drops padding empty cells and shifts columns.
      const rows: string[][] = [];
      i++;
      while (i < lines.length) {
        const rowLine = lines[i]; // raw, no trim
        if (rowLine.trim() === "") break;
        rows.push(rowLine.split("\t"));
        i++;
      }
      if (rows.length > 0) {
        blocks.push({ type: "table", text: "", rows });
      }
      continue;
    }

    // Handle bullets
    if (line.startsWith(BULLET)) {
      blocks.push({ type: "item", text: line.slice(BULLET.length).trim() });
    } else {
      blocks.push({ type: "paragraph", text: line });
    }

    i++;
  }

  return blocks;
}

/** What the screen shows for a reply: the unavailable rule (tool failure, empty text) is decided here. */
export function replyView(reply: BriefingReply): ReplyView {
  if (reply.outcome === "unavailable" || reply.outcome === "tool_failed") {
    return { kind: "unavailable", text: reply.text };
  }
  if (reply.text.trim() === "") return { kind: "unavailable", text: "" };
  if (reply.outcome === "needs_input" || reply.outcome === "out_of_scope" || reply.outcome === "refused") {
    return { kind: "note", text: reply.text };
  }
  return { kind: "answer", caption: reply.model_written ? "model" : "code", blocks: toBlocks(reply.text) };
}

export function documentHref(id: number): string {
  return `/api/drafts/${id}/document`;
}

/** The synthesis can follow a reply that exists and is not « unavailable ». */
export function offersSynthesis(view: ReplyView | null): boolean {
  return view !== null && view.kind !== "unavailable";
}
