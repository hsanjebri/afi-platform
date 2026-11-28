export type DataTableRow = { key: string; cells: string[] };

type DataTableProps = {
  id: string;
  summary: string;
  caption: string;
  columns: string[];
  rows: DataTableRow[];
};

export function DataTable({ id, summary, caption, columns, rows }: DataTableProps) {
  return (
    <details className="data-table" id={id}>
      <summary>{summary}</summary>
      <table>
        <caption>{caption}</caption>
        <thead>
          <tr>
            {columns.map((column, index) => (
              <th key={index} scope="col">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} data-row={row.key}>
              {row.cells.map((cell, index) => (
                <td key={index}>{cell}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

const ENTITIES: Record<string, string> = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#x27;": "'",
  "&#39;": "'",
};

function decode(text: string): string {
  return text.replace(/&(?:amp|lt|gt|quot|#x27|#39);/g, (entity) => ENTITIES[entity] ?? entity);
}

function stripTags(html: string): string {
  return decode(html.replace(/<[^>]*>/g, ""));
}

function escapeRegExp(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Test helper: the cell texts of the table row carrying data-row={rowKey}.
export function rowCellsFromHtml(html: string, rowKey: string): string[] {
  const escaped = escapeRegExp(rowKey.replace(/&/g, "&amp;").replace(/"/g, "&quot;"));
  const row = new RegExp(`<tr[^>]*\\sdata-row="${escaped}"[^>]*>([\\s\\S]*?)</tr>`).exec(html);
  if (!row) return [];
  return [...row[1].matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map((cell) => stripTags(cell[1]));
}

// Test helper: every <text class="datum" data-row=...> drawn in an SVG; ticks are ignored.
export function datumTexts(html: string): { row: string; text: string }[] {
  const found: { row: string; text: string }[] = [];
  for (const match of html.matchAll(/<text\b([^>]*)>([\s\S]*?)<\/text>/g)) {
    const attrs = match[1];
    const classes = /\sclass="([^"]*)"/.exec(` ${attrs}`)?.[1].split(/\s+/) ?? [];
    if (!classes.includes("datum")) continue;
    const row = /\sdata-row="([^"]*)"/.exec(` ${attrs}`)?.[1] ?? "";
    found.push({ row: decode(row), text: stripTags(match[2]) });
  }
  return found;
}
