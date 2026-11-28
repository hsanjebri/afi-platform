import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import {
  ASSISTANT_ROLES,
  QUESTION_MAX,
  askError,
  basisKey,
  canAsk,
  cleanQuestion,
  flagKey,
  isAnswer,
  labelKey,
  parsePositiveInt,
} from "@/lib/assistant";

const root = fileURLToPath(new URL("../..", import.meta.url));
const policy = readFileSync(`${root}platform/app/access.py`, "utf8");

describe("who may ask", () => {
  it("matches the API's permission table for the ask route", () => {
    expect(policy).toContain('("POST", "/assistant/ask"): READ_TENDERS');
    const m = /READ_TENDERS: frozenset\[Role\] = frozenset\(\{([^}]*)\}\)/.exec(policy);
    expect(m, "READ_TENDERS missing from platform/app/access.py").not.toBeNull();
    const roles = [...m![1].matchAll(/"([a-z_]+)"/g)].map((x) => x[1]);
    expect([...ASSISTANT_ROLES].sort()).toEqual(roles.sort());
  });

  it("allows readers and refuses others", () => {
    expect(canAsk(["finance"])).toBe(true);
    expect(canAsk(["legal_admin", "director_general"])).toBe(true);
    expect(canAsk(["legal_admin"])).toBe(false);
    expect(canAsk([])).toBe(false);
  });

  it("keeps the question limit of the API", () => {
    const models = readFileSync(`${root}platform/modules/proc_assistant/models.py`, "utf8");
    expect(models).toContain(`QUESTION_MAX = ${QUESTION_MAX}`);
  });
});

describe("askError", () => {
  it.each([
    [0, "unavailable"],
    [400, "invalid"],
    [401, "forbidden"],
    [403, "forbidden"],
    [422, "invalid"],
    [500, "unavailable"],
    [503, "unavailable"],
  ])("status %i is %s", (status, expected) => {
    expect(askError(status)).toBe(expected);
  });
});

describe("parsePositiveInt", () => {
  it("accepts positive integers", () => {
    expect(parsePositiveInt("1")).toBe(1);
    expect(parsePositiveInt("42")).toBe(42);
    expect(parsePositiveInt(" 7 ")).toBe(7);
  });
  it("refuses everything else", () => {
    for (const v of ["0", "-1", "1.5", "01", "abc", "", "12345678901", null, undefined, 3]) {
      expect(parsePositiveInt(v)).toBeNull();
    }
  });
});

describe("cleanQuestion", () => {
  it("is empty at 0 characters or only spaces", () => {
    expect(cleanQuestion("")).toBe("empty");
    expect(cleanQuestion("   ")).toBe("empty");
    expect(cleanQuestion(undefined)).toBe("empty");
  });
  it("keeps one character", () => {
    expect(cleanQuestion("a")).toBe("a");
  });
  it("keeps 2000 characters and refuses 2001", () => {
    expect(cleanQuestion("a".repeat(2000))).toBe("a".repeat(2000));
    expect(cleanQuestion("a".repeat(2001))).toBe("too_long");
  });
  it("counts characters, not UTF-16 units", () => {
    expect(cleanQuestion("😀".repeat(2000))).toBe("😀".repeat(2000));
    expect(cleanQuestion("ع".repeat(2001))).toBe("too_long");
  });
  it("only trims the question", () => {
    expect(cleanQuestion("  quelle procédure ?  ")).toBe("quelle procédure ?");
  });
});

describe("keys", () => {
  it("are distinct per value", () => {
    expect(labelKey("legal")).toBe("labels.legal");
    expect(flagKey("to_confirm")).toBe("flags.to_confirm");
    expect(basisKey("corpus_unconfirmed")).toBe("basis.corpus_unconfirmed");
  });
});

describe("isAnswer", () => {
  const ok = {
    outcome: "answered",
    sentences: [{ kind: "amount", text: "x", label: "legal", flags: [] }],
    citations: [],
    conflicts: [],
    notes: [],
  };
  it("accepts an answer and a needs_input answer", () => {
    expect(isAnswer(ok)).toBe(true);
    expect(isAnswer({ ...ok, outcome: "needs_input", sentences: [] })).toBe(true);
  });
  it("refuses malformed values", () => {
    expect(isAnswer(null)).toBe(false);
    expect(isAnswer("x")).toBe(false);
    expect(isAnswer({ ...ok, outcome: "other" })).toBe(false);
    expect(isAnswer({ ...ok, citations: undefined })).toBe(false);
    expect(isAnswer({ ...ok, sentences: [{ text: "x", label: "bogus", flags: [] }] })).toBe(false);
    expect(isAnswer({ ...ok, sentences: [{ text: 1, label: "legal", flags: [] }] })).toBe(false);
  });
});
