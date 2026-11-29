# Plan #61 : côté plateforme du push-to-talk du Directeur Général (Rassed)

- **Issue :** #61, « Rassed : mode vocal tunisien pour le Directeur Général ». Bloquée par #13 (moteur vocal) et
  #49 (assistant juridique), toutes deux livrées.
- **Portée :** push-to-talk **en HTTP seulement**. LiveKit, l'émission de jetons et le mains libres relèvent de
  #91. Pas de réponse parlée : le dock n'a besoin que d'une transcription pour reconnaître une des trois
  commandes.
- **Côté écran :** déjà livré par la PR #204 (panneau vocal du DG, consentement d'abord, push-to-talk, trois
  commandes, repli tactile) via l'interface `VoiceTransport`. Ce plan ne fournit que l'implémentation de ce
  transport côté plateforme et la ligne qui le branche. Les composants de l'écran restent à @hsanjebri.
- **Date :** 2026-11-28

## Règles d'or appliquées

- Les faits viennent du code, les choix des modèles de décision, les mots du LLM. La transcription ne sert qu'à
  reconnaître une commande : aucun appel LLM, aucune action, aucune navigation en dehors des trois liens (BF18
  intact).
- Aucune donnée confidentielle ni personnelle ne part vers un service externe : le niveau vient de la
  configuration (`VoiceSettings`), jamais de la requête, et un plafond dans le code le borne.
- Ni audio ni transcription conservés : pas de disque, pas de table, pas de ligne de journal, pas de cache, pas
  dans le détail de l'audit.
- Aucune clé dans le dépôt : tout reste dans `.env`.

## Décisions à trancher avant tout merge (bloquantes)

| # | Décision | Défaut du planificateur | Bloque |
|---|---|---|---|
| D1 | Niveau pour cette phase | `VOICE_DATA_LEVEL=public` en déploiement, plus un **plafond dans le code** `PUSH_TO_TALK_CEILING = "public"` : tout niveau configuré au-dessus est refusé. Le relever est un changement d'une ligne, relu, une fois un fournisseur formellement autorisé (les entrées du registre sont encore `to_confirm: true`). | U1 |
| D2 | Texte du consentement (fr + ar, `voice.consentBody`, fichier de @hsanjebri) | Remplacer « aucun service extérieur » par la vérité : le micro n'écoute que bouton maintenu ; l'audio est transcrit par un service externe (Cohere, Azure en secours) puis supprimé ; ne citer ni marché, ni soumissionnaire, ni montant. Même correction du commentaire de `web/lib/voice.ts:3-4`. Passer `consent_notice_version` à `v2` avec ce texte. | U5 et fin de U4 |
| D3 | Formulation des trois commandes | Garder les indices actuels ; le « document d'architecture » n'est pas dans le dépôt. `toConfirm` reste à l'écran. | rien |
| D4 | `VoiceMic` de l'assistant juridique | **Non branché dans #61.** Les questions juridiques dictées sont les plus susceptibles de contenir des détails de marché, et l'étiquette est une valeur de configuration, pas un contrôle du contenu. Issue de suivi. | rien |

Réponses reçues : à renseigner dans la PR (D1 à D4 restent aux valeurs par défaut tant que l'équipe n'a pas
répondu ; U5 et U4b ne sont pas dans cette livraison de code).

## Ordre d'atterrissage

`U0 plan` → `U1 contrat voice` → `U2 route HTTP + accès` → `U3 gabarit d'environnement` →
`U4 transport web (non monté)` → `U5 texte de consentement (@hsanjebri)` → `U4b ligne de montage`.

U4b ne doit jamais précéder U5 : brancher le transport sous le texte actuel recueillerait un consentement sous
une affirmation fausse.

## U1 : `modules/voice`, un tour push-to-talk sans état

Fichiers : `contract.py` (ajouts seulement), `push_to_talk.py` (nouveau, importé par `service.py`),
`tests/test_push_to_talk.py`, `tests/push_to_talk_helpers.py`.

