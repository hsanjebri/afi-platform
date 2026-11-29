import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { TagChip } from "@/components/dalila/tag-chip";
import type { Tag } from "@/lib/dalila-conversation";

const t = (key: string) =>
  ({ "tags.LOT": "Lot", "tags.PDF": "Fiche", pdfSoon: "bientôt" })[key] ?? key;

const html = (tag: Tag) => renderToStaticMarkup(<TagChip tag={tag} t={t} />);
const text = (markup: string) => markup.replace(/<!-- -->/g, "").replace(/<[^>]+>/g, "");

describe("TagChip", () => {
  it("shows the label, not the id", () => {
    const markup = html({ kind: "LOT", ref: 1002, label: "A1" });
    expect(text(markup)).toBe("Lot · A1");
    expect(markup).not.toContain("1002");
    expect(markup).toContain('class="tag-chip pv-chip"');
    expect(markup).toContain('data-kind="LOT"');
  });

  it("falls back to the ref when the label is absent, null or blank", () => {
    for (const label of [undefined, null, "  "]) {
      expect(text(html({ kind: "LOT", ref: 1002, label }))).toBe("Lot · 1002");
    }
  });

  it("keeps the soon note on the PDF chip", () => {
    const markup = html({ kind: "PDF", ref: "sheet", label: null });
    expect(text(markup)).toBe("Fiche · sheet · bientôt");
    expect(markup).toContain('aria-disabled="true"');
  });
});
