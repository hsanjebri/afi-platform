# Rassed : chaque phase du cahier des charges a sa place dans le modèle de données

- **Issue :** #68 « Tracker covers 7 steps instead of the 9 phases of the specification » (liée à #56)
- **Branche :** `issue-68-tracker-covers-7-steps-instead-of-the-9`
- **Source :** `docs/PLAN.md`, lot R2-01 « Neuf phases » et § « Défauts de l'existant », n° 4
- **Date :** 2026-11-28
- **Modules touchés :** `proc_contracts` (offres, séances), `proc_execution` (les sept autres phases)

## Contexte

Le suivi de l'AFI couvre 7 étapes (`STEPS` : de l'insertion TUNEPS à la signature). Le cahier des charges décrit
un marché de la planification au règlement définitif. L'exécution, les paiements, les garanties, les offres et
les séances de commission n'ont aucune table : rien ne peut y être enregistré. Cette issue crée ces tables et
les fonctions typées qui les remplissent. Elle n'ajoute ni route, ni écran, ni échéance.

## Les neuf phases

Elles viennent de R2-01 (huit types d'objets) plus son point d'arrivée, le « règlement définitif » :

| # | Phase (clé) | Propriétaire | Table |
| --- | --- | --- | --- |
| 1 | `bids` (offres) | `proc_contracts` | `proc_contracts.bids` |
| 2 | `committee_sessions` (séances de commission) | `proc_contracts` | `proc_contracts.committee_sessions` |
| 3 | `contract` (marché signé) | `proc_execution` | `proc_execution.signed_contracts` |
| 4 | `service_orders` (ordres de service) | `proc_execution` | `proc_execution.service_orders` |
| 5 | `payment_statements` (décomptes) | `proc_execution` | `proc_execution.payment_statements` |
| 6 | `amendments` (avenants) | `proc_execution` | `proc_execution.amendments` |
| 7 | `acceptances` (réceptions) | `proc_execution` | `proc_execution.acceptances` |
| 8 | `guarantees` (garanties) | `proc_execution` | `proc_execution.guarantees` |
| 9 | `final_settlement` (règlement définitif) | `proc_execution` | `proc_execution.final_settlements` |

La planification (`plan_items`) et la chaîne d'attribution (`STEPS`, `lifecycle_events`) sont en amont et déjà
stockées : elles ne font pas partie des neuf.

## Décisions fixées (ne pas rouvrir)

- `STEPS`, `EVENT_ORDER`, `Step` et `TenderStatus` ne changent pas : `proc_or` utilise `len(STEPS)`, les modifier
  changerait les scores de risque J120.
- Aucune colonne n'est ajoutée à `tender_lots` : `replace_all` les effacerait (#65). Chaque phase a sa propre
  table, en ajout seul.
- Pas de clé étrangère entre schémas. Le lien est un champ texte (`lot_id` ou `contract_ref`) vérifié par
  `contract.py` uniquement.
- Les montants sont des `Decimal`, stockés en `Numeric(14, 3)` (TND au millime) ; les dates sont des `Date`.
  Chaque table porte `recorded_by`, `recorded_at`, `note` et une clé `id BIGINT` (Identity).
- Aucun enregistrement sans `confirmed=True` d'une personne nommée (BF18). Aucun calcul, aucune date, aucun
  contrôle de séquence ne vient d'un modèle : tout est du code.
- Les offres (`bidder_ref`, `amount_tnd`) sont confidentielles : jamais envoyées à un modèle externe, jamais lues
  par un agent, un assistant, `insights` ou `inference` (test de garde). `bidder_ref` est un code opaque, jamais
  un nom, un CIN ou un RNE.
- Aucun seuil légal inventé (plafond des avenants, pourcentage des garanties, délais des articles 101 à 104). Le
  contrôle « décomptes > montant du marché + avenants » est de l'arithmétique, libellée « interne ».

## Hors périmètre

- Routes HTTP et écrans fr/ar : #56 (reste ouverte).
- Délais d'exécution (articles 101 à 104) : R2-02.
- `proc_or` lisant `list_committee_sessions()` à la place de `ORSettings.commission_sessions`, et les lignes de
  pénalités lisant les réceptions et ordres de service enregistrés au lieu de `start` / `delivered` du YAML : suites.

## Lots

1. `proc_contracts` : `bids` et `committee_sessions` (contrat, service, trois adaptateurs, migration 0006).
2. `proc_execution` : sept tables, `record_phase`, `phase_history`, migration 0003.
3. Test transversal : chaque phase a un seul propriétaire et une table déclarée ; `len(STEPS) == 7`.

## Vérification

```
cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest modules/proc_contracts modules/proc_execution \
  modules/proc_or modules/proc_assistant app/tests -x -q && lint-imports
```
