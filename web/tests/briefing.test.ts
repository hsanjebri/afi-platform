import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  BRIEFING_ROLES,
  QUESTION_MAX,
  RISK_ROLES,
  RISK_TOPICS,
  SUGGESTIONS,
  SYNTHESIS_ROLES,
  briefingError,
  canBrief,
  canPrepareSynthesis,
  canReadRisk,
  cleanQuestion,
  documentHref,
  isBriefingReply,
  isDraftSummary,
  isSuggestionTopic,
  replyView,
  offersSynthesis,
  suggestionsFor,
  synthesisError,
  type BriefingReply,
} from "@/lib/briefing";

const root = fileURLToPath(new URL("../..", import.meta.url));
const policy = readFileSync(`${root}platform/app/access.py`, "utf8");

function roleSet(name: string): string[] {
  const m = new RegExp(`${name}: frozenset\\[Role\\] = frozenset\\(\\{([^}]*)\\}\\)`).exec(policy);
  expect(m, `${name} missing from platform/app/access.py`).not.toBeNull();
  return [...m![1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]);
}

function reply(over: Partial<BriefingReply> = {}): BriefingReply {
  return {
    text: "Résumé",
    outcome: "code_answer",
    language: "fr",
    route: "at_risk",
    model_written: false,
    ...over,
  };
}

/** What the screen does with a failed call or a returned body: the view kind, or the error. */
function screen(status: number | "ok", body?: unknown): string {
  if (status !== "ok") return briefingError(status);
  if (!isBriefingReply(body)) return "unavailable";
  return replyView(body).kind;
}

describe("briefing view is unavailable for every failure", () => {
  it.each([0, 500, 503])("status %i", (status) => {
    expect(screen(status)).toBe("unavailable");
  });

  it("malformed body", () => {
    expect(screen("ok", { nope: true })).toBe("unavailable");
    expect(screen("ok", null)).toBe("unavailable");
    expect(screen("ok", { text: "x", outcome: "weird", model_written: false })).toBe("unavailable");
  });

  it("outcome unavailable and tool_failed, keeping the text", () => {
    for (const outcome of ["unavailable", "tool_failed"] as const) {
      expect(replyView(reply({ outcome, text: "Indisponible" }))).toEqual({ kind: "unavailable", text: "Indisponible" });
    }
  });

  it("empty text", () => {
    expect(replyView(reply({ text: "" })).kind).toBe("unavailable");
    expect(replyView(reply({ text: "  \n " })).kind).toBe("unavailable");
  });

  it("a normal code answer is not unavailable", () => {
    expect(screen("ok", reply())).toBe("answer");
  });
});

describe("reply view", () => {
  it("code answer keeps line order and bullets", () => {
    const text = "[Marchés à risque]\nDeux lots.\n• AO 1, lot 1 : risque 60 % (simulé)\n• AO 2, lot 1 : risque 55 % (simulé)\nNote finale";
    const view = replyView(reply({ text }));
    expect(view).toEqual({
      kind: "answer",
      caption: "code",
      blocks: [
        { type: "paragraph", text: "[Marchés à risque]" },
        { type: "paragraph", text: "Deux lots." },
        { type: "item", text: "AO 1, lot 1 : risque 60 % (simulé)" },
        { type: "item", text: "AO 2, lot 1 : risque 55 % (simulé)" },
        { type: "paragraph", text: "Note finale" },
      ],
    });
  });

  it("caption follows model_written", () => {
    expect(replyView(reply({ outcome: "answered", model_written: true }))).toMatchObject({ caption: "model" });
  });

  it("refusals and missing input are notes", () => {
    for (const outcome of ["needs_input", "out_of_scope", "refused"] as const) {
      expect(replyView(reply({ outcome, text: "Précisez" }))).toEqual({ kind: "note", text: "Précisez" });
    }
  });
});

describe("suggestions", () => {
  it("map to answerable topics", () => {
    expect(SUGGESTIONS.map((s) => s.topic).sort()).toEqual(["alerts", "at_risk", "portfolio", "save_all"]);
    expect(SUGGESTIONS.map((s) => s.key).sort()).toEqual(["alerts", "critical", "portfolio", "save"]);
    for (const s of SUGGESTIONS) expect(isSuggestionTopic(s.topic)).toBe(true);
    expect(isSuggestionTopic("tender")).toBe(false);
    expect(isSuggestionTopic(undefined)).toBe(false);
  });
});

describe("roles", () => {
  it("roles pinned to access.py", () => {
    expect(policy).toContain('("POST", "/assistant/briefing"): READ_TENDERS');
    expect([...BRIEFING_ROLES].sort()).toEqual(roleSet("READ_TENDERS").sort());
    expect([...SYNTHESIS_ROLES].sort()).toEqual(roleSet("DRAFT_EDITORS").sort());
  });

  it("canBrief refuses legal_admin and dalila_admin", () => {
    expect(canBrief(["director_general"])).toBe(true);
    expect(canBrief(["legal_admin"])).toBe(false);
    expect(canBrief(["dalila_admin"])).toBe(false);
    expect(canBrief([])).toBe(false);
  });

  it("only editors prepare the synthesis", () => {
    expect(canPrepareSynthesis(["committee_secretariat"])).toBe(true);
    expect(canPrepareSynthesis(["finance"])).toBe(false);
  });
});

