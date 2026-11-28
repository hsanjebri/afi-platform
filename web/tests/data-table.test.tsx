import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { DataTable, datumTexts, rowCellsFromHtml } from "@/components/rassed/data-table";

const html = renderToStaticMarkup(
  <DataTable
    id="t1"
    summary="Voir les données"
    caption="Durées par étape"
    columns={["Étape", "Cas"]}
    rows={[
      { key: "7", cells: ["Ouverture", "12"] },
      { key: "8", cells: ["A & B", "3"] },
    ]}
  />,
);

describe("DataTable", () => {
  it("renders a details with a summary, a caption and scoped header cells", () => {
    expect(html).toMatch(/^<details[^>]*id="t1"/);
    expect(html).toContain("<summary>Voir les données</summary>");
    expect(html).toContain("<caption>Durées par étape</caption>");
    expect(html.match(/<th scope="col">/g)).toHaveLength(2);
  });

  it("renders one tr per row with its data-row", () => {
    expect(html).toContain('data-row="7"');
    expect(html).toContain('data-row="8"');
    expect(html.match(/<tr data-row=/g)).toHaveLength(2);
  });

  it("rowCellsFromHtml returns the cells of the named row", () => {
    expect(rowCellsFromHtml(html, "7")).toEqual(["Ouverture", "12"]);
    expect(rowCellsFromHtml(html, "8")).toEqual(["A & B", "3"]);
    expect(rowCellsFromHtml(html, "9")).toEqual([]);
  });

  it("datumTexts finds text.datum elements and ignores text.tick", () => {
    const svg = renderToStaticMarkup(
      <svg>
        <text className="tick">Jan</text>
        <text className="datum" data-row="7">
          12
        </text>
        <text className="datum small" data-row="8">
          3
        </text>
      </svg>,
    );
    expect(datumTexts(svg)).toEqual([
      { row: "7", text: "12" },
      { row: "8", text: "3" },
    ]);
  });
});
