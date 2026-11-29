# Dalila : indexer la base de connaissances du dump, expurgée et relue

- **Issue :** #177 (wave 3, labels `features`, `dalila`)
- **Planificateur :** Opus, 2026-11-28
- **Modules touchés :** `platform/modules/dalila_data`, `platform/modules/dalila_semantic`,
  `platform/kernel/tests/test_migrations_all.py` (inventaire des relations), `platform/app/tests/`
  (`test_dalila_semantic_traces.py`, exécuté tel quel)
- **Base :** `origin/main` à `2add9fe`

## Contexte

Le dump de l'AFI contient la table de connaissances de l'ancien chatbot (`chatbot_connaissances`, typée en
`dalila_data.chatbot_knowledge`). `dalila_data` la déclare `personal` et ne l'expose pas ; #29 ne cherche donc que dans
la collection `dalila_sources` alimentée par AFI.

#177 demande de rendre cette base cherchable par le module sémantique, une fois sûre. Deux dangers : des lignes peuvent
porter un nom ou un téléphone, et l'ancien chatbot répondait à des visiteurs, donc la sortie doit rester locale.

## Décisions (non rouvertes pendant l'implémentation)

1. **Le code arrive fermé par défaut.** Aucune ligne n'atteint la recherche sans relecture humaine. La relecture est
   enregistrée dans un fichier versionné de couples `(id, content_sha256)`
   (`platform/modules/dalila_data/knowledge_review.json`), sans jamais le texte. Le fichier part avec **zéro ligne** :
   ce changement n'indexe donc rien sur le vrai dump.
   *Pourquoi :* `guards` attrape les noms précédés d'un titre (`M. Karim`, `السيد كريم`) et les noms connus, mais pas un
   nom nu inconnu (`Karim Ben Ali` seul, ou une partie d'un nom arabe après « السيد »). Le code seul ne peut pas
   promettre « aucune donnée personnelle » ; seule une relecture ligne à ligne le peut, et elle se prouve.
   *Alternative rejetée :* un drapeau `DALILA_KNOWLEDGE_CONFIRMED=true`. Moins cher, mais il ne montre pas quelle ligne
   a été vérifiée et un import ultérieur passerait sans relecture.
2. **La table brute reste `personal`.** `TABLE_LEVELS["chatbot_knowledge"]` et `EXPOSED_TABLES` ne changent pas. Seule
   la projection expurgée et relue est `confidential` (`KNOWLEDGE_LEVEL`).
3. **Deux couches d'expurgation.** `dalila_data` expurge avec `guards.redact_personal_data` et, comme noms connus, les
   valeurs `lot_holders.promoter` du dump (elles ne sortent jamais du module). `dalila_semantic` refait une passe
   `textprep.prepare_payload` sur le texte exact qu'il indexe, comme `sync.py` le fait déjà.
4. **Synchronisation et état séparés.** Une fonction `sync_knowledge()`, ses ports propres, sa table d'état
   `dalila_semantic.knowledge_index` et sa clé de verrou. Les ports et les faux du sync des concepts ne changent pas.
5. **`KnowledgePassage` porte `level`**, pour qu'un futur rédacteur de réponse (#30) route un extrait confidentiel vers
   un modèle local seulement.
6. **Doublon :** #171 couvre le même périmètre ; le fermer comme doublon de #177 est une action de suivi, hors code.
7. **Clôture de #177 :** le code peut être fusionné seul. Le « done when » (de vraies réponses citées) demande la
   décision de l'AFI, enregistrée dans `knowledge_review.json` (bloc `ruling` + lignes). Tant qu'elle manque, l'issue
   reste ouverte avec `needs-review`.

## Ce que ce changement ne fait pas

- Ne change pas `TABLE_LEVELS["chatbot_knowledge"]`, n'ajoute pas la table à `EXPOSED_TABLES` et ne modifie pas les
  tests qui le vérifient.
- Ne lit, ne renvoie, n'indexe et ne cite jamais `source_log_id`, `created_by`, `nb_utilisations`, et ne joint jamais
  `chatbot_logs` (`source_log_id` pointe vers des conversations de visiteurs).
- N'indexe à aucun niveau autre que `confidential`. Aucun modèle n'est appelé, sauf `retrieval.embed` (local).
- Ne versionne aucun texte de ligne : ni dans le fichier de relecture, ni dans les fixtures, ni dans les journaux, ni
  dans ce plan. Les tests utilisent `synthetic.SENTINEL` et des chaînes inventées.
- Ne journalise et ne met dans une exception aucun texte de ligne : seulement des codes de raison et des comptages.
- N'ajoute aucune clé, ne touche pas `data/rassed/raw/` ni `data/dalila/`, ne change ni l'API ni l'interface web.

## Unités

### Unité 1 : l'export expurgé et relu (`dalila_data`)

- `knowledge.py` : logique pure (sans moteur) — expurgation d'une ligne, empreinte, porte de relecture, export.
- `knowledge_review.py` + `knowledge_review.json` : chargement Pydantic (`extra="forbid"`) du fichier versionné ;
  `{"ruling": null, "rows": []}` au départ ; deux fois le même id → `ValueError`.
- `adapters/knowledge.py` : SQL seulement (`chatbot_knowledge` sans les colonnes de lien, `lot_holders.promoter`,
  dernier `import_runs.run_id`), même refus « schema dalila_data is not migrated » que `imported.py`.
- `contract.py` : `KNOWLEDGE_LEVEL`, `KNOWLEDGE_REDACTION_SCHEME`, `KnowledgeHold`, `KnowledgeEntry`,
  `KnowledgeExport`, `list_knowledge_redacted()`.
- `service.py` : câblage adaptateur + fichier de relecture + expurgateur `guards`.
- `__main__.py` : sous-commande `knowledge-pending [--json]`, sortie confidentielle, texte expurgé seulement.
- `synthetic.py` : une seconde ligne `chatbot_connaissances` inactive.

Règles, chacune dans le code et testée :

- R1 `actif` faux → retenue `inactive`, avant toute expurgation.
- R2 expurgation de `question`, `reponse`, `mots_cles` avec les mêmes noms connus.
- R3 exception de `guards` (texte au-delà de `MAX_TEXT_CHARS`, budget de valeurs connu épuisé) → retenue `refused`,
  les autres lignes continuent. Fermé.
- R4 question ou réponse vide après expurgation (y compris réduite à des marqueurs `[PHONE]`, `[NAME]`…) → `refused` ; `mots_cles` vide ou réduit à des marqueurs → `None`.
- R5 id absent de la liste relue → `pending_review` ; empreinte différente → `changed_since_review` ; empreinte
  identique et `ruling` présent → exportée.
- R6 l'empreinte couvre le schéma d'expurgation : changer l'expurgateur ou les noms connus change l'empreinte.

### Unité 2 : synchronisation et recherche (`dalila_semantic`)

- `KnowledgePassage.level`, `KnowledgeSyncReport`, `sync_knowledge()`, `DUMP_KNOWLEDGE_COLLECTION`,
  `KNOWLEDGE_COLLECTIONS = (dalila_sources.COLLECTION, "dalila_knowledge")`, `KNOWLEDGE_DOCUMENT_PREFIX`.
- `knowledge_sync.py` : construit les documents (`id=knowledge/<id>`, `level="confidential"` codé en dur), indexe,
  retire les ids sortis de l'export, écrit l'état en dernier. Version = sha256 de `[import_run_id, entrées triées]`.
- `ports.py` : `KnowledgeSyncPorts`.
- `adapters/sql.py` : `SqlStateStore(engine=None, *, table=concept_index, lock_key=SYNC_LOCK_KEY)`, table
  `knowledge_index` (la colonne `concepts` y compte les entrées), `KNOWLEDGE_LOCK_KEY`.
- migration `dalila_semantic_0002_knowledge_index.py` ; `kernel/tests/test_migrations_all.py` gagne la relation.
- `__main__.py` : `sync-knowledge [--force] [--json]`, résumés français avec comptages seulement.
- `knowledge.py` : la recherche passe les deux collections dans l'ordre et la passage porte son niveau.

Règles : export sans `import_run_id` → `not_imported` (rien supprimé) ; même version sans `force` → `up_to_date` ;
ids sortis de l'export supprimés ; échec d'expurgation → `failed/redaction_failed` avant tout index ; état écrit en
dernier ; exception de l'export → `failed/source_unavailable` sans index ni suppression.

## Tests

`dalila_data/tests/` : `knowledge_helpers.py` puis un fichier par comportement — `test_knowledge_active.py`,
`test_knowledge_redaction.py` (un test par genre de donnée personnelle, appliqué à chacun des trois champs),
`test_knowledge_refusal.py` (dont les bornes `MAX_TEXT_CHARS` et `MAX_TEXT_CHARS+1`, et l'absence de texte dans les
journaux), `test_knowledge_review_gate.py` (dont empreinte déterministe et fichier versionné sans texte),
`test_knowledge_adapter.py` (Postgres, jeu synthétique : colonnes de lien jamais lues, nom de promoteur connu expurgé,
schéma non migré). `test_build.py` passe `chatbot_knowledge` à 2 lignes ; `test_cli.py` vérifie que
`knowledge-pending` n'imprime pas un téléphone brut.

`dalila_semantic/tests/` : `test_knowledge_sync.py` (niveaux, citation exacte, double expurgation, retrait, version,
pannes, verrou, journaux), `test_knowledge.py` (ordre des deux collections, niveau porté par le passage),
`test_state_store.py` (état et verrou de connaissances isolés), `test_cli.py` (codes de sortie), `test_contract.py`
(constantes et modèles).

## Risques

- **Noms nus.** `guards` ne voit pas un nom nu inconnu. Seule la porte de relecture l'arrête :
  `test_unknown_bare_name_is_not_exported_without_review` reste strict.
- **Budget des noms connus.** Si `lot_holders.promoter` dépasse `guards.MAX_KNOWN_VALUES` ou
  `MAX_KNOWN_VALUE_CHARS`, chaque ligne est `refused` et l'index reste vide sans erreur : surveiller `held["refused"]`.
- **Un réimport invalide les relectures** (promoteurs ou texte changés → empreintes changées → lignes
  `changed_since_review`, retirées à la synchronisation suivante). Comportement correct mais surprenant : écrit dans
  le README.
- **Le retrait dépend de la ligne d'état.** Après une remise à zéro de `knowledge_index`, relancer avec `--force`.
- **`KnowledgePassage.level` est indicatif.** Un rédacteur (#30) qui l'ignore enverrait du confidentiel à un modèle
  externe : à noter dans le plan de #30.
- **Exposition au visiteur.** Le niveau contrôle le routage des modèles, pas qui peut lire le passage. L'ancien
  chatbot montrait déjà ces réponses aux visiteurs ; la décision de l'AFI doit le dire explicitement.

## Vérification

```
cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest modules/dalila_data modules/dalila_semantic \
  modules/retrieval modules/guards app/tests -q && lint-imports
```
