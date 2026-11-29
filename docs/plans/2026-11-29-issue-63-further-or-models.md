# Issue #63 — Trois modèles de recherche opérationnelle supplémentaires

Plan item R2-11 · phase 2 · wave 3. Issue GitHub : hsanjebri/afi-platform#63.
Rédigé le 2026-11-29 après lecture du code (proc_or, proc_contracts, proc_rules, proc_execution).

## Constat de départ (vérifié dans le code)

- `proc_or` possède déjà `scheduler.py` (CP-SAT commissions/CA), `risk.py`, `critical.py`, `simulate.py`,
  `save.py`, `backtest.py`. `contract.py` (491 lignes) est la seule surface publique.
- `PlanItem` (`proc_contracts/contract.py:95-113`) : `planned: dict[str, str | None]`, `estimated_cost_kdt`,
  `duration_days`, `procedure`. Aucune notion de capacité.
- Aucune donnée de personnel, de charge ou d'affectation n'existe dans le dépôt.
  `identity/contract.py` ne porte que des rôles, sans capacité.
- Art. 103 : `payment_order` = 30 j (45 j cas spécial), `payment_by_accountant` = 15 j, tous deux
  `status: to_confirm` (`data/rassed/rules/rules_draft.yaml:108-126`). Ils doivent venir de
  `proc_rules.contract.deadline_for`, jamais de constantes dans `proc_or`.
- Les relevés de paiement non payés se lisent via
  `proc_execution.contract.phase_history("payment_statements", ref)` : `PaymentStatement.submitted_on`,
  `paid_on is None` = non payé.
- #56 est fermé : la fiche neuf phases existe, la dépendance de l'issue est périmée.
- `data/rassed/clean/` est gitignoré : les tests n'utilisent que des fixtures synthétiques.

Trois modèles, un par unité, plus un socle d'explication partagé et les routes HTTP.
Aucune persistance, aucune migration : tout est calcul à la demande.

## Forme commune des résultats (introduite en unité 1, réutilisée par 2 et 3)

Dans `platform/modules/proc_or/contract.py` :

```python
class ProposalReason(BaseModel):
    item_id: str | None = None
    code: str                     # code stable : "capacity_saturated", "rule_to_confirm", ...
    text: str                     # français, chiffres issus du solveur — jamais d'un LLM

class ProposalMeta(BaseModel):
    label: str = SIMULATED
    proposal_rule: str            # règle de décision appliquée, en français
    explanation: list[ProposalReason]
    assumptions: list[str]
    flags: list[str] = []
    requires_human_decision: bool = True   # BF18 : rien n'est appliqué par Rassed
```

Chaque résultat des trois modèles hérite de `ProposalMeta`. `explanation` est construite par le code
(texte gabarit + chiffres du solveur), `code` est stable et testé.

---

## Unité 0 — Fichier de plan

Fichiers : `docs/plans/2026-11-29-issue-63-further-or-models.md` (français, ce plan).
Aucun test. Commit : `docs: plan for further operations research models (#63)`.

## Unité 1 — Ordonnancement du plan annuel sous capacité

Fichiers :
- `platform/modules/proc_or/plan_schedule.py` (nouveau, solveur CP-SAT + dataclasses, sur le modèle de
  `scheduler.py` : `num_workers = 1`, `random_seed`, deux phases lexicographiques)
- `platform/modules/proc_or/contract.py` : `ProposalReason`, `ProposalMeta`, les modèles ci-dessous,
  et `plan_schedule(request: PlanScheduleRequest) -> PlanScheduleResult`
- `platform/modules/proc_or/service.py` : `plan_schedule(req, items: list[PlanItem] | None = None)`,
  charge `contracts.list_plan()` quand `items is None`
- `platform/modules/proc_or/tests/test_plan_schedule.py`

Contrat typé ajouté :

