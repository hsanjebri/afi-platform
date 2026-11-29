# Dalila : vues phase 2 des Insights et note du lundi

- **Issue :** #40 · features · dalila · wave-3 (plan item D2-04, phase 2)
- **Bloquée par :** #36 (tableau de bord Insights, quatre vues phase 1), livrée
- **Modules touchés :** `insights` (contrat, `dashboard_dalila_phase2.py`, service, route), `dalila_conversation`
  (canal de conversation), `proc_drafts` (nouveau type `dalila_weekly_brief`, migration, rendu), `platform/app`
  (worker, table d'accès), écran web `/dalila/insights/phase-two`
- **Branche :** `issue-40-dalila-insights-phase-2-views-and-weekly`
- **Date :** 2026-11-29

## Contexte

La phase 1 (#36) montre la demande, l'offre, la demande non satisfaite et les questions sans réponse. La phase 2
ajoute le parcours du visiteur (« journey »), la langue, le canal d'arrivée, la connaissance des aides, et une note
du lundi préparée sans geste manuel. Tout chiffre vient du code : les cellules publiées des résumés nocturnes
(`insights.daily_summary`, seuil `MIN_SESSIONS` = 5 sessions distinctes) et les faits déjà calculés ailleurs. Aucun
chiffre, taux, seuil ni score n'est produit par un modèle.

## Décisions prises dans ce plan (à confirmer par l'équipe, sinon s'arrêter)

| # | Décision | Pourquoi | Alternative écartée |
|---|----------|----------|---------------------|
| D1 | Seuls le parcours (funnel par `step`) et la langue ont des données aujourd'hui ; les deux vues sont bâties sur les cellules publiées. | `turn_completed` porte déjà `step` et `language` depuis #36. | Inventer des événements de parcours. |
| D2 | Le canal devient une dimension fermée de bout en bout : `web \| widget \| mobile \| unknown`, du client à `ConverseRequest`, puis `insight_events.build_events`, `ALLOWLIST` et `DIMENSIONS`. | Un code fermé est seul compatible avec la règle de confidentialité (jamais d'URL, de referrer ni d'UTM). | Lire le `Referer` ou un paramètre UTM : donnée libre, non allowlistée. |
| D3 | Les aides (« incentive awareness ») ne sont pas collectées : la vue est typée avec `status="not_collected"` et une liste de cellules vide, affichée « non collecté », jamais `0`. Une issue kata liée couvre l'émission d'un code `incentive_seen`. | On n'invente pas de donnée ; on ne montre pas `0` pour une absence. | Fabriquer un événement d'aide. |
| D4 | L'origine (pays du visiteur) n'est pas collectée : `projection.py` est bâti pour la jeter, et c'est une donnée quasi personnelle. La vue « origine et langue » se limite à la langue. | La règle de confidentialité prime ; rien à afficher sans donnée. | Géolocaliser par IP ou par langue : inférence, pas une mesure. |
| D5 | La note du lundi est un **nouveau** type de brouillon `dalila_weekly_brief` ; on ne réutilise pas la note Rassed `weekly_brief` (autre contenu, autres lecteurs). | Le gate de confiance garde un type, un lecteur et un rendu par document. | Réutiliser `weekly_brief` : les rôles Dalila liraient des chiffres Rassed. |
| D6 | Les unités qui ne touchent que `insights` passent avant les autres ; U5–U7 dépendent des contrats de U1–U4. | Éviter de figer un contrat avant ses tests de bornes. | — |

## Unités de travail (un commit par unité)

1. **U1 `insights`** : `DalilaJourneyStep`, `DalilaLanguageCell`, `DalilaPhaseTwoPayload`, `dalila_phase_two()` dans
   `contract.py` ; constructeur dans `dashboard_dalila_phase2.py` ; helpers de test partagés. Le taux de continuation
   est `n_sessions[step] / n_sessions[previous step]` du **même jour**, calculé par le code, `None` si l'une des deux
   cellules est retenue ou absente.
2. **U2 `insights` + API** : `service.dalila_phase_two`, `GET /dashboard/dalila/phase-two` (`day_from`, `day_to`),
   entrée dans `app/access.py` avec `DALILA_INSIGHT_READERS`.
3. **U3 canal** : `Channel` dans `dalila_conversation/contract.py`, `ConverseRequest.channel` par défaut `unknown`,
   émission dans `turn_completed`, `channel` dans `ALLOWLIST` et `DIMENSIONS`, vue canal dans la charge utile.
   Un ancien client qui n'envoie rien reste `unknown`, jamais une erreur.
4. **U4 aides** : vue `not_collected`, cellules vides ; un test échoue si `ALLOWLIST` gagne un événement d'aide, ce
   qui force la vue à être mise à jour.
5. **U5 `proc_drafts`** : `dalila_weekly_brief` dans `DraftKind`, `DRAFT_KINDS`, `EDITABLE_FIELDS`, `REQUIRED_FIELDS`,
   `KIND_READERS` (lus par `DALILA_BRIEF_READER_ROLES`, égal à `DALILA_INSIGHT_READERS` par un test), migration
   `proc_drafts_0008` qui réécrit `ck_drafts_kind`, constructeur `dalila_weekly.py` (chiffres copiés de
   `insights.dalila_dashboard()` et `insights.dalila_phase_two()`), rendu Word. Cible de déduplication
   `dalila_weekly:{week_start}:{fingerprint}` : une redélivrance ne crée pas un second brouillon.
6. **U6 worker** : tâche `proc_drafts.dalila_weekly_brief`, beat le lundi à 07:45 (Africa/Tunis), après la note
   Rassed de 07:30.
7. **U7 web** : écran `/dalila/insights/phase-two`, composants `insights-journey`, `insights-language`,
   `insights-channel`, `insights-incentives`, helpers purs dans `web/lib/dalilaInsights.ts`, copie FR + AR (RTL).
8. **U8 final** : suites complètes et plan de QA dans la PR. Rien n'est poussé.

## Règles et calculs introduits (tous testés aux bornes)

- `MIN_SESSIONS` : 4 sessions retenues / 5 publiées, par cellule et par jour.
- Parcours : une étape absente n'existe pas (jamais une ligne à `0`) ; `n_sessions` n'est **jamais** additionné
  entre jours (deux jours à 3 sessions restent retenus) ; continuation exacte (5 → 4 = `0.8`) et `None` quand le
  prédécesseur est absent.
- Langue : cellules `fr` / `ar` par jour, seuil identique.
- Canal : code fermé seulement, valeur hors ensemble jetée à la projection ; vue `not_collected` tant qu'aucun
  événement ne porte la dimension.
- Aides : `not_collected`, liste vide, aucun `0`.
- Note du lundi : bornes de semaine lundi–dimanche (le lundi est son propre début, le dimanche appartient à la
  semaine précédente), une note par semaine et par empreinte des faits, statut `pending` (« projet à valider »).

## Interdit dans ce changement

- Chiffre, taux, seuil ou score produit par un LLM ; l'observation libre reste optionnelle et ne porte aucun chiffre.
- Texte libre, mot du visiteur, origine, canal brut, referrer, appareil ou `conversation_id` dans les événements, les
  résumés ou la note (codes d'ensembles fermés seulement ; inconnu → jeté).
- Collecte de l'origine ou du pays ; appel à un modèle externe avec des données Dalila au-delà des agrégats déjà
  autorisés.
- Note envoyée ou validée automatiquement : un validateur humain décide (BF18).
- `0` pour une cellule retenue ; somme de `n_sessions` entre jours ; donnée d'aide ou de canal inventée.
- Clé ou secret dans le dépôt ; toucher `data/rassed/raw/`.

## Ce qui peut casser en silence

- Ajouter la dimension côté émetteur sans `ALLOWLIST` + `DIMENSIONS` : les résumés restent vides et les tests en
  mémoire passent quand même.
- Nouveau type de brouillon sans migration `ck_drafts_kind` : passe en mémoire, échoue sur PostgreSQL en CI.
- `/drafts` lit avec `READ_TENDERS`, qui exclut les rôles Dalila : la note de leur propre tableau de bord donnerait
  403 sans le chemin de lecture dédié.
- Redélivrance Celery : sans cible de déduplication, deux notes dans la même semaine.
- Anciens clients du widget sans `channel` : doivent tomber sur `unknown`, pas une 422.
- Import-linter : `proc_drafts` n'importe que `insights.contract`.

## Vérification

```
cd platform && python -m pytest modules/insights -x -q && lint-imports
cd platform && python -m pytest app/tests/test_api_dalila_phase_two.py -x -q
cd platform && python -m pytest modules/dalila_conversation modules/insights -x -q
cd platform && python -m pytest modules/proc_drafts app/tests -k "draft or migration" -x -q
cd platform && python -m pytest app/tests/test_dalila_weekly_brief_job.py app/tests/test_weekly_brief_job.py -x -q
cd web && npm test -- dalila-insights
```

## Plan de QA

1. Un lundi en staging : la tâche `proc_drafts.dalila_weekly_brief` crée un seul brouillon « projet à valider » ;
   aucun envoi, aucune validation automatique.
2. `dalila_admin` et `afi_agent` lisent la note et la route phase 2 ; les rôles achats reçoivent 403 ; anonyme 401.
3. Données réelles : une cellule à 4 sessions reste « non publié », une à 5 s'affiche ; continuation recalculée à la
   main sur la même journée.
4. Canal : ancien widget sans code → `unknown`, aucune erreur ; une valeur libre est jetée.
5. Écran arabe : RTL, mêmes clés qu'en français, « non collecté » pour les aides.
