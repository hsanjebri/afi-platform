"use client";

import type { Tag } from "@/lib/dalila-conversation";

type Translate = (key: string, values?: Record<string, string | number>) => string;

/** One chip per code-owned tag; the PDF tag points at a sheet that is not built yet, so it is disabled. */
export function TagChip({ tag, t }: { tag: Tag; t: Translate }) {
  const soon = tag.kind === "PDF";
  const label = tag.label?.trim() ? tag.label : String(tag.ref);
  return (
    <span className="tag-chip pv-chip" data-kind={tag.kind} aria-disabled={soon ? true : undefined}>
      {t(`tags.${tag.kind}`)} · {label}
      {soon && <span className="tag-note"> · {t("pdfSoon")}</span>}
    </span>
  );
}

/** The chips of a reply, in the order the API wrote them. */
export function TagChips({ tags, t }: { tags: Tag[]; t: Translate }) {
  if (tags.length === 0) return null;
  return (
    <ul className="tag-list" aria-label={t("tagsLabel")}>
      {tags.map((tag) => (
        <li key={`${tag.kind}-${String(tag.ref)}`}>
          <TagChip tag={tag} t={t} />
        </li>
      ))}
    </ul>
  );
}
