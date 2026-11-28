import { describe, expect, it } from "vitest";
import ar from "@/messages/ar.json";
import fr from "@/messages/fr.json";
import { VOICE_COMMANDS, canUseVoice, matchCommand, normaliseSpeech } from "@/lib/voice";

describe("voice commands", () => {
  it.each([
    ["Quels marchés sont à risque ?", "at_risk"],
    ["Montre-moi les marchés critiques", "at_risk"],
    ["ما هي الصفقات المعرضة للخطر", "at_risk"],
    ["Lis-moi les alertes", "alerts"],
    ["Quelles échéances arrivent ?", "alerts"],
    ["ما هي التنبيهات", "alerts"],
    ["Prépare le briefing", "briefing"],
    ["Fais-moi la synthèse du jour", "briefing"],
    ["عطيني الخلاصة", "briefing"],
  ])("« %s » drives %s", (said, id) => {
    expect(matchCommand(said)?.id).toBe(id);
  });

  it("asks instead of guessing when nothing or several commands match", () => {
    expect(matchCommand("")).toBeNull();
    expect(matchCommand("   ")).toBeNull();
    expect(matchCommand("Bonjour")).toBeNull();
    expect(matchCommand("les alertes des marchés à risque")).toBeNull();
  });

  it("matches whole words only", () => {
    expect(matchCommand("risquerons-nous ?")).toBeNull();
    expect(matchCommand("alertement")).toBeNull();
  });

  it("normalises accents, case and Arabic letter forms", () => {
    expect(normaliseSpeech("Échéances, À RISQUE !")).toBe("echeances a risque");
    expect(normaliseSpeech("الخُلاصة")).toBe("الخلاصه");
  });

  it("every command links inside Rassed and is named in both languages", () => {
    for (const c of VOICE_COMMANDS) {
      expect(c.href.startsWith("/rassed")).toBe(true);
      expect(fr.voice.commands[c.id]).toBeTruthy();
      expect(ar.voice.commands[c.id]).toBeTruthy();
    }
  });

  it("only the Director General sees the voice button", () => {
    expect(canUseVoice(["director_general"])).toBe(true);
    expect(canUseVoice(["procurement_officer"])).toBe(false);
    expect(canUseVoice([])).toBe(false);
  });
});