Contrat ajouté : `TurnOutcome` reçoit `heard` ; `PUSH_TO_TALK_CEILING`, `PushToTalkResult`, `clip_from_wav`,
`max_turn_bytes`, `transcribe_turn`.

Comportement, dans cet ordre (chaque étape est une règle avec un test) :

1. `notice_version` différent de `settings.consent_notice_version` → `consent_required`, sans entrée d'audit
   ni appel d'inférence.
2. Consentement tracé : une entrée `voice.consent_granted` par acteur, version de notice et jour **Africa/Tunis**
   (`dedupe_key`). Si `audit.record` échoue → `consent_required` (fail closed), sans appel d'inférence.
3. Niveau : `settings.data_level` (jamais un paramètre). Au-dessus de `PUSH_TO_TALK_CEILING` →
   `voice_not_allowed`, sans appel d'inférence. Le niveau configuré (pas le plafond) est passé à `transcribe`.
4. Audio : mêmes contrôles et même ordre que le moteur (taux hors `SPEECH_RATES` ou longueur impaire →
   `unsupported_audio` ; durée > `max_utterance_s` → `too_long` ; durée 0 → `empty_audio`), factorisés dans une
   fonction privée commune avec `_turn` (aucun changement de comportement du moteur).
5. `transcribe` : `PolicyBlocked` → `voice_not_allowed` ; autre exception → `stt_unavailable` ; texte vide →
   `nothing_heard` ; sinon `heard`.
6. Journal : issue et durées seulement, jamais le texte, le PCM ni l'acteur.

Tests : bornes de taux (8000/16000 acceptés, 24000/48000 refusés), de durée (480000 échantillons acceptés,
480016 → `too_long`), de 0 ms (15 échantillons → `empty_audio`, 16 → passe), de minuit à Tunis (22:59:59 UTC
et 23:00:00 UTC en hiver), du plafond (`internal` refusé, un cran au-dessus), `max_turn_bytes` (960044 ;
19244 pour `max_utterance_s=0.6`).

Validation : `cd platform && python -m pytest modules/voice/tests -x -q && lint-imports`.

## U2 : route HTTP, accès, table de permissions

Fichiers : `modules/voice/adapters/http.py`, `app/api.py`, `app/access.py`, `app/tests/test_api_voice.py`.

- `POST /voice/turns`, corps `audio/wav` brut, en-tête `X-Voice-Notice` (version de la notice). Tout le reste
  (`level` en paramètre ou en en-tête) est ignoré.
- `Content-Length` > `max_turn_bytes()` → 413 avant lecture ; seconde vérification sur la longueur réelle
  (corps en morceaux) ; mauvais `content-type` → 415 ; WAV illisible → 200 avec `unsupported_audio`.
- L'acteur est `request.state.user.id` (la session, jamais le corps). `Cache-Control: no-store`.
- Permission : `VOICE_USERS = {"director_general"}` seulement, dans `POLICY`. La matrice littérale de
  `test_access.py` est mise à jour avec cette route.

Validation : `cd platform && python -m pytest app/tests/test_api_voice.py app/tests/test_access.py
app/tests/test_voice_end_to_end.py -x -q && lint-imports`.

## U3 : gabarit d'environnement

