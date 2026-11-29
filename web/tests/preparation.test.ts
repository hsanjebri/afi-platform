import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import {
  DOC_KEYS,
  ITEMS,
  PROBLEMS,
  SKIPPABLE,
  STEP_FLAGS,
  STEP_NAMES,
  STEP_REASONS,
  canSkip,
  checklistRequest,
  dateText,
  docKey,
  flagMessage,
  givenItems,
  isComplete,
  isPreparationAnswer,
  labelBadge,
  prepareError,
  preparationHref,
  reasonKey,
  skipRequest,
  stepLabel,
  toRequest,
  type PreparationAnswer,
  type PreparationState,
} from "@/lib/preparation";

const STATE: PreparationState = {
  question: "Acquérir 50 ordinateurs",
  language: "fr",
  nature: "supplies",
  it: true,
  estimated_ttc: "153456.789",
  quantity: 50,
  lots: 1,
  skipped: ["budget_line"],
  // fields the API does not accept: they must never be sent back
  ...({ extra: "x", answering: "amount", answer: "old" } as object),
};

function lookup(tree: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((node, k) => (node as Record<string, unknown> | undefined)?.[k], tree);
}

describe("requests", () => {
  it("merges the answer into the state the API returned", () => {
    const r = toRequest(STATE, "delivery_date", " 15/03/2027 ");
    expect(r).toMatchObject({ question: STATE.question, nature: "supplies", estimated_ttc: "153456.789", answering: "delivery_date", answer: "15/03/2027" });
    expect(Object.keys(r)).not.toContain("extra");
  });

  it("a correction re-answers an item already given and keeps the rest", () => {
    const r = toRequest(STATE, "amount", "200 000");
    expect(r).toMatchObject({ answering: "amount", answer: "200 000", nature: "supplies", quantity: 50, lots: 1 });
  });

  it("caps the answer at the 300 characters the API accepts", () => {
    expect(toRequest(STATE, "budget_line", "x".repeat(400)).answer).toHaveLength(300);
  });

  it("skips only the items that may be skipped", () => {
    for (const item of ITEMS) {
      const skip = skipRequest(STATE, item);
      if (SKIPPABLE.includes(item)) expect(skip).toMatchObject({ answering: item, answer: "je ne sais pas" });
      else expect(skip).toBeNull();
    }
    expect(canSkip("amount")).toBe(false);
    expect(canSkip("nature")).toBe(false);
    expect(canSkip("it_marker")).toBe(false);
    expect(skipRequest({ ...STATE, language: "ar" }, "in_plan")?.answer).toBe("لا أعرف");
  });

  it("the checklist request answers nothing", () => {
    const r = checklistRequest(STATE) as unknown as Record<string, unknown>;
    expect(r.answering).toBeUndefined();
    expect(r.answer).toBeUndefined();
    expect(r.estimated_ttc).toBe("153456.789");
  });

  it("lists what was given, for corrections", () => {
    expect(givenItems(STATE).map((g) => g.item)).toEqual(["nature", "it_marker", "amount", "quantity_lots"]);
  });
});

describe("answers", () => {
  const prepared = { outcome: "prepared", state: STATE, question: null, sentences: [], steps: [], documents: [] };
  it("recognises both outcomes and refuses other shapes", () => {
    expect(isPreparationAnswer(prepared)).toBe(true);
    expect(isComplete(prepared as unknown as PreparationAnswer)).toBe(true);
    expect(isPreparationAnswer({ ...prepared, outcome: "needs_input" })).toBe(false);
    expect(isPreparationAnswer({ ...prepared, outcome: "needs_input", question: { missing: "amount" } })).toBe(true);
    expect(isPreparationAnswer(null)).toBe(false);
    expect(isPreparationAnswer({ outcome: "prepared" })).toBe(false);
  });

  it("maps refusals", () => {
    expect([400, 401, 403, 409, 500, 0].map(prepareError)).toEqual(["invalid", "forbidden", "forbidden", "incomplete", "unavailable", "unavailable"]);
  });

  it("writes dates the way the drafts do and never invents one", () => {
    expect(dateText("2026-12-22")).toBe("22/12/2026");
    expect(dateText(null)).toBeNull();
    expect(dateText("soon")).toBeNull();
  });

  it("falls back to generic keys for what it does not know", () => {
    expect(reasonKey("brand_new")).toBe("reasons.unknown");
    expect(docKey("brand_new")).toBe("docs.unknown");
    expect(flagMessage("holidays_unknown_for_year:2028")).toBe("stepFlags.holidays_unknown_for_year");
    expect(flagMessage("whatever")).toBeNull();
  });
});