```python
class MonthCapacity(BaseModel):
    month: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")   # "YYYY-MM"
    seats: int = Field(ge=0)

class PlanScheduleRequest(BaseModel):
    as_of: date
    capacity: list[MonthCapacity] = Field(min_length=1)   # obligatoire : AFI n'a fourni aucune capacité
    max_delay_months: int = Field(6, ge=0, le=24)
    item_ids: list[str] | None = None                     # None = tout le plan
    seed: int = 42
    solver_time_limit_s: float = Field(10.0, gt=0)
    # model_validator : mois de capacité uniques, tri implicite par mois

class PlanSlot(BaseModel):
    item_id: str
    n: int
    kind: Literal["tender", "consultation"]
    planned_month: str | None
    scheduled_month: str | None
    delay_months: int | None          # mois calendaires après le mois prévu
    cost_kdt: float | None
    flags: list[str] = []

class MonthLoad(BaseModel):
    month: str
    capacity: int
    used: int

class PlanScheduleResult(ProposalMeta):
    solver_status: str
    slots: list[PlanSlot]             # dans l'ordre du plan
    unscheduled: list[str]
    month_load: list[MonthLoad]
    delayed_count: int
    total_delay_months: int
```

Règles de calcul (chacune testée numériquement) :
1. Un poste ne peut être placé que dans un mois de capacité `>= planned_month` et
   `<= planned_month + max_delay_months` (fenêtre en mois calendaires, pas en entrées de capacité).
   `max_delay_months = 0` ⇒ uniquement le mois prévu.
2. `planned_month is None` ⇒ mois de sortie = premier mois de capacité, `delay_months = 0`,
   flag `no_planned_month`.
3. Capacité : `used <= seats` pour chaque mois, à tout instant.
4. Objectif phase 1 : minimiser la somme des retards pondérés par `max(1, round(estimated_cost_kdt/1000))`
   (poids par montant, même esprit que `scheduler.py`). Phase 2, cet optimum fixé : minimiser
   `total_delay_months`; égalité tranchée par l'ordre des variables (déterministe, `num_workers=1`).
5. Aucun mois éligible ⇒ `scheduled_month = None`, flag `no_capacity_in_horizon`, présent dans
   `unscheduled`, et `ProposalReason(code="no_capacity_in_horizon")`.
6. `delay_months` = différence d'indices de mois (année × 12 + mois − 1), donc correcte au passage
   d'année (2026-12 → 2027-01 = 1).

Tests (`test_plan_schedule.py`, appellent le solveur pur avec des `PlanItem` construits à la main) :
- `test_capacity_respected_per_month` — 3 postes, 2 sièges : `used <= seats` et somme des sièges utilisés.
- `test_release_month_respected` — aucun `scheduled_month` antérieur à `planned_month`.
- `test_capacity_exactly_equal_to_demand` (borne) — sièges = demande : `delay_months == 0` partout.
- `test_zero_capacity_month` (borne) — mois à 0 siège : aucun poste placé ce mois, placement au mois suivant,
  `delay_months == 1`.
- `test_zero_delay_window_leaves_item_unscheduled` (borne `max_delay_months=0`) — mois plein ⇒ non planifié
  avec `no_capacity_in_horizon`.
- `test_year_boundary_delay` — prévu 2026-12, capacité 2027-01 : `delay_months == 1`.
- `test_missing_planned_month_flagged` — `planned_month is None` ⇒ `no_planned_month`, pas de retard.
- `test_unscheduled_items_listed` — cohérence `unscheduled` / `slots`.
- `test_deterministic_with_seed` — deux appels identiques ⇒ sortie sérialisée identique.
- `test_explanation_and_decision_marker` — `label == "simulé"`, `requires_human_decision is True`,
  `explanation` non vide, `proposal_rule` non vide, chaque `PlanSlot` a un `ProposalReason` si retardé.

