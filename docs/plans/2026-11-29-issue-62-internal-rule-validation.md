# #62 — Dépôt juridique versionné et validation des règles internes (R2-10)

Plan écrit avant le code. Une règle interne n'est active qu'après la validation d'une personne autorisée ;
aucun modèle, worker, import ou rechargement YAML ne peut l'activer.

## Déjà livré par les issues fusionnées (à ne pas refaire)

| Besoin | Où il est déjà | Preuve |
| --- | --- | --- |
| Corpus par article et version | `proc_legal/contract.py` : `import_source`, `get_article`, `list_texts`, `search` | `platform/modules/proc_legal/service.py:85-88` (version courante), `get_article` exact |
| Garde-fous du corpus | `VersionConflict` (contenu, rang, champs, date prise) et `SourceRefused("effective_date_in_future")`, `actor` sur l'import | `platform/modules/proc_legal/service.py:140-160` |
| Règle légale active seulement après confirmation d'une personne | `RuleConfirmation` + `citations.py` | `platform/modules/proc_rules/citations.py:85-168`, `confirm.py:104-148` |
| `confirm_rule` refuse les règles internes | — | `platform/modules/proc_rules/confirm.py:112` (`not_a_legal_rule`) : #73 n'a rien donné aux règles internes |

## Ce qui manque, donc ce que cette issue construit

1. **Liens d'amendement** entre versions d'un texte (`amends`, `repeals`, `supersedes`), append-only, refusés si une
   version est inconnue, si les deux versions sont identiques ou si le lien crée un cycle.
2. **Notes internes** : référence, titre, hash du texte (le texte réel n'entre jamais dans le dépôt), date de
   réception par une personne. Une note est `awaiting` tant que la réception n'est pas enregistrée.
3. **Chemin de décision des règles internes** : journal append-only de décisions (`validate`, `deactivate`, `undo`)
   par `legal_admin` ou `director_general`, chacune avec l'empreinte exacte relue, son motif et son heure de commit.
   L'état d'une règle interne ne vient plus jamais du statut YAML ni d'un changement de libellé.
4. **Portes de calcul** : une règle interne inactive ne produit aucune valeur (`evaluation_target`, drapeau
   d'autorisation DG dans `proc_contracts` et dans l'importeur).
5. **Interface** : écran des règles internes, routes `/rules/internal*` et `/legal/notes`, `/legal/amendments/{id}`.

## Règles de conception

- Une règle garde son libellé (`legal` / `contractual` / `internal` / `recommendation`), sa source et sa version ;
  une règle interne cite l'identifiant de la note interne, jamais un article de décret.
- L'état d'une règle interne est le pli du journal : `validate` n'active que si le libellé épinglé et l'empreinte
  courante correspondent ; `deactivate` désactive ; `undo` restaure l'état d'avant la dernière décision qui a
  réellement pris effet. Une décision qui ne correspond plus à l'instantané courant (note plus récente, amendement,
  édition du catalogue, changement de libellé) est ignorée et lève le drapeau `review_needed` — jamais d'activation.
- Échec fermé : toute erreur de lecture du journal, de la note ou du corpus donne `inactive` + `review_needed`.
- L'heure d'activation est celle du commit (verrou consultatif par règle puis `clock_timestamp()` en SQL) ; une
  lecture à un instant passé ne change jamais après coup.
- L'audit suit le motif `confirmation_event` / `repair_confirmation_audit` : l'événement est construit et vérifié
  avant toute écriture ; si l'écriture d'audit échoue après l'ajout, la décision reste et `InternalDecisionNotAudited`
  le dit, une nouvelle décision identique répare l'entrée (journal append-only, donc pas de suppression).

## Unités (vagues ; une unité = un commit)

### V1 — U1 `proc_legal` : notes internes et liens d'amendement
- `notes.py` (modèles `InternalNote`, `AmendmentLink`, erreurs `NoteRefused`, `AmendmentRefused`, port + choix du
  magasin), `adapters/notes_memory.py`, `adapters/notes_sql.py`, `migrations/proc_legal_0003_notes.py`.
- `service.py` : `add_internal_note`, `receive_internal_note`, `get_internal_note`, `list_internal_notes`,
  `add_amendment_link`, `list_amendments`, `get_article_with_amendments`.
- Les notes n'entrent jamais dans l'index : `search`, `get_article`, `list_texts` inchangés.
- Tests : `test_amendments.py` (version inconnue, auto-lien, cycle, veille/veille au jour de la version amendante),
  `test_internal_notes.py` (awaiting vs received, pas de texte inventé), `test_notes_not_in_search.py`.

### V2 — U2 `proc_rules` : journal de décisions et empreinte
- `decisions.py` (modèle `RuleDecision` gelé, port, choix du magasin, repli pur), `decisions_memory.py`,
  `decisions_sql.py`, `fingerprint_internal.py`, `migrations/proc_rules_0003_decisions.py`.
- Empreinte : valeurs de la règle (statut inclus), libellé, note (id, réception, hash), liens d'amendement du texte
  de la note ; espaces superflus sans effet.
- Tests : `test_internal_fingerprint.py`, `test_decision_log_append_only.py`.

