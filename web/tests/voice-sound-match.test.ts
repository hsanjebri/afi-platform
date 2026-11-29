import { describe, expect, it } from "vitest";
import { matchCommand, soundKey } from "@/lib/voice";

describe("sound keys bring French spelling and Arabic script together", () => {
  it.each([
    ["alertes", "ليرت"],
    ["risque", "ريسك"],
    ["critique", "كريتيك"],
    ["briefing", "بريفينغ"],
    ["synthèse", "سانتاز"],
    ["échéance", "ايشيانس"],
  ])("« %s » sounds like « %s »", (french, arabic) => {
    expect(soundKey(french)).toBe(soundKey(arabic));
    expect(soundKey(french).length).toBeGreaterThanOrEqual(3);
  });
});

describe("French commands the ar-TN recogniser wrote in Arabic letters", () => {
  it.each([
    // real transcript from the DG screen, 2026-11-29: « Lis-moi les alertes »
    ["لي موا ديزاليرت", "alerts"],
    ["ليزاليرت", "alerts"],
    ["مونتري موا ليزيشيانس", "alerts"],
    // real pipeline transcript: « Prépare le briefing »
    ["(تريق البريفينغ)", "briefing"],
    ["بريبار لو بريفينغ", "briefing"],
    ["بري فينغ دو جور", "briefing"],
    ["في موا لا سانتاز دو جور", "briefing"],
    ["كال مارشي سون آ ريسك", "at_risk"],
    ["مونتري موا لي مارشي كريتيك", "at_risk"],
  ])("« %s » drives %s", (heard, id) => {
    expect(matchCommand(heard)?.id).toBe(id);
  });
});

describe("misspelt French and Tunisian Arabic still match", () => {
  it.each([
    ["prépare le brifing", "briefing"],
    ["lis moi les alèrtes", "alerts"],
    ["fais moi la sinthèse", "briefing"],
    ["وريني الصفقات اللي في خطر", "at_risk"],
    ["شنوة الصفقات الحرجة", "at_risk"],
    ["اقرالي التنبيهات", "alerts"],
    ["شنية الآجال اللي قربت", "alerts"],
    ["عطيني الملخص متاع اليوم", "briefing"],
    ["اعطيني الخلاصه", "briefing"],
  ])("« %s » drives %s", (heard, id) => {
    expect(matchCommand(heard)?.id).toBe(id);
  });
});

describe("matching by sound does not invent commands", () => {
  it.each([
    "لي موا",
    "بونجور",
    "شنية الأخبار اليوم",
    "درسك",
    "رزمة الوثائق",
    "بلدية تونس",
    "ما هي الصفقات",
    "montre le tableau des ventes",
  ])("« %s » matches nothing", (heard) => {
    expect(matchCommand(heard)).toBeNull();
  });

  it("still asks when two commands are heard, in either script", () => {
    expect(matchCommand("ليزاليرت دي مارشي آ ريسك")).toBeNull();
    expect(matchCommand("les alertes des marchés à risque")).toBeNull();
  });
});

describe("spellings seen in real ar-TN transcripts (Azure voices through the platform, 2026-11-29)", () => {
  it.each([
    ["بربر ريبريفينج", "briefing"], // ج for a hard g, a sound glued in front
    ["فاسموي لو سينثيس دوغور", "briefing"],
    ["كيز شينسز رئيفاً", "alerts"],
    ["عطيني الخلاصت متاع اليوم", "briefing"], // ة heard as ت
    ["اقرا للتنبيهات", "alerts"],
  ])("« %s » drives %s", (heard, id) => {
    expect(matchCommand(heard)?.id).toBe(id);
  });

  it("does not stretch short keys: « critique » is not found inside a longer word", () => {
    expect(matchCommand("كريتيكوبوليس")).toBeNull();
  });
});
