import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ReplyBlocks, ReplyCitations } from "@/components/reply-blocks";
import { isCitation, isReplyBlock, textToBlocks, type ReplyCitationView } from "@/lib/reply-blocks";

const labels = { legal: "Légal", contractual: "Contractuel", internal: "Interne", recommendation: "Conseil" };

const citation: ReplyCitationView = {
  kind: "source_page",
  title: "Page AFI",
  url: "https://afi.example/page",
  document: "Guide",
  page: 3,
  article: "Art. 5",
  version: "v2",
  excerpt: "Texte cité",
  fetched_at: null,
  label: "legal",
};

describe("ReplyBlocks", () => {
  it("renders a table with one header cell per column", () => {
    const html = renderToStaticMarkup(
      <ReplyBlocks blocks={[{ type: "table", columns: ["A", "B", "C"], rows: [["1", "2", "3"]] }]} />,
    );
    expect(html.match(/<th scope="col"/g)).toHaveLength(3);
    expect(html).toContain('class="reply-table"');
    expect(html.match(/<td /g)).toHaveLength(3);
  });

  it("renders nothing for an empty table", () => {
    expect(renderToStaticMarkup(<ReplyBlocks blocks={[{ type: "table", columns: ["A"], rows: [] }]} />)).not.toContain(
      "<table",
    );
    expect(renderToStaticMarkup(<ReplyBlocks blocks={[{ type: "table", columns: [], rows: [["x"]] }]} />)).not.toContain(
      "<table",
    );
  });

  it("keeps dir=auto on Arabic text", () => {
    const html = renderToStaticMarkup(
      <ReplyBlocks
        blocks={[
          { type: "paragraph", text: "مرحبا" },
          { type: "item", text: "قطعة" },
          { type: "table", columns: ["عمود"], rows: [["قيمة"]] },
        ]}
      />,
    );
    expect(html).toContain('<p dir="auto">مرحبا</p>');
    expect(html).toContain('<li dir="auto">قطعة</li>');
    expect(html).toContain('<th scope="col" dir="auto">عمود</th>');
    expect(html).toContain('<td dir="auto">قيمة</td>');
  });

  it("groups consecutive items in one list and splits them only on request", () => {
    const blocks = textToBlocks("Deux.\n• AO 1, lot 1 : risque\n• autre");
    const plain = renderToStaticMarkup(<ReplyBlocks blocks={blocks} />);
    expect(plain.match(/<ul>/g)).toHaveLength(1);
    expect(plain).not.toContain("brief-lot");
    const split = renderToStaticMarkup(<ReplyBlocks blocks={blocks} splitItems />);
    expect(split).toContain('<span class="brief-lot">AO 1, lot 1</span><span class="brief-line">risque</span>');
    expect(split).not.toContain("reply-blocks");
  });
});

describe("ReplyCitations", () => {
  it("escapes an excerpt holding a script", () => {
    const html = renderToStaticMarkup(
      <ReplyCitations citations={[{ ...citation, excerpt: "<script>alert(1)</script>" }]} labels={labels} />,
    );
    expect(html).not.toContain("<script>");
    expect(html).toContain("&lt;script&gt;");
  });

  it("renders no link without a url", () => {
    const html = renderToStaticMarkup(<ReplyCitations citations={[{ ...citation, url: null }]} labels={labels} />);
    expect(html).not.toContain("<a ");
    expect(html).toContain("Page AFI");
  });

  it("renders a safe link, the label badge, and article with version", () => {
    const html = renderToStaticMarkup(<ReplyCitations citations={[citation]} labels={labels} />);
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain("Légal");
    expect(html).toContain("Art. 5 v2");
    expect(html).toContain("<blockquote");
  });

  it("renders nothing for no citation", () => {
    expect(renderToStaticMarkup(<ReplyCitations citations={[]} labels={labels} />)).toBe("");
  });
});

describe("guards", () => {
  it("accepts well-formed blocks and citations only", () => {
    expect(isReplyBlock({ type: "table", columns: ["a"], rows: [["b"]] })).toBe(true);
    expect(isReplyBlock({ type: "table", columns: ["a"], rows: [[1]] })).toBe(false);
    expect(isReplyBlock({ type: "html", text: "x" })).toBe(false);
    expect(isCitation(citation)).toBe(true);
    expect(isCitation({ ...citation, label: "other" })).toBe(false);
  });
});

describe("isCitation url scheme", () => {
  const base = { kind: "source_page", title: "t", url: null, document: null, page: null, article: null,
    version: null, excerpt: "e", fetched_at: null, label: "legal" };
  it("accepts a null or http(s) url and refuses any other scheme", () => {
    expect(isCitation(base)).toBe(true);
    expect(isCitation({ ...base, url: "https://example.org/a" })).toBe(true);
    expect(isCitation({ ...base, url: "javascript:alert(1)" })).toBe(false);
    expect(isCitation({ ...base, url: "data:text/html,x" })).toBe(false);
  });
});

describe("ReplyCitations page label", () => {
  const c = { kind: "zone_document", title: "T", url: null, document: "Cahier", page: 4, article: null,
    version: null, excerpt: "e", fetched_at: null, label: "legal" } as const;
  const labels = { legal: "L", contractual: "C", internal: "I", recommendation: "R" };
  it("uses p. by default and the given label otherwise", () => {
    expect(renderToStaticMarkup(<ReplyCitations citations={[c]} labels={labels} />)).toContain("Cahier, p. 4");
    expect(renderToStaticMarkup(<ReplyCitations citations={[c]} labels={labels} pageLabel="ص." />)).toContain("Cahier, ص. 4");
  });
});
