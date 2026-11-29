# Plan #280 — argent par contrat et dates serveur (suite de #255)

- **Issue:** #280 (suite de #255, « phase 2 follow-ups »)
- **Date:** 2026-11-29
- **Modules touchés:** `platform/kernel`, `platform/modules/proc_or`, `platform/modules/proc_drafts`,
  `platform/modules/proc_assistant`, `platform/modules/proc_execution`, `platform/modules/insights`,
  `platform/app` (table d'accès), `web` (payload phase 2)
- **Base:** worktree `issue-280` sur `938c09a2`

## Constats vérifiés (le texte de l'issue est faux sur 2 points)

- `ScheduleRequest.as_of` et `save_all(as_of=)` n'existent pas dans cette base (#255 non fusionné) :
  cette issue les ajoute (`proc_or/contract.py`, `save_all`).
- `kernel.clock.tunis_date` n'existe pas. Seule une requête SQL existe (`insights/store.py:78`), et
  importer `insights.store` depuis un autre module est interdit par `lint-imports`. On crée donc
  `kernel/clock.py`.
- `dg_synthesis` n'utilise pas une date figée : `get_settings().today()` (`proc_drafts/synthesis.py`)
  rend la date du serveur (UTC) ou la surcharge `AS_OF`. Le défaut est la date serveur, pas un gel ; le
  `now` passé au brouillon est ignoré pour le calcul des faits.

## Décisions de rôles (livrable de l'issue)

Rôles « argent » = `procurement_officer, finance, director_general, legal_admin`. Exclus :
`evaluation_member, technical, committee_secretariat` (aucun besoin métier du montant contractuel ;
confidentialité des estimations et des offres).

1. `/execution/penalties` et `/execution/exposure` : réservés aux rôles argent (403 sinon). Les écritures
   (saisie de livraison, lettre de pénalité, mise en demeure) gardent leurs rôles actuels.
2. Brouillon `penalty_letter` : le montant reste imprimé (la lettre l'exige) ; lecture limitée à
   `rôles argent ∩ éditeurs de brouillon` = `{procurement_officer, director_general}` (`KIND_READERS`).
3. Outil `execution_status` : un rôle hors argent voit le statut, les jours de retard et l'état, sans
   montants TND ; les chiffres restent calculés par le code.
4. Route phase 2 : on garde `READ_TENDERS`, mais pour un rôle hors argent le bloc pénalités est `None`
   (même mécanisme que `committee_load=None`) : pas de 403, donc pas de casse du front.

Alternative écartée : 403 sur la route phase 2 (casse la page Rassed, rien ne le justifie) ; retirer le
montant de l'outil pour tous (perd les chiffres du plafond 5 %).

Trace passerelle : la sortie de l'outil (`BriefingOutput`) est déclarée `opaque_fields` dans le
`ToolSpec` ; le modèle ne la reçoit pas. Un test capture le prompt sortant pour le prouver.

## Unités (ordre obligatoire)

### U1 `kernel` — horloge des faits

- `kernel/clock.py` : `tunis_date(now=None) -> date` (zoneinfo `Africa/Tunis`, `now` naïf = UTC) et
  `facts_date(now=None)` qui respecte la surcharge `Settings.as_of`.
- Tests `kernel/tests/test_clock.py` : passage de 23h30 UTC, bornes 22h59/23h00 UTC, surcharge
  `as_of`, égalité avec la date SQL d'`insights` sur le même instant.

### U2 `proc_or` — `as_of`

- `ScheduleRequest.as_of: date | None = None` ; `schedule()` l'utilise.
- `save_all(threshold, settings=None, *, as_of=None)` et `service.save_all(..., as_of=)` ; le repli de
  `build_context` devient `clock.facts_date()`.
- `GET /or/save` passe la date des faits.
- Tests : `proc_or/tests/test_save_all_as_of.py`, `app/tests/test_api_or_save_all.py`
  (dont la borne J120 : veille / jour J / lendemain).

### U3 `proc_drafts` + `proc_assistant` — date des faits

- `dg_synthesis` : `as_of = clock.facts_date(at)` (la surcharge `AS_OF` reste respectée) et la même
  date est passée à `build_fields` → `lot_risks_and_steps` / `save_all`.
- `tools.save_all_options` : `save_all(..., as_of=clock.facts_date())`.
- Mise à jour des `lambda` de monkeypatch (signature `as_of`).
- Tests `proc_drafts/tests/test_synthesis_facts_date.py` et
  `proc_assistant/tests/test_save_all_as_of.py`.

### U4 `app` + `proc_execution` — accès `/execution/*`

- `app/access.py` : `EXECUTION_MONEY_ROLES`, utilisé par `/execution/penalties` et `/execution/exposure`.
- Tests `app/tests/test_api_execution_money_roles.py`: 403 pour les rôles hors argent, montants du
  plafond 5 % pour les rôles argent, aucun montant dans le corps d'un 403.

### U5 `proc_drafts` — lettre de pénalité

- `KIND_READERS["penalty_letter"] = PENALTY_READER_ROLES` (constante du contrat, sans import d'`app`).
- Tests `proc_drafts/tests/test_penalty_letter_readers.py` : lecture refusée hors argent, liste filtrée,
  montant lisible par un rôle argent.

### U6 `proc_assistant` + `insights` — outil et phase 2

- `execution_status` : contexte `exec_money` (rôle argent), lignes sans TND hors argent.
- `dashboard_phase2.rassed_phase_two(..., include_money=...)` : `penalties=None` hors argent ;
  `web` accepte `penalties: null` et affiche le motif « restreint ».
- Tests `proc_assistant/tests/test_execution_status_money.py` (dont capture du prompt sortant),
  `app/tests/test_api_rassed_phase2.py`, mise à jour de `test_risk_access.py` et
  `web/tests/rassed-phase-two.test.ts`.

## Interdit par les règles d'or

- Aucune pénalité, date ou seuil produit par un LLM ; l'outil garde des nombres calculés par le code.
- Aucun envoi, signature ou paiement : la lettre reste « projet à valider » (BF18).
- Aucun import `insights.store` hors du module ; aucun montant brut vers un modèle externe ; ne pas
  toucher `data/rassed/raw/`.

## Ce qui peut casser en silence

- `dg_synthesis` : la date entre dans `target`/empreinte → les clés de dédoublonnage changent autour de
  minuit Tunis ; un brouillon existant n'est plus retrouvé (comportement voulu par jour de faits).
- Un `lambda` de monkeypatch sans `as_of` plante après U2.
- Resserrer `/execution/*` : la page `web/.../rassed/execution` affiche déjà l'état 403.
- Heure UTC vs Tunis près de 23h : un jour d'écart sur J120.
- `KIND_READERS` absent = « rôles de la route » : l'oublier ré-ouvre la fuite.
