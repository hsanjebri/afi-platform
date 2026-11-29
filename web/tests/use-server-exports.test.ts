import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/** Every file under app/ and components/ that starts with "use server". */
function serverFiles(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) serverFiles(p, out);
    else if (/\.tsx?$/.test(name) && /^\s*["']use server["']/.test(readFileSync(p, "utf8"))) out.push(p);
  }
  return out;
}

describe('"use server" files', () => {
  it("export only async functions and types (a constant reaches the browser as a server reference)", () => {
    const files = [...serverFiles("app"), ...serverFiles("components")];
    expect(files.length).toBeGreaterThan(0);
    for (const f of files) {
      const bad = readFileSync(f, "utf8").match(/^export\s+(const|let|var|class|enum)\s+\w+/gm);
      expect(bad, f).toBeNull();
    }
  });
});
