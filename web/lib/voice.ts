/**
 * Director General voice mode (#61), screen side: the commands that drive the screen and the matching of a
 * transcript to one of them. Pure, no audio here: the transcript comes from the platform's voice module once it
 * is wired (speech never goes to a browser or third-party recogniser: confidential data stays on the platform).
 *
 * The three commands follow the architecture document; their exact wording is to be confirmed with it.
 */
import type { Role } from "./roles";

export type VoiceCommandId = "at_risk" | "alerts" | "briefing";

export interface VoiceCommand {
  id: VoiceCommandId;
  href: string;
  /** Key words, normalised (lower case, no accents, Arabic alef and taa marbuta folded). Any one matches. */
  cues: readonly string[];
}

export const VOICE_COMMANDS: readonly VoiceCommand[] = [
  {
    id: "at_risk",
    href: "/rassed",
    cues: ["risque", "risques", "critique", "critiques", "a risk", "at risk", "خطر", "المعرضه", "مخاطر", "khatar", "risk"],
  },
  {
    id: "alerts",
    href: "/rassed/alerts",
    cues: ["alerte", "alertes", "alert", "alerts", "echeance", "echeances", "تنبيه", "تنبيهات", "tanbih", "tanbihat"],
  },
  {
    id: "briefing",
    href: "/rassed/briefing",
    cues: ["briefing", "synthese", "resume", "point du jour", "خلاصه", "ملخص", "بريفينغ", "khoulasa"],
  },
];

/** The roles that see the voice button: the Director General only (#61). */
export const VOICE_ROLES: readonly Role[] = ["director_general"];

export function canUseVoice(roles: readonly Role[]): boolean {
  return roles.some((r) => VOICE_ROLES.includes(r));
}

/** Lower case, accents and Arabic diacritics removed, alef forms and taa marbuta folded, spaces collapsed. */
export function normaliseSpeech(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ًͯ-ٰٟـ]/g, "")
    .toLowerCase()
    .replace(/[أإآٱ]/g, "ا")
    .replace(/ة/g, "ه")
    .replace(/ى/g, "ي")
    .replace(/[^\p{L}\p{N}\s]/gu, " ")
    .replace(/\s+/g, " ")
    .trim();
}

const ARABIC_PREFIXES = ["", "ال", "لل", "وال", "بال", "و", "ب", "ل"];

/** A cue as written, plus its forms with the Arabic article or a one-letter proclitic (« التنبيهات »). */
function forms(cue: string): string[] {
  const base = normaliseSpeech(cue);
  return /^[؀-ۿ]/.test(base) ? ARABIC_PREFIXES.map((p) => p + base) : [base];
}

/**
 * The one command a transcript asks for, or null: none matches, or several do (the screen then asks instead of
 * guessing). A cue matches as whole words.
 */
export function matchCommand(transcript: string): VoiceCommand | null {
  const text = ` ${normaliseSpeech(transcript)} `;
  if (text.trim() === "") return null;
  const found = VOICE_COMMANDS.filter((c) => c.cues.some((cue) => forms(cue).some((f) => text.includes(` ${f} `))));
  return found.length === 1 ? found[0] : null;
}
