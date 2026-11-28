const MAX_ID = 2 ** 31 - 1;
const DEFAULT_DISPOSITION = 'attachment; filename="document.docx"';
const SAFE_DISPOSITION = /^attachment; filename="[A-Za-z0-9._-]+"$/;

/** A draft id from a URL segment: digits only, 1..2^31-1; anything else is null. */
export function parseDraftId(raw: string): number | null {
  if (!/^[0-9]+$/.test(raw)) return null;
  const id = Number(raw);
  return id >= 1 && id <= MAX_ID ? id : null;
}

/** Keeps a plain attachment filename from the API; anything else becomes the default name. */
export function safeDisposition(value: string | null): string {
  return value !== null && SAFE_DISPOSITION.test(value) ? value : DEFAULT_DISPOSITION;
}
