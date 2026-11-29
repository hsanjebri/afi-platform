import type { ReactNode } from "react";

import type { ReplyBlock, ReplyCitationView } from "@/lib/reply-blocks";

import "./reply-blocks.css";

type ReplyBlocksProps = {
  blocks: ReplyBlock[];
  /** Briefing display: « AO 4, lot 2 : … » items split into a lot and the rest; no wrapper element. */
  splitItems?: boolean;
  className?: string;
};

/** « AO 4, lot 2 : J120, échéance… » as the lot and the rest; a line without a label stays whole. Display only. */
function splitLine(line: string): [string, string | null] {
  const match = /^(.{1,40}?)\s?:\s(.+)$/su.exec(line);
  return match ? [match[1], match[2]] : [line, null];
}

type Group =
  | { type: "paragraph"; text: string }
  | { type: "list"; items: string[] }
  | { type: "table"; columns: string[]; rows: string[][] };

function group(blocks: ReplyBlock[]): Group[] {
  const groups: Group[] = [];
  for (const block of blocks) {
    const last = groups[groups.length - 1];
    if (block.type === "item") {
      if (last && last.type === "list") last.items.push(block.text);
      else groups.push({ type: "list", items: [block.text] });
    } else if (block.type === "table") {
      if (block.columns.length > 0 && block.rows.length > 0) {
        groups.push({ type: "table", columns: block.columns, rows: block.rows });
      }
    } else groups.push({ type: "paragraph", text: block.text });
  }
  return groups;
}

/** Blocks in the order given: consecutive items share one list, tables carry their header cells. */
export function ReplyBlocks({ blocks, splitItems = false, className }: ReplyBlocksProps) {
  const body = group(blocks).map((g, i): ReactNode => {
    if (g.type === "paragraph") {
      return (
        <p key={i} dir="auto">
          {g.text}
        </p>
      );
    }
    if (g.type === "table") {
      return (
        <table key={i} className="reply-table">
          <thead>
            <tr>
              {g.columns.map((c, j) => (
                <th key={j} scope="col" dir="auto">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {g.rows.map((row, r) => (
              <tr key={r}>
                {row.map((cell, j) => (
                  <td key={j} dir="auto">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      );
    }
    return (
      <ul key={i}>
        {g.items.map((item, j) => {
          const [head, rest] = splitItems ? splitLine(item) : [item, null];
          return (
            <li key={j} dir="auto">
              {rest === null ? (
                item
              ) : (
                <>
                  <span className="brief-lot">{head}</span>
                  <span className="brief-line">{rest}</span>
                </>
              )}
            </li>
          );
        })}
      </ul>
    );
  });
  if (splitItems) return <>{body}</>;
  return <div className={className ? `reply-blocks ${className}` : "reply-blocks"}>{body}</div>;
}

type ReplyCitationsProps = {
  citations: ReplyCitationView[];
  /** Translated label of each citation label. */
  labels: Record<ReplyCitationView["label"], string>;
  /** Translated short label before a page number; "p." when absent. */
  pageLabel?: string;
};

/** Sources of a reply. Every field is shown as text, never as HTML. */
export function ReplyCitations({ citations, labels, pageLabel }: ReplyCitationsProps) {
  if (citations.length === 0) return null;
  return (
    <ul className="reply-citations">
      {citations.map((c, i) => {
        const place = [c.document, c.page !== null ? `${pageLabel ?? "p."} ${c.page}` : null].filter(Boolean).join(", ");
        const legal = [c.article, c.version].filter(Boolean).join(" ");
        return (
          <li key={i}>
            <span className="reply-citation-title" dir="auto">
              {c.title}
            </span>
            {c.url ? (
              <a href={c.url} rel="noopener noreferrer" target="_blank">
                {c.url}
              </a>
            ) : null}
            {place !== "" ? <span dir="auto">{place}</span> : null}
            {legal !== "" ? <span dir="auto">{legal}</span> : null}
            <span className="reply-citation-label">{labels[c.label]}</span>
            {c.excerpt !== "" ? <blockquote dir="auto">{c.excerpt}</blockquote> : null}
          </li>
        );
      })}
    </ul>
  );
}
