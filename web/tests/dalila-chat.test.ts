import { describe, expect, it } from "vitest";

import { addError, addReply, addYou, latestReplyId, moodFor, showsLots, THREAD_MAX, type ChatEntry } from "@/lib/dalila-chat";
import type { Reply } from "@/lib/dalila-conversation";

const reply = (over: Partial<Reply> = {}): Reply => ({
  conversation_id: "0123456789abcdef0123456789abcdef",
  step: "governorate",
  text: "Dans quel gouvernorat ?",
  language: "fr",
  tags: [],
  choices: [],
  ranked: [],
  candidates: null,
  outcome: "question",
  model_written: false,
  grounding_problems: [],
  simulated: false,
  ...over,
});

const lot = { rank: 1, lot_id: 7, zone_code: 1, zone_name_fr: "Zone", zone_name_ar: "منطقة", area: 5000, score: "8", max_score: "10" };

describe("Dalila chat thread", () => {
  it("test_turns_are_kept_in_order_with_growing_ids", () => {
    let thread: ChatEntry[] = [];
    thread = addYou(thread, "  Sousse ");
    thread = addReply(thread, reply());
    thread = addError(thread, "unavailable");
    expect(thread.map((e) => e.who)).toEqual(["you", "dalila", "error"]);
    expect(thread.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(thread[0]).toMatchObject({ text: "Sousse", spoken: false });
  });

  it("test_blank_words_add_nothing_and_spoken_words_are_marked", () => {
    expect(addYou([], "   ")).toEqual([]);
    expect(addYou([], "Nabeul", true)[0]).toMatchObject({ who: "you", spoken: true });
  });

  it("test_only_the_latest_reply_keeps_its_buttons", () => {
    let thread: ChatEntry[] = addReply([], reply());
    thread = addYou(thread, "Sousse");
    thread = addReply(thread, reply({ step: "zone" }));
    thread = addYou(thread, "x");
    expect(latestReplyId(thread)).toBe(3);
    expect(latestReplyId([])).toBeNull();
  });

  it("test_the_thread_is_bounded_and_drops_the_oldest", () => {
    let thread: ChatEntry[] = [];
    for (let i = 0; i < THREAD_MAX + 5; i += 1) thread = addYou(thread, `m${i}`);
    expect(thread).toHaveLength(THREAD_MAX);
    expect(thread[0]).toMatchObject({ text: "m5" });
  });

  it("test_no_lot_area_on_a_question_step_but_an_honest_none_after_a_search", () => {
    expect(showsLots(reply())).toBe(false);
    expect(showsLots(reply({ outcome: "none_found" }))).toBe(true);
    expect(showsLots(reply({ outcome: "ranked", ranked: [lot] }))).toBe(true);
  });

  it("test_mood_follows_the_most_immediate_thing", () => {
    const found = addReply([], reply({ outcome: "ranked", ranked: [lot] })).at(-1);
    expect(moodFor({ micListening: true, waiting: true, playing: true, last: found })).toBe("listening");
    expect(moodFor({ micListening: false, waiting: true, playing: true, last: found })).toBe("thinking");
    expect(moodFor({ micListening: false, waiting: false, playing: true, last: found })).toBe("speaking");
    expect(moodFor({ micListening: false, waiting: false, playing: false, last: found })).toBe("happy");
    expect(moodFor({ micListening: false, waiting: false, playing: false, last: undefined })).toBe("idle");
  });
});
