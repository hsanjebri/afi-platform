import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("server-only", () => ({}));
vi.mock("next/headers", () => ({ cookies: async () => ({ get: () => undefined }) }));
vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  apiPost: vi.fn(),
}));

import { apiPost } from "@/lib/api";
import { converse } from "@/app/[locale]/(dalila)/dalila/actions";
import { INITIAL_TURN } from "@/lib/dalila-conversation";

const post = vi.mocked(apiPost);
const DEVICE = "device-0123456789ab";

function form(fields: Record<string, string>): FormData {
  const data = new FormData();
  data.set("device_id", DEVICE);
  data.set("conversation_id", "");
  data.set("language", "fr");
  for (const [key, value] of Object.entries(fields)) data.set(key, value);
  return data;
}

beforeEach(() => {
  post.mockReset();
  post.mockResolvedValue({ ok: false, status: 503 } as never);
});

describe("converse: button and typed text", () => {
  it("test_choice_wins_over_typed_text", async () => {
    await converse(INITIAL_TURN, form({ choice: "gov:7", text: "je cherche 5000 m2" }));
    expect(post).toHaveBeenCalledTimes(1);
    const body = post.mock.calls[0][1] as Record<string, unknown>;
    expect(body.choice).toBe("gov:7");
    expect(body).not.toHaveProperty("text");
  });

  it("test_text_alone_is_sent", async () => {
    await converse(INITIAL_TURN, form({ choice: "", text: "  je cherche 5000 m2  " }));
    const body = post.mock.calls[0][1] as Record<string, unknown>;
    expect(body.text).toBe("je cherche 5000 m2");
    expect(body).not.toHaveProperty("choice");
  });

  it("test_neither_is_invalid", async () => {
    const result = await converse(INITIAL_TURN, form({ choice: "", text: "   " }));
    expect(result.error).toBe("invalid");
    expect(post).not.toHaveBeenCalled();
  });
});
