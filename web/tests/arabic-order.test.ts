import { describe, expect, it } from "vitest";
import { logicalOrder, looksVisualOrder } from "@/lib/arabic-order";

describe("logicalOrder", () => {
  it("puts questions pasted in visual order back in reading order", () => {
    expect(logicalOrder("50 لصفلا بسح طسبملا ءارجإلا تابتع يه ام")).toBe("ما هي عتبات الإجراء المبسط حسب الفصل 50");
    expect(logicalOrder("- ؟عفدلا ضفرب ةقفصلا بحاص مالعإ هيف بجي يذلا لجألا وه ام")).toBe(
      "ما هو الأجل الذي يجب فيه إعلام صاحب الصفقة برفض الدفع؟",
    );
  });

  it("leaves Arabic already in reading order alone", () => {
    for (const q of ["ما هي عتبات الإجراء المبسط حسب الفصل 50", "متى يمكن فسخ الصفقة ؟", "شنوة غرامات التأخير في الصفقة ؟"]) {
      expect(looksVisualOrder(q)).toBe(false);
      expect(logicalOrder(q)).toBe(q);
    }
  });

  it("leaves French and short text alone", () => {
    expect(logicalOrder("Quel est le plafond des pénalités de retard ?")).toBe("Quel est le plafond des pénalités de retard ?");
    expect(logicalOrder("لصفلا 50")).toBe("لصفلا 50");
  });
});
