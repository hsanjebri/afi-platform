# mobile — application Expo de Dalila

Application iOS et Android, un seul code (Expo 58, React Native, TypeScript). Elle parle à l'API de
`platform/` par les routes publiques de Dalila ; **aucune logique métier, aucun calcul de fait, aucune
clé d'API ici** : dates, scores, rangs et textes viennent de l'API et sont rendus tels quels.
Livrée hors Docker (le dossier est refusé par les contextes de build, voir `ops_tests/test_contexts.py`).

## Démarrage

```
cd mobile
cp .env.example .env          # EXPO_PUBLIC_API_URL : l'API, joignable depuis le téléphone
npm ci
npm run typecheck && npm test
npm start                     # puis scanner le QR avec un build de développement
```

`EXPO_PUBLIC_API_URL` est la seule variable lue ; elle est publique par nature (incluse dans le paquet),
jamais de clé. L'API doit être joignable **depuis le téléphone** : pas `127.0.0.1` (adresse par défaut de
Compose, voir `AFI_BIND_ADDRESS`) mais l'adresse du poste sur le réseau, ou l'URL de staging.

## Builds

```
npx eas-cli build --platform ios --profile preview
npx eas-cli build --platform android --profile preview
```

Les comptes Apple et Expo sont ceux du propriétaire, jamais dans le dépôt ; aucun build EAS en CI.
Utiliser un build `preview` (ou `development`) plutôt qu'Expo Go : `AudioStream` est dans `expo-audio` 58.

## Ce que l'application fait et ne fait pas

- Routes utilisées (publiques, sans session) : `POST /dalila/conversation`, `/resume`, `/spoken`,
  `DELETE /dalila/conversation/{id}` et `POST /voice/visitor/transcribe`. Rien d'autre.
- Push-to-talk : maintenir le bouton, relâcher, lire le texte transcrit, « Envoyer » ou « Annuler ».
- Mains libres : détection d'activité vocale côté client ; le texte transcrit est montré, puis envoyé
  après 3 s sauf « Annuler ». Une limite de 12 transcriptions par minute (celle du serveur) arrête la boucle.
- Le micro ne s'ouvre qu'après la notice de consentement (`x-voice-consent: v1`) et s'arrête dès que
  l'application quitte le premier plan. L'audio et le texte transcrit ne sont ni journalisés ni stockés.
- Aucun fait n'est calculé ici : rangs, scores (chaînes Decimal), surfaces, `« simulé »` et textes viennent de
  l'API et sont affichés tels quels. Aucune attribution, approbation, signature ni paiement : une personne décide.
- Arabe : direction par composant (pas de `I18nManager.forceRTL`, qui exige un rechargement).

## Tests

`npm test` (Vitest, Node) couvre le contrat, les corps de requête, le WAV 16 kHz plafonné à 30 s, le détecteur
vocal, le client HTTP, le consentement, la fenêtre de 12 appels par minute, la copie FR/AR et la lecture audio,
avec leurs bornes. Les écrans et le micro se vérifient sur appareils réels (recette du plan, U7).

## Limites connues

- Mains libres = détection d'activité vocale côté client sur les routes HTTP existantes ; le transport
  LiveKit n'est pas branché (la réponse actuelle est une phrase d'espace réservé), sujet de suivi.
- La recette sur iPhone et Android réels est consignée dans la PR (plan, U7).
