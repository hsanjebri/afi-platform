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

## Limites connues

- Mains libres = détection d'activité vocale côté client sur les routes HTTP existantes ; le transport
  LiveKit n'est pas branché (la réponse actuelle est une phrase d'espace réservé), sujet de suivi.
- La recette sur iPhone et Android réels est consignée dans la PR (plan, U7).
