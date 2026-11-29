import { Modal, Pressable, StyleSheet, Text, View } from "react-native";

import { t, textDirection } from "../lib/copy";
import type { Lang } from "../lib/dalila";
import { colors, shared } from "./theme";

/** Language and « forget this conversation ». Nothing else is kept on the phone. */
export function SettingsSheet({
  visible,
  lang,
  canForget,
  onLanguage,
  onForget,
  onClose,
}: {
  visible: boolean;
  lang: Lang;
  canForget: boolean;
  onLanguage: (lang: Lang) => void;
  onForget: () => void;
  onClose: () => void;
}) {
  const direction = textDirection(lang);
  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose}>
      <View style={styles.backdrop}>
        <View style={styles.sheet}>
          <Text style={[styles.title, direction]}>{t(lang, "settings")}</Text>
          <Text style={[shared.caption, direction]}>{t(lang, "language")}</Text>
          <View style={[styles.row, lang === "ar" && styles.rowRtl]}>
            {(["fr", "ar"] as const).map((code) => (
              <Pressable
                key={code}
                onPress={() => onLanguage(code)}
                accessibilityRole="button"
                accessibilityState={{ selected: lang === code }}
                style={[lang === code ? shared.button : shared.buttonGhost, styles.grow]}
              >
                <Text style={lang === code ? shared.buttonText : shared.buttonGhostText}>{code === "fr" ? "Français" : "العربية"}</Text>
              </Pressable>
            ))}
          </View>
          <Pressable
            onPress={onForget}
            disabled={!canForget}
            accessibilityRole="button"
            style={[shared.buttonGhost, !canForget && styles.disabled]}
          >
            <Text style={shared.buttonGhostText}>{t(lang, "forget")}</Text>
          </Pressable>
          <Pressable onPress={onClose} accessibilityRole="button" style={shared.button}>
            <Text style={shared.buttonText}>{t(lang, "cancel")}</Text>
          </Pressable>
        </View>
      </View>
    </Modal>
  );
}

const styles = StyleSheet.create({
  backdrop: { flex: 1, justifyContent: "flex-end", backgroundColor: "rgba(0,0,0,0.35)" },
  sheet: { backgroundColor: colors.paper, padding: 16, gap: 12, borderTopLeftRadius: 16, borderTopRightRadius: 16 },
  title: { color: colors.ink, fontSize: 18, fontWeight: "700" },
  row: { flexDirection: "row", gap: 10 },
  rowRtl: { flexDirection: "row-reverse" },
  grow: { flex: 1 },
  disabled: { opacity: 0.5 },
});