VALIDATE : `cd platform && python -m pytest modules/proc_or/tests/test_plan_schedule.py modules/proc_or/tests/test_scheduler.py modules/proc_or/tests/test_service.py -x -q && lint-imports`

Commit : `proc_or: annual plan scheduling under capacity (#63)`.

## Unité 2 — Affectation par charge de travail

Fichiers :
- `platform/modules/proc_or/assignment.py` (nouveau, CP-SAT)
- `platform/modules/proc_or/contract.py` : modèles + `assign_work(request) -> AssignmentResult`
- `platform/modules/proc_or/tests/test_assignment.py`
- `platform/modules/proc_or/tests/workload_helpers.py` (fixtures `item()`, `person()`, partagées par les
  futurs tests de charge)

Contrat typé ajouté (aucune donnée de personnel n'existe : tout vient de la requête, rien n'est inventé) :

```python
class WorkItem(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    effort_days: int = Field(ge=1)
    due: date | None = None

class Person(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    capacity_days: int = Field(ge=0)

class AssignmentRequest(BaseModel):
    items: list[WorkItem] = Field(min_length=1)
    people: list[Person] = Field(min_length=1)
    seed: int = 42
    solver_time_limit_s: float = Field(10.0, gt=0)
    # model_validator : identifiants de personnes et de postes uniques

class WorkAssignment(BaseModel):
    item_id: str
    person_id: str | None
    effort_days: int
    flags: list[str] = []

class PersonLoad(BaseModel):
    person_id: str
    capacity_days: int
    load_days: int
    utilisation: float                # load/capacity, 0.0 quand capacity == 0

class AssignmentResult(ProposalMeta):
    solver_status: str
    assignments: list[WorkAssignment]
    loads: list[PersonLoad]
    unassigned: list[str]
    makespan_days: int | None
```

Règles (testées numériquement) :
1. `sum(effort_days)` par personne `<= capacity_days`.
2. Un poste au plus une personne ; un poste dont l'effort dépasse toute capacité reste non affecté,
   flag `exceeds_every_capacity`.
3. Objectif phase 1 : minimiser l'effort non affecté (servir le plus possible). Phase 2 : minimiser le
   makespan (`max(load)`). Égalité : minimiser `sum(load_i × (i+1))` sur l'ordre des personnes fourni.
4. Liste de personnes vide refusée par Pydantic (`min_length=1`) ; personne à capacité 0 jamais chargée.
5. La discussion est explicitement une hypothèse : `assumptions` contient la phrase « capacités et charges
   fournies par la personne qui demande ; aucune donnée de personnel n'existe dans Rassed ».

Tests :
- `test_balances_workload` — 4 postes de 3 j, 2 personnes de 6 j : charges 6/6, makespan 6.
- `test_tie_breaks_to_first_person` — 1 poste de 2 j, 2 personnes de 10 j : la personne d'indice 0 est choisie.
- `test_exact_capacity_boundary` (borne) — 2 postes 2+3 j, 1 personne 5 j : `load_days == 5`,
  `utilisation == 1.0`, `unassigned == []`.
- `test_zero_capacity_person_unused` (borne) — personne à 0 j : charge 0, `utilisation == 0.0`.
- `test_single_person_gets_everything` — 3 postes, 1 personne : toutes les affectations à elle.
- `test_item_exceeding_every_capacity_flagged` — poste 10 j, personnes 4 et 5 j : non affecté,
  `exceeds_every_capacity`, `makespan_days is None` si rien n'est affecté.
- `test_unassigned_when_capacity_short` — 3 postes de 4 j, 1 personne 8 j : 2 affectés, 1 non affecté,
  effort non affecté = 4.
- `test_explanation_and_decision_marker` — `label == "simulé"`, `requires_human_decision is True`,
  une raison par affectation et par non-affectation.

VALIDATE : `cd platform && python -m pytest modules/proc_or/tests/test_assignment.py -x -q && lint-imports`

Commit : `proc_or: workload assignment model (#63)`.

