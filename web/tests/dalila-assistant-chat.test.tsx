import { NextIntlClientProvider } from "next-intl";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/app/[locale]/(dalila)/dalila/assistant-actions", () => ({
  askAssistant: vi.fn(),
  askAssistantSpoken: vi.fn(),
  forgetAssistant: vi.fn(),
  INITIAL_ASSISTANT_TURN: { reply: null, error: null, text: "" },
}));

import { DalilaAssistantChat, type DalilaAssistantLabels } from "@/components/dalila/assistant-chat";
import type { ChatTurn } from "@/lib/chat";
import type { AssistantReply } from "@/lib/dalila-assistant";
import type { Reply } from "@/lib/dalila-conversation";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";

const CID = "0123456789abcdef0123456789abcdef";
/** A database lot id: it may sit in a link or a key, never in a text a person reads. */
const DB_LOT_ID = 98765;

const LABELS: DalilaAssistantLabels = {
  title: "Assistant Dalila",
  placeholder: "Votre question",
  send: "Envoyer",
  counter: "caractères",
  input: "Question",
  you: "Vous",
  assistant: "Dalila",
  thinking: "Je cherche",
  welcome: "BIENVENUE",
  suggestions: ["Un terrain à Sfax", "Les lots de la zone 12", "Puis-je installer une usine ?"],
  caption: { model: "Rédigé par le modèle, vérifié", code: "Écrit par le code" },
  ranked: { rank: "Rang", lot: "Lot", zone: "Zone", area: "Surface", score: "Score" },
  citations: {
    title: "Sources",
    label: { legal: "légal", contractual: "contractuel", internal: "interne", recommendation: "recommandation" },
  },
  study: "Télécharger l'étude PDF",
  newConversation: "Nouvelle conversation",
  heard: "Entendu :",
  humansDecide: "Une personne de l'AFI décide.",
  choices: "Raccourcis",
  simulated: "simulé",
  errors: { invalid: "invalide", unavailable: "indisponible", rate_limited: "trop vite", consent: "consentement", voice: "voix", length: "trop long", mic_unavailable: "micro indisponible", voice_unavailable: "voix indisponible" },
  lengthLimit: "limite de 500 caractères",
};

const GUIDED: Reply = {
  conversation_id: CID,
  step: "ranked",
  text: "Voici trois lots.",
  language: "fr",
  tags: [],
  choices: [],
  ranked: [
    { rank: 1, lot_id: DB_LOT_ID, lot_number: "A1", zone_code: 7, zone_name_fr: "Zone du port", zone_name_ar: "منطقة الميناء", area: 5000, score: "8", max_score: "10" },
  ] as unknown as Reply["ranked"],
  candidates: 3,
  outcome: "ranked",
  model_written: false,
  grounding_problems: [],
  simulated: false,
};

function reply(over: Partial<AssistantReply> = {}): AssistantReply {
  return {
    conversation_id: CID,
    route: "knowledge",
    outcome: "code_answer",
    text: "Voici les textes.",
    language: "fr",
    script: "latin",
    model_written: false,
    grounding_problems: [],
    blocks: [],
    citations: [],
    guided: null,
    choices: [],
    focus: { zone_code: null, lot_ids: [] },
    study: null,
    simulated: false,
    ...over,
  };
}

const RESTART = {
  key: "flow:restart",
  labels: { fr: "Recommencer", ar: "البدء من جديد", en: "Restart", de: "Neu beginnen", tr: "Yeniden başla" },
  value: null,
};

const GUIDED_TURN = reply({
  route: "find_land",
  outcome: "guided",
  text: "Voici trois lots.",
  guided: GUIDED,
  choices: [RESTART],
  focus: { zone_code: null, lot_ids: [DB_LOT_ID] },
  // the API's own ranked table carries the database id: the screen must not show it
  blocks: [{ type: "table", columns: ["Rang", "Lot"], rows: [["1", String(DB_LOT_ID)]] }],
});

function render(turns: ChatTurn<AssistantReply>[], locale: "fr" | "ar" = "fr"): string {
  return renderToStaticMarkup(
    <NextIntlClientProvider locale={locale} messages={(locale === "ar" ? ar : fr) as never}>
      <DalilaAssistantChat locale={locale} labels={LABELS} initialTurns={turns} />
    </NextIntlClientProvider>,
  );
}

/** What a person reads: the markup without tags (attributes such as href are not read). */
function visibleText(html: string): string {
  return html.replace(/<[^>]*>/g, " ");
}