### V3 — U3 `proc_rules` : valider / désactiver / annuler, et l'état
- `internal.py` : `validate_internal_rule`, `deactivate_internal_rule`, `undo_internal_decision`,
  `InternalDecisionRefused` (codes stables), `InternalDecisionNotAudited`, audit + réparation.
- `citations.py:119-121` : une règle interne ne lit jamais le statut YAML (drapeau `yaml_status_ignored`).
- `CitationState` gagne `review_needed`, `decision`, `note`, `flags`.
- Tests : `test_internal_validation.py`, `test_internal_undo.py`, `test_internal_audit.py`,
  `test_internal_state_failclosed.py`, `test_internal_point_in_time.py`.

### V4 — U4 `proc_rules` : portes de calcul
- `evaluation_target` : inactif ⇒ `value=None`, `over_target=None`, statut `inactive` ; actif ⇒ date et seuil.
- Contrat : `internal_rule_active(rule_id, at=None)`, `internal_rule_days(rule_id, at=None)` (None si inactive).
- Tests : mise à jour `test_rules.py`, `test_citation_in_results.py` ; nouveau
  `test_internal_rule_value_from_validation_instant.py`.

### V5 — U5 `proc_contracts`, U6 `proc_importers` (parallèles)
- `proc_contracts/service.py:196` et `snapshot_as_of` : plus de 15 littéral, seuil et activité via le contrat
  `proc_rules` ; `dg_authorization_needed` vaut `None` tant que la règle est inactive ; un instantané passé lit
  l'état de la règle à cet instant. `guards/levels.py` reste un simple classement de champ.
- `proc_importers/adapters/tracking_xlsx.py:175` : même porte. `data/rassed/scripts/import_tracking.py:157` n'émet
  plus le drapeau (script hors modules, documenté ici pour le test structurel).

### V6 — U7 test structurel, U8 API
- `platform/tests/test_no_internal_literals.py` : aucun `15` de seuil d'évaluation hors `proc_rules`, avec
  auto-contrôle par mutation sur un fichier temporaire.
- `app/access.py` : `RULE_VALIDATORS` et les routes ; `test_access.py` (matrice littérale et toutes les routes).

### V7 — U9 SQL et concurrence, U10 écran
- `test_internal_store_sql.py` : PostgreSQL réel, deux validations concurrentes, ordre de commit, lecture passée
  stable ; fixtures SQL ajustées. Aucun skip sous `AFI_TESTS_FORBID_SKIPS=1`.
- Web : `web/app/[locale]/(rassed)/rassed/rules/page.tsx`, `components/rassed/internal-rule-panel.tsx`,
  `lib/internal-rules.ts`, `lib/rule-facts.ts` (valeur nulle), textes fr + ar, tests `internal-rules.test.ts` et
  `rule-facts.test.ts`.

## Interdits rappelés
- Aucun texte réel de décret ou de note ; les tests utilisent un texte inventé et étiqueté.
- Aucune valeur produite par un modèle ; le 15 vient du catalogue, lu par le code.
- Aucune réécriture du passé, aucune notification ni attribution déclenchée par une activation.

## Écarts constatés à l'exécution
- **Retour arrière d'audit** : le journal est en ajout seul ; si l'audit échoue, une ligne `deactivate` compensatoire
  est ajoutée (la règle reste inactive) et `InternalDecisionNotAudited` est levée ; `repair_decision_audit` complète la piste.
- **Instantané passé** (`snapshot_as_of`) : l'instant lu est la fin du jour demandé (`_instant_for`), jamais « maintenant » ;
  le seuil est lu une fois par lot de lignes, pas par ligne.
- **API** : les noms sont `INTERNAL_RULE_DECIDERS` (équivalent de `RULE_VALIDATORS`) et `LEGAL_RECORDERS` (notes et
  amendements : administrateur juridique seul). Un compte de test nommé « Test User » est refusé comme identité machine :
  les tests API créent une personne au nom réel.
- **Écran** : la page est `rassed/rules/` avec `decide-form.tsx` et `actions.ts` à côté (motif des écrans voisins) au lieu de
  `components/rassed/internal-rule-panel.tsx`. Les refus ne portent que le statut HTTP, le texte vient des messages fr/ar.
  `RULE_FACTS.evaluation` vaut `null` et `SHOWN_FACTS` masque ce fait sur l'accueil et la connexion.
- **Test SQL** : `test_internal_store_sql.py` couvre huit ajouts concurrents (ordre de commit strict), lecture à un instant
  passé, triggers et « non migré » ; les deux validations concurrentes passent par ce même chemin d'ajout.
- **kata** : le démon est inutilisable (version incompatible) ; aucune fiche n'a pu être créée ni fermée.
- Risques restants : fenêtre de microsecondes entre l'horodatage SQL et le commit, drapeaux dérivés déjà persistés non
  réécrits avant une nouvelle dérivation, une lecture de base par appel de `citation_state` pour une règle non pinée.
- **Jeu d'évaluation committé** (`eval/rassed/calculation/rules.yaml`, `app/evaluation/models.py`) : les cas `calc.eval15.01/02`
  attendaient une cible au 16/04 pour une règle inactive (le trou que ce ticket ferme). Ils attendent maintenant
  `value: null` ; la signature de `evaluation_target` accepte un résultat nul et son test de refus est remplacé.