describe("risk gate (#162)", () => {
  const contract = readFileSync(`${root}platform/modules/proc_assistant/contract.py`, "utf8");
  const pySet = (name: string): string[] => {
    const m = new RegExp(`${name}: frozenset\\[str\\] = frozenset\\(\\{([^}]*)\\}\\)`).exec(contract);
    expect(m, `${name} missing from proc_assistant/contract.py`).not.toBeNull();
    return [...m![1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]);
  };

  it("RISK_ROLES mirrors RISK_READERS of the backend; the risk suggestions are in RISK_TOPICS", () => {
    expect([...RISK_ROLES].sort()).toEqual(["committee_secretariat", "director_general", "procurement_officer"]);
    expect([...RISK_ROLES].sort()).toEqual(pySet("RISK_READERS").sort());
    for (const topic of RISK_TOPICS) expect(pySet("RISK_TOPICS")).toContain(topic);
    expect(SUGGESTIONS.filter((s) => !RISK_TOPICS.includes(s.topic)).map((s) => s.topic)).toEqual(["alerts", "portfolio"]);
  });

  it.each([
    ["procurement_officer", true],
    ["committee_secretariat", true],
    ["director_general", true],
    ["evaluation_member", false],
    ["technical", false],
    ["finance", false],
  ] as const)("canReadRisk(%s) is %s", (role, expected) => {
    expect(canReadRisk([role])).toBe(expected);
  });

  it("canReadRisk boundaries: no role, a mixed account, a role that does not read", () => {
    expect(canReadRisk([])).toBe(false);
    expect(canReadRisk(["finance", "director_general"])).toBe(true);
    expect(canReadRisk(["legal_admin"])).toBe(false);
  });

  it("suggestionsFor hides at_risk and save_all from non-readers only", () => {
    expect(suggestionsFor(["finance"]).map((s) => s.topic)).toEqual(["alerts", "portfolio"]);
    expect(suggestionsFor([]).map((s) => s.topic)).toEqual(["alerts", "portfolio"]);
    expect(suggestionsFor(["director_general"])).toEqual(SUGGESTIONS);
    expect(suggestionsFor(["director_general"])).toHaveLength(4);
  });
});

describe("errors", () => {
  it("briefingError maps statuses", () => {
    expect(briefingError(400)).toBe("invalid");
    expect(briefingError(422)).toBe("invalid");
    expect(briefingError(401)).toBe("forbidden");
    expect(briefingError(403)).toBe("forbidden");
    expect(briefingError(404)).toBe("unavailable");
  });

  it("synthesisError maps 409", () => {
    expect(synthesisError(409)).toBe("noData");
    expect(synthesisError(403)).toBe("forbidden");
    expect(synthesisError(401)).toBe("forbidden");
    expect(synthesisError(0)).toBe("unavailable");
    expect(synthesisError(500)).toBe("unavailable");
  });
});

describe("cleanQuestion bounds", () => {
  it("refuses empty and whitespace", () => {
    expect(cleanQuestion("")).toBe("empty");
    expect(cleanQuestion("   \n")).toBe("empty");
    expect(cleanQuestion(null)).toBe("empty");
  });

  it("accepts 4000 characters and refuses 4001", () => {
    expect(QUESTION_MAX).toBe(4000);
    expect(cleanQuestion("a".repeat(4000))).toBe("a".repeat(4000));
    expect(cleanQuestion("a".repeat(4001))).toBe("too_long");
  });

  it("trims", () => {
    expect(cleanQuestion("  bonjour ")).toBe("bonjour");
  });
});

describe("draft summary and href", () => {
  it("guards the draft shape", () => {
    const d = { id: 3, kind: "dg_synthesis", title: "t", label: "projet à valider", status: "pending" };
    expect(isDraftSummary(d)).toBe(true);
    expect(isDraftSummary({ ...d, id: "3" })).toBe(false);
    expect(isDraftSummary(null)).toBe(false);
  });

  it("builds the download href", () => {
    expect(documentHref(12)).toBe("/api/drafts/12/document");
  });
});

describe("offersSynthesis", () => {
  it("is true after an answer or a note, false after unavailable or nothing", () => {
    expect(offersSynthesis({ kind: "answer", caption: "code", blocks: [] })).toBe(true);
    expect(offersSynthesis({ kind: "note", text: "x" })).toBe(true);
    expect(offersSynthesis({ kind: "unavailable", text: "" })).toBe(false);
    expect(offersSynthesis(null)).toBe(false);
  });
});
