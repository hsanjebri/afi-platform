/**
 * Director General voice mode (#61), screen side: the commands that drive the screen and the matching of a
 * transcript to one of them. Pure, no audio here: the transcript comes from the platform's voice module once it
 * is wired (speech never goes to a browser or third-party recogniser: confidential data stays on the platform).
 *
 * The three commands follow the architecture document; their exact wording is to be confirmed with it.
 */
import type { Role } from "./roles";

export type VoiceCommandId = "at_risk" | "alerts" | "sessions" | "projects" | "execution" | "legal" | "briefing";

export interface VoiceCommand {
  id: VoiceCommandId;
  href: string;
  /** Key words, normalised (lower case, no accents, Arabic alef and taa marbuta folded). Any one matches. */
  cues: readonly string[];
  /** French words also matched by sound (see `soundKey`), so a French command the ar-TN recogniser wrote in
   * Arabic letters (« ديزاليرت » for « des alertes ») or misspelt (« brifing ») still matches. */
  sounds: readonly string[];
}

export const VOICE_COMMANDS: readonly VoiceCommand[] = [
  {
    id: "at_risk",
    href: "/rassed",
    cues: ["risque", "risques", "critique", "critiques", "a risk", "at risk", "خطر", "المعرضه", "مخاطر", "khatar", "risk",
      "حرجه", "مهدده", "tableau de bord", "dashboard", "accueil", "لوحه القياده", "الداشبورد"],
    sounds: ["risque", "critique", "dashboard"],
  },
  {
    id: "alerts",
    href: "/rassed/alerts",
    cues: ["alerte", "alertes", "alert", "alerts", "echeance", "echeances", "تنبيه", "تنبيهات", "tanbih", "tanbihat",
      "اجال", "انذار", "انذارات"],
    sounds: ["alerte", "echeance"],
  },
  {
    id: "sessions",
    href: "/rassed/seances",
    cues: ["seance", "seances", "commission", "commissions", "reunion", "reunions", "جلسه", "جلسات", "لجنه", "لجان",
      "اجتماع", "اجتماعات"],
    sounds: ["seance", "commission"],
  },
  {
    id: "projects",
    href: "/rassed/projets",
    cues: ["projet", "projets", "dossier", "dossiers", "مشروع", "مشاريع", "ملف", "ملفات"],
    sounds: ["projet", "dossier"],
  },
  {
    id: "execution",
    href: "/rassed/execution",
    cues: ["execution", "penalite", "penalites", "livraison", "livraisons", "retard", "retards", "تنفيذ", "غرامه",
      "غرامات", "خطيه", "خطايا", "تاخير"],
    sounds: ["execution", "penalite", "livraison"],
  },
  {
    id: "legal",
    href: "/rassed/legal",
    cues: ["juridique", "juridiques", "loi", "decret", "article", "articles", "legal", "legale", "قانون", "قانوني",
      "الفصل", "امر", "تشريع"],
    sounds: ["juridique", "decret"],
  },
  {
    id: "briefing",
    href: "/rassed/briefing",
    cues: ["briefing", "synthese", "resume", "point du jour", "خلاصه", "ملخص", "بريفينغ", "khoulasa", "تلخيص"],
    sounds: ["briefing", "synthese"],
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
  if (!/^[؀-ۿ]/.test(base)) return [base];
  // a final ة (folded to ه) is often heard and written ت before the next word (« الخلاصت متاع »)
  const spellings = base.endsWith("ه") ? [base, base.slice(0, -1) + "ت"] : [base];
  return spellings.flatMap((b) => ARABIC_PREFIXES.map((p) => p + b));
}

// ---- matching by sound: French spelling and Arabic script brought to one consonant key ----

const ARABIC_SOUND: Record<string, string> = {
  // ج is g: Tunisian spelling uses it for a hard g (« بريفينج ») as well as for j
  ب: "b", پ: "b", ت: "t", ط: "t", ث: "t", ج: "g", د: "d", ض: "d", ذ: "d", ظ: "d", ر: "r", ز: "s", س: "s", ص: "s",
  ش: "S", ف: "f", ڤ: "f", ق: "k", ك: "k", گ: "k", خ: "k", غ: "g", ل: "l", م: "m", ن: "n",
  // vowels and letters French does not sound (ا و ي ى ه ة ء ع ح …) carry no key
};

/** Consonant key of one Arabic-script word: short vowels are not written in Arabic, so only consonants count. */
function arabicKey(word: string): string {
  return collapse([...word].map((ch) => ARABIC_SOUND[ch] ?? "").join(""));
}

/** Consonant key of one French word, by the spelling rules that matter here. Silent final s/x, silent h. */
function frenchKey(word: string): string {
  const w = normaliseSpeech(word)
    .replace(/[sx]$/, "")
    .replace(/tion$/, "sion")
    .replace(/(?<=[aeiouy])[td]$/, "");
  const key = w
    .replace(/sch|ch|sh/g, "S") // the « ch » sound, kept apart from c and s
    .replace(/ph/g, "f")
    .replace(/th/g, "t")
    .replace(/qu|ck|q/g, "k")
    .replace(/gu/g, "g")
    .replace(/gn/g, "n")
    .replace(/c(?=[eiy])/g, "s")
    .replace(/c/g, "k")
    .replace(/j/g, "g") // folded with g: ج stands for both
    .replace(/x/g, "ks")
    .replace(/z/g, "s")
    .replace(/p/g, "b")
    .replace(/v/g, "f")
    .replace(/w/g, "")
    .replace(/h/g, "")
    .replace(/[aeiouy]/g, "");
  return collapse(key);
}

function collapse(key: string): string {
  return key.replace(/(.)\1+/g, "$1");
}

/** A word's sound key, whatever its script. Exported for tests. */
export function soundKey(word: string): string {
  return isArabic(word) ? arabicKey(word) : frenchKey(word);
}

/** What a recogniser glues in front of a French word that starts with a vowel: the article, in liaison
 * (« des alertes » → « ديزاليرت », « les échéances » → « ليزيشيانس »), or the Arabic article. */
const LIAISON_PREFIXES = ["", "l", "ls", "d", "ds", "dl", "ms", "ss", "n", "bl"];
/** Before a consonant only the Arabic article (« الريسك »): « درسك » must not read as « d'risque ». */
const ARTICLE_PREFIXES = ["", "l", "bl"];

/** Keys shorter than this are too common to trust (« rs », « lt »…). */
const MIN_SOUND_KEY = 3;
/** A key this long is distinctive enough to be found inside a word with a stray sound glued on (« ريبريفينج »). */
const INSIDE_SOUND_KEY = 5;

const isArabic = (w: string) => /[؀-ۿ]/.test(w);

function soundsLike(words: string[], sounds: readonly string[]): boolean {
  const targets = sounds
    .map((word) => ({
      key: frenchKey(word),
      prefixes: /^[aeiouy]/.test(normaliseSpeech(word)) ? LIAISON_PREFIXES : ARTICLE_PREFIXES,
    }))
    .filter((t) => t.key.length >= MIN_SOUND_KEY);
  const candidates: { key: string; arabic: boolean }[] = [];
  words.forEach((w, i) => {
    candidates.push({ key: soundKey(w), arabic: isArabic(w) });
    // a word the recogniser split in two (« بري فينغ »)
    if (i + 1 < words.length && isArabic(w) && isArabic(words[i + 1])) {
      candidates.push({ key: arabicKey(w + words[i + 1]), arabic: true });
    }
  });
  return candidates.some(({ key, arabic }) =>
    targets.some(
      (t) =>
        (t.key.length >= INSIDE_SOUND_KEY && key.includes(t.key)) ||
        (arabic ? t.prefixes.some((p) => key === p + t.key) : key === t.key),
    ),
  );
}

/**
 * The one command a transcript asks for, or null: none matches, or several do (the screen then asks instead of
 * guessing). A cue matches as whole words.
 */
export function matchCommand(transcript: string): VoiceCommand | null {
  const text = ` ${normaliseSpeech(transcript)} `;
  if (text.trim() === "") return null;
  const words = text.trim().split(" ");
  const found = VOICE_COMMANDS.filter(
    (c) =>
      c.cues.some((cue) => forms(cue).some((f) => text.includes(` ${f} `))) || soundsLike(words, c.sounds),
  );
  return new Set(found.map((c) => c.href)).size === 1 ? found[0] : null;
}

// ---- open a screen or ask a question ----

/** Words that ask to go somewhere: with one, a matched screen opens even if the sentence is a question. */
const NAVIGATION_WORDS = [
  "ouvre", "ouvrir", "ouvrez", "va", "vas", "aller", "allez", "montre", "montrez", "affiche", "affichez", "emmene",
  "amene", "ramene", "lis", "lire", "lisez", "prepare", "preparez", "passe", "retour",
  "افتح", "افتحلي", "حل", "حللي", "هزني", "اديني", "وريني", "روح", "اقرا", "اقرالي", "ورينا", "عطيني", "اعطيني",
];

/** Words that open a question (French and Tunisian Arabic). */
const QUESTION_WORDS = [
  "quel", "quelle", "quels", "quelles", "combien", "pourquoi", "comment", "quand", "qui", "que", "quoi", "est ce",
  "qu est", "y a t il", "ou en",
  "شنوه", "شنيه", "شنو", "اش", "قداش", "علاش", "كيفاش", "وقتاش", "وين", "ما هي", "ما هو", "هل", "شكون", "اشنوه",
];

const COMMON_FRENCH = ["le", "la", "les", "des", "de", "du", "un", "une", "est", "sont", "en", "et", "a", "au", "aux",
  "pour", "sur", "il", "y", "quel", "quels", "quelle", "quelles", "combien", "moi", "ce", "cette", "mes", "nos"];

function hasPhrase(text: string, phrases: readonly string[]): boolean {
  const padded = ` ${normaliseSpeech(text)} `;
  return phrases.some((p) => padded.includes(` ${normaliseSpeech(p)} `));
}

/** True when the words are in Arabic script (the ar-TN recogniser's output, French included). */
export function isArabicScript(text: string): boolean {
  const letters = text.match(/\p{L}/gu) ?? [];
  return letters.length > 0 && letters.filter((ch) => isArabic(ch)).length / letters.length > 0.5;
}

/** True when a transcript reads as real French (two common French words or more), not sounds written in Latin. */
export function looksFrench(text: string): boolean {
  const words = normaliseSpeech(text).split(" ");
  return words.filter((w) => COMMON_FRENCH.includes(w)).length >= 2;
}

/** True when the sentence is a question: a question mark or a question word. */
export function isQuestion(text: string): boolean {
  return /[?؟]/.test(text) || hasPhrase(text, QUESTION_WORDS);
}

export type SpeechRoute =
  | { kind: "open"; command: VoiceCommand }
  | { kind: "ask"; question: string; command: VoiceCommand | null }
  | { kind: "none" };

/**
 * What one transcript asks for. A screen named with a going word (« ouvre les séances ») or alone (« les
 * alertes ») opens; a question (« combien de lots sont critiques ? ») goes to the briefing, which answers from code,
 * with the screen it names offered as a link; anything else is not understood.
 */
export function routeSpeech(transcript: string): SpeechRoute {
  const text = transcript.trim();
  if (normaliseSpeech(text) === "") return { kind: "none" };
  const command = matchCommand(text);
  const question = isQuestion(text);
  if (command && (hasPhrase(text, NAVIGATION_WORDS) || !question)) return { kind: "open", command };
  if (question || normaliseSpeech(text).split(" ").length >= 3) return { kind: "ask", question: text, command };
  return { kind: "none" };
}

/**
 * The question to send to the briefing and its language: the French second pass when it reads as real French,
 * else the ar-TN transcript (Arabic when written in Arabic script), else the screen's language.
 */
export function questionFrom(first: string, french: string | null, screenLocale: "fr" | "ar") {
  if (french && looksFrench(french)) return { text: french, language: "fr" as const };
  if (isArabicScript(first)) return { text: first, language: "ar" as const };
  return { text: first, language: screenLocale };
}

/** The briefing's code-built topics (SUGGESTIONS in lib/briefing.ts): answered without any model. */
export type QuestionTopic = "save_all" | "portfolio" | "alerts" | "at_risk";

const TOPIC_CUES: readonly { topic: QuestionTopic; cues: readonly string[] }[] = [
  // first: « que faire pour sauver les marchés à risque » names risk too
  { topic: "save_all", cues: ["sauver", "sauve", "sauvetage", "que faire", "quoi faire", "ننقذ", "انقاذ", "نسلك", "اشنوه نعمل", "شنعملو"] },
  { topic: "portfolio", cues: ["portefeuille", "ouverts", "ouvert", "statut", "statuts", "المحفظه", "المفتوحه", "مفتوحه"] },
];

/**
 * The code-built topic a spoken question asks for, or null for a free question. Free questions need a local
 * model on the platform; a topic is answered from code alone, so the voice panel prefers it.
 */
export function questionTopic(question: string): QuestionTopic | null {
  for (const { topic, cues } of TOPIC_CUES) if (hasPhrase(question, cues)) return topic;
  const command = matchCommand(question);
  if (command?.id === "alerts") return "alerts";
  if (command?.id === "at_risk" && !hasPhrase(question, ["tableau de bord", "dashboard", "accueil"])) return "at_risk";
  return null;
}
