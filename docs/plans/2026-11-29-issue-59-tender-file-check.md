# Issue #59 : Rassed — Vérification du dossier d'appel d'offres (pièces et clauses manquantes)

**Date :** 2026-11-29
**Status :** ✅ Completed
**Branch :** `feat/issue-59-tender-file-check`
**Base commit :** `8fb80af` (main)
**Plan item :** R2-05 — Contrôle de dossier

---

## Contexte

L'issue #59 (lot R2-05 du plan) demande de signaler les pièces et clauses manquantes dans le
dossier d'un appel d'offres, en référence aux articles 29 et 30 du décret 2014-1039.

**Principe invariant (plan R2-05) :** un dossier incomplet est signalé, **jamais déclaré complet**
par le code. Seule une personne habilitée peut tirer cette conclusion.

---

## Architecture

### 1. Catalogue de règles (`rules_draft.yaml`)

Ajout de la clé `tender_file_requirements` :

```yaml
tender_file_requirements:
  pieces:    # art. 29 — pièces du dossier d'AO
    - id: cahier_des_charges
      label: {fr: "Cahier des charges et ses annexes", ar: "...", en: "..."}
      article: "29"
      applies: [ordinary, simplified, framework]
      status: to_confirm
    # 7 autres pièces (avis_appel_offres, reglement_consultation, modele_enveloppe,
    #                   projet_contrat, planning_execution, modeles_caution, pieces_techniques)
  clauses:   # art. 30 — clauses obligatoires des documents du marché
    - id: clause_validite_offres
      label: {fr: "Validité des offres (durée en jours)", ar: "...", en: "..."}
      article: "30"
      applies: [ordinary, simplified, framework]
      status: to_confirm
    # 6 autres clauses (clause_delai_execution, clause_criteres_evaluation, clause_penalites,
    #                    clause_garantie, clause_reception, clause_montant_source)
```

Toutes les règles sont `status: to_confirm` — elles seront activées après lecture du décret
consolidé et enregistrement de la confirmation (`rassed confirm-rule`), exactement comme les
autres règles légales du catalogue.

**8 pièces (art. 29) + 7 clauses (art. 30) = 15 items requis**, filtrés par `nature` du marché
(`ordinary` / `simplified` / `framework`).

### 2. Migration DB (`proc_contracts_0006`)

Nouvelle table `tender_document_checks` dans le schéma `proc_contracts` :

```sql
CREATE TABLE proc_contracts.tender_document_checks (
    id          SERIAL PRIMARY KEY,
    n           INTEGER NOT NULL,          -- numéro du marché
    item_id     TEXT NOT NULL,             -- ex. "cahier_des_charges"
    article     TEXT NOT NULL,             -- "29" ou "30"
    kind        TEXT NOT NULL,             -- "piece" ou "clause"
    present     BOOLEAN NOT NULL,
    note        TEXT,
    checked_by  TEXT NOT NULL,
    checked_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX ix_proc_contracts_tender_document_checks_n
    ON proc_contracts.tender_document_checks (n);
```

Append-only : chaque vérification ajoute une ligne. La dernière vérification par `item_id` fait
foi (last wins).

### 3. Contrat `proc_contracts` (nouveaux modèles)

```python
DocumentKind = Literal["piece", "clause"]

class DocumentCheck(BaseModel):
    n: int; item_id: str; article: str; kind: DocumentKind
    present: bool; note: str | None; checked_by: str; checked_at: datetime

class DocumentCheckChange(BaseModel):
    """Ce qu'une personne enregistre. confirmed=True obligatoire (BF18)."""
    n: int; item_id: str; article: str; kind: DocumentKind
    present: bool; checked_by: str; confirmed: bool = False; note: str | None

class DocumentCheckItem(BaseModel):
    """Un item du catalogue avec son statut de vérification."""
    item_id: str; article: str; kind: DocumentKind; label: str
    present: bool | None   # None = jamais vérifié

class TenderFileReport(BaseModel):
    """Rapport de vérification. N'a PAS de champ 'complete'."""
    n: int; nature: str | None
    items: list[DocumentCheckItem]
    missing: list[str]      # item_ids absents
    unchecked: list[str]    # item_ids jamais vérifiés

def record_document_check(change, *, session, actor_kind) -> DocumentCheck: ...
def tender_file_report(n, language="fr") -> TenderFileReport: ...
```

### 4. Service de vérification (`proc_contracts/service.py`)

- `_catalogue_items(nature, language)` — lit `tender_file_requirements` du catalogue YAML, filtre
  par `nature` et localise les labels.
- `record_document_check(change)` — valide `confirmed=True` (BF18) et l'existence du marché,
  appelle `repo.add_document_check()`.
- `tender_file_report(n, language)` — charge les items du catalogue, applique les checks
  enregistrés (last wins par `item_id`), construit `TenderFileReport`.

**Adaptateurs :**
- `JsonRepository` — `list_document_checks()` → `[]` ; `add_document_check()` → `ReadOnlyStore`
- `SqlRepository` — `list_document_checks(n=None)` / `add_document_check(check)`

### 5. Outil agent (`proc_assistant`)

**`tools.py` — `tender_file_check(tender, language) -> BriefingOutput`**

