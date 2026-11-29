# Dalila : tableau de bord Insights, quatre vues phase 1

- **Issue :** #36 · features · dalila · wave-2 (plan item D1-14, phase 1)
- **Bloquée par :** #14 (moteur Insights), #11 (web shell), #30 (agent conversationnel guidé), tous livrés
- **Modules touchés :** `identity`, `dalila_conversation`, `insights` (contrat, projection, tableau de bord, route),
  `platform/app/access.py`, écran web `/dalila/insights`
- **Branche :** `issue-36-dalila-insights-dashboard-four-phase-1-v`
- **Date :** 2026-11-28

## Contexte

Le tableau de bord montre à l'équipe Dalila ce que les visiteurs demandent : demande contre offre par zone, demande
non satisfaite, tendances, questions sans réponse. Tout vient des résumés nocturnes de l'engine Insights (#14) et
respecte la règle des 5 sessions : une cellule n'est publiée que si au moins `MIN_SESSIONS` (5) sessions distinctes
y contribuent. Aucun chiffre, bande, taux ou seuil n'est produit par un modèle.

## Décisions prises dans ce plan (à confirmer par l'équipe, sinon s'arrêter)

| # | Décision | Pourquoi | Alternative écartée |
|---|----------|----------|---------------------|
| D1 | La session anonyme = HMAC(`SESSION_REF_KEY`, `"dalila:" + conversation_id`), même forme `ref`/`key_fp` que Rassed, émise par `identity`. | Réutilise la clé, le format et le regroupement par `key_fp` de `store.py` ; séparation de domaine avec les sessions connectées ; non liable entre conversations. | Hash du `device_id` : plus strict pour le seuil (un appareil ne peut pas faire 5 sessions) mais rend tous les échanges d'un appareil liables → traçage. À rouvrir si le gonflage (voir « Ce qui peut casser en silence ») inquiète. |
| D2 | Trois événements, tout en codes : `dalila_conversation.turn_completed` (chaque tour), `dalila_conversation.search_completed` (chaque classement), `dalila_conversation.search_unmet` (classement `none_found` / `fewer_than_three`). | `daily_summary` ne fait qu'une dimension à la fois (pas de tableau croisé) ; « demande non satisfaite × zone » exige donc son propre événement. Couvre aussi D1-13 (« chaque recherche laisse un événement »). | Attribut composite `outcome_zone` en `open_code` : fragile, illisible, contourne les ensembles fermés. |
| D3 | « Tendances secteur » : le secteur n'est **pas** collecté (`dalila_conversation/README.md`). La vue livre la tendance **par gouvernorat** avec `basis="governorate"` et `sector_captured=False`, affichée « Secteur non encore demandé aux visiteurs ». Ouvrir une issue kata « Dalila : capture du secteur » (décision produit). | Pas de donnée inventée, pas de secteur déduit par un modèle. | Bloquer #36 entièrement ; ou étiqueter le secteur par LLM (interdit). |
| D4 | Une cellule retenue (< 5 sessions) **et** une cellule vide sont toutes deux renvoyées absentes ; l'écran affiche « non affiché » pour toute cellule absente, jamais `0`. | Distinguer « retenu » de « aucun » révélerait 1 à 4 sessions. | Statut `held` explicite : fuite de présence. |

Tranches de surface : les bandes de surface sont un choix d'équipe, étiquette `recommendation` (aucune source).

## Unités de travail (un commit au moins par unité)

1. **U1 `identity`** : `visitor_session_ref(conversation_id)` dans `contract.py`, HMAC-SHA256 sous `SESSION_REF_KEY`
   avec le préfixe de domaine `dalila:`, `conversation_id` validé contre `^[0-9a-f]{32}$`.
2. **U2 `dalila_conversation`** : `AreaBand`, `area_band()`, groupes d'issues, `INSIGHT_EVENTS` dans `contract.py` ;
   publication dans `insight_events.py`, appelée par `converse()` seulement, après `memory.save`. Charges utiles en
   codes uniquement : jamais `request.text`, `device_id`, `conversation_id` brut ni surface brute. `resume()` et
   `forget()` ne publient rien. Clé absente : publication sans `session_ref` (sera retenue). Toute exception de
   publication est avalée et journalisée.
