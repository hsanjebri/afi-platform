# Rassed : graphiques de phase 2 (données d'exemple et simulations) et note du lundi

- **Issue :** #77 (libellés `features`, `rassed`, `wave-3`)
- **Statut :** prêt à implémenter, plan validé
- **Produit / type :** features · rassed
- **Base :** `e9b088c`
- **Branche / worktree :** `issue-77-rassed-phase-2-charts-on-sample-data-and`, `/home/coder/afi-platform-wt/77`
- **Modules touchés :** `platform/modules/insights`, `platform/modules/proc_drafts`,
  `platform/app` (route, accès, worker), `web/`
- **Plan item :** R2-07 · phase 2 · wave 3
- **Date :** 2026-11-28

## Contexte

La phase 1 du tableau de bord (#74) affiche la chronologie des offres, les marchés signés prévu/réalisé,
les durées par étape, les écarts au plan et la liste de surveillance. La phase 2 ajoute quatre lectures que
la Direction générale demande pour piloter : la charge des commissions face à leur capacité, l'exposition
aux pénalités avec le plafond de 5 % par marché, l'engagement et le paiement sur les contrats d'exemple, et
l'avancement par zone sur une carte en tuiles des 24 gouvernorats. Elle ajoute aussi la note du lundi,
préparée sans geste manuel dans le portail de validation (`proc_drafts`), jamais envoyée.

Les deux dépendances sont closes : #74 (tableau de bord) et #57 (données d'exemple d'exécution étiquetées
« simulé »).

## État actuel

- `insights` expose `rassed_dashboard` et six vues unitaires ; il n'existe ni route ni charge de commission.
- `proc_execution` fournit `penalty_lines`, `exposure` et `list_contracts` sur les contrats d'exemple ;
  `PenaltyLine.cap` porte le plafond calculé par `proc_rules` (`service.py`, `late_penalty`).
- `proc_or.schedule` renvoie `ScheduleResult.session_load` (capacité et occupation par séance) et
  `current_practice.session_load` pour la comparaison « premier arrivé, premier servi ».
- `proc_contracts.list_tenders` fournit `zone`, `governorate` et `location_status`
  (`validated`, `proposed`, `none`).
- `proc_drafts` connaît cinq types de brouillons, une table `ck_drafts_kind` à cinq valeurs et un rendu Word
  par type. `synthesis.build_fields` fournit les lots critiques et les alertes, `fingerprint` sert à la
  déduplication.
- Le worker porte quatre tâches planifiées ; `daily_alerts` tourne à 07:00 Africa/Tunis.
- Le web dessine des SVG écrits à la main, sans bibliothèque de graphiques ; les composants sont rendus côté
  serveur, sans `"use client"`.

## Décisions (non rouvertes)

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | Les quatre graphiques vivent sur une route séparée, `GET /dashboard/rassed/phase-two`, construite par `insights.rassed_phase_two()`. | La charge des commissions exige `proc_or.schedule()`, un solve CP-SAT qui peut prendre jusqu'à 10 s. La phase 1 doit rester rapide. | Ajouter les champs à `RassedDashboard` : chaque chargement paierait le solve. |
| D2 | Chaque graphique porte une étiquette de provenance exacte : `basis` = `sample` (pénalités, budget), `simulated` (charge des commissions), `tracking` (zones AFI réelles, proposées ou validées). | Étiqueter « simulé » partout masquerait les données réelles de suivi. | Un seul badge « données d'exemple » sur les quatre. |
| D3 | Le plafond de 5 % est marqué **par contrat**, avec le `cap` fourni par `proc_execution` / `proc_rules`. Aucune ligne sur le total, aucun `* 0.05` dans `insights` ni dans le web. | Le plafond est par marché et calculé à un seul endroit. | Une ligne horizontale à 5 % du total. |
| D4 | Engagé et payé viennent tous deux des contrats d'exemple : engagé = `amount_excl_vat` au mois de `start`, payé = `payments` jusqu'à `as_of`. | L'argent réel et l'argent d'exemple ne se mélangent pas. `TenderLot.amount_tnd` et `PlanItem.estimated_cost_kdt` sont interdits ici. | Engagé pris sur le suivi réel. |
| D5 | La ligne de capacité est un escalier par séance, avec `SessionLoad.capacity`. Le plan optimisé et la pratique actuelle viennent du même solve. | La capacité change à chaque séance. | Une constante à 5. |
| D6 | Les filtres du tableau de bord ne s'appliquent **qu'à la carte des zones** ; les trois autres graphiques l'indiquent (`filters_apply: false`). L'écran écrit « filtres non appliqués ». | Les contrats d'exemple n'ont ni zone, ni procédure, ni direction. | Appliquer silencieusement les filtres à tout. |
| D7 | La « carte » est une grille de tuiles des 24 gouvernorats, disposition fixe dans `web/lib/zone-map.ts`, avec les zones sous chaque gouvernorat. Un gouvernorat inconnu ou vide part dans « non placés ». Pas de GeoJSON, pas de Leaflet. | Aucun fond de carte dans le dépôt ; une vue testable et compatible RTL n'ajoute ni licence ni dépendance. | GeoJSON + react-simple-maps / Leaflet : lourd, licence et asset. Suivi hors périmètre. |
| D8 | La note du lundi est un brouillon `weekly_brief` dans `proc_drafts`, créé chaque lundi à 07:30 Africa/Tunis par Celery beat, après `daily_alerts` à 07:00. Il n'est jamais envoyé. | « Sans geste manuel » et BF18, avec l'export Word gratuit. | Une vue en lecture seule dans `insights` : aucune validation humaine, aucun Word. |
| D9 | La note réutilise les chiffres de `insights.rassed_phase_two()` et de `synthesis.build_fields()`, sans les recalculer. | L'écran et la note montrent les mêmes chiffres. | Recopier les calculs. |
| D10 | La déduplication porte sur `weekly:{week_start}:{fingerprint(fields)}`, comme `dg_synthesis`. | Une redélivrance Celery (au moins une fois) ou un second passage le même jour avec les mêmes données ne crée pas un second brouillon. | Une note par semaine, strictement : elle vieillirait si les données changent. |