describe("DalilaAssistantChat", () => {
  it("renders the initial turns in order, then the composer", () => {
    const html = render([
      { id: 1, you: "première question", reply: reply({ text: "première réponse" }) },
      { id: 2, you: "deuxième question", reply: reply({ text: "deuxième réponse", model_written: true }) },
    ]);
    const order = ["première question", "première réponse", "deuxième question", "deuxième réponse"].map((s) => html.indexOf(s));
    expect(order.every((i) => i >= 0)).toBe(true);
    expect([...order].sort((a, b) => a - b)).toEqual(order);
    expect(html).toContain(LABELS.caption.code);
    expect(html).toContain(LABELS.caption.model);
    expect(html).not.toContain("BIENVENUE");
    expect(html).toContain('name="text"');
    expect(html).toContain('maxLength="500"');
    expect(html).toContain('<input type="hidden" name="conversation_id" value="' + CID + '"/>');
  });

  it("shows the welcome and the three suggestions when there is no turn", () => {
    const html = render([]);
    expect(html).toContain("BIENVENUE");
    for (const s of LABELS.suggestions) expect(html).toContain(s.replace("'", "&#x27;"));
  });

  it("a guided reply renders the ranked table once and the shortcut buttons submitting a choice", () => {
    const html = render([{ id: 1, you: "un terrain", reply: GUIDED_TURN }]);
    expect(html.match(/<table class="reply-table">/g)).toHaveLength(1);
    for (const c of ["Rang", "Lot", "Zone", "Surface", "Score"]) expect(html).toContain(`>${c}</th>`);
    expect(html).toContain(">A1</td>");
    expect(html).toContain("Zone du port");
    expect(html).toMatch(/<form[^>]*class="dalila-chat-choices"[\s\S]*<button type="submit" value="flow:restart"[^>]*name="choice">Recommencer<\/button>[\s\S]*?<\/form>/);
    expect(html).toMatch(/<form[^>]*class="dalila-chat-choices"/);
  });

  it("never shows a database lot id to a person, only in the study link", () => {
    const html = render([
      { id: 1, you: "un terrain", reply: GUIDED_TURN },
      { id: 2, you: "l'étude", reply: reply({ route: "study", study: { lot_id: DB_LOT_ID, lang: "fr" } }) },
    ]);
    expect(visibleText(html)).not.toContain(String(DB_LOT_ID));
    expect(html).toContain(`lot_id=${DB_LOT_ID}`);
  });

  it("without a lot number the lot column is left out rather than filled with the id", () => {
    const noNumber = { ...GUIDED, ranked: [{ ...GUIDED.ranked[0], lot_number: undefined }] } as unknown as Reply;
    const html = render([{ id: 1, you: "un terrain", reply: { ...GUIDED_TURN, guided: noNumber } }]);
    expect(visibleText(html)).not.toContain(String(DB_LOT_ID));
    expect(html).not.toContain(">Lot</th>");
    expect(html).toContain(">Zone</th>");
  });

  it("renders citations with their label and excerpt as text", () => {
    const html = render([
      {
        id: 1,
        you: "les avantages",
        reply: reply({
          citations: [
            { kind: "catalogue", title: "Code de l'investissement", url: "https://afi.tn/code", document: null, page: null, article: "art. 5", version: "2016", excerpt: "<script>x</script> extrait", fetched_at: null, label: "legal" },
          ],
        }),
      },
    ]);
    expect(html).toContain("Sources");
    expect(html).toContain('<ul class="reply-citations">');
    expect(html).toContain("art. 5 2016");
    expect(html).toContain(">légal<");
    expect(html).toContain("&lt;script&gt;x&lt;/script&gt; extrait");
    expect(html).not.toContain("<script>x");
  });

  it("the study link points to the study proxy", () => {
    const html = render([{ id: 1, you: "l'étude", reply: reply({ route: "study", study: { lot_id: 42, lang: "ar" } }) }]);
    expect(html).toContain('href="/api/dalila/study?lot_id=42&amp;lang=ar"');
    expect(html).toContain(LABELS.study.replace("'", "&#x27;"));
  });

  it("labels a reply built on sample data as simulated", () => {
    expect(render([{ id: 1, you: "q", reply: reply({ simulated: true }) }])).toContain(">simulé<");
    expect(render([{ id: 1, you: "q", reply: reply() }])).not.toContain(">simulé<");
  });

  it("its root is section.dalila-chat and nothing carries the class assistant", () => {
    const html = render([{ id: 1, you: "un terrain", reply: GUIDED_TURN }]);
    expect(html).toMatch(/^<section class="dalila-chat"/);
    const classes = [...html.matchAll(/class="([^"]*)"/g)].flatMap((m) => m[1].split(/\s+/));
    expect(classes).not.toContain("assistant");
    expect(classes).toContain("dalila-chat-thread");
  });

  it("an Arabic screen sends language=ar and renders the Arabic text with dir=auto", () => {
    const html = render(
      [{ id: 1, you: "أريد أرضا", reply: reply({ text: "هذه هي النصوص.", language: "ar", script: "arabic" }) }],
      "ar",
    );
    expect(html).toContain('<input type="hidden" name="language" value="ar"/>');
    expect(html).toContain('<p class="dalila-chat-text" dir="auto">هذه هي النصوص.</p>');
  });

  it("can be mounted without the voice button", () => {
    const html = renderToStaticMarkup(<DalilaAssistantChat locale="fr" labels={LABELS} voice={false} />);
    expect(html).not.toContain("vmic");
    expect(html).toContain("dalila-chat-composer");
  });

  it("offers a new conversation button, labelled from props, that submits nothing", () => {
    const html = renderToStaticMarkup(<DalilaAssistantChat locale="fr" labels={LABELS} voice={false} />);
    expect(html).toMatch(/<button type="button"[^>]*>Nouvelle conversation<\/button>/);
  });
});
