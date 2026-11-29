export type ReplyBlock =
  | { type: "paragraph" | "item"; text: string }
  | { type: "table"; columns: string[]; rows: string[][] };

export type CitationLabel = "legal" | "contractual" | "internal" | "recommendation";

export interface ReplyCitationView {
  kind: "source_page" | "zone_document" | "catalogue";
  title: string;
  url: string | null;
  document: string | null;
  page: number | null;
  article: string | null;
  version: string | null;
  excerpt: string;
  fetched_at: string | null;
  label: CitationLabel;
}

const BULLET = "• ";

/** Lines starting with a bullet become items, other non-empty lines paragraphs, in the order returned. */
export function textToBlocks(text: string): ReplyBlock[] {
  const blocks: ReplyBlock[] = [];
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (line === "") continue;
    if (line.startsWith(BULLET)) blocks.push({ type: "item", text: line.slice(BULLET.length).trim() });
    else blocks.push({ type: "paragraph", text: line });
  }
  return blocks;
}

function isStringArray(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((v) => typeof v === "string");
}

export function isReplyBlock(value: unknown): value is ReplyBlock {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  if (v.type === "paragraph" || v.type === "item") return typeof v.text === "string";
  if (v.type === "table") {
    return isStringArray(v.columns) && Array.isArray(v.rows) && v.rows.every(isStringArray);
  }
  return false;
}

const KINDS = ["source_page", "zone_document", "catalogue"];
const LABELS = ["legal", "contractual", "internal", "recommendation"];

function nullableString(value: unknown): boolean {
  return value === null || typeof value === "string";
}

export function isCitation(value: unknown): value is ReplyCitationView {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.kind === "string" &&
    KINDS.includes(v.kind) &&
    typeof v.title === "string" &&
    (v.url === null || (typeof v.url === "string" && /^https?:\/\//i.test(v.url))) &&
    nullableString(v.document) &&
    (v.page === null || typeof v.page === "number") &&
    nullableString(v.article) &&
    nullableString(v.version) &&
    typeof v.excerpt === "string" &&
    nullableString(v.fetched_at) &&
    typeof v.label === "string" &&
    LABELS.includes(v.label)
  );
}
