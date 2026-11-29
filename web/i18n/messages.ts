export const FULL_LOCALES = ["fr", "ar"] as const;

export const PARTIAL_NAMESPACES = [
  "app",
  "areas",
  "roles",
  "signIn",
  "shell",
  "areaHints",
  "dalilaNav",
  "dalila",
  "dalilaInsights",
  "voice",
] as const;

export type Messages = { [key: string]: string | Messages };

function isTree(value: unknown): value is Messages {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Deep merge: every leaf of `own` overrides `base`; a leaf/object clash keeps `base`; inputs are not mutated. */
export function mergeMessages(base: Messages, own: Messages): Messages {
  const out: Messages = {};
  for (const [key, value] of Object.entries(base)) out[key] = isTree(value) ? mergeMessages(value, {}) : value;
  for (const [key, value] of Object.entries(own)) {
    const current = out[key];
    if (current === undefined) out[key] = isTree(value) ? mergeMessages({}, value) : value;
    else if (isTree(current) && isTree(value)) out[key] = mergeMessages(current, value);
    else if (!isTree(current) && !isTree(value)) out[key] = value;
  }
  return out;
}
