import { StyleSheet, Text, View } from "react-native";

import { t, textDirection } from "../lib/copy";
import { zoneName, type Lang, type RankedLot } from "../lib/dalila";
import { colors, shared } from "./theme";

/**
 * The ranked cards, drawn from `ranked` only and in the order the API wrote them. Scores and areas are shown as
 * received (strings and numbers of the API): nothing is computed, sorted or reformatted here, and a simulated
 * answer says so on every card.
 */
export function RankedLots({
  ranked,
  candidates,
  simulated,
  lang,
}: {
  ranked: RankedLot[];
  candidates: number | null;
  simulated: boolean;
  lang: Lang;
}) {
  const direction = textDirection(lang);
  if (ranked.length === 0) {
    return (
      <View style={shared.card} testID="dalila-no-lot">
        <Text style={[shared.body, direction]}>{t(lang, "none")}</Text>
      </View>
    );
  }
  return (
    <View style={styles.list}>
      <Text style={[shared.caption, direction]} testID="dalila-count">
        {t(lang, "candidates", { n: candidates ?? ranked.length })}
      </Text>
      {ranked.map((lot) => (
        <View key={lot.lot_id} style={shared.card} testID={`dalila-lot-${lot.lot_id}`}>
          <Text style={[styles.rank, direction]}>{t(lang, "rankLabel", { rank: lot.rank })}</Text>
          <Text style={[styles.lot, direction]}>{t(lang, "lotLabel", { id: lot.lot_id })}</Text>
          <Text style={[shared.body, direction]}>{zoneName(lot, lang)}</Text>
          <Text style={[shared.body, direction]}>
            {lot.area === null ? t(lang, "areaUnknown") : t(lang, "areaValue", { area: lot.area })}
          </Text>
          <Text style={[shared.body, direction]}>{t(lang, "scoreValue", { score: lot.score, max: lot.max_score })}</Text>
          {simulated && (
            <Text style={[styles.badge, direction]} testID="dalila-simulated">
              {t(lang, "simulated")}
            </Text>
          )}
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  list: { gap: 10 },
  rank: { color: colors.accent, fontWeight: "700", fontSize: 14 },
  lot: { color: colors.ink, fontWeight: "700", fontSize: 18 },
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
});
