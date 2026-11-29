# #35 — Dalila : boucle d'apprentissage, contrôles et annulation

Plan item D1-12 · phase 1 · wave 2. Bloqueurs #29, #30 et #18 sont fermés.

## Ce que la boucle apprend, et rien d'autre

Un mot ou une locution tapée (fr, ar, arabe tunisien en lettres latines, en) devient un **synonyme d'un
concept existant**. Aucun concept nouveau, aucune entrée de connaissance, aucun écran web (le journal
d'apprentissage s'affichera dans la console #39).

Portée réelle, vérifiée dans le code : dans la conversation guidée, seuls les boutons `zone:<code>`
désignent un concept (`INDIVIDUALS + "zone/" + code`, `dalila_ontology/graph.py:126`). Les boutons
`governorate:<id>`, `lot:<id>` et `zone:any` n'ont aucun individu. Le module n'accepte donc que des
synonymes de zone, et le dit dans son README.

**Limite assumée et écrite dans le README et le PR** : `dalila_conversation` n'appelle encore aucun
mapping de concepts (grep : `map_concepts` n'est appelé nulle part dans `dalila_conversation`,
`dalila_widget`, `dalila_tools`). « Compris le lendemain » est donc prouvé sur le chemin consommateur
public qui existe, `dalila_semantic.contract.map_concepts` : le mot tapé est un match `exact` après la
nuit et ne l'est plus après l'annulation ; il redevient exact après un `rebuild()` de l'ontologie.
Aucun visiteur ne voit encore ce match dans le flux guidé, et le plan ne prétend pas le contraire.

## Décisions d'architecture

1. **Synonymes en surcouche, pas dans le graphe.** `dalila_ontology.rebuild()` remplace tout le graphe
   (`service.py:118`) : un label écrit dans Fuseki serait effacé au rebuild suivant, et un synonyme
   annulé ressusciterait. Les synonymes vivent dans la table `dalila_learning.synonyms` ;
   `dalila_semantic.mapping._exact` interroge la surcouche après `ports.match_label`. Annulation =
   immédiate, sans rebuild, sans changement de version. Le rebuild ne touche pas la table.
2. **Aucun modèle n'écrit ni ne choisit.** Les propositions viennent de comptages en code (`candidate.py`).
   Le seul appel à `guards` est le scan local `scan_outbound` ; aucun texte ne part.
3. **Nuit : constater, mettre en scène, évaluer, promouvoir.** Rien n'est publié si l'évaluateur ne
   tourne pas (report `deferred`, date non complétée). Un synonyme `staged` n'est jamais vu par un
   visiteur.
4. **Un seul travail de nuit à la fois, avec jeton de clôture.** Une ligne globale `claim` dont le
   `token` augmente à chaque prise. Toute écriture d'un run est conditionnée à son jeton : un worker
   dépossédé n'écrit rien.
5. **Ordre fixe de tout appel** : vider la boîte d'audit → purger les preuves expirées → contrôler la
   date et prendre le jeton. Même sur une date complétée, même en reprise.
6. **Les réglages ne peuvent que durcir** : `min_conversations >= 5`, `min_dates >= 2`,
   `max_publications <= 10`, `consistency_min >= 2/3`, via `Field(ge=…)` / `Field(le=…)`.

## Constantes (code, testées aux bornes)

`modules/dalila_learning/contract.py` :

```python
MIN_CONVERSATIONS = 5          # règle interne `recommendation` (anti-empoisonnement)
MIN_DATES = 2                  # idem : au moins 2 jours tunisiens distincts
MAX_PUBLICATIONS_PER_NIGHT = 10
CONSISTENCY_NUM, CONSISTENCY_DEN = 2, 3     # part des conversations d'un terme qui désignent le même concept
MAX_TERM_CHARS = 64
MAX_TERM_WORDS = 4
MAX_DIGIT_RUN = 4              # un fragment de téléphone est refusé avant normalisation
EVIDENCE_RETENTION_DAYS = 90
PROBE_MIN_ITEMS = 1
ZONE_IRI_PREFIX = INDIVIDUALS + "zone/"
```

Taux de cohérence : `per_concept[c] / conversations_total >= CONSISTENCY_NUM / CONSISTENCY_DEN`, comparaison
en `Fraction` (jamais en flottant). Égalité au seuil = accepté.

## Schéma `dalila_learning` (une migration, aucune autre)

| table | colonnes | contrainte |
|---|---|---|
| `evidence` | `term_normalized`, `concept_iri`, `conversation_id`, `typed_date`, `seen_at` | PK `(term_normalized, conversation_id)` : une conversation compte une fois par terme |
| `synonyms` | `id`, `term_normalized`, `concept_iri`, `state`, `run_id`, `conversations`, `dates`, `staged_at`, `decided_at`, `decided_by`, `reason` | UNIQUE `term_normalized`; index `(state)` |
| `blocked_terms` | `term_normalized` (PK), `blocked_at`, `by`, `reason` | un terme annulé ne revient jamais |
| `runs` | `id`, `run_date` (UNIQUE), `token`, `state`, `baseline_score`, `baseline_total`, `baseline_snapshot` (JSONB), `staged`, `published`, `rejected`, `deferred_reason`, `started_at`, `finished_at` | `state ∈ staged/completed/deferred` |
| `claim` | `id = 1`, `token`, `run_date` | une seule ligne |
| `decisions` | `id`, `kind`, `term_normalized`, `concept_iri`, `at`, `by`, `reason`, `conversations`, `dates`, `audited` | boîte d'audit; `audited = false` tant que `audit.record` n'a pas réussi |

`state ∈ staged/published/rejected/withdrawn`. `rejected` est terminal pour le terme (pas de nouvelle
proposition ; la console #39 pourra le lever). Dépassement du plafond ≠ rejet : les lignes en trop sont
supprimées et reproposées la nuit suivante.

---

# Unités de travail, dans l'ordre

## U0 — Fichier de plan

`docs/plans/2026-11-29-issue-35-dalila-boucle-apprentissage.md` (ce fichier). Commit avant tout code.
VALIDATE : `test -f docs/plans/2026-11-29-issue-35-dalila-boucle-apprentissage.md`.

## U1 — `dalila_ontology` : exposer `normalize_label`

Le contrôle de collision doit normaliser comme le matcher. Importer `dalila_ontology.normalize`
depuis un autre module casserait `lint-imports` ; le contrat gagne la fonction.

Fichiers : `platform/modules/dalila_ontology/contract.py` (ré-export `normalize_label`),
`platform/modules/dalila_ontology/tests/test_contract.py`.

Contrat : `def normalize_label(text: str) -> str` (délègue à `normalize.normalize_label`).

Tests :
- `test_contract_exposes_normalize_label` (identique à `normalize.normalize_label`, `"Lac 2"` → `"lac 2"`).

VALIDATE : `cd platform && python -m pytest modules/dalila_ontology/tests/test_contract.py -x -q && lint-imports`

## U2 — module `dalila_learning` (trois commits : a, b, c)

Arborescence (forme standard exigée par `app/tests/test_architecture.py`) :
`platform/modules/dalila_learning/{__init__.py,contract.py,service.py,candidate.py,checks.py,store.py,adapters/{__init__.py,sql.py,memory.py},settings.py,README.md,migrations/dalila_learning_0001_schema.py,tests/{__init__.py,learning_helpers.py,…}}`.

Inscriptions dans la même unité (sinon `lint-imports` et le test des migrations échouent) :
`platform/pyproject.toml` (`modules.dalila_learning` dans la liste `modules`),
`platform/kernel/tests/test_migrations_all.py` (`"dalila_learning": {"alembic_version", "evidence",
"synonyms", "blocked_terms", "runs", "claim", "decisions"}`),
`platform/conftest.py` (`os.environ["DALILA_LEARNING_STORE"] = "memory"`).

### U2a — preuve : capture

`contract.py` :

```python
class Evidence(BaseModel):            # frozen, extra="forbid"
    term_normalized: str
    concept_iri: str
    conversation_id: str
    typed_date: date
    seen_at: datetime

class TermCounts(BaseModel):
    conversations: int
    dates: int
    per_concept: dict[str, int]

CaptureReason = Literal["ok","not_typed","charset","guards","too_long","concept","store_unavailable"]

class CaptureResult(BaseModel):       # frozen
    stored: bool
    reason: CaptureReason

def concept_for_zone(zone_code: int) -> str      # ZONE_IRI_PREFIX + str(zone_code)
def capture(*, term_raw: str, concept_iri: str, conversation_id: str, typed: bool,
            now: datetime | None = None) -> CaptureResult
```

`checks.py` :
- `reject_term(text: str) -> str | None` : jeu de caractères **sur le texte brut**, avant
  normalisation. Un token commence par une lettre ; ensuite lettres (`ch.isalpha()`, latin ou arabe),
  espaces, `'`, `-`, chiffres (0-9 et ٠-٩), au plus `MAX_DIGIT_RUN` chiffres consécutifs. Refuse `_`,
  `.`, `@`, `"`, `/`, `+`, devises, tout autre ponctuation. Refuse plus de `MAX_TERM_WORDS` mots ou
  plus de `MAX_TERM_CHARS` caractères, et un texte sans au moins deux lettres.
- `scan_clean(text: str) -> bool` : `guards.contract.scan_outbound(OutboundScanRequest(
  text=text, task="dalila_learning.capture", model="none", clearance="public", level="public"))` ;
  propre si `allowed` **et** `findings == []`. Appliqué au brut **et** au normalisé ; un refus ne stocke rien.

`service.capture` : refuse `typed is False` (`not_typed`) → `reject_term` brut → `scan_clean(brut)` →
`normalize_label(brut)` → `scan_clean(normalisé)` → `concept_iri.startswith(ZONE_IRI_PREFIX)` sinon
`concept` → stocke `Evidence` (jamais le texte brut). Toute panne du store → `store_unavailable`, jamais
d'exception. Date = `now` (défaut : horloge) convertie en `Africa/Tunis`.

`store.py` : `LearningStore` (Protocol) + `MemoryLearningStore` ; `store()` / `reset()` selon
`settings.store`.

Contrat de store utilisé dès U2a :
```python
def add_evidence(self, evidence: Evidence) -> bool          # False si (terme, conversation) déjà là
def counts(self, terms: Sequence[str]) -> dict[str, TermCounts]
def purge_evidence(self, before: date) -> int
```

Tests (`tests/test_capture_rules.py`, `tests/test_evidence_counts.py`) :
- `test_a_clean_term_is_stored_normalized` (`"Lac2"` → `evidence.term_normalized == "lac2"`)
- `test_the_raw_text_is_never_stored` (aucune colonne ne contient `"Lac2"`)
- `test_an_email_with_quotes_is_never_captured` (`'"alice"@example.test'` → `charset`)
- `test_an_email_is_never_captured` (`alice@example.test` → `charset`)
- `test_a_phone_normalization_would_join_is_never_captured` (`"+216 99 000 000"`)
- `test_a_leading_digit_is_refused` (`5dt`)
- `test_an_arabizi_digit_inside_a_word_is_accepted` (`lac2`, `bardo2`)
- `test_a_digit_run_longer_than_four_is_refused` (`lac12345`)
- `test_a_spoken_turn_is_not_evidence` (`typed=False`)
- `test_one_conversation_counts_once_per_term` (deux `capture` même conversation → 1)
- `test_a_non_zone_concept_is_refused` (`NAMESPACE + "Lot"`)
- `test_guards_findings_on_the_normalized_term_store_nothing` (téléphone séparé par des espaces)
- `test_a_store_failure_is_not_an_exception`
- `test_two_dates_are_counted` (2 jours tunisiens, 2 conversations → `dates == 2`)

VALIDATE : `cd platform && python -m pytest modules/dalila_learning/tests/test_capture_rules.py modules/dalila_learning/tests/test_evidence_counts.py -x -q && lint-imports`

### U2b — propositions, nuit, clôture, audit

`candidate.py` :
```python
def propose(counts: dict[str, TermCounts], *, published: dict[str, str],
            live_labels: dict[str, str], settings) -> list[Candidate]
```
Filtres en code, dans cet ordre : conversations ≥ `settings.min_conversations` ; dates ≥
`settings.min_dates` ; meilleur `per_concept` / `conversations` ≥ `settings.consistency_min` en
`Fraction` ; pas d'égalité au sommet (ambigu → écarté) ; `normalize_label(term)` absent des labels
(pref + alt normalisés de `dalila_ontology.concepts()`) et des synonymes publiés d'un **autre** concept ;
le terme n'est pas déjà un synonyme de ce concept ni bloqué ni rejeté.

`contract.py` ajoute :
```python
class MappingScore(BaseModel):     # frozen
    unchanged: int                 # éléments de sonde dont le mapping ne change pas
    total: int
    snapshot: tuple[tuple[str, ...], ...] = ()   # IRIs du mapping de référence, baseline seulement

class MappingProbe(Protocol):
    def baseline(self) -> MappingScore: ...
    def score(self, snapshot: tuple[tuple[str, ...], ...], *, staged_run: str) -> MappingScore: ...

class ProbeUnavailable(Exception): ...
class ClaimLost(Exception): ...

class Decision(BaseModel):  # frozen : id, kind ∈ published/rejected/withdrawn, term, concept_iri, at,
                            # by, reason, conversations, dates, audited
class NightReport(BaseModel):  # frozen : date, state ∈ completed/already_completed/deferred,
                               # published, rejected, staged, deferred_reason, token
def run_night(*, evaluator: MappingProbe, on_date: date | None = None,
              now: datetime | None = None) -> NightReport
```

`service.run_night` — ordre exact, une fonction par étape dans `night.py` (ou `service.py` si court) :
1. `flush_outbox()` : toutes les `decisions` à `audited = false`, **toutes dates confondues** ; `audit.existing_keys` puis
   `audit.record` (clé de dédoublonnage `dalila_learning.<decision id>`, `actor_kind="system"`,
   `details={"term":…, "concept_iri":…, "conversations":…, "dates":…, "reason":…}`), puis `audited = true`.
2. `purge_evidence(today - EVIDENCE_RETENTION_DAYS)`.
3. `today = on_date or now.date()` en `Africa/Tunis` ; run `completed` pour cette date → `already_completed`
   (l'outbox et la purge ont déjà eu lieu).
4. `token = claim(today)` : `INSERT … ON CONFLICT (id) DO UPDATE SET token = claim.token + 1 … RETURNING token`.
5. Reprise : un run `staged` pour cette date avec `baseline_snapshot` → sauter à 8.
   Sinon `baseline = evaluator.baseline()` (`ProbeUnavailable` ou `total < PROBE_MIN_ITEMS` → `deferred`) ;
   `room = max(0, settings.max_publications - count_published(today))` ; `rows = propose(...)[:room]` ;
   `run_id = save_run(today, token, baseline)` ; `stage(rows, run_id=run_id, token=token)`.
6. `after = evaluator.score(baseline.snapshot, staged_run=run_id)` (le staged n'est visible que de ce run).
7. `after.unchanged < baseline.unchanged` → `reject(run_id, reason="probe_regression", token)` (dans la
   même transaction que les `Decision` `audited=false`), état `completed`, retour.
8. `published = promote(run_id, token)` : dans une transaction, sous le jeton, ignore les termes de
   `blocked_terms`, recalcule `room` (plafond **cumulé** de la date tunisienne), publie au plus `room`
   lignes triées par `(conversations desc, term asc)`, supprime les `staged` restants, écrit les
   `Decision` `audited=false`. Jeton périmé → `ClaimLost`, aucune écriture, run `deferred`.
9. `complete_run(today, token, published, rejected)` puis `flush_outbox()` ; retour `completed`.

Tests (`tests/test_candidates.py`, `tests/test_night_run.py`, `tests/test_audit_outbox.py`,
`tests/test_fencing.py`, `tests/test_settings_bounds.py`) :
- bornes par la capture réelle, jamais par insertion directe :
  `test_four_conversations_are_not_enough`, `test_five_conversations_on_two_dates_are_enough`,
  `test_five_conversations_on_one_date_are_not_enough`,
  `test_a_boundary_of_two_of_three_conversations_is_consistent`,
  `test_three_of_five_conversations_is_inconsistent`,
  `test_a_tie_between_two_concepts_is_dropped`
- `test_collision_with_another_concept_label_is_dropped`, `test_collision_with_a_published_synonym_is_dropped`
- `test_ten_publications_block_the_eleventh` (9 publiés + 2 candidats → 1),
  `test_ten_publications_leave_nothing_to_publish`,
  `test_the_cap_is_cumulative_after_a_crash_and_retry` (6 puis 6 → 4)
- `test_a_rejected_term_is_not_proposed_again`
- `test_the_evaluator_is_required` (`TypeError`), `test_a_probe_failure_defers_and_completes_nothing`,
  `test_a_regression_rejects_the_batch` (sonde factice qui régresse),
  `test_resume_promotes_the_persisted_staged_run` (baseline relue, pas recalculée)
- `test_a_staged_synonym_is_not_matched_by_the_overlay`
- `test_overlapping_runners_the_later_token_wins`,
  `test_a_stale_worker_writes_nothing_after_a_takeover`
- `test_an_unaudited_decision_is_audited_on_any_date`,
  `test_a_completed_date_still_flushes_the_outbox`,
  `test_a_crash_between_promotion_and_audit_keeps_the_evidence` (promotion + décision dans une
  transaction ; `audit.record` en échec ; le run suivant audite une seule fois — dédoublonnage)
- `test_settings_refuse_four_conversations`, `test_settings_refuse_one_date`,
  `test_settings_refuse_eleven_publications` (ValidationError),
  `test_settings_may_only_tighten` (6/3/5 acceptés)
- `test_evidence_older_than_retention_is_purged`, `test_evidence_at_the_retention_boundary_stays`
- `test_undo_between_stage_and_promote_publishes_nothing`

### U2c — annulation, lecture, santé, README

`contract.py` :
```python
def lookup(term: str, *, staged_run: str | None = None) -> list[str]   # IRIs de concepts, jamais d'exception
def undo(term: str, *, by: str) -> Decision                            # UnknownTerm si aucun publié
def health() -> ModuleHealth
```
`lookup` normalise, lit `synonyms` (`published` ; ou `run_id = staged_run` et `staged`), renvoie les IRIs
triés ; une panne du store renvoie `[]` et ne journalise que la classe de l'exception.
`undo` : `published → withdrawn`, ligne dans `blocked_terms`, `Decision(kind="withdrawn",
by=..., audited=false)`, puis `flush_outbox()` ; effet immédiat (aucun cache).

Tests (`tests/test_undo.py`, `tests/test_lookup.py`) :
- `test_a_published_synonym_is_returned`
- `test_a_staged_synonym_is_only_returned_for_its_run`
- `test_undo_withdraws_at_once`, `test_a_withdrawn_term_is_blocked_for_every_concept`,
  `test_new_evidence_for_a_blocked_term_is_ignored`
- `test_undo_of_an_unknown_term_raises_unknown_term`
- `test_undo_is_audited_with_its_author` (`by` retrouvé dans `audit.list_events`)
- `test_a_store_failure_returns_no_synonym`

VALIDATE (U2 complet) :
`cd platform && python -m pytest modules/dalila_learning/tests -x -q && lint-imports`

## U3 — `dalila_semantic` : surcouche dans le matcher

Fichiers : `platform/modules/dalila_semantic/ports.py` (champ `learning_lookup: Callable[..., Any]`),
`service.py` (`default_ports()`), `mapping.py` (`_exact`, `_read`, `map_concepts`),
`contract.py` (`map_concepts`), `tests/fakes.py` (`make_ports`), `tests/test_mapping.py`,
`tests/test_mapping_overlay.py`.

Contrat :
```python
def map_concepts(text: str, *, variety: VarietyCode | None = None,
                 staged_run: str | None = None) -> ConceptMapping
```
`staged_run` n'est utilisé que par la sonde de la nuit (aperçu) ; documenté comme tel.
`_exact` : après `ports.match_label(gram)`, `for iri in ports.learning_lookup(gram, staged_run=staged_run)`
et garde les IRIs présents dans le catalogue (`iri in cat`), même dédoublonnage `seen`.

Tests :
- `test_a_published_synonym_gives_an_exact_match` (`how == "exact"`, `probability is None`)
- `test_a_staged_synonym_is_invisible_without_its_run`
- `test_a_staged_synonym_is_visible_to_its_run` (`staged_run=…`)
- `test_an_overlay_iri_absent_from_the_catalogue_is_skipped`
- `test_an_overlay_store_failure_does_not_break_mapping`
- `test_a_withdrawn_synonym_is_not_matched`

VALIDATE : `cd platform && python -m pytest modules/dalila_semantic/tests -x -q && lint-imports`

## U4 — `dalila_conversation` : capturer « terme tapé puis bouton »

Fichiers : `contract.py` (`converse(request, *, evidence: bool = True)`),
`service.py` (`converse`, `_turn`), `memory.py` (`remember_term`, `take_term`), `spoken.py`
(`converse(turn, evidence=False)`), `tests/test_evidence_capture.py`.

`memory.py` : clé `term:<device>:<conversation>`, même validation que `key()`, TTL = `settings.ttl_s`,
`take_term` supprime en lisant. Aucun mot dans `DialogueState` (le modèle reste `extra="forbid"`).
`_turn` : texte refusé hors étape `area` (`restate`) et `evidence=True` → `remember_term` ; bouton
`zone:<code>` accepté et `evidence=True` → `take_term` puis
`dalila_learning.contract.capture(term_raw=…, concept_iri=concept_for_zone(code),
conversation_id=…, typed=True)` (import dans la branche, pour que les tests puissent le remplacer).
Réponse construite avant la capture ; toute erreur avalée.

Tests :
- `test_a_typed_term_then_a_zone_button_is_captured` (IRI de zone attendu)
- `test_the_dialogue_state_still_holds_no_text`
- `test_a_spoken_turn_never_captures`
- `test_a_governorate_button_captures_nothing`
- `test_a_term_is_captured_once` (deux boutons après un texte → une capture)
- `test_the_pending_term_expires`

VALIDATE : `cd platform && python -m pytest modules/dalila_conversation/tests -x -q && lint-imports`

## U5 — entry points : CLI, sonde d'évaluation, worker, santé

Fichiers : `platform/app/learning/__init__.py`, `platform/app/learning/__main__.py`,
`platform/app/learning/probe.py`, `platform/app/worker.py`, `platform/app/api.py` (+
`dalila_learning` dans `MODULES`), `platform/app/access.py` (+ dans `_HEALTH_MODULES`),
`platform/app/tests/test_learning_cli.py`, `platform/app/tests/test_learning_probe.py`,
`platform/app/tests/test_worker_learning.py`.

`probe.py` :
```python
class DalilaMappingProbe:
    def __init__(self, questions: Sequence[str], *, map_fn=map_concepts) -> None
    @classmethod
    def from_sets(cls, root: Path = REPO_ROOT / "eval") -> "DalilaMappingProbe"
    def baseline(self) -> MappingScore
    def score(self, snapshot, *, staged_run: str) -> MappingScore
```
`from_sets` charge `app.evaluation.loader.load_all(root)`, prend les `question` des jeux `fact_exact` et
`no_answer` (tâches Dalila de #18). `baseline` : mapping sans staged, snapshot = `tuple(sorted(iris))` par
question. `score` : même calcul avec `staged_run`, `unchanged` = nombre d'items identiques au snapshot.
`mapping.status == "unavailable"` ou moins de `PROBE_MIN_ITEMS` items ou un snapshot entièrement vide →
`ProbeUnavailable` (la nuit défère : pas de porte vide).

`__main__.py` : `argparse` avec `_Parser.error` → exit 2 ; sous-commandes
`run [--date YYYY-MM-DD] [--sets DIR] [--json]` (0 = completed/already_completed, 1 = deferred, 2 = usage)
et `undo <terme> --by <identifiant>` (0, 1 = terme inconnu, 2 = usage). Les deux construisent la sonde de
la même façon que le worker (`DalilaMappingProbe.from_sets`).

`worker.py` : `@celery.task(name="dalila_learning.night_run")` appelant `run_night(evaluator=DalilaMappingProbe.from_sets())`
et retournant `report.model_dump(mode="json")` ; entrée `beat_schedule`
`"dalila-learning-night": {"task": "dalila_learning.night_run", "schedule": crontab(hour=settings.hour, minute=settings.minute)}`
avec `get_learning_settings()` (`Africa/Tunis` est déjà la timezone du worker).

Tests :
- `test_cli_run_reports_completed` / `test_cli_run_reports_deferred_with_exit_one`
- `test_cli_undo_takes_by_and_exits_zero` / `test_cli_undo_unknown_term_exits_one` /
  `test_cli_bad_arguments_exit_two`
- `test_the_probe_reads_the_dalila_sets` (nombre d'items > 0, questions non vides)
- `test_the_probe_refuses_an_empty_snapshot`
- `test_the_probe_scores_a_hijacked_question_as_a_change` (questions + `map_fn` factice)
- `test_the_worker_registers_the_night_task_and_its_schedule` (heure/minute = réglages)
- `test_health_route_is_declared` (déjà couvert par `app/tests/test_access.py`, qui exige la parité
  `POLICY` / `MODULES`)

VALIDATE : `cd platform && python -m pytest app/tests/test_learning_cli.py app/tests/test_learning_probe.py app/tests/test_worker_learning.py app/tests/test_access.py app/tests/test_api.py -x -q && lint-imports`

## U6 — « appris la nuit, compris le lendemain, annulé »

`platform/modules/dalila_learning/tests/test_done_when.py`, forme de
`dalila_ontology/tests/test_done_when.py`, tout par les contrats :
1. graphe mémoire (`MemoryStore`, `dalila_ontology.rebuild(store=…)`) avec les zones du jeu de test ;
   `monkeypatch.setattr("modules.dalila_semantic.service.default_ports", lambda: ports)` avec un
   `learning_lookup` réel ;
2. cinq conversations sur deux dates tunisiennes : `dalila_conversation.contract.converse(text="lac2")`
   (`restate`), puis `converse(choice="zone:3")` → capture réelle ;
3. `run_night(evaluator=MapProbe(...), now=…)` → `published == 1` ;
4. `dalila_semantic.contract.map_concepts("lac2")` → `matched[0].iri == zone 3`, `how == "exact"` ;
5. `dalila_ontology.rebuild(store=…)` puis re-mapping → toujours `exact` (le rebuild n'efface pas) ;
6. `undo("lac2", by="chef de service")` → re-mapping sans match, puis `rebuild()` → toujours sans match ;
7. une preuve nouvelle pour `lac2` (2 dates de plus) → aucune nouvelle proposition.

VALIDATE : `cd platform && python -m pytest modules/dalila_learning/tests/test_done_when.py -x -q`

## U7 — PostgreSQL : le store réel

`platform/modules/dalila_learning/tests/test_store_sql.py`, patron de
`modules/audit/tests/test_store_sql.py` (`pytest.mark.integration`, `skipif(not db_available())`,
`temporary_database` + `guarded_engine`).
Tests : `test_claim_increments_its_token`, `test_a_stale_token_promotes_nothing`,
`test_the_cap_counts_published_rows_of_the_date`, `test_the_outbox_is_deduplicated`,
`test_evidence_is_unique_per_term_and_conversation`.

VALIDATE : `cd platform && python -m pytest modules/dalila_learning/tests/test_store_sql.py -x -q`

## Ordre de livraison et validations finales

U0 → U1 → U2a → U2b → U2c → U3 → U4 → U5 → U6 → U7.
Dépendances réelles : U3 et U4 consomment le contrat de U2a/U2c ; U5 consomme U2b et U3 ; U6 consomme
tout. Un commit par unité (sujet `dalila_learning: … (#35)`, `dalila_ontology: … (#35)`,
`dalila_semantic: … (#35)`, `dalila_conversation: … (#35)`, `app: … (#35)`, `tests: … (#35)`).

Fin de vague :
`cd platform && python -m pytest modules/dalila_learning modules/dalila_semantic modules/dalila_conversation modules/dalila_ontology app/tests -q && lint-imports`
puis la suite complète en 4 shards comme la CI.

---

# Ce que les règles d'or interdisent ici, explicitement

- **Aucune décision par modèle** : ni `inference`, ni `language` dans le module ; les seuils, comptages et
  scores sont des constantes et du code. Aucun `pytest` ne peut voir un modèle dans ce chemin.
- **Aucune donnée personnelle ni confidentielle stockée** : scan `guards` complet (personnel **et**
  confidentiel) sur le brut et sur le normalisé, jeu de caractères strict avant normalisation, et seule la
  forme normalisée est écrite. Rien ne sort d'AFI : le scan est local, aucun `record_egress`, aucun appel
  réseau.
- **Rien de réservé à l'humain** : publier un synonyme n'est ni une attribution, ni une approbation, ni une
  signature, ni une notification, ni un paiement (BF18). `undo` exige `--by` et l'audit porte l'auteur.
- **Aucune réponse juridique** : ce module ne répond à aucune question de droit, donc aucune citation
  d'article n'est produite. Le module n'importe pas `proc_legal`.
- **Aucun écran, aucun concept nouveau, aucune entrée de connaissance** : hors périmètre (console #39).
- **Aucune clé, aucun secret** dans le dépôt ; rien n'est écrit sous `data/rassed/raw/` (la sonde ne fait
  que lire `eval/`).

# Ce qui pourrait casser en silence

1. **Divergence mémoire / PostgreSQL** : jeton, plafond cumulé et unicité sont dans le SQL ; U7 les teste,
   sinon le store mémoire passerait seul.
2. **La surcouche tombe avec la base** : `lookup` avale les pannes et renvoie `[]`, donc `map_concepts`
   reste correct mais un synonyme cesse d'être compris sans erreur visible. Journaliser la classe de
   l'exception ; le README le dit.
3. **Coût par tour** : `_exact` ajoute une lecture par n-gram. Aucun cache → l'annulation est immédiate ;
   assumé, index sur `term_normalized`.
4. **Version d'ontologie et catalogue** : publier un synonyme ne change pas `version()`, donc le cache de
   `dalila_semantic.catalogue` reste valide — c'est voulu (le concept existe déjà). Un IRI absent du
   catalogue est ignoré, ce qui protège après un rebuild qui supprime une zone.
5. **Capture dans le tour** : appelée après la construction de la réponse, jamais bloquante ; une régression
   ici casserait le flux guidé sans test de conversation, d'où `test_a_store_failure_is_not_an_exception`
   et `test_the_dialogue_state_still_holds_no_text`.
6. **Clés de store** : le terme en attente partage le store du dialogue ; préfixe `term:` distinct et même
   validation d'identifiants, sinon un visiteur pourrait lire l'état d'un autre.
7. **Heure de la nuit lue à l'import** : `beat_schedule` est construit une fois ; changer
   `DALILA_LEARNING_HOUR` demande un redémarrage du worker (à écrire dans le README).
8. **Tests SQL et `AFI_TESTS_FORBID_SKIPS=1`** : un shard sans PostgreSQL échouerait ; suivre exactement le
   patron `integration` + `skipif(not db_available())` déjà utilisé par `audit`.
9. **Détails d'audit** : `audit.check_event` refuse les clés `name`, `comment`, `note`, `message` ; n'écrire
   que `term`, `concept_iri`, `conversations`, `dates`, `reason`.
10. **Course annulation / promotion** : `promote` doit relire `blocked_terms` dans sa transaction, sinon une
    annulation concurrente est écrasée par une publication.
11. **Croissance des preuves** : purge par `typed_date` seulement ; un terme jamais résolu reste jusqu'à la
    rétention (90 jours). Pas de purge des `decisions` (piste d'audit).
12. **Porte d'évaluation vide** : si les jeux #18 changent et que le snapshot devient vide, la nuit doit
    déférer, pas publier ; `PROBE_MIN_ITEMS` et le refus de snapshot vide sont testés.
