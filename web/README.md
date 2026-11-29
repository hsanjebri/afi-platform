# web — écrans Next.js

Interface web commune (Next.js 16 + TypeScript, next-intl pour le français et l'arabe RTL).
Elle ne calcule rien : elle affiche ce que renvoie l'API de `platform/`.

```
web/
  app/[locale]/
    sign-in/      connexion (formulaire, actions serveur signIn / signOut)
    (rassed)/     écrans Rassed : veille J120, fiche AO, planning des séances, « et si »
    (dalila)/     espace Dalila
    (admin)/      administration (comptes, invitations, rôles)
  components/     console partagée (navigation des espaces, utilisateur, langue, déconnexion)
  i18n/           routage fr/ar (fr par défaut, préfixe toujours présent : /fr/..., /ar/...)
  lib/            règles pures testées : accès aux espaces, redirections sûres, sessions
  messages/       textes fr.json et ar.json (mêmes clés, vérifié par les tests)
  proxy.ts        redirige vers la connexion une page de console sans cookie de session
  tests/          tests unitaires (vitest)
```

## Lancer

```bash
cd web
npm ci                      # .npmrc active legacy-peer-deps (bogue npm 9/10 sur cet arbre)
cp .env.example .env.local
npm run dev                 # http://localhost:3000
npm test                    # tests unitaires
npm run typecheck && npm run build
```

## Connexion

- `AUTH_MODE=api` (défaut) : le serveur Next.js appelle l'API d'identité :
  `POST /auth/login` `{email, password}` → pour les rôles métier, cookie de session (nom : `API_SESSION_COOKIE`,
  défaut `afi_session`) ; pour le super admin, `202` avec un cookie de défi (`afi_challenge`, que le serveur
  Next.js garde dans son propre cookie HttpOnly `afi_web_challenge`), puis
  `POST /auth/login/code` (code TOTP), ou `GET`/`POST /auth/enrolment` à la première connexion ;
  `GET /auth/me` → l'utilisateur (`id`, `display_name`, `email`, `roles`) ou 401 ; `POST /auth/logout`.
- `AUTH_MODE=dev` : comptes de test locaux (`lib/auth/dev.ts`, mot de passe `dev`). Refusé quand
  `NODE_ENV=production` (donc jamais avec `next start`).

Le jeton reste dans un cookie HttpOnly posé par le serveur Next.js (`afi_web_session`) ; le navigateur ne le lit
jamais. Chaque rendu de console revérifie la session auprès de l'API ; `proxy.ts` ne fait qu'un contrôle
optimiste (présence du cookie).

## Accès aux espaces

`lib/access.ts` : `rassed` pour les rôles métier des marchés, `dalila` pour `dalila_admin` et `afi_agent`,
`admin` pour `super_admin` seul (le super admin ne voit aucune donnée métier). C'est un réglage d'écran : l'API
reste l'autorité et refuse elle-même chaque route métier. Défaut à confirmer par l'équipe, comme la table des
permissions de #7. La liste des rôles est copiée de `platform/modules/identity/contract.py` ; un test échoue si
elles divergent.

## Thème

Direction : les plans de lotissement de l’AFI. La page de connexion est un plan de zone industrielle (lots, voies),
le formulaire est un lot tracé à l’encre ; une seule parcelle porte la limite rouge, couleur réservée aux délais
(J120) et aux erreurs. Police unique Readex Pro (arabe et latin dessinés ensemble). Jetons en tête de
`app/globals.css` ; la charte graphique de l’AFI, si elle arrive, les remplace là. Propriétés logiques CSS
(`inline-start`/`inline-end`) : l’arabe s’affiche en miroir sans règle supplémentaire.

## Carte Dalila

La carte de zone de l’espace Dalila affiche les lots d’une zone industrielle (statut, position) à partir de ce que
renvoie l’API ; l’écran ne classe ni ne calcule rien. Sans fond de carte, elle s’affiche sur le seul plan des lots,
sans requête vers un tiers. Deux variables, vides par défaut, activent un fond :

- `DALILA_MAP_BASEMAP_URL` : modèle d’URL en `https` avec `{z}/{x}/{y}` ; le navigateur charge alors les tuiles
  depuis cet hôte. Aucune clé dans le dépôt.
- `DALILA_MAP_BASEMAP_ATTRIBUTION` : mention d’attribution, obligatoire avec un fond.

En local, les mettre dans `web/.env.local` (modèle : `.env.example`). Avec Docker Compose, les exporter ou les
mettre dans le `.env` racine sous les noms `MAP_BASEMAP_URL` et `MAP_BASEMAP_ATTRIBUTION` : le service `web` les reçoit (`${MAP_BASEMAP_URL:-}`, vide par défaut ; le fichier compose principal ne nomme jamais Dalila).

L’interface existe en cinq langues (fr, ar en RTL, en, de, tr). Quand un catalogue est partiel, les textes
manquants retombent sur le français.