## Unités, dans l'ordre d'atterrissage

`U0 → U1 → U2 → U3 → U4 → U5`.

### U0 — Plan

`docs/plans/2026-11-28-issue-77-phase2-charts-weekly-brief.md` (ce fichier), en français.

### U1 — `insights` : la charge utile des graphiques de phase 2

- `contract.py` : nouveaux modèles (`CommitteeLoadPoint`, `CommitteeLoad`, `PenaltyBar`,
  `PenaltyExposureChart`, `BudgetPoint`, `BudgetSeries`, `ZoneProgress`, `GovernorateProgress`, `ZoneMap`,
  `PhaseTwoCharts`), `HeadingKey` étendu de dix clés, `rassed_phase_two(filters, include_risk, as_of=None)`.
- `dashboard_phase2.py` : quatre constructeurs purs (`committee_load_from`, `penalties_from`, `budget_from`,
  `zones_from`), un chargeur (`load_committee`) et l'entrée `rassed_phase_two`. `OR_SETTINGS` module-level
  pour abaisser la limite du solveur dans les tests.
- `Signature = used >= capacity` (0/0 est pleine). Capacité par séance, pas de constante.
- Budget : engagé si `start <= as_of`, payé si `paid_on <= as_of`, cumuls mensuels sans trou, dernier point
  égal aux totaux, `paid_pct` arrondi vers le bas.
- Zones : `select_lots` et `is_expired` réutilisés ; expiration seulement après J120 ; seaux
  signé / ouvert / expiré / infructueux sommant aux lots ; zone absente avec gouvernorat → pseudo-zone `unset`.
- Aucun appel de modèle, aucune recopie du plafond.

### U2 — `app` : la route

`GET /dashboard/rassed/phase-two` dans `insights/adapters/http.py`, mêmes paramètres que la phase 1,
`include_risk=has_any_role(user, RISK_READERS)`, 422 sur filtre invalide. Entrée d'accès
`READ_TENDERS`. Tests de route dans `app/tests/test_api_rassed_phase2.py`.

### U3 — `proc_drafts` : le brouillon `weekly_brief`

- `DraftKind` / `DRAFT_KINDS` / `REQUIRED_FIELDS` / `EDITABLE_FIELDS` / `KIND_READERS`, migration `0005` et
  contrainte SQL à six valeurs.
- `weekly.py` : `build_weekly_fields(as_of)` et `weekly_brief(created_by, now, store=None)`.
  Semaine du lundi au dimanche, bornes incluses ; liste des offres expirant cette semaine plafonnée à 10
  avec le total complet ; expirées la semaine passée ; lots critiques et alertes recopiés de
  `synthesis.build_fields` ; séances de la semaine ; pénalités et budget recopiés de `rassed_phase_two`.
  Aucun nom de soumissionnaire, aucun montant de suivi, aucune estimation.
- Rendu Word : six sections, tirets « — » pour les blancs, aucune valeur devinée.

### U4 — `app/worker` : la tâche du lundi

Entrée beat `rassed-weekly-brief` à `crontab(day_of_week="mon", hour=7, minute=30)` et tâche
`proc_drafts.weekly_brief`. Elle renvoie `created` / `unavailable`, ne notifie ni n'envoie rien.

### U5 — `web` : les quatre graphiques et le type dans l'écran des brouillons

- `lib/rassed-phase-two.ts` : types, `parsePhaseTwo` défensif (les décimaux restent exacts, convertis en
  nombre pour le dessin seulement), `fetchPhaseTwo`.
- `lib/zone-map.ts` : `GOVERNORATE_TILES` (24 gouvernorats), `normaliseGovernorate` (tatweel, hamza, ta
  marbouta), `placeGovernorates`.