`.env.example` : commentaire français au-dessus de `VOICE_DATA_LEVEL` (mettre `public` en déploiement ; au-dessus
de `public` le tour push-to-talk est refusé par le code ; la limite d'essai Cohere de 5 requêtes par minute
s'applique désormais aux tours du DG). La valeur reste **vide** dans le gabarit (fail closed).
`VOICE_DATA_LEVEL=public` se règle dans les variables du déploiement, pas dans le dépôt.

## U4 : transport web (non monté)

- `web/lib/pcm.ts` (pur) : `floatTo16`, `downsample` (filtre en boîte, 16 kHz), `encodeWav`, `maxSamples`.
- `web/lib/voice-transport.ts` : `createVoiceTransport` ; micro et `AudioContext` injectables ; plafonne à
  480000 échantillons ; ferme chaque piste sur tous les chemins ; renvoie le texte seulement pour `heard`, `null`
  sinon, sans jamais lever.
- `web/public/voice-capture-worklet.js`, `web/lib/api.ts` (`apiPostBinary`), `web/app/api/voice/turn/route.ts`
  (proxy ; 413 au-delà de 960044 octets ; `no-store`).
- Tests : `pcm.test.ts`, `voice-transport.test.ts`, `voice-turn-route.test.ts`.

## U5 : texte de consentement (propriété de @hsanjebri)

`voice.consentBody` fr et ar selon D2, `consent_notice_version` à `v2`, en-tête du transport à `v2` dans la même
PR, clé `sessionStorage` du dock à changer. Tests : `web/tests/voice-copy.test.ts`, `test_settings.py`.

## U4b : la ligne de montage (après U5 seulement)

`web/components/console-shell.tsx` : `<VoiceDock transport={voiceTransport} />`. `VoiceMic` n'est pas touché (D4).

## Interdit dans ce changement

- Lire le niveau dans la requête, ou le fixer à `internal` « pour que ça marche ».
- Appeler `voice.transcribe` directement depuis la route (contourne consentement et audit).
- Un contrôle de rôle seulement à l'écran : `/voice/turns` est dans `POLICY` pour `director_general` seulement.
- Monter le transport tant que le texte de consentement dit que l'audio reste chez AFI.
- Brancher `VoiceMic`, utiliser la reconnaissance vocale du navigateur, envoyer l'audio ailleurs que vers notre
  route Next.
- Conserver l'audio ou la transcription ; toute clé ou jeton dans le dépôt ; toucher `data/rassed/raw/`, le code
  des salles LiveKit ou le périmètre de #91.

## Ce qui peut casser en silence

- 48 kHz envoyé tel quel → chaque tour est `unsupported_audio` et le dock affiche « noMatch » : gardé par
  `pcm.test.ts` et par le test du transport.
- `VOICE_DATA_LEVEL` vide en déploiement → chaque tour est `voice_not_allowed`, même symptôme.
- Les raisons de refus sont invisibles : `VoiceTransport.stop()` ne renvoie que `string | null`. Suivi pour
  @hsanjebri ; l'issue est journalisée côté serveur en attendant.
- Limite d'essai Cohere (5 requêtes/min) : repli Azure, sinon `stt_unavailable`.
- Dérive de version de notice ou de limite de corps entre le web et la plateforme : un test lit les deux valeurs.
- Refactorer les contrôles audio de `_turn` : `test_engine.py` doit passer sans modification.
- Micro resté ouvert : un chemin de sortie qui oublie `track.stop()` : le test du transport vérifie toutes les
  sorties.
- Jour calculé en UTC au lieu d'Africa/Tunis : deux ou zéro entrées de consentement autour de minuit ; un test de
  frontière le fixe.

## Plan de QA (staging, avant clôture)

1. En DG : ouvrir le dock, accepter le consentement, maintenir et dire « les alertes » → `/rassed/alerts` ;
   répéter pour les deux autres commandes.
2. Maintenir moins de 0,3 s puis relâcher ; maintenir 35 s (coupure à 30 s) : pas de plantage, état cohérent.
3. Refuser l'autorisation du micro : le dock reste utilisable au toucher.
4. En `procurement_officer` : pas de dock ; `curl -X POST /voice/turns` avec sa session → 403.
5. Page d'audit (DG) : une seule entrée `voice.consent_granted` pour le jour, aucune transcription dans le détail.
6. DevTools, onglet Réseau : la requête va vers `/api/voice/turn` seulement, `audio/wav`, réponse `no-store`.
