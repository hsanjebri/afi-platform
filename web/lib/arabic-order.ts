/**
 * Arabic copied from a PDF (the decree, a scanned letter) often arrives in visual order: words and letters
 * reversed, « ما هي عتبات الإجراء » becomes « ءارجإلا تابتع يه ام ». The assistants then cannot read it.
 * This puts such a question back in reading order; text that is already in reading order is left as it is.
 */

const ARABIC_LETTER = /[ء-يٱ-ۓ]/;
const ARABIC_WORD = /^[ء-ي٠-٩ٱ-ۓ؟،؛.:!?،؛؟()«»"'-]+$/;

/** Frequent words (questions, prepositions, pronouns) in reading order; their reversal signals visual order. */
const COMMON = new Set(
  "ما هو هي هل كم كيف متى أين اين ماذا لماذا من في على عن إلى الى مع التي الذي الذين حسب بعد قبل عند كل أو او لا لم يجب يمكن شنوة شنو قداش كيفاش وقتاش علاش وين".split(
    " ",
  ),
);

const reverse = (s: string) => [...s].reverse().join("");

/** Mirrored punctuation once the letters of a word are reversed. */
const MIRROR: Record<string, string> = { "(": ")", ")": "(", "«": "»", "»": "«" };

function score(words: string[]): number {
  let n = 0;
  for (const w of words) {
    const bare = w.replace(/[^ء-يٱ-ۓ]/g, "");
    if (bare.length < 2) continue;
    if (COMMON.has(bare)) n += 2;
    if (bare.startsWith("ال")) n += 1;
  }
  return n;
}

export function looksVisualOrder(text: string): boolean {
  const words = text.split(/\s+/).filter((w) => ARABIC_LETTER.test(w));
  if (words.length < 3) return false;
  const asIs = score(words);
  const flipped = score(words.map(reverse));
  return flipped >= 3 && flipped > asIs * 2;
}

/** The question in reading order: word order reversed, letters of Arabic words reversed, numbers kept. */
export function logicalOrder(text: string): string {
  if (!looksVisualOrder(text)) return text;
  const fixed = text
    .trim()
    .split(/\s+/)
    .reverse()
    .map((w) => (ARABIC_LETTER.test(w) && ARABIC_WORD.test(w) ? [...w].reverse().map((c) => MIRROR[c] ?? c).join("") : w));
  return fixed
    .join(" ")
    .replace(/^[-–—\s]+|[-–—\s]+$/g, "")
    .trim();
}
