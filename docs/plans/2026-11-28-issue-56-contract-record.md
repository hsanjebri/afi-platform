# Rassed : dossier de marché en neuf phases (R2-01)

- **Issue :** #56 (kata : à renseigner, le démon kata était indisponible au moment de la construction)
- **Statut :** implémenté, en revue
- **Type / produit :** features · rassed · wave-3
- **Modules touchés :** `platform/modules/proc_contracts` (tout le dossier), `platform/modules/guards`
  (niveaux de données), `platform/app/access.py` et `platform/app/tests/test_access.py` (routes),
  `docs/PLAN.md`
- **Élément du plan :** R2-01 · phase 2 · wave 3 · bloqué par #3 (une base par module, migrations) : levé
- **Branche :** `issue-56-rassed-full-nine-phase-contract-record`
- **Date :** 2026-11-28

## Contexte

AFI suit aujourd'hui sept étapes de la passation (`STEPS`) plus la date de dossier complet. Tout ce qui vient
après la signature (ordres de service, décomptes, avenants, réceptions, cautions) et une partie de ce qui vient
avant (offres reçues, séances de commission) n'a aucune table. Le critère de fin de l'issue est qu'**un marché
puisse être suivi du plan à la liquidation finale** : un dossier lisible, calculé par le code, sans rien inventer.

## Décisions (non rouvertes à l'implémentation)