## Unité 3 — Échéancier de paiement dans les limites de l'art. 103

Fichiers :
- `platform/modules/proc_or/payment_schedule.py` (nouveau)
- `platform/modules/proc_or/contract.py` : modèles + `payment_schedule(request) -> PaymentScheduleResult`
- `platform/modules/proc_or/tests/test_payment_schedule.py`

Contrat typé ajouté :

```python
class PaymentToSchedule(BaseModel):
    statement_id: str
    amount_tnd: Decimal = Field(gt=0, max_digits=14, decimal_places=3)
    submitted_on: date                  # date de réception / régularisation du dossier
    special_case: bool = False          # cas spécial de l'art. 103 (45 j)

class PaymentScheduleRequest(BaseModel):
    as_of: date
    statements: list[PaymentToSchedule] | None = None
    contract_ref: str | None = None     # si statements is None : relevés non payés du contrat
    # model_validator : exactement l'une des deux sources

class PaymentStep(BaseModel):
    rule_id: str                        # "payment_order" / "payment_by_accountant"
    source: str                         # "Art. 103"
    kind: RuleKind                      # "legal"
    status: RuleStatus                  # to_confirm propagé tel quel
    trigger: date
    days: int | None
    due: date | None
    formula: str                        # formule française de deadline_for
    flags: list[str] = []

class ScheduledPayment(BaseModel):
    statement_id: str
    amount_tnd: Decimal
    submitted_on: date
    order_due: date | None
    payment_due: date | None
    proposed_payment_on: date | None    # = payment_due : dernier jour légal, le plus favorable à la trésorerie
    days_left: int | None               # payment_due - as_of (négatif = dépassé)
    steps: list[PaymentStep]
    flags: list[str] = []

class PaymentScheduleResult(ProposalMeta):
    as_of: date
    payments: list[ScheduledPayment]
    total_tnd: Decimal
    overdue_count: int
```

Règles (chacune testée numériquement) :
1. `order_due = deadline_for("payment_order", submitted_on, special_case=...).value`.
2. `payment_due = deadline_for("payment_by_accountant", order_due).value`.
3. 30 j / 45 j / 15 j ne sont **jamais** écrits dans `proc_or` : ils viennent du catalogue via
   `proc_rules.contract.deadline_for`; `days`, `source`, `kind`, `status`, `formula`, `flags` sont recopiés.
4. `to_confirm` propagé : tout pas non `active` ajoute `rule_to_confirm` au résultat et une
   `ProposalReason(code="rule_to_confirm", text=...)` citant l'article et le statut.
5. `due is None` (règle sans période uniforme / plafond) ⇒ `proposed_payment_on is None`,
   flag `no_legal_date`, raison explicative.
6. `as_of > due` ⇒ flag `overdue`; `as_of == due` ⇒ pas de retard (`days_left == 0`).
7. Source contrat : `phase_history("payment_statements", ref)`, garder `paid_on is None`,
   `statement_id = f"{ref}:{record.id}"`; `ContractNotFound` ⇒ `ValueError` traduit en 404 par la route.
8. Hypothèses explicites : la date de l'ordre de paiement n'est pas enregistrée ; le modèle propose le
   dernier jour légal et ne paie rien.

Tests (dates de référence : déclencheur 2026-11-02) :
- `test_order_and_payment_deadlines_numeric` — `order_due == 2026-12-02`, `payment_due == 2027-01-01`,
  `days_left` calculé depuis `as_of = 2026-12-20` ⇒ 12.
- `test_special_case_45_days` (borne) — `special_case=True` ⇒ `order_due == 2026-12-17`,
  `payment_due == 2027-01-01` (45 + 15).
- `test_order_deadline_boundary_day_30` (borne) — `as_of == order_due` (2026-12-02) ⇒ pas `overdue`,
  `days_left` sur le paiement = 30; `test_order_deadline_boundary_day_31` — `as_of == 2026-12-03` ⇒
  `overdue` sur l'ordre, `days_left` sur le paiement = 29.
