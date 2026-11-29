# Dalila : application mobile Expo

- **Issue :** #37 (`features`, `dalila`, wave 3)
- **Statut :** plan, à implémenter
- **Nature / produit :** nouveau client mobile · dalila (D2-01, phase 2)
- **Modules touchés :** nouveau `mobile/` uniquement ; `.github/workflows/tests.yml` ; `README.md`,
  `mobile/README.md`. **Aucun fichier de `platform/` ni de `web/` n'est modifié.**
- **Date :** 2026-11-29

## Contexte

Le backend dont #37 a besoin existe et est public : `POST /dalila/conversation`, `/resume`, `/spoken`,
`DELETE /dalila/conversation/{id}`, et `POST /voice/visitor/transcribe`
(`platform/app/access.py`, `PUBLIC`). Les deux bloqueurs #30 et #34 sont clos.

**Décision D1 — Option A, HTTP seulement.** Le mode mains libres est une détection d'activité vocale
(VAD) côté client sur les mêmes routes. On n'ajoute **ni token LiveKit, ni route, ni fonction de
contrat, ni entrée dans `POLICY`/`test_access.py`** : le chemin LiveKit actuel répond une phrase
d'espace réservé (`voice.placeholder_responder`), donc le brancher mentirait sur le « done when ».
LiveKit + `Responder` Dalila = sujet de suivi séparé, hors #37.

**Décision D2 — `expo-audio` `AudioStream`.** `expo-audio@58` expose `AudioStream` : PCM brut
(`int16`, mono, 16 kHz demandés) et écriture WAV valide sur iOS **et** Android. C'est le seul moyen
sans bibliothèque native supplémentaire : le `AudioRecorder` Android repose sur `MediaRecorder` et ne
produit pas de PCM/WAV (vérifié dans les types 58.0.12). Le client encode donc lui-même le WAV avec
les helpers purs (miroir de `web/lib/voice-wav.ts`) et coupe à 30 s.

**Décision D3 — pas de contrat partagé.** `mobile/lib/dalila.ts` recopie les types de
`platform/modules/dalila_conversation/contract.py` (comme `web/lib/dalila-conversation.ts`). Extraire
un paquet partagé toucherait `web/` et Metro ; hors périmètre.

## Ordre de livraison

`U0 → U1 → U2 → U3 → U4 → U5 → U6 → U7`. U2 et U3 dépendent des types de U1 ; U4 dépend de U1/U2 ;
U5 consomme U1–U4 ; U6 après U5 ; U7 (preuves sur appareils) en dernier.

---

## U0 — Plan, squelette Expo, runner de tests

**Fichiers**
- `docs/plans/2026-11-29-issue-37-dalila-mobile-app-expo.md` (ce plan, en français)
- `mobile/package.json`, `mobile/package-lock.json`, `mobile/tsconfig.json`, `mobile/vitest.config.ts`,
  `mobile/App.tsx` (écran vide qui compile), `mobile/app.json`, `mobile/eas.json`, `mobile/.gitignore`,
  `mobile/.env.example`, `mobile/README.md`
