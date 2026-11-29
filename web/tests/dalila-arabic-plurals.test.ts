import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";
import messages from "@/messages/ar.json";

const root = createTranslator({ locale: "ar", messages: messages as never }) as unknown as (
  key: string,
  values: Record<string, number>,
) => string;
const t = (key: string, values: Record<string, number>) => root(`dalila.conversation.${key}`, values);
const tm = (key: string, values: Record<string, number>) => root(`dalila.map.${key}`, values);

describe("Arabic number agreement in the conversation", () => {
  it("test_candidates_noun_form_follows_the_count", () => {
    const f = (n: number) => t("candidates", { n });
    expect(f(0)).toBe("لا توجد قطعة مطابقة لطلبكم.");
    expect(f(1)).toBe("قطعة واحدة مطابقة لطلبكم.");
    expect(f(2)).toBe("قطعتان مطابقتان لطلبكم.");
    for (const n of [3, 10]) expect(f(n)).toMatch(/قطع مطابقة لطلبكم\.$/);
    for (const n of [11, 100]) expect(f(n)).toMatch(/قطعة مطابقة لطلبكم\.$/);
    expect(f(8)).not.toContain("قطعة");
  });

  it("test_candidates_top_agrees_for_both_numbers", () => {
    const f = (n: number, shown: number) => t("candidatesTop", { n, shown });
    expect(f(8, 3)).toMatch(/قطع تطابق طلبكم؛ أول .* قطع مرتّبة أدناه\.$/);
    expect(f(11, 3)).toMatch(/قطعة تطابق طلبكم؛ أول .* قطع مرتّبة أدناه\.$/);
    expect(f(100, 2)).toMatch(/قطعة تطابق طلبكم؛ الأوليان مرتّبتان أدناه\.$/);
    expect(f(5, 1)).toMatch(/قطع تطابق طلبكم؛ الأولى مرتّبة أدناه\.$/);
    expect(f(2, 1)).toMatch(/^قطعتان تطابقان طلبكم؛ الأولى/);
    expect(f(8, 3)).not.toContain("طلبك؛");
  });

  it("test_map_counts_agree", () => {
    expect(tm("legendCount", { count: 1 })).toBe("قطعة واحدة");
    expect(tm("legendCount", { count: 2 })).toBe("قطعتان");
    expect(tm("legendCount", { count: 3 })).toMatch(/قطع$/);
    expect(tm("legendCount", { count: 11 })).toMatch(/قطعة$/);
    expect(tm("zonesNotPlaced", { count: 2 })).toMatch(/^منطقتان/);
    expect(tm("zonesNotPlaced", { count: 3 })).toMatch(/مناطق/);
    expect(tm("zonesNotPlaced", { count: 11 })).toMatch(/منطقة/);
    expect(tm("notDrawnTitle", { count: 2 })).toMatch(/^قطعتان/);
    expect(tm("notDrawnTitle", { count: 10 })).toMatch(/قطع دون/);
    expect(tm("notDrawnTitle", { count: 100 })).toMatch(/قطعة دون/);
  });
});