- Composants `committee-load-chart`, `penalty-chart`, `budget-chart`, `zone-map` : SVG écrit à la main comme
  les graphiques de phase 1 (pas de nouvelle dépendance), badge de provenance, tableau « voir les données ».
- Section « Phase 2 » sous la phase 1, chargée dans `<Suspense>` ; la phase 1 n'attend jamais le solve.
- `lib/drafts.ts` et les catalogues `fr.json` / `ar.json` : le type `weekly_brief`, la copie des dix nouvelles
  clés de titre, les libellés de graphiques, « filtres non appliqués », « non placés ».

## Tests

Chaque règle et chaque calcul a son test unitaire, y compris les bornes :

| Règle | Bornes testées |
|---|---|
| Séance pleine = `used >= capacity` | 5/5 pleine, 4/5 de la place, 0/0 pleine |
| Capacité par séance (escalier) | 5 puis 3 après un what-if |
| Plafond de 5 % par contrat (calculé par `proc_rules`, seulement transmis) | jours 49 / 50 / 51 à 1/1000 ; S-03 plafonné, S-04 non |
| Payé compté si `paid_on <= as_of` | le jour même compté, le lendemain non ; 31/10 et 01/11 séparés |
| Engagé si `start <= as_of`, au mois du start | start = as_of+1 exclu |
| `paid_pct` arrondi vers le bas | 174 000 / 180 000 → 96 ; engagé 0 → titre vide |
| Expiré après J120, pas le jour J120 | j120 = as_of ouvert, as_of − 1 expiré |
| Seaux de zones sommant aux lots | invariant |
| Semaine du lundi au dimanche, bornes incluses | dimanche → lundi précédent ; J120 à week_start, week_end, week_end+1, week_start−1 |
| Liste des expirations plafonnée à 10 | 11 lots → 10 lignes, total 11 |
| Déduplication par semaine + empreinte | deux fois le même jour → 1 ; données changées → 2 |
| Beat : lundi 07:30 Tunis, après 07:00 | champs du crontab |

## Ce que les règles d'or interdisent ici

- Aucun modèle : tous les comptes, plafonds, cumuls, pourcentages et champs de la note sont calculés par le
  code ; les titres sont des gabarits fr/ar remplis d'entiers.
- Aucun recalcul du plafond : `0.05`, `5/100` et `* 5 %` n'apparaissent ni dans `insights`, ni dans
  `proc_drafts/weekly.py`, ni dans le web ; le plafond vient de `PenaltyLine.cap`.
- Aucun mélange d'argent réel et d'argent d'exemple : `TenderLot.amount_tnd` et
  `PlanItem.estimated_cost_kdt` ne servent ni aux graphiques ni à la note.
- Rien n'est envoyé (BF18) : la note est un brouillon « projet à valider » ; aucune notification, aucun
  courriel, aucun appel `notify_*`.
- Aucune donnée confidentielle ou personnelle : ni soumissionnaire, ni estimation, ni rapport d'évaluation.
- Étiquettes exactes : « simulé » sur les contrats d'exemple et le calendrier supposé ; jamais sur la carte
  des zones, qui est du suivi réel avec des zones proposées et validées.
- Aucun secret, aucune modification de `data/rassed/raw/`, aucune donnée réelle dans les fixtures.

## QA

Après la fusion, avant la recette :

- Se connecter comme `director_general` (compte de test, chemin du fichier d'identifiants seulement) →
  `/fr/rassed`. La phase 1 s'affiche immédiatement, la phase 2 ensuite.
  - Pénalités : S-03 montre le repère du plafond à 9 000 et la barre fantôme à 29 700.
  - Budget : les totaux égalent `/execution/exposure` et le fichier d'exemple.
  - Charge : l'escalier de capacité est visible, les séances pleines sont mises en évidence.
- Même chose comme `finance` : la charge affiche « réservé », les trois autres graphiques sont présents.
- Appliquer un filtre de zone : seule la carte change, les trois autres disent « filtres non appliqués ».
- `/ar/rassed` : grille et axes miroir, toutes les chaînes traduites.
- Lancer `celery -A app.worker call proc_drafts.weekly_brief` deux fois → un seul brouillon en attente.
  L'ouvrir, télécharger le Word et vérifier chaque section. Modifier `observations` (autorisé), tenter de
  modifier un chiffre (refusé), puis valider. Confirmer qu'aucun envoi n'a eu lieu : aucun journal Telegram,
  aucun courriel.

## Notes d'exécution

- `kata` est indisponible dans cet environnement (base locale dans un schéma incompatible avec le binaire
  installé) ; l'issue #77 existe déjà sur GitHub, aucun doublon n'est créé.
- Les tests web et Python tournent localement ; les commandes exactes et leurs résultats sont dans le corps
  de la PR / du rapport de tâche.