| # | Décision | Pourquoi | Écartée |
|---|---|---|---|
| D1 | Tout dans `proc_contracts` ; rien dans `proc_execution`. | Une chronologie, un seul schéma d'ajout seul / confirmation / audit ; `plan_links` y est déjà. Les données réelles ne se mélangent pas aux données « simulé ». | Scinder avant / après signature. |
| D2 | **Une table ajout seul `proc_contracts.record_entries`** : colonnes communes typées (`amount NUMERIC(18,3)`, `days_delta`, `on_date`, `kind`, `subkind`) et un `details JSONB` pour les rares textes propres à un genre. Chaque genre est un modèle Pydantic distinct, discriminé par `kind`. | Un seul `add_entry` / `list_entries` pour les adapters, une seule voie de correction et d'audit. | Huit tables typées : huit fois les méthodes et la dérive à garder, sans gain sur le critère. |
| D3 | **La phase « contrat » n'ajoute pas de troisième source.** La vérité est la ligne `tender_lots` : `signature_date`, `amount_tnd`, `contract_days`, `awardee`. Un avenant est une entrée ; montant courant = `Decimal(str(amount_tnd))` + Σ avenants. | Pas de copie qui puisse diverger. | Une entrée « contrat signé ». |
| D4 | `Step`, `TenderLot`, `derive_status`, `snapshot_as_of`, `LINKED`, `reapply_recorded_steps` **ne changent pas**. | Piège de fond. | Élargir `Step`. |
| D5 | Les entrées sont rattachées à `lot_id` **sans clé étrangère** (comme `lifecycle_events`) et gardent un instantané `n` + `lot_label`. `contract_record` signale un lot dont l'étiquette a changé. | `replace_all` supprime `tender_lots` ; une clé en cascade effacerait le dossier. | FK vers `tender_lots.id`. |
| D6 | Les neuf phases (**à confirmer par AFI / l'équipe**, une seule constante `PHASES`) : `planning, bids, committee_sessions, contract, service_orders, payment_statements, amendments, acceptances, guarantees`. « Liquidation finale » est un **stade dérivé** (`settled`), pas une phase. `amendments` est facultative. | `docs/PLAN.md` cite huit noms plus la planification ; la spécification n'est pas dans le dépôt. | Attendre la spécification. |
| D7 | Délais des art. 101 à 104 : hors périmètre (#76). On expose seulement le nom du déclencheur de `rules_draft.yaml` sur l'entrée et dans l'événement. Aucune règle activée, `rules_draft.yaml` inchangé. | Piège de fond. | |
| D8 | Ni écran ni outil d'assistant dans cette issue : API et contrat seulement. | Exposer ces données au modèle demande des filtres (soumissionnaires, montants) : autre issue. | |
| D9 | `label: "recorded" \| "simulé"`. La route HTTP force `"recorded"`. Seul un appel interne peut passer `"simulé"`. `simulated = True` dès qu'une entrée est « simulé ». | Règle d'or : ce qui est simulé est étiqueté. | |

## Les neuf phases (à confirmer)

| Phase | Couverte quand | Stade atteint |
|---|---|---|
| `planning` | la ligne du plan n'est pas `unmatched` (`match_plan`) | `planned` |
| `bids` | au moins une offre reçue | `tendering` |
| `committee_sessions` | une séance, ou `commission_submission` / `board_date` sur le lot | `tendering` / `awarded` |
| `contract` | `signature_date` sur le lot | `signed` |
| `service_orders` | un ordre de service | `in_execution` |
| `payment_statements` | un décompte | `in_execution` |
| `amendments` (facultative) | un avenant | n/a |
| `acceptances` | une réception | `provisionally_accepted` / `finally_accepted` |
| `guarantees` | une caution déposée | n/a |

Stade (le plus avancé gagne) : `settled` = réception définitive **et** décompte final → `finally_accepted` →
`provisionally_accepted` → `in_execution` (ordre `start`) → `signed` → `awarded` (`board_date`) → `tendering`
(ouverture, offre ou séance) → `planned` → `not_planned`. `missing_phases` = non couvertes, hors facultatives,
**limitées aux phases jusqu'au stade atteint**.

## Règles introduites

Rejets (`EntryRejected`, rien d'écrit) : R1 confirmation humaine ; R2 `recorded_by` non vide ; R3 date `<=` jour
courant ; R4 lot connu ; R5 lot infructueux : aucune entrée d'exécution ; R6 correction : note + entrée du même
lot et du même genre, pas déjà corrigée ; R7 `corrects` sans `correction` ; R8 note ≤ 500 ; R9 montants > 0 ;
R10 avenant non nul ; R11 occurrences uniques (un ordre `start`, une réception de chaque sorte, un décompte
final, numéros uniques) sauf correction ; R12 mainlevée d'une caution courante et non levée ; R13 avenant qui
ramène le montant courant à 0 ou moins ; R14 au plus 3 décimales.

Alertes (`flags`, rien de bloqué ; le même jour est toujours accepté) : `bid_after_opening`, `before_signature`,
`no_signature_recorded`, `statement_before_start_order`, `final_acceptance_before_provisional`,
`guarantee_released_before_final_acceptance`, `resume_without_stop`, puis sur le dossier : `paid_exceeds_contract`
(égal : pas d'alerte ; +0,001 : alerte), `contract_amount_unknown`, `lot_changed_since_recording:<ids>`,
`simulated_entries`.

Calculs : tous en `Decimal`, arrondis à 0,001 demi-supérieur, jamais `float` ; le montant du lot passe par
`Decimal(str(x))`. Une entrée est « courante » tant qu'aucune correction ne la remplace ; les deux restent en base.

## Ce que les règles d'or interdisent ici

- **Aucun LLM** dans un chiffre : montants, totaux, jours, stade, alertes et déclencheurs viennent de code.
- **Aucune décision (BF18)** : on enregistre un fait déjà survenu. Aucune fonction ou route n'approuve, ne
  paie, ne libère, ne notifie, ne signe. Aucune action d'audit ni aucun événement ne finit par
  `approved|signed|paid|notified|awarded|confirmed` : l'action est `proc_contracts.entry_recorded`.
- **Données confidentielles** : soumissionnaire, montants, avis et notes sont `confidential`, `recorded_by` est
  `personal`. Ils n'apparaissent ni dans la charge de l'événement, ni dans les détails d'audit.
- **Rien d'inventé présenté comme réel** : la route force `recorded` ; aucun jeu d'exécution sur de vrais lots.
- Aucune échéance art. 101 à 104 activée ; migrations 0001 à 0005 inchangées ; pas de clé ni de secret.

## Unités et validation

U0 ce plan · U1 `guards` (niveaux + `known_fields`) · U2 `proc_contracts` modèle et règles pures · U3 stockage,
migration 0006, audit, ré-import · U4 routes + politique d'accès · U5 `docs/PLAN.md`.
Validation finale : `cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest -x -q && lint-imports`.

## Suites (à créer dans kata)

Écran « Dossier du marché » (chronologie par lot, FR/AR) ; outil d'assistant lisant `contract_record` à travers
guards ; délais 101 à 104 branchés sur `trigger` (#76) ; suspensions et date contractuelle de fin (proc_rules
#46) ; pénalités sur de vrais lots (R2-04) ; rattachement de `sample_contracts.yaml` par des entrées « simulé »
(R2-03) ; action guidée « déplacer les entrées d'un lot qui a glissé » après ré-import.
