import { Pressable, StyleSheet, Text, View } from "react-native";

import { t, textDirection } from "../lib/copy";
import type { Lang } from "../lib/dalila";
import { colors, shared } from "./theme";

/** The notice shown before the first recording: no microphone until the visitor accepts it. */
export function ConsentNotice({ lang, onAccept, onDecline }: { lang: Lang; onAccept: () => void; onDecline: () => void }) {
  const direction = textDirection(lang);
  return (
    <View style={styles.box} accessibilityViewIsModal>
      <Text style={[styles.title, direction]}>{t(lang, "consentTitle")}</Text>
      <Text style={[shared.body, direction]}>{t(lang, "consentBody")}</Text>
      <Pressable onPress={onAccept} accessibilityRole="button" style={shared.button}>
        <Text style={shared.buttonText}>{t(lang, "consentAccept")}</Text>
      </Pressable>
      <Pressable onPress={onDecline} accessibilityRole="button" style={shared.buttonGhost}>
        <Text style={shared.buttonGhostText}>{t(lang, "cancel")}</Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  box: {
    backgroundColor: colors.paper,
    borderColor: colors.accent,
    borderWidth: 1,
    borderRadius: 12,
    padding: 16,
    gap: 12,
  },
  title: { color: colors.ink, fontSize: 18, fontWeight: "700" },
});
