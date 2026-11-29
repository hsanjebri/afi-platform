import { Pressable, StyleSheet, Text, View } from "react-native";

import { errorKey, t, textDirection, type ScreenError } from "../lib/copy";
import type { Lang } from "../lib/dalila";
import { colors } from "./theme";

const RETRYABLE: readonly ScreenError[] = ["network", "unavailable", "server"];

/** One error in the visitor's language, with a retry button when trying again can help. */
export function ErrorBanner({
  error,
  lang,
  onRetry,
  onDismiss,
}: {
  error: ScreenError;
  lang: Lang;
  onRetry: () => void;
  onDismiss: () => void;
}) {
  const direction = textDirection(lang);
  return (
    <View style={styles.box} accessibilityRole="alert">
      <Text style={[styles.text, direction]}>{t(lang, errorKey(error))}</Text>
      <View style={[styles.row, lang === "ar" && styles.rowRtl]}>
        {RETRYABLE.includes(error) && (
          <Pressable onPress={onRetry} accessibilityRole="button" style={styles.action}>
            <Text style={styles.actionText}>{t(lang, "retry")}</Text>
          </Pressable>
        )}
        {error !== "config" && (
          <Pressable onPress={onDismiss} accessibilityRole="button" style={styles.action}>
            <Text style={styles.actionText}>{t(lang, "cancel")}</Text>
          </Pressable>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  box: { backgroundColor: colors.dangerBg, borderRadius: 10, padding: 12, gap: 8 },
  text: { color: colors.danger, fontSize: 15, lineHeight: 21 },
  row: { flexDirection: "row", gap: 16 },
  rowRtl: { flexDirection: "row-reverse" },
  action: { paddingVertical: 6 },
  actionText: { color: colors.danger, fontWeight: "700", fontSize: 15 },
});