- `test_payment_deadline_boundary` (borne) — `as_of == payment_due` ⇒ pas `overdue`, `days_left == 0`;
  `as_of == payment_due + 1` ⇒ `overdue`, `days_left == -1`.
- `test_rule_status_propagated` — chaque pas porte `status == "to_confirm"`, `kind == "legal"`,
  `source == "Art. 103"`, et le résultat porte `rule_to_confirm`.
- `test_limits_come_from_catalogue` — `steps[0].days == 30` et `steps[1].days == 15`
  comparés à `deadline_for(...).details["days"]` (aucune constante locale).
- `test_no_legal_date_flagged` — règle sans période (catalogue monkeypatché ou `payment_by_accountant`
  sur un déclencheur sans date) ⇒ `no_legal_date`, pas de date proposée.
- `test_unknown_contract_raises` — `contract_ref` inconnu ⇒ `ValueError`.
- `test_explanation_and_decision_marker` — `label == "simulé"`, `requires_human_decision is True`,
  `proposal_rule` mentionne l'art. 103, `total_tnd` = somme exacte des montants.

VALIDATE : `cd platform && python -m pytest modules/proc_or/tests/test_payment_schedule.py modules/proc_rules/tests/test_deadlines.py modules/proc_rules/tests/test_catalogue_shape.py -x -q && lint-imports`

Commit : `proc_or: payment schedule within article 103 limits (#63)`.

## Unité 4 — Routes HTTP en lecture seule

Fichiers :
- `platform/modules/proc_or/adapters/http.py` : trois `POST`
  - `/or/plan-schedule` → `PlanScheduleResult` (corps `PlanScheduleRequest`)
  - `/or/assignments` → `AssignmentResult` (corps `AssignmentRequest`)
  - `/or/payment-schedule` → `PaymentScheduleResult` (corps `PaymentScheduleRequest`; `ValueError` ⇒ 404)
- `platform/app/tests/test_api_or_proposals.py`

Aucune route n'écrit, n'envoie, n'affecte ni ne paie. Rien à enregistrer dans `api.py`
(`or_router` est déjà monté) ni dans `pyproject.toml` (pas de nouvelle dépendance).

Tests (client signé `procurement_officer`, `modules.proc_contracts.service.repository` monkeypatché avec
`InMemoryRepository` comme dans `test_api_plan_matching.py`) :
- `test_plan_schedule_route` — 200 ; `label == "simulé"` ; `requires_human_decision is True` ;
  `used <= capacity` sur chaque `month_load` ; 422 si `capacity == []`, si `seats == -1`, si `as_of` absent.
- `test_assignment_route` — 200 ; charges cohérentes ; 422 si `people == []`, `effort_days == 0`,
  `capacity_days == -1`.
- `test_payment_route_cites_article_103` — déclencheur 2026-11-02, `as_of 2026-12-20` :
  `payment_due == "2027-01-01"`, `days_left == 12`, `status == "to_confirm"`, `source == "Art. 103"`.
- `test_payment_route_overdue_boundary` — `as_of 2027-01-02` ⇒ `overdue`, `days_left == -1`.
- `test_payment_route_unknown_contract_404` — `contract_ref` inconnu ⇒ 404, pas 500.
- `test_routes_require_authentication` — sans session signée : 401/403 sur les trois routes.

VALIDATE : `cd platform && python -m pytest app/tests/test_api_or_proposals.py app/tests/test_api_or_v2.py app/tests/test_architecture.py -x -q && lint-imports`

Commit : `proc_or: read-only HTTP routes for the three proposals (#63)`.

---

## Ordre de livraison

