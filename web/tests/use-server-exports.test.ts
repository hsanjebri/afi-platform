import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const ROOT = join(__dirname, "..");
const DIRS = ["app", "lib", "components"];

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" ? [] : sources(path);
    return /\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

function isUseServer(file: ts.SourceFile): boolean {
  const first = file.statements[0];
  return (
    first !== undefined &&
    ts.isExpressionStatement(first) &&
    ts.isStringLiteral(first.expression) &&
    first.expression.text === "use server"
  );
}

const hasModifier = (node: ts.Node, kind: ts.SyntaxKind) =>
  ts.canHaveModifiers(node) && (ts.getModifiers(node) ?? []).some((m) => m.kind === kind);

/** Every exported value of a "use server" file that is not an async function declared in it. */
function violations(text: string, name: string): string[] {
  const file = ts.createSourceFile(name, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const asyncFunctions = new Set<string>();
  for (const s of file.statements) {
    if (ts.isFunctionDeclaration(s) && s.name && hasModifier(s, ts.SyntaxKind.AsyncKeyword)) {
      asyncFunctions.add(s.name.text);
    }
  }
  const bad: string[] = [];
  for (const s of file.statements) {
    if (ts.isTypeAliasDeclaration(s) || ts.isInterfaceDeclaration(s)) continue;
    if (ts.isExportDeclaration(s)) {
      if (s.isTypeOnly) continue;
      if (!s.exportClause || !ts.isNamedExports(s.exportClause) || s.moduleSpecifier) {
        bad.push(s.getText(file));
        continue;
      }
      for (const el of s.exportClause.elements) {
        if (!el.isTypeOnly && !asyncFunctions.has((el.propertyName ?? el.name).text)) bad.push(el.name.text);
      }
      continue;
    }
    if (ts.isExportAssignment(s)) {
      bad.push("export default");
      continue;
    }
    if (!hasModifier(s, ts.SyntaxKind.ExportKeyword)) continue;
    if (ts.isFunctionDeclaration(s) && hasModifier(s, ts.SyntaxKind.AsyncKeyword) && !hasModifier(s, ts.SyntaxKind.DefaultKeyword)) {
      continue;
    }
    if (ts.isVariableStatement(s)) {
      for (const d of s.declarationList.declarations) bad.push(d.name.getText(file));
    } else if (ts.isFunctionDeclaration(s) || ts.isClassDeclaration(s)) {
      bad.push(s.name?.text ?? "default");
    } else if (!ts.isEnumDeclaration(s) || !hasModifier(s, ts.SyntaxKind.ConstKeyword)) {
      bad.push(s.getText(file).slice(0, 40));
    }
  }
  return bad;
}

describe("use server files export only async functions", () => {
  const files = DIRS.flatMap((d) => sources(join(ROOT, d))).filter((f) => isUseServer(ts.createSourceFile(f, readFileSync(f, "utf8"), ts.ScriptTarget.Latest)));

  it("finds the server action files", () => {
    expect(files.map((f) => relative(ROOT, f))).toContain(join("app", "[locale]", "(dalila)", "dalila", "actions.ts"));
  });

  for (const f of files) {
    it(relative(ROOT, f), () => {
      expect(violations(readFileSync(f, "utf8"), f)).toEqual([]);
    });
  }

  it("rejects a plain value, a re-export and a sync function", () => {
    const src = `"use server";
export type T = { a: 1 };
export const INITIAL: T = { a: 1 };
export function sync() {}
async function ok() {}
const notAsync = () => 1;
export { ok, notAsync };
export async function fine() {}`;
    expect(violations(src, "x.ts").sort()).toEqual(["INITIAL", "notAsync", "sync"]);
  });
});
