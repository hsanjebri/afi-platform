import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { VOICE_COMMANDS, isQuestion, looksFrench, matchCommand, questionFrom, questionTopic, routeSpeech, soundKey } from "@/lib/voice";

const opens = (said: string) => {
  const r = routeSpeech(said);
  return r.kind === "open" ? r.command.href : r.kind;
};

describe("every sidebar screen opens by voice, in French and Tunisian Arabic", () => {
  it.each([
    ["Ouvre le tableau de bord", "/rassed"],
    ["Va au dashboard", "/rassed"],
    ["افتح لوحة القيادة", "/rassed"],
    ["Lis-moi les alertes", "/rassed/alerts"],
    ["اقرالي التنبيهات", "/rassed/alerts"],
    ["Va aux séances", "/rassed/seances"],
    ["Ouvre les commissions", "/rassed/seances"],
    ["هزني للجلسات", "/rassed/seances"],
    ["Montre les projets", "/rassed/projets"],
    ["وريني المشاريع", "/rassed/projets"],
    ["Ouvre l'exécution", "/rassed/execution"],
    ["Affiche les pénalités", "/rassed/execution"],
    ["افتح التنفيذ", "/rassed/execution"],
    ["L'assistant juridique", "/rassed/legal"],
    ["Ouvre le décret", "/rassed/legal"],
    ["حلّ القانون", "/rassed/legal"],
    ["Prépare le briefing", "/rassed/briefing"],
    ["عطيني الخلاصة", "/rassed/briefing"],
  ])("« %s » opens %s", (said, href) => {
    expect(opens(said)).toBe(href);
  });

  it.each([
    // French said to the ar-TN model, written as sounds in Arabic letters
    ["ليزاليرت", "/rassed/alerts"],
    ["اوفر ليزيكسيكيسيون", "/rassed/execution"],
    ["اوفر لو ديكري", "/rassed/legal"],
    ["لاسيستون جوريديك", "/rassed/legal"],
    ["لي كوميسيون", "/rassed/seances"],
    ["لي بروجي", "/rassed/projets"],
    ["لي بينالتي", "/rassed/execution"],
  ])("« %s » (French in Arabic letters) opens %s", (said, href) => {
    expect(opens(said)).toBe(href);
  });

  it("sounds of the new screens: French spelling and Arabic letters agree", () => {
    expect(soundKey("exécution")).toBe(soundKey("اكزيكيسيون"));
    expect(soundKey("commission")).toBe(soundKey("كوميسيون"));
    expect(soundKey("projet")).toBe(soundKey("بروجي"));
    expect(soundKey("juridique")).toBe(soundKey("جوريديك"));
    expect(soundKey("décret")).toBe(soundKey("ديكري"));
  });
});

describe("a question goes to the briefing instead of opening a screen", () => {
  it.each([
    ["Quels marchés sont à risque ?", "/rassed"],
    ["Combien de lots sont critiques ?", "/rassed"],
    ["Quelles alertes sont en cours ?", "/rassed/alerts"],
    ["شنوة الصفقات الحرجة", "/rassed"],
    ["قداش من تنبيه", "/rassed/alerts"],
  ])("« %s » is asked, with %s offered as a link", (said, href) => {
    const r = routeSpeech(said);
    expect(r.kind).toBe("ask");
    expect(r.kind === "ask" && r.command?.href).toBe(href);
  });

  it.each(["Où en est le portefeuille ouvert ?", "Que faire pour sauver les marchés ?", "Quel est le lot le plus urgent"])(
    "« %s » is asked with no screen named",
    (said) => {
      const r = routeSpeech(said);
      expect(r.kind).toBe("ask");
    },
  );

  it("a going word wins over the question form", () => {
    expect(opens("Tu peux ouvrir les alertes ?")).toBe("/rassed/alerts");
    expect(opens("وريني التنبيهات ؟")).toBe("/rassed/alerts");
  });

  it("one or two words that name nothing are not understood", () => {
    expect(routeSpeech("bonjour").kind).toBe("none");
    expect(routeSpeech("لي موا").kind).toBe("none");
    expect(routeSpeech("   ").kind).toBe("none");
  });

  it("recognises questions in both languages", () => {
    expect(isQuestion("combien de lots")).toBe(true);
    expect(isQuestion("شنية الآجال")).toBe(true);
    expect(isQuestion("les alertes")).toBe(false);
  });
});

describe("which transcript the question is sent as", () => {
  it("prefers the French second pass when it reads as French", () => {
    expect(questionFrom("كومبيا دو لو", "Combien de lots sont critiques ?", "fr")).toEqual({
      text: "Combien de lots sont critiques ?",
      language: "fr",
    });
  });

  it("keeps the Arabic transcript when the French pass is noise", () => {
    expect(questionFrom("شنوة الصفقات الحرجة", "Chenoua sevkat el harja", "fr")).toEqual({
      text: "شنوة الصفقات الحرجة",
      language: "ar",
    });
  });

  it("falls back to the screen language for a Latin transcript", () => {
    expect(questionFrom("Quels lots ?", null, "fr").language).toBe("fr");
    expect(looksFrench("Chenoua sevkat el harja")).toBe(false);
  });
});

describe("the panel lists every screen in both languages", () => {
  it("names each command and its screen", () => {
    expect(VOICE_COMMANDS.map((c) => c.href).sort()).toEqual(
      ["/rassed", "/rassed/alerts", "/rassed/briefing", "/rassed/execution", "/rassed/legal", "/rassed/projets", "/rassed/seances"],
    );
    for (const c of VOICE_COMMANDS) {
      expect(fr.voice.commands[c.id]).toBeTruthy();
      expect(ar.voice.commands[c.id]).toBeTruthy();
      expect(fr.voice.commandHints[c.id]).toBeTruthy();
      expect(ar.voice.commandHints[c.id]).toBeTruthy();
    }
  });

  it("two screens in one sentence still ask instead of guessing", () => {
    expect(matchCommand("les séances et les projets")).toBeNull();
  });
});

describe("spoken questions use the briefing's code-built topics", () => {
  it.each([
    ["Quelles alertes sont en cours ?", "alerts"],
    ["قداش من تنبيه", "alerts"],
    ["Combien de lots sont critiques ?", "at_risk"],
    ["شنوة الصفقات الحرجة", "at_risk"],
    ["Que faire pour sauver les marchés à risque ?", "save_all"],
    ["Où en est le portefeuille ouvert ?", "portfolio"],
    ["Quel est le statut des lots ?", "portfolio"],
  ])("« %s » → %s", (q, topic) => {
    expect(questionTopic(q)).toBe(topic);
  });

  it("a question on nothing listed stays a free question", () => {
    expect(questionTopic("Qui préside la commission de demain ?")).toBeNull();
    expect(questionTopic("Quel article fixe le délai de validité ?")).toBeNull();
  });
});