1. Unité 0 (plan) — obligatoire avant le code.
2. Unité 1 (socle `ProposalMeta` + plan annuel) — introduit les types partagés.
3. Unité 2 (affectation) — dépend seulement de l'unité 1 pour `ProposalMeta`.
4. Unité 3 (paiement) — dépend de l'unité 1 pour `ProposalMeta`, et de `proc_rules` / `proc_execution`
   déjà livrés.
5. Unité 4 (routes) — dépend des unités 1, 2, 3.

Unités 2 et 3 peuvent avancer en parallèle après l'unité 1 ; unité 4 en dernier.
Un commit par unité, petit, sujet `proc_or: … (#63)`.

## Vérification finale (une seule fois, après l'unité 4)

`cd platform && python -m pytest modules/proc_or app/tests/test_api_or_proposals.py app/tests/test_architecture.py -x -q && lint-imports`

## Ce que les règles d'or interdisent dans ce changement

- **Aucune exécution** : pas d'affectation enregistrée, pas de paiement ordonné, pas de courrier, pas de
  notification, pas d'écriture en base. Les trois résultats portent `requires_human_decision = True` (BF18).
- **Aucun chiffre légal produit par un LLM** : `explanation` est du texte gabarit rempli par le solveur et
  `deadline_for`; aucune génération de modèle, aucun appel `inference`.
- **Aucune constante 30/45/15 dans `proc_or`** : uniquement `proc_rules.contract.deadline_for`.
- **Aucune règle promue** : `to_confirm` reste `to_confirm` et apparaît dans `flags` et `rule_to_confirm`.
- **Aucune donnée de personnel inventée** : capacités et charges sont des entrées explicites obligatoires ;
  chaque résultat est `simulé` et les hypothèses sont listées.
- **Aucune donnée confidentielle ou personnelle** : les modèles ne portent que des identifiants fournis par
  l'appelant, aucun nom, téléphone, CIN, RNE, offre ni estimation d'offre.
- **Aucune dépendance nouvelle** : OR-Tools est déjà là ; pas de clé, pas de `.env`, pas de
  `data/rassed/raw/`.

## Ce qui pourrait casser silencieusement

- **Fenêtre de retard en mois calendaires** : `max_delay_months` compte des mois, pas des entrées de
  capacité ; un poste peut être déclaré non planifié alors qu'un mois plus lointain a des sièges. C'est
  voulu et testé (`no_capacity_in_horizon`), mais une lecture rapide peut le prendre pour un bug.
- **Passage d'année** : toute arithmétique de mois écrite en `int(month[5:])` casserait 2026-12 → 2027-01.
  Le test `test_year_boundary_delay` le verrouille.
- **Doublons de mois de capacité** : deux entrées pour le même mois doubleraient la contrainte sans erreur ;
  le `model_validator` doit refuser, sinon les tests de capacité passeraient pour la mauvaise raison.
- **Déterminisme CP-SAT** : oublier `num_workers = 1` ou `random_seed` rend `test_deterministic_with_seed`
  et les assertions d'affectation exactes instables (échecs intermittents en CI).
- **Catalogue Art. 103** : les dates de test supposent des jours calendaires. Si le catalogue passe ces
  règles en jours ouvrables, les valeurs attendues changeront — les tests doivent échouer franchement,
  pas être relâchés.
- **`phase_history`** : un `contract_ref` inconnu lève `ContractNotFound`; non traduit, la route renverrait
  500 au lieu de 404.
- **Relevés payés non enregistrés** : `paid_on is None` ne prouve pas qu'un relevé est impayé. L'hypothèse
  doit figurer dans `assumptions`, sinon le modèle propose de payer deux fois.
- **Import-linter** : importer `modules.proc_execution.service` ou `modules.proc_rules.service` au lieu de
  `.contract` casse `lint-imports`, donc pytest et la CI.
- **Surface publique** : ajouter `ProposalMeta` ne touche aucun modèle existant, mais un champ ajouté plus
  tard à cette base changerait toutes les réponses `/or/*` d'un coup ; garder la base minimale.