3. **U3 `insights`** : `CAPTURED_EVENTS` += `INSIGHT_EVENTS`, `ALLOWLIST` (ensembles fermés pour `step`, `outcome`,
   `language`, `area_band`), `DIMENSIONS`. Le worker s'abonne par `CAPTURED_EVENTS`.
4. **U4 `insights`** : charge utile `DalilaDashboard` (`dashboard_dalila.py`), lue uniquement par `breakdowns()`
   (donc `visible()`), offre par `dalila_tools.group_lots(by="zone")` et `zone_markers()` via `contract.py`.
5. **U5 API** : `GET /dashboard/dalila`, rôles `dalila_admin` et `afi_agent`, jamais `PUBLIC`. Fenêtre par défaut :
   30 jours finissant hier (Tunis).
6. **U6 test de bout en bout** : cinq vraies conversations → capture → reconstruction → tableau de bord ;
   quatre ne publient rien.
7. **U7 web** : écran `/dalila/insights`, quatre vues, copie FR + AR (RTL), logique pure dans
   `web/lib/dalila-insights.ts`.

## Règles et calculs introduits (tous testés aux bornes)

`area_band` (bornes 1 000 / 5 000 / 20 000 / 100 000, `None`, maximum) · `MIN_SESSIONS` 4/5/0 · somme de `n_events`
sur les jours publiés seulement · jamais de somme de `n_sessions` entre jours · `rate` seulement si les deux cellules
sont publiées · fenêtre 366/367 jours · « entrée dans `ranked` » = une recherche · regroupements `UNMET_OUTCOMES` /
`UNANSWERED_OUTCOMES`.

## Interdit dans ce changement

- Stocker ou publier `ConverseRequest.text`, une question du visiteur, `device_id`, `conversation_id` brut ou la
  surface brute.
- Baisser `MIN_SESSIONS`, compter `device_id` ou l'id d'événement comme session, additionner `n_sessions` entre
  jours, afficher `0` pour une cellule non publiée.
- Déduire ou étiqueter le secteur par un modèle ; tout chiffre, bande, taux ou seuil produit par un LLM.
- Rendre `/dashboard/dalila` ou la page `PUBLIC` parce que `/dalila/conversation` l'est.
- Importer autre chose que `contract.py` entre modules ; toucher `data/rassed/raw/` ; ajouter une clé.

## Ce qui peut casser en silence

- **Écran vide en production** : `SESSION_REF_KEY` absent → toutes les refs `None` → tout retenu, aucun test unitaire
  ne le voit. Vérifier la variable et `GET /health/insights` avant la démo.
- **Worker non abonné** : la capture passe par `CAPTURED_EVENTS` ; sans U3, l'API publie dans le vide.
- **Gonflage du seuil** (D1) : un visiteur qui relance 5 conversations compte 5 sessions. Même faiblesse que Rassed
  (5 connexions) ; documenté, ou passer au hash d'appareil.
- **Double comptage** : publier aussi dans `resume()`, ou republier la recherche quand on choisit un lot.
- **Fuite par différence** : total publié + sous-groupes publiés laissent déduire un sous-groupe retenu ; accepté par
  #14 (chaque ligne jugée seule).
- **Offre trompeuse** : `group_lots` compte tous les lots, `state_code` non interprété → la vue affiche la mention
  `supply_basis`, sinon « offre » = lots déjà attribués.
- **Résumés non reconstruits** : la nuit ne reconstruit que 7 jours ; un événement capturé en retard reste invisible
  jusqu'à reconstruction manuelle.
- **`converse()` qui lève** à cause d'une publication casserait l'écran visiteur ; d'où le test d'échec de
  publication.

## Vérification

```
cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest -q && lint-imports
cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest app/tests/test_dalila_insights_flow.py -q
cd web && npm test && npm run typecheck
```

## Plan de QA

1. Cinq conversations réelles (cinq `conversation_id` distincts) jusqu'au classement dans la même zone, nuit
   reconstruite : la zone apparaît dans « demande contre offre ».
2. Quatre conversations seulement : l'écran affiche « non affiché », jamais `0`.
3. Une conversation à dix tours compte pour une session.
4. Connecté `procurement_officer` : 403 ; anonyme : 401.
5. Écran en arabe : RTL, mêmes clés que le français, mention « secteur non encore demandé » visible.
