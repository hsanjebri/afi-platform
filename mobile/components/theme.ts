import { StyleSheet } from "react-native";

/** One small palette for the whole screen. */
export const colors = {
  ink: "#1b2a2f",
  muted: "#5b6b70",
  line: "#d5dde0",
  paper: "#ffffff",
  ground: "#f4f7f8",
  accent: "#0f6b5c",
  accentInk: "#ffffff",
  danger: "#9b2c2c",
  dangerBg: "#fdeeee",
  simulated: "#8a5a00",
  simulatedBg: "#fff4d6",
};

export const shared = StyleSheet.create({
  button: {
    backgroundColor: colors.accent,
    borderRadius: 10,
    paddingHorizontal: 16,
    paddingVertical: 12,
    alignItems: "center",
    justifyContent: "center",
    minHeight: 44,
  },
  buttonText: { color: colors.accentInk, fontSize: 16, fontWeight: "600" },
  buttonGhost: {
    backgroundColor: colors.paper,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: colors.accent,
    paddingHorizontal: 16,
    paddingVertical: 12,
    alignItems: "center",
    justifyContent: "center",
    minHeight: 44,
  },
  buttonGhostText: { color: colors.accent, fontSize: 16, fontWeight: "600" },
  card: {
    backgroundColor: colors.paper,
    borderColor: colors.line,
    borderWidth: 1,
    borderRadius: 12,
    padding: 14,
    gap: 6,
  },
  caption: { color: colors.muted, fontSize: 13 },
  body: { color: colors.ink, fontSize: 16, lineHeight: 23 },
});
