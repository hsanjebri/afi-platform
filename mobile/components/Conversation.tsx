import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { t, textDirection, type CopyKey } from "../lib/copy";
import { labelOf, TEXT_MAX, type ConversationState, type Lang, type Tag } from "../lib/dalila";
import { RankedLots } from "./RankedLots";
import { colors, shared } from "./theme";

/**
 * The guided conversation as the API wrote it: the text verbatim, the buttons with the API's own labels, the
 * cards from `ranked`. The screen adds only its chrome. `simulated` and `model_written` are always shown.
 */
export function Conversation({
  state,
  lang,
  resuming,
  busy,
  heard,
  onStart,
  onChoose,
  onSendText,
}: {
  state: ConversationState;
  lang: Lang;
  resuming: boolean;
  busy: boolean;
  heard: string | null;
  onStart: () => void;
  onChoose: (key: string) => void;
  onSendText: (text: string) => void;
}) {
  const [area, setArea] = useState("");
  const direction = textDirection(lang);
  const reply = state.reply;

  if (reply === null) {
    return (
      <View style={styles.stack}>
        {resuming ? (
          <Text style={[shared.body, direction]}>{t(lang, "resuming")}</Text>
        ) : (
          <Pressable onPress={onStart} disabled={busy} accessibilityRole="button" style={[shared.button, busy && styles.disabled]}>
            <Text style={shared.buttonText}>{t(lang, "start")}</Text>
          </Pressable>
        )}
      </View>
    );
  }

  return (
    <View style={styles.stack}>
      <View style={shared.card}>
        <Text style={[shared.body, direction]} testID="dalila-reply-text">
          {reply.text}
        </Text>
        <Text style={[shared.caption, direction]} testID="dalila-written-by">
          {t(lang, reply.model_written ? "modelWritten" : "codeWritten")}
        </Text>
        {reply.simulated && (
          <Text style={[styles.badge, direction]} testID="dalila-reply-simulated">
            {t(lang, "simulated")}
          </Text>
        )}
        {heard !== null && (
          <Text style={[shared.caption, direction]}>{t(lang, "transcriptHeard", { text: heard })}</Text>
        )}
      </View>
      <TagChips tags={reply.tags} lang={lang} />
      {(reply.step === "ranked" || reply.ranked.length > 0) && (
        <RankedLots ranked={reply.ranked} candidates={reply.candidates} simulated={reply.simulated} lang={lang} />
      )}
      {reply.step === "area" && (
        <View style={shared.card}>
          <Text style={[shared.caption, direction]}>{t(lang, "areaLabel")}</Text>
          <TextInput
            value={area}
            onChangeText={setArea}
            inputMode="numeric"
            maxLength={TEXT_MAX}
            accessibilityLabel={t(lang, "areaLabel")}
            style={[styles.input, direction]}
          />
          <Pressable
            onPress={() => {
              onSendText(area);
              setArea("");
            }}
            disabled={busy || area.trim() === ""}
            accessibilityRole="button"
            style={[shared.button, (busy || area.trim() === "") && styles.disabled]}
          >
            <Text style={shared.buttonText}>{t(lang, "send")}</Text>
          </Pressable>
        </View>
      )}
      <View style={styles.choices}>
        {reply.choices.map((option) => (
          <Pressable
            key={option.key}
            onPress={() => onChoose(option.key)}
            disabled={busy}
            accessibilityRole="button"
            testID={`dalila-choice-${option.key}`}
            style={[shared.buttonGhost, busy && styles.disabled]}
          >
            <Text style={shared.buttonGhostText}>{labelOf(option, lang)}</Text>
          </Pressable>
        ))}
      </View>
      <Text style={[shared.caption, direction]}>{t(lang, "humansDecide")}</Text>
    </View>
  );
}

const TAG_KEY: Record<Tag["kind"], CopyKey> = { ZONE: "tagZONE", LOT: "tagLOT", CHOIX: "tagCHOIX", PDF: "tagPDF" };

/** One chip per code-owned tag, in the order the API wrote them; the PDF sheet is not built yet. */
function TagChips({ tags, lang }: { tags: Tag[]; lang: Lang }) {
  if (tags.length === 0) return null;
  return (
    <View style={[styles.tags, lang === "ar" && styles.tagsRtl]}>
      {tags.map((tag) => (
        <Text key={`${tag.kind}-${String(tag.ref)}`} style={styles.chip}>
          {t(lang, TAG_KEY[tag.kind])} · {String(tag.ref)}
          {tag.kind === "PDF" ? ` · ${t(lang, "pdfSoon")}` : ""}
        </Text>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  stack: { gap: 12 },
  disabled: { opacity: 0.5 },
  choices: { gap: 8 },
  input: {
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 8,
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    color: colors.ink,
  },
  badge: {
    alignSelf: "flex-start",
    color: colors.simulated,
    backgroundColor: colors.simulatedBg,
    borderRadius: 6,
    paddingHorizontal: 8,
    paddingVertical: 2,
    fontSize: 13,
    fontWeight: "700",
    overflow: "hidden",
  },
  tags: { flexDirection: "row", flexWrap: "wrap", gap: 6 },
  tagsRtl: { flexDirection: "row-reverse" },
  chip: {
    color: colors.muted,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 14,
    paddingHorizontal: 10,
    paddingVertical: 3,
    fontSize: 13,
    overflow: "hidden",
  },
});
