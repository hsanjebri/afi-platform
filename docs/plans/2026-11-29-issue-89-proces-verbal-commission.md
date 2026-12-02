# Plan #89 — procès-verbal de commission à partir d'un enregistrement (Rassed)

- **Issue :** #89 · features · rassed · wave-3
- **Modules touchés :** `platform/modules/proc_drafts`, `platform/modules/proc_minutes`,
  `platform/app` (montage du routeur et table de permissions)
- **Élément de plan :** plan fusionné, « Could, if time allows » (bonus)
- **Date :** 2026-11-29

## Décisions de conception (à valider par l'utilisateur)

1. **Transcription locale = bloquant.** Aucun STT local n'existe (`registry.yaml:48-61` : cohere/azure,
   clearance `internal` ; `LOCAL_PROVIDERS={"ollama","fake"}` ; `OpenAICompatAdapter` n'a pas
   `transcribe`). Options :
   - A (recommandée) : adaptateur `local_whisper` (serveur faster-whisper/whisper.cpp, API
     `/v1/audio/transcriptions`), ajouté à `LOCAL_PROVIDERS`. Pour : reste local, simple. Contre :
     GPU/CPU à héberger.
   - B : Ollama (pas de STT natif aujourd'hui).
   - C : Azure/Cohere avec niveau abaissé — INTERDIT (règle confidentialité).
   - Tant que non décidé : la fonctionnalité accepte un **transcript texte** (fichier .txt/.vtt) ;
     l'audio reste refusé.
2. **Format Word :** `python-docx` par code (convention `proc_drafts/documents.py`), pas de `docxtpl`,
   sauf gabarit AFI fourni. À demander.
3. **« Avis rendu » :** pas d'étape `Step` correspondante. Seules les dates sont proposées comme
   `record_event` ; le contenu de l'avis reste dans le brouillon, en texte cité, jamais déduit.
   La séance elle-même n'est pas enregistrée par ce changement : aucun numéro de séance fiable n'est
   déduit du transcript ; l'enregistrement de séance reste un geste humain séparé.
4. **Nouveau module `proc_minutes`** (`SCHEMA = None`, aucun stockage ; le brouillon porte les
   propositions).

## Ordre d'atterrissage

U1 (`proc_drafts`) → U2 (`proc_minutes`) → U3 (API) → U4 (`voice`/`inference`, bloqué par la
décision 1) → U5 (écran, optionnel).

## U1 — `proc_drafts` : nouveau type `commission_minutes`

- Fichiers : `proc_drafts/contract.py` (`DraftKind`, `DRAFT_KINDS`, `EDITABLE_FIELDS`,
  `REQUIRED_FIELDS`, `KIND_READERS` confidentiel comme `dg_synthesis`), `documents.py` (rendu,
  bandeau « projet à valider », placeholders vides), `adapters/sql.py` (contrainte `ck_drafts_kind`),
  `migrations/proc_drafts_0009_commission_minutes.py` (calqué sur `_0008`).
- Contrat : ajout du littéral `"commission_minutes"` ; champs `session_body`, `held_on`, `lot_ids`,
  `statements[]` (texte cité + horodatage), `proposed_steps[]` ; `observations` seule formulation
  modifiable.
- Tests : `proc_drafts/tests/test_commission_minutes_draft.py` (`test_kind_registered`,
  `test_blank_placeholders_not_invented`, `test_banner_projet_a_valider`,
  `test_confidential_reader_only`) ; mise à jour de `test_store_sql.py` (contrainte et aller-retour).
- VALIDATE : `cd platform && python -m pytest modules/proc_drafts -x -q && lint-imports`.

## U2 — `proc_minutes` (nouveau)

- Fichiers : `platform/modules/proc_minutes/{__init__,contract.py,service.py,extract.py,tests/}` ;
  enregistrement dans l'import-linter.
- Contrat :
  - `class ProposedStep(BaseModel): lot_id: str; step: proc_contracts.Step; on: date;
    evidence_span: tuple[int,int]`
  - `def draft_minutes_from_transcript(lot_ids: list[str], transcript: str, session_body: str,
    held_on: date, *, created_by: str) -> Draft` — code pur, aucun LLM pour dates/avis.
  - `def confirm_proposed_step(draft_id: str, index: int, actor: str) -> RecordedEvent` — seul
    appelant de `record_event(confirmed=True, recorded_by=actor)`.
  - `def reject_proposed_step(draft_id, index, actor) -> Draft`.
- `extract.py` : analyseur déterministe de dates (FR : « le 12 mars 2026 », « 12/03/2026 », mois en
  lettres) + mots-clés d'étape (ouverture, évaluation, rapport, séance commission…). Dates avant
  `held_on` ou futures → rejetées (cf. `_check_phase_request`, `proc_contracts/service.py:273`).
  Ambigu → aucune proposition (la personne saisit).
- Le LLM (local seulement) peut reformuler la prose ; PII retirées avant tout appel ; si pas de
  modèle local, repli en texte brut sans IA.
- Tests (échantillon étiqueté « simulé ») : `test_extract_steps.py` (tuples `(lot_id, step, on)`
  exacts ; limites : date = `held_on` acceptée, `held_on` − 1 jour refusée, lendemain de aujourd'hui
  refusée, date invalide 31/02 refusée, deux dates concurrentes → pas de proposition),
  `test_nothing_recorded_before_confirmation.py` (`list_events` vide après brouillon ; après
  `confirm` un événement `confirmed=True` ; `validate_draft` n'enregistre rien),
  `test_reject_step.py`, `test_no_transcript_persisted.py` (aucun texte du transcript dans
  audit/log/DB hors brouillon), `test_pii_stripped_before_model.py`, `test_minutes_document.py`,
  `test_no_award_or_elimination.py` (aucune proposition d'attribution/élimination).
- VALIDATE : `cd platform && python -m pytest modules/proc_minutes -x -q && lint-imports`.

## U3 — API

- Fichiers : `modules/proc_minutes/adapters/http.py` (routes fines : POST brouillon depuis transcript,
  POST confirmer/rejeter une étape, GET document .docx), montage dans `app/api.py`, permissions dans
  `app/access.py`. (Le plan nommait `app/api/minutes.py` ; `app/api.py` est un module, un paquet
  `app/api/` ne peut pas coexister avec lui : le routeur vit dans l'adaptateur du module, comme tous
  les autres.)
- Tests : `platform/app/tests/test_api_minutes.py` (`test_draft_records_nothing`,
  `test_confirm_requires_actor`, `test_confirm_records_event`, `test_reject`,
  `test_audio_upload_refused_until_local_stt`).
- VALIDATE : `cd platform && python -m pytest app/tests/test_api_minutes.py -x -q && lint-imports`.

## U4 — `voice`/`inference` : transcription longue, locale (BLOQUÉ par la décision 1)

- Fichiers : `inference/adapters/local_whisper.py`, `inference/contract.py` (`LOCAL_PROVIDERS`),
  `inference/registry.yaml` (tâche `voice.transcribe_long`, niveau `confidential`, uniquement local,
  sans repli externe), `voice/contract.py` (`transcribe_recording(path, *, locale) ->
  TranscriptText`, découpage en tronçons < `max_utterance_s`, rien gardé sur disque).
- Tests : `inference/tests/test_local_transcribe.py`
  (`test_confidential_audio_refused_at_cohere_azure` — sans passer par le provider `fake`, qui est
  exempté `service.py:437-440` ; `test_local_adapter_is_local`),
  `voice/tests/test_long_recording_chunks.py` (limite : tronçon = 55 s accepté, 55,01 s découpé),
  `test_nothing_kept.py`. Aucun test sauté (`AFI_TESTS_FORBID_SKIPS=1`) : adaptateur testé via
  serveur HTTP factice.
- VALIDATE : `cd platform && python -m pytest modules/inference modules/voice -x -q && lint-imports`.

## U5 — Écran (optionnel, si temps)

`web/app/[locale]/rassed/minutes/page.tsx`, `web/components/rassed/minutes/*`,
`web/lib/minutes.ts`, textes `fr.json` ET `ar.json`, `web/tests/minutes.test.ts`. Chaque étape
proposée : Accepter / Rejeter, jamais d'acceptation en lot.

## Interdit par les règles d'or dans ce changement

- Un LLM qui produit dates, étapes ou avis ; avis déduit, attribution ou élimination proposées.
- `record_event` sans `confirmed=True` et acteur nommé ; `validate_draft` qui enregistre.
- Audio/transcript vers Cohere/Azure ou tout modèle externe ; abaisser le niveau de données ;
  noms/téléphones/CIN/RNE vers un modèle.
- Conserver audio ou transcript (disque, audit, logs) ; toucher `data/rassed/raw/` ; clé API dans le
  repo.
- Texte du transcript pris pour des instructions.

## Ce qui pourrait casser sans bruit

- Test vert via l'adaptateur `fake` (exempté du contrôle de localité) sans preuve de blocage des
  moteurs externes.
- `ck_drafts_kind` non migrée → échec en base seulement (SQL), pas en mémoire ; listes de types
  épinglées dans `test_service.py`.
- Import-linter : `proc_minutes` doit passer par `contract.py` de `proc_drafts` et `proc_contracts`.
- Fuite de texte du transcript dans les logs/audit ; dates ambiguës (JJ/MM vs MM/JJ) mal lues.
- Données d'échantillon sans étiquette « simulé » ; documentation/plan manquants ; chaînes
  `ar.json` oubliées.
- Question ouverte restante : lot(s) de la séance fournis par l'utilisateur, pas devinés depuis le
  texte.
