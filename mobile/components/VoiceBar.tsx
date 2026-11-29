import { Pressable, StyleSheet, Switch, Text, View } from "react-native";

import { t, textDirection } from "../lib/copy";
import type { Lang } from "../lib/dalila";
import type { VoicePhase } from "../hooks/useVoice";
import { colors, shared } from "./theme";

/**
 * Push to talk (hold the button) and hands free (a switch). The words heard are shown before they are sent:
 * push to talk waits for « Envoyer », hands free sends after the countdown unless « Annuler » is pressed.
 */
export function VoiceBar({
  lang,
  phase,
  handsFree,
  transcript,
  countdownMs,
  disabled,
  onPressIn,
  onPressOut,
  onToggleHandsFree,
  onSend,
  onCancel,
}: {
  lang: Lang;
  phase: VoicePhase;
  handsFree: boolean;
  transcript: string | null;
  countdownMs: number;
  disabled: boolean;
  onPressIn: () => void;
  onPressOut: () => void;
  onToggleHandsFree: (on: boolean) => void;
  onSend: () => void;
  onCancel: () => void;
}) {
  const direction = textDirection(lang);
  const rowStyle = [styles.row, lang === "ar" && styles.rowRtl];

  if (phase === "confirm" && transcript !== null) {
    return (
      <View style={styles.bar}>
        <Text style={[shared.body, direction]} testID="dalila-transcript">
          {t(lang, "transcriptHeard", { text: transcript })}
        </Text>
        <Text style={[shared.caption, direction]}>
          {handsFree ? t(lang, "handsFreeOn", { n: Math.ceil(countdownMs / 1000) }) : t(lang, "heardBeforeSend")}
        </Text>
        <View style={rowStyle}>
          <Pressable onPress={onSend} accessibilityRole="button" style={[shared.button, styles.grow]}>
            <Text style={shared.buttonText}>{t(lang, "send")}</Text>
          </Pressable>
          <Pressable onPress={onCancel} accessibilityRole="button" style={[shared.buttonGhost, styles.grow]}>
            <Text style={shared.buttonGhostText}>{t(lang, "cancel")}</Text>
          </Pressable>
        </View>
      </View>
    );
  }

  const label =
    phase === "listening" ? t(lang, "listening") : phase === "transcribing" ? t(lang, "transcribing") : t(lang, "holdToTalk");
  return (
    <View style={styles.bar}>
      <Pressable
        onPressIn={onPressIn}
        onPressOut={onPressOut}
        disabled={disabled || phase === "transcribing" || handsFree}
        accessibilityRole="button"
        accessibilityLabel={t(lang, "holdToTalk")}
        testID="dalila-talk"
        style={[shared.button, phase === "listening" && styles.live, (disabled || handsFree) && styles.disabled]}
      >
        <Text style={shared.buttonText}>{label}</Text>
      </Pressable>
      <View style={rowStyle}>
        <Text style={[shared.body, styles.grow, direction]}>{t(lang, "handsFree")}</Text>
        <Switch
          value={handsFree}
          onValueChange={onToggleHandsFree}
          disabled={disabled && !handsFree}
          accessibilityLabel={t(lang, handsFree ? "handsFreeOn" : "handsFreeOff", { n: 3 })}
          trackColor={{ true: colors.accent }}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { gap: 10, padding: 12, backgroundColor: colors.paper, borderTopColor: colors.line, borderTopWidth: 1 },
  row: { flexDirection: "row", alignItems: "center", gap: 12 },
  rowRtl: { flexDirection: "row-reverse" },
  grow: { flex: 1 },
  live: { backgroundColor: colors.danger },
  disabled: { opacity: 0.5 },
});