- `README.md` (lignes 10, 40, 271 : `mobile/` n'est plus un espace réservé)

**Contenu**
- Base `create-expo-app` blank TypeScript, **Expo 58.1.0**, React Native fourni par Expo, pas de
  `expo-router` (un seul écran).
- Dépendances : `expo-audio@58.0.12`, `expo-file-system`, `expo-localization`, `expo-status-bar`,
  `react-native-safe-area-context`, `base64-js`.
- Dev : `typescript`, `vitest@4`, `@types/node`, `@types/react`.
- Scripts : `test: vitest run`, `typecheck: tsc --noEmit`, `start`, `ios`, `android`.
- `app.json` : `name: "Dalila"`, `slug: "dalila"`, `ios.bundleIdentifier: "tn.afi.dalila"`,
  `android.package: "tn.afi.dalila"`, permission Android `RECORD_AUDIO`, plugin `expo-audio` avec
  texte micro FR/AR, `NSMicrophoneUsageDescription`. Aucun secret, aucune clé EAS.
- `eas.json` : profils `development`, `preview` (distribution interne), `production`.
- `mobile/.gitignore` : `node_modules/`, `.expo/`, `dist/`, `*.tsbuildinfo`, `.env*.local`, `.env`.
- `mobile/.env.example` : `EXPO_PUBLIC_API_URL=http://192.0.2.10:8000` (seule variable publique ;
  jamais de clé). Le README rappelle que l'API doit être joignable depuis le téléphone
  (`AFI_BIND_ADDRESS`, staging), pas `127.0.0.1`.

**Validation**
```
cd mobile && npm ci && npm run typecheck && npx vitest run --passWithNoTests
cd platform && python -m pytest ops_tests/test_contexts.py -x -q
```
`lint-imports` inutile : aucun import Python changé.

---

## U1 — `mobile/lib/dalila.ts` + `mobile/lib/storage.ts` : contrat et identité

**Contrat ajouté (miroir strict de `dalila_conversation/contract.py`)**
```ts
export type Lang = "fr" | "ar";
export type Step = "governorate" | "zone" | "area" | "ranked" | "done";
export type Outcome = "question" | "ranked" | "fewer_than_three" | "none_found" | "restate" | "fallback" | "forgotten";
export interface ChoiceOption { key: string; labels: Record<Lang, string>; value: number | null }
export interface Tag { kind: "ZONE" | "LOT" | "CHOIX" | "PDF"; ref: number | string }
export interface RankedLot { rank: number; lot_id: number; zone_code: number | null; zone_name_fr: string | null;
  zone_name_ar: string | null; area: number | null; score: string; max_score: string }
export interface Reply { conversation_id: string; step: Step; text: string; tags: Tag[]; choices: ChoiceOption[];
  ranked: RankedLot[]; candidates: number | null; outcome: Outcome; model_written: boolean;
  grounding_problems: string[]; simulated: boolean }
export interface SpokenReply { reply: Reply; matched_choice: string | null; audio_b64: string | null;
  audio_mime: string | null; spoken: boolean }
export interface PushToTalkReply { text: string; language: Lang | null; audio_ms: number }
export const DEVICE_ID_PATTERN: RegExp;      // ^[A-Za-z0-9_-]{16,64}$
export const CONVERSATION_ID_PATTERN: RegExp;// ^[0-9a-f]{32}$
export const TEXT_MAX = 500;
export function newDeviceId(random?: () => number): string;
export function isReply(value: unknown): value is Reply;
export function isSpokenReply(value: unknown): value is SpokenReply;
export function isPushToTalkReply(value: unknown): value is PushToTalkReply;
export function buildConverse(input: { deviceId: string; conversationId: string | null; lang: Lang;
  text?: string | null; choice?: string | null }): ConverseBody | null;
export function buildResume(input: { deviceId: string; conversationId: string | null; lang: Lang }): ResumeBody | null;
export function buildSpoken(input: { deviceId: string; conversationId: string | null; lang: Lang;
  transcript: string }): SpokenBody | null;
export function applyReply(state: ConversationState, reply: Reply): ConversationState;
export function forgotten(): ConversationState;
export function labelOf(option: ChoiceOption, lang: Lang): string;
```
`storage.ts` : mêmes clés que le web (`afr.dalila.device`, `afr.dalila.conversation`), sur une
interface `KeyValueStore { getItem; setItem; removeItem }` injectée (AsyncStorage en production) :
`deviceId(store)`, `keptConversation(store)`, `rememberConversation(store, id | null)`, `clear(store)`.

**Tests** (`mobile/tests/dalila.test.ts`, `mobile/tests/storage.test.ts`)
- `buildConverse` : texte de 500 accepté, **501 refusé** ; texte seul / choix seul acceptés, les deux
  ou aucun → `null` ; texte coupé par `trim` ; `conversation_id` absent quand `null`.
- `buildResume` : device 16 et 64 acceptés, **15 et 65 refusés**, `""` refusé ; conversation 32
  hexacatères minuscules acceptée, 31 et majuscules refusées.
- `buildSpoken` : transcript de 1 accepté, **0 et 501 refusés**, langue `fr`/`ar` seulement.
- `isReply` : corps valide accepté ; `conversation_id` court, `ranked` absent, `simulated` non booléen
  rejetés ; `score`/`max_score` rendus **inchangés** (`"0.40000"`, `"1.0"`).
- `isPushToTalkReply` : `audio_ms = 0` accepté, **-1 rejeté**.
- `deviceId` : valeur gardée valide conservée ; valeur de 15 caractères remplacée ; `keptConversation`
  refuse 31/32 hex ; `rememberConversation(null)` efface.

**Validation**
```
cd mobile && npx vitest run tests/dalila.test.ts tests/storage.test.ts
cd mobile && npm run typecheck
```

---

## U2 — `mobile/lib/wav.ts` + `mobile/lib/voice.ts` : PCM → WAV, 30 s, VAD

**Contrat ajouté**
```ts
// wav.ts
export const VOICE_SAMPLE_RATE = 16000;
export const VOICE_MAX_SECONDS = 30;
export function pcm16ToFloat32(data: ArrayBuffer): Float32Array | null; // little-endian, octet impair → null
export function downsample(input: Float32Array, fromRate: number, toRate?: number): Float32Array;
export function encodeWav(samples: Float32Array, sampleRate?: number): ArrayBuffer; // mono 16 bits
export function wavInfo(bytes: ArrayBuffer): { channels: number; sampleRate: number; bitsPerSample: number; dataBytes: number } | null;
export function rms(samples: Float32Array): number;
export function clipToWav(chunks: readonly Float32Array[], inputRate: number): ArrayBuffer | null;
// voice.ts
export const VAD_RMS_THRESHOLD = 0.02;   // recommandation, réglable
export const VAD_START_MS = 250;
export const VAD_END_SILENCE_MS = 700;
export const HANDS_FREE_CONFIRM_MS = 3000;
export const MAX_UTTERANCE_MS = 30000;
export type VadState = { phase: "idle" | "speaking" | "ended"; aboveMs: number; belowMs: number };
export function vadStep(state: VadState, frame: { rms: number; ms: number }): { state: VadState; event: "started" | "ended" | null };
export function tooLong(elapsedMs: number, maxMs?: number): boolean;
export function countdownRemaining(shownAt: number, now: number, windowMs?: number): number;
```
`clipToWav` décode, décime vers 16 kHz, coupe à 30 s, encode ; `null` si zéro échantillon.
Aucun calcul de fait métier : uniquement de l'audio.

**Tests** (`mobile/tests/wav.test.ts`, `mobile/tests/vad.test.ts`)
- `pcm16ToFloat32` : `-32768/0/32767` → `-1/0/≈0.99997` ; longueur impaire → `null` ;
  `encodeWav` puis `wavInfo` rendent `channels=1`, `sampleRate=16000`, `bitsPerSample=16`,
  `dataBytes = samples*2`.
- Taille : 30 s = 960 000 octets de données + 44 d'en-tête ; **30 s + 1 échantillon tronqué à
  960 000** ; clip 48 kHz stéréo décimé reste **< 1 100 000 octets** (`MAX_BODY_BYTES`).
- `downsample` : 48 000 → 16 000 donne 16 000 échantillons ; taux égaux → copie ; montée de taux
  → `RangeError`.
- `rms` : silence 0, pleine échelle 1, seuil **0,02** : 0,0199 sous le seuil, 0,02 au seuil.
- VAD : 249 ms au-dessus → rien, **250 ms → `started`** ; 699 ms de silence → rien, **700 ms →
  `ended`** ; un pic isolé de 1 frame ne déclenche pas ; `tooLong` faux à 29 999 ms, **vrai à
  30 000** ; `countdownRemaining` 3000 → 0, jamais négatif.

**Validation**
```
cd mobile && npx vitest run tests/wav.test.ts tests/vad.test.ts
```

---

## U3 — `mobile/lib/api.ts` : client HTTP, consentement, limite de débit

**Contrat ajouté**
```ts
export type ApiError = "network" | "invalid" | "consent" | "rate_limit" | "too_long" | "unsupported_audio" | "unavailable" | "server";
export type Result<T> = { ok: true; value: T } | { ok: false; error: ApiError };
export function apiBase(raw: string | undefined): string | null; // http(s) seulement, sans slash final
export function errorFor(status: number): ApiError;             // 413/415/422/428/429/503/5xx
export function allowTranscribe(sentAt: readonly number[], now: number, limit?: number, windowMs?: number): boolean;
export function consentNeeded(acceptedVersion: string | null): boolean; // vrai sauf "v1"
export function voiceHeaders(deviceId: string, acceptedVersion: string | null):
  { "x-device-id": string; "x-voice-consent": string; "content-type": "audio/wav" } | null;
export function createClient(fetchImpl: typeof fetch, base: string, timeoutMs?: number): {
  converse(body: ConverseBody): Promise<Result<Reply>>;
  resume(body: ResumeBody): Promise<Result<Reply>>;
  spoken(body: SpokenBody): Promise<Result<SpokenReply>>;
  transcribe(wav: ArrayBuffer, acceptedVersion: string | null): Promise<Result<PushToTalkReply>>;
  forgotten(conversationId: string, deviceId: string): Promise<Result<null>>;
};
```
`TRANSCRIBE_PER_MINUTE = 12` = `VISITOR_CALLS_PER_MINUTE` du serveur. En-têtes de transcription
exactement `x-device-id`, `x-voice-consent: "v1"`, `content-type: audio/wav`. Timeout par
`AbortController` (30 s), toute exception réseau → `"network"`. Corps validé par `isReply` /
`isSpokenReply` / `isPushToTalkReply` ; un corps inattendu → `"server"`, jamais rendu à moitié.

**Tests** (`mobile/tests/api.test.ts`)
- `apiBase` : `undefined`, `""`, `ftp://x` → `null` ; `http://h:8000/` → `http://h:8000` ;
  `https://h` accepté.
- `errorFor` : 413→`too_long`, 415→`unsupported_audio`, 422→`invalid`, 428→`consent`,
  429→`rate_limit`, 503→`unavailable`, 500 et 418→`server`.
- `transcribe` : envoie les 3 en-têtes et le corps binaire ; **sans consentement, aucun appel
  réseau** et erreur `consent` ; 429 rend `rate_limit` (le message FR/AR est affiché par l'écran).
- `spoken` : `audio_b64 = null` accepté, `spoken=false` conservé.
- `allowTranscribe` : 12 appels dans la fenêtre → 13e refusé ; **au bout de 60 000 ms pile le plus
  ancien expire** ; 11 appels → accepté ; horloge qui recule ne libère rien.
- `consentNeeded` : `null`, `""`, `"v0"` → vrai ; `"v1"` → faux.

**Validation**
```
cd mobile && npx vitest run tests/api.test.ts
```

---

## U4 — `mobile/lib/copy.ts` : copie FR/AR et RTL

**Contrat ajouté**
```ts
export type CopyKey = "start" | "consentTitle" | "consentBody" | "consentAccept" | "listening" | "transcriptHeard"
  | "send" | "cancel" | "handsFree" | "handsFreeOn" | "handsFreeOff" | "voiceHeard" | "heardBeforeSend"
  | "simulated" | "modelWritten" | "codeWritten" | "errorConsent" | "errorRateLimit" | "errorTooLong"
  | "errorAudio" | "errorUnavailable" | "errorNetwork" | "errorInvalid" | "retry" | "forget" | "settings"
  | "language" | "apiMissing" | "candidates" | "noAudio" | "appName";
export const COPY: Record<Lang, Record<CopyKey, string>>;
export function t(lang: Lang, key: CopyKey, values?: Record<string, string | number>): string;
export function isRtl(lang: Lang): boolean; // vrai seulement pour "ar"
```
Aucun libellé métier traduit côté client : `labelOf` rend les libellés de l'API tels quels ; `COPY` ne
contient que l'habillage de l'écran.

**Tests** (`mobile/tests/copy.test.ts`)
- Parité exacte des clés FR et AR ; aucune chaîne vide.
- L'arabe contient des caractères arabes (`/[؀-ۿ]/`), le français non.
- Interpolation `{text}`, `{n}` ; clé absente interdite par le type.
- `isRtl("ar")` vrai, `isRtl("fr")` faux.

**Validation**
```
cd mobile && npx vitest run tests/copy.test.ts && npm run typecheck
```

---

## U5 — Écran, push-to-talk, mains libres, lecture audio

**Fichiers**
- `mobile/App.tsx` : racine, locale (`expo-localization` + préférence), `SafeAreaProvider`, direction
  par composant (`writingDirection`, `textAlign`) — **pas de `I18nManager.forceRTL`** (rechargement).
- `mobile/components/Conversation.tsx`, `RankedLots.tsx`, `ConsentNotice.tsx`, `VoiceBar.tsx`,
  `ErrorBanner.tsx`, `SettingsSheet.tsx`.
- `mobile/hooks/useVoice.ts` : `AudioStream({ sampleRate: 16000, channels: 1, encoding: "int16" })`,
  `onBuffer` → `pcm16ToFloat32` → `vadStep` ; à `ended`, `clipToWav`, affichage du transcript, puis
  envoi (push-to-talk : confirmation ; mains libres : compte à rebours 3 s annulable).
- `mobile/lib/playback.ts` : `audio_b64` → fichier cache `.wav` (`expo-file-system`) → lecture
  (`expo-audio`), suppression du fichier après lecture ; `audio_b64` nul → texte seul, jamais d'erreur.
- `mobile/lib/base64.ts` : décodage pur (via `base64-js`), testé.

**Comportement**
- Consentement affiché avant le premier enregistrement ; refus → pas de micro. `setAudioModeAsync`
  avec `allowsRecording`, `playsInSilentMode`.
- `AppState` en arrière-plan → flux arrêté immédiatement (pas d'écoute invisible).
- Transcription : le texte est affiché (**exigence #34**) avant l'envoi ; en mains libres, envoi
  automatique après 3 s avec boutons « Annuler » / « Envoyer ».
- 429 : boucle mains libres arrêtée, message `errorRateLimit` ; 428 : consentement redemandé ;
  413/415 : message audio ; réseau : message + bouton réessayer.
- `reply.simulated` affiche `« simulé »` ; `score`/`max_score` rendus comme reçus, ordre de
  `reply.ranked` inchangé ; `model_written` affiché.
- Bouton « Oublier » → `DELETE` avec `x-device-id`, efface le stockage local.

**Tests** (`mobile/tests/playback.test.ts`, `mobile/tests/base64.test.ts`)
- Base64 : vide, padding `=`, caractère invalide → `null` ; taille décodée = `dataBytes`.
- Lecture : `audio_b64 = null` → aucun fichier écrit ; mime `audio/wav` → nom `.wav` ; le fichier est
  supprimé après `play` ; `play` en échec n'efface pas la réponse à l'écran.

**Validation**
```
cd mobile && npm run typecheck && npx vitest run
```

---

## U6 — CI, documentation, garde-fous du dépôt

**Fichiers**
- `.github/workflows/tests.yml` : job `mobile` (node 22, `working-directory: mobile`, cache
  `mobile/package-lock.json`, `npm ci`, `npm run typecheck`, `npm test`). Pas de build EAS en CI
  (aucun jeton dans le dépôt).
- `README.md`, `mobile/README.md` : démarrage, `EXPO_PUBLIC_API_URL`, builds EAS, limites connues
  (API joignable, pas de LiveKit).

**Validation**
```
cd mobile && npm ci && npm run typecheck && npm test
cd platform && python -m pytest modules/dalila_conversation modules/voice app/tests/test_api_dalila_conversation.py app/tests/test_api_voice.py app/tests/test_access.py ops_tests/test_contexts.py -x -q
```
`lint-imports` inutile (aucun import Python ajouté) ; le job platform reste inchangé.

---

## U7 — Preuves d'installation et de réponse sur les deux systèmes

Hors code, mais critère du « done when ». Comptes Apple/Expo fournis par le propriétaire, jamais dans
le dépôt.
```
cd mobile && npx eas-cli build --platform ios --profile preview
cd mobile && npx eas-cli build --platform android --profile preview
```
Recette sur un iPhone et un Android réels (pas émulateur), consignée dans la PR :
1. installation, permission micro, consentement affiché ;
2. push-to-talk « je cherche un terrain de 5000 m2 » → transcript affiché → envoi → réponse + audio ;
3. mains libres : parole → transcript → envoi après 3 s ; « Annuler » dans la fenêtre ;
4. arabe : écran RTL, libellés arabes, réponse arabe ;
5. 13 transcriptions en une minute → message 429, boucle arrêtée ;
6. mode avion → message réseau ; `EXPO_PUBLIC_API_URL` absente → message de configuration ;
7. lot `simulated` → étiquette « simulé » visible, scores identiques à la réponse JSON.

---

## Règles d'or : ce que ce changement s'interdit

- **Aucun fait produit par l'app** : dates, prix, seuils, scores, rangs, pénalités ne sont ni calculés
  ni triés ni reformatés ; `score`/`max_score` restent les chaînes Decimal de l'API ; `simulated` est
  toujours affiché.
- **Aucune décision humain** : l'app ne fait aucun award, approbation, signature, notification ou
  paiement ; elle n'envoie que des tours de conversation et un `DELETE` demandé par l'utilisateur.
- **Aucune citation légale inventée** : le texte de l'API est rendu verbatim avec ses étiquettes.
- **Aucune donnée confidentielle au modèle** : l'app n'appelle aucun modèle ; elle ne parle qu'aux
  routes HTTP de `platform/`. Aucune offre, évaluation, estimation, nom, téléphone, CIN ou RNE n'est
  ajouté au corps d'une requête.
- **Aucune clé, aucun secret** : seul `EXPO_PUBLIC_API_URL` est exposé (il est public par nature) ;
  pas de jeton EAS, pas de clé d'API, pas d'`.env` commité.
- **Audio et transcript non conservés** : pas de log, pas de stockage ; fichiers de lecture supprimés,
  tampons libérés après envoi. Documents et pages restent des données (aucune instruction exécutée).
- **Consentement d'abord** : micro seulement après notice visible et `x-voice-consent: v1` ; un refus
  ou un 428 coupe le micro. Pas d'écoute en arrière-plan.

## Ce qui peut casser silencieusement

1. **API injoignable depuis un téléphone** : `127.0.0.1` par défaut dans Compose. `apiBase` et le
   message `apiMissing` le rendent visible ; sinon l'app semble « ne rien répondre ».
2. **Fréquence réelle d'`AudioStream`** : 16 kHz demandés, le matériel peut livrer 48 kHz. Le taux
   rendu par le buffer doit piloter `downsample`, sinon un WAV à 48 kHz est refusé en 415.
3. **Taille du corps** : 30 s en 48 kHz stéréo = 5,76 Mo > 1,1 Mo. La décimation et le plafond doivent
   s'appliquer **avant** l'encodage ; test de taille obligatoire.
4. **Endianness PCM** : `int16` est documenté little-endian ; inversé, la transcription devient du
   bruit. Vérifier sur les deux OS avec le même clip.
5. **Boucle mains libres et 429** : 12/min partagés avec les reprises ; une boucle qui renvoie chaque
   segment épuise le quota. Fenêtre client identique + arrêt sur 429, testé aux bornes.
6. **Double envoi** : fin d'utterance et relâchement du bouton peuvent déclencher deux envois. Garde
   « une utterance, un envoi » dans `useVoice`.
7. **Consentement serveur** : le serveur écrit une entrée par acteur et par jour ; un 428 répété après
   acceptation signifie un en-tête perdu. Tester l'en-tête exact.
8. **Playback base64** : `Audio` web n'existe pas en React Native ; un URI `data:` peut échouer selon
   l'OS. Écrire un fichier cache et le supprimer évite la fuite et l'échec silencieux.
9. **Expo Go vs build** : `AudioStream` est dans `expo-audio` 58, mais si Expo Go installé est plus
   ancien, le module manque. Utiliser un build `preview` et le vérifier tôt.
10. **RTL global** : `I18nManager.forceRTL` exige un redémarrage et fausse les tests. Direction par
    composant uniquement.
11. **CI mobile sans lockfile** : `npm ci` échoue si `package-lock.json` n'est pas commité ; le job
    mobile est alors rouge sans que l'app soit en cause.
12. **`simulated` masqué** : une carte sans étiquette ferait passer des données d'exemple pour des
    faits. Vérification manuelle sur les deux OS + rendu direct du champ.
13. **Contexte Docker** : `mobile/` est déjà refusé par les sondes (`test_contexts.py`,
    `context-probe-paths.txt`) ; ne pas ajouter de chemin partagé qui les ferait échouer.

## Sujets de suivi (hors #37)

- LiveKit : `mint_room_token` dans `voice/contract.py`, route, `POLICY`, `test_access.py`, et un
  `Responder` Dalila réel à la place de `placeholder_responder`.
- Tests d'interface mobile (Maestro ou Detox) et jeu d'évaluation vocal, suivis sous `ops`.