Textes multilingues (FR/AR/EN) pour les états :
- `ok` — toutes les pièces présentes
- `missing` — N pièces/clauses manquantes sur total
- `unchecked` — N non encore vérifiées sur total
- `empty` — aucune pièce dans le catalogue pour ce type
- `not_found` — marché introuvable

Chaque ligne : `{label} (art. {article}) : {état} [— note]`

Invariants respectés :
- Aucun nom de titulaire, montant ni estimation
- `FACT_BUDGET` lignes max
- Ne déclare jamais le dossier complet

**`briefing.py`**
- `TOPIC_QUESTIONS["tender_file"]` : FR/AR/EN
- `_ROUTE_DESCRIPTIONS["tender_file"]` : sans chiffre (contrainte du skeleton)
- `_tool_specs()["tender_file"]` : `tender_file_check`, `TenderFileInput`, `confidential`, `read`

**`contract.py`**
- `BriefingTopic` : `Literal[..., "tender_file"]` (10 topics)

**`proc_conversation/contract.py`**
- `BriefingTopicRef` : `Literal[..., "tender_file"]` (garde les deux Literals synchrones)

---

## Tests

### `proc_contracts/tests/test_document_checks.py` (18 tests)

- `TestCatalogueItems` — 9 tests : items ordinaire/simplifié, nature inconnue, labels FR/AR/EN,
  present=None, article 29/30, kind piece/clause
- `TestTenderFileReport` — 7 tests : all unchecked, item présent, item manquant, last-wins,
  marché inconnu, absence du champ `complete`, propagation de note
- `TestRecordDocumentCheck` — 2 tests : check confirmé stocké, check non confirmé rejeté (BF18),
  marché inconnu rejeté

### `proc_assistant/tests/test_tender_file_tool.py` (11 tests)

Toutes les branches de `tender_file_check` : all present, missing, unchecked, item line format,
art. reference, empty catalogue, tender not found, note in line, AR, EN, BriefingOutput type,
pas de titulaire/montant.

### Tests existants mis à jour

| Fichier | Changement |
|---|---|
| `test_spec.py` | `TOOL_OF_ROUTE += tender_file`, `len(TOPICS)==10`, `len(tools)==10` |
| `test_service.py` | `len(spec.routes) == 12` (10 topics + reminder_help + out_of_scope) |
| `test_memory.py` | `BriefingTopicRef` synchronisé via `proc_conversation/contract.py` |
| `test_migrations_all.py` | `proc_contracts` inventory + `tender_document_checks` |

**Total : 1366 tests passent, 7 ignorés (afi_data manquantes en CI).**

---

## Décisions de conception

### Checklist sans OCR dans cette issue
Le plan note que #59 est le consommateur prévu du module OCR (#55). Cette issue implémente la
checklist par enregistrement manuel : une personne coche chaque item. L'intégration OCR (lire un
PDF et détecter les pièces automatiquement) est un scope séparé.

### Catalogue `to_confirm`, jamais `active` automatiquement
Les articles 29/30 ne sont pas encore lus sur le décret consolidé. Comme toutes les règles
légales, elles restent `to_confirm` jusqu'à `rassed confirm-rule`. L'outil fonctionne même avec
des règles `to_confirm` : il présente les items et leurs états sans citer une version légale.

### `TenderFileReport` sans champ `complete`
Le champ est volontairement absent du modèle. Un futur développeur ne peut pas accidentellement
déclarer un dossier complet par code — il faudrait ajouter le champ explicitement.

### Append-only, last wins
Comme les locations et les plan links, les checks sont append-only. La correction d'une erreur
ajoute une nouvelle ligne sans supprimer l'ancienne.

---

## Fichiers modifiés

| Fichier | Rôle |
|---|---|
| `data/rassed/rules/rules_draft.yaml` | +`tender_file_requirements` (8 pièces + 7 clauses) |
| `platform/modules/proc_contracts/migrations/proc_contracts_0006_document_checks.py` | Nouvelle table |
| `platform/modules/proc_contracts/contract.py` | +DocumentCheck, DocumentCheckChange, DocumentCheckItem, TenderFileReport, +2 fonctions |
| `platform/modules/proc_contracts/service.py` | +Protocol méthodes, +_catalogue_items, +record_document_check, +tender_file_report |
| `platform/modules/proc_contracts/adapters/sql.py` | +tender_document_checks table, +list/add méthodes |
| `platform/modules/proc_contracts/adapters/json_files.py` | +list/add (ReadOnlyStore) |
| `platform/modules/proc_contracts/tests/test_document_checks.py` | 18 tests ✅ NOUVEAU |
| `platform/modules/proc_assistant/contract.py` | BriefingTopic + tender_file |
| `platform/modules/proc_assistant/tools.py` | +TenderFileInput, +tender_file_check |
| `platform/modules/proc_assistant/briefing.py` | +TOPIC_QUESTIONS, +ROUTE_DESCRIPTIONS, +_tool_specs |
| `platform/modules/proc_assistant/tests/test_tender_file_tool.py` | 11 tests ✅ NOUVEAU |
| `platform/modules/proc_assistant/tests/test_spec.py` | Mis à jour (10 topics) |
| `platform/modules/proc_assistant/tests/test_service.py` | Mis à jour (12 routes) |
| `platform/modules/proc_conversation/contract.py` | BriefingTopicRef + tender_file |
| `platform/kernel/tests/test_migrations_all.py` | +tender_document_checks dans inventaire |