describe("the link from the legal assistant", () => {
  it("never carries a digit, so an amount typed in the question stays out of the URL", () => {
    for (const q of ["Marché de 153 456,789 dinars pour 50 ordinateurs", "صفقة بقيمة ١٥٣٤٥٦ دينار", "1,5 million"]) {
      const href = decodeURIComponent(preparationHref(q));
      expect(href).not.toMatch(/\p{Nd}/u);
    }
    expect(preparationHref("12345")).toBe("/rassed/preparation");
  });
});

describe.each([
  ["fr", fr],
  ["ar", ar],
])("preparation messages (%s)", (name, catalogue) => {
  const prep = (catalogue as Record<string, unknown>).preparation;
  const wanted = [
    "title", "lede", "notAllowed", "startLabel", "start", "given", "correct", "send", "skip", "stepsTitle", "docsTitle",
    "toConfirm", "createChecklist", "checklistHint", "checklistCreated", "restart", "humansDecide", "choice.yes", "choice.no",
    "errors.invalid", "errors.forbidden", "errors.incomplete", "errors.unavailable", "reasons.unknown", "docs.unknown",
    "natures.works", "natures.supplies", "natures.services", "natures.studies", "stepFlags.holidays_unknown_for_year",
    ...ITEMS.map((i) => `items.${i}`),
    ...STEP_NAMES.map(stepLabel),
    ...STEP_REASONS.map(reasonKey),
    ...DOC_KEYS.map(docKey),
    ...PROBLEMS.map((p) => `problems.${p}`),
    ...STEP_FLAGS.map((f) => flagMessage(f) as string),
  ];

  it.each(wanted)("has preparation.%s", (key) => {
    const value = lookup(prep, key);
    expect(typeof value).toBe("string");
    expect((value as string).trim()).not.toBe("");
    if (name === "ar") expect(value).toMatch(/\p{Script=Arabic}/u);
  });

  it("has the label badges in the assistant catalogue", () => {
    for (const l of ["legal", "contractual", "internal", "recommendation"] as const) {
      expect(typeof lookup((catalogue as Record<string, unknown>).assistant, labelBadge(l))).toBe("string");
    }
    expect(typeof lookup((catalogue as Record<string, unknown>).assistant, "prepareButton")).toBe("string");
  });

  it("offers the checklist as a draft to validate, with no launching verb anywhere", () => {
    const text = JSON.stringify(prep);
    expect(String(lookup(prep, "createChecklist"))).toMatch(name === "fr" ? /projet à valider/ : /مشروع للمصادقة/);
    const verbs = name === "fr" ? /\b(lancer|publier|envoyer|attribuer|notifier)\b/i : /(أطلق|انشر|أرسل|أسند)/;
    // the foot note names what the screen never does, so only the buttons and labels are checked
    for (const key of ["createChecklist", "start", "send", "restart", "openDrafts"]) {
      expect(String(lookup(prep, key))).not.toMatch(verbs);
    }
    expect(text.length).toBeGreaterThan(0);
  });
});

describe("the screen's sources", () => {
  const read = (...p: string[]) => readFileSync(join(__dirname, "..", ...p), "utf8");
  const files = [
    read("app/[locale]/(rassed)/rassed/preparation/preparation-flow.tsx"),
    read("lib/preparation.ts"),
    read("app/[locale]/(rassed)/rassed/preparation/actions.ts"),
    read("app/[locale]/(rassed)/rassed/preparation/page.tsx"),
  ];

  it("keeps the state in memory only", () => {
    for (const source of files) expect(source).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie/);
  });

  it("calls only the two preparation routes", () => {
    const routes = files.join("\n").match(/"\/preparation[^"]*"/g) ?? [];
    expect([...new Set(routes)].sort()).toEqual(['"/preparation"', '"/preparation/checklist"']);
  });

  it("has no launch, publish, send or award action", () => {
    expect(files.join("\n")).not.toMatch(/\/(launch|publish|send|award|notify|approve)\b/i);
  });
});
