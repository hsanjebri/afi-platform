import AsyncStorage from "@react-native-async-storage/async-storage";
import { getLocales } from "expo-localization";
import { StatusBar } from "expo-status-bar";
import { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaProvider, SafeAreaView } from "react-native-safe-area-context";

import { ConsentNotice } from "./components/ConsentNotice";
import { Conversation } from "./components/Conversation";
import { ErrorBanner } from "./components/ErrorBanner";
import { SettingsSheet } from "./components/SettingsSheet";
import { colors } from "./components/theme";
import { VoiceBar } from "./components/VoiceBar";
import { useConversation } from "./hooks/useConversation";
import { useVoice } from "./hooks/useVoice";
import { apiBase, createClient, VOICE_NOTICE_VERSION } from "./lib/api";
import { resolveLang, t, textDirection } from "./lib/copy";
import type { Lang } from "./lib/dalila";
import { nativePlaybackPorts } from "./lib/nativePlayback";
import { playSpoken } from "./lib/playback";
import { forgetConsent, keptConsent, keptLanguage, rememberConsent, rememberLanguage } from "./lib/storage";

const store = AsyncStorage;

/** One screen: Dalila's guided conversation, by buttons, typing and voice. Facts all come from the API. */
export default function App() {
  const [lang, setLang] = useState<Lang>(() => resolveLang(null, getLocales()[0]?.languageCode ?? null));
  const [consent, setConsent] = useState<string | null>(null);
  const [consentShown, setConsentShown] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);

  // EXPO_PUBLIC_API_URL is the only setting; a missing one is shown on the screen, never guessed
  const client = useMemo(() => {
    const base = apiBase(process.env.EXPO_PUBLIC_API_URL);
    return base === null ? null : createClient(fetch, base);
  }, []);

  const conversation = useConversation({ client, store, lang });

  useEffect(() => {
    void keptLanguage(store).then((saved) => {
      if (saved !== null) setLang(resolveLang(saved, null));
    });
    void keptConsent(store).then(setConsent);
  }, []);

  const voice = useVoice({
    client,
    deviceId: conversation.deviceId,
    consentVersion: consent,
    onNeedConsent: () => setConsentShown(true),
    onConsentRefused: () => {
      setConsent(null);
      void forgetConsent(store);
      setConsentShown(true);
    },
    busy: conversation.busy,
    onError: conversation.setError,
    onSend: async (transcript) => {
      const answer = await conversation.sendSpoken(transcript);
      // the words and the answer are on the screen; the voice is a bonus that never raises an error
      if (answer !== null) await playSpoken(answer, nativePlaybackPorts, Date.now().toString(36));
    },
  });

  const direction = textDirection(lang);
  const canTalk = client !== null && conversation.deviceId !== "";

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.root}>
        <StatusBar style="dark" />
        <View style={[styles.header, lang === "ar" && styles.headerRtl]}>
          <Text style={[styles.title, direction]}>{t(lang, "appName")}</Text>
          <Pressable onPress={() => setSettingsOpen(true)} accessibilityRole="button" accessibilityLabel={t(lang, "settings")}>
            <Text style={styles.settings}>{t(lang, "settings")}</Text>
          </Pressable>
        </View>
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          {conversation.error !== null && (
            <ErrorBanner error={conversation.error} lang={lang} onRetry={conversation.retry} onDismiss={conversation.dismissError} />
          )}
          {consentShown && (
            <ConsentNotice
              lang={lang}
              onAccept={() => {
                setConsent(VOICE_NOTICE_VERSION);
                void rememberConsent(store, VOICE_NOTICE_VERSION);
                setConsentShown(false);
              }}
              onDecline={() => setConsentShown(false)}
            />
          )}
          <Conversation
            state={conversation.state}
            lang={lang}
            resuming={conversation.resuming}
            busy={conversation.busy}
            heard={voice.heard}
            onStart={conversation.start}
            onChoose={conversation.choose}
            onSendText={conversation.sendText}
          />
        </ScrollView>
        <VoiceBar
          lang={lang}
          phase={voice.phase}
          handsFree={voice.handsFree}
          transcript={voice.transcript}
          countdownMs={voice.countdownMs}
          disabled={!canTalk || conversation.busy}
          onPressIn={voice.pressIn}
          onPressOut={voice.pressOut}
          onToggleHandsFree={voice.setHandsFreeMode}
          onSend={voice.send}
          onCancel={voice.cancel}
        />
        <SettingsSheet
          visible={settingsOpen}
          lang={lang}
          canForget={conversation.state.conversationId !== null}
          onLanguage={(next) => {
            setLang(next);
            void rememberLanguage(store, next);
          }}
          onForget={() => {
            voice.clearHeard();
            void conversation.forget();
            setSettingsOpen(false);
          }}
          onClose={() => setSettingsOpen(false)}
        />
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1, backgroundColor: colors.ground },
  header: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", padding: 16 },
  headerRtl: { flexDirection: "row-reverse" },
  title: { fontSize: 22, fontWeight: "800", color: colors.ink },
  settings: { color: colors.accent, fontSize: 15, fontWeight: "700" },
  content: { padding: 16, gap: 12 },
});
