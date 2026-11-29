# Flux OpenAI-compatible sans texte = `invalid_response`

- **Issue:** #243
- **Status:** Draft
- **Kind / product:** bug · platform (labels : `bug`, `platform`)
- **Modules touchés :** `platform/modules/inference` uniquement
- **Plan item :** aucun (trouvé pendant la préparation de #16)
- **Base :** `main` à `7489566`
- **Date :** 2026-11-29

Le service considère le premier événement d'un flux comme un succès. Or
`OpenAICompatAdapter.chat_stream` (LunaRoute, Ollama, bientôt OpenAI) peut se terminer sans aucun
texte : flux « reasoning only », choix vide, aucun choix. L'appelant reçoit alors une réponse vide et
aucun modèle de repli n'est essayé. Comme le nouvel adaptateur Anthropic (règle E du plan #16), le
flux doit lever `invalid_response` avant de produire quoi que ce soit, pour que le modèle suivant
prenne le relais.

## Décisions

1. **Le correctif vit dans l'adaptateur**, pas dans le service. Dans
   `modules/inference/adapters/openai_compat.py:chat_stream`, un drapeau `has_text` passe à `True`
   là où un `text` truthy est yieldé (`:267`). Après `[DONE]` (`:274`), si `not has_text` : le
   `finally` ferme la réponse et l'adaptateur lève `ProviderError("invalid_response")` avant de
   yielder l'événement terminal, sans étendre `stream_deadline` (`:276`).
2. **Ne pas tester la présence de la clé `content`** : un delta `{"content": ""}`, un delta
   role-only et un chunk `choices: []` + usage sont normaux. Seul un texte truthy compte.
3. **Non-stream** : `chat()` (`:225-227`) traite `content == ""` comme `invalid_response`,
   symétriquement à `content: null` déjà invalide. Même règle de vérité que le flux : un texte d'un
   seul espace reste accepté.
4. Le service (`modules/inference/service.py:651`) propage déjà l'erreur de `next(source)`;
   `invalid_response` n'est pas dans `RETRYABLE` (`adapters/base.py:22`) donc la chaîne passe
   directement au modèle suivant. Aucune garde dans le service : elle ne remplacerait pas le
   contrôle de l'adaptateur.

## État actuel

Chemins relatifs à `platform/`.

- `modules/inference/adapters/openai_compat.py:260-280`: `chat_stream` boucle sur les événements
  SSE, yield chaque texte, et après `[DONE]` étend le deadline puis yield l'événement terminé. Un
  flux sans texte suit ce même chemin : l'événement `done` est yieldé, le service le prend pour un
  succès.
- `modules/inference/adapters/openai_compat.py:222-227`: `chat()` valide `content` comme `str` mais
  accepte `""`.
- `modules/inference/service.py:645-658`: `attempt()` appelle `next(source)`; un `StopIteration`
  devient déjà `invalid_response`, une `ProviderError` remonte telle quelle. `run_chain`
  (`resilience.py:104-124`) ne réessaie pas un kind hors `RETRYABLE` et passe au modèle suivant.
- `modules/inference/tests/test_openai_compat.py:233`: `test_stream_with_only_done_extends_once_at_the_end`
  fige le comportement fautif (événement `done` accepté et extension du deadline).
- `modules/inference/tests/test_guarantees.py:418-450` (section G8) contient le repli de flux
  bout en bout sur de vrais sockets ; `test_stream_over_http_with_fallback_before_first_chunk` sert
  de modèle.
- `modules/inference/contract.py` documente déjà que `stream()` lève `NoModelAvailable` avant le
  premier chunk : aucun changement de contrat public.

## Unités

### U0 — fichier de plan (docs)

Ce document.

- VALIDATE : `test -s docs/plans/2026-11-29-issue-243-flux-sans-texte.md`
- Commit : `docs: plan du flux sans texte (#243)`

### U1 — adaptateur `openai_compat` + tests adaptateur

- Fichiers : `modules/inference/adapters/openai_compat.py`,
  `modules/inference/tests/test_openai_compat.py`.
- Contrat : aucune nouvelle signature. `chat_stream(...) -> Iterator[StreamEvent]` lève
  `ProviderError(kind="invalid_response")` au premier `next` si le flux se termine sans texte;
  `chat(...) -> ChatReply` lève `ProviderError("invalid_response")` si `text == ""`.
- Test modifié : `test_stream_with_only_done_extends_once_at_the_end` attend
  `ProviderError invalid_response`, `response.closed`, `response.extensions == []`.
- Tests ajoutés (réutilisent `ScriptedResponse` / `ScriptedHttp` / `sse()` / `delta()`) :
  - `test_stream_without_any_text_is_invalid_response` paramétré sur quatre formes : aucun choix,
    reasoning only, `content` vide, role only. Asserts : kind, réponse fermée, aucun événement
    yieldé, `extensions == []`.
  - `test_stream_with_one_character_of_text_succeeds` (frontière).
  - `test_empty_content_delta_before_real_text_is_not_a_failure`.
  - `test_usage_only_chunk_after_text_is_not_a_failure`.
  - `test_empty_chat_reply_is_invalid_response` et `test_one_character_chat_reply_succeeds`.
- VALIDATE : `python -m pytest modules/inference/tests/test_openai_compat.py modules/inference/tests/test_stream.py -x -q`
- Commit : `inference: a stream or reply without text is invalid_response (#243)`

### U2 — tests de chaîne (repli bout en bout)

- Fichier : `modules/inference/tests/test_guarantees.py` (section G8), calqué sur
  `test_stream_over_http_with_fallback_before_first_chunk`.
- Tests :
  - `test_textless_stream_falls_back_to_the_next_model`, paramétré sur les quatre formes `Sse`.
    Asserts numériques : `"".join(c.text) == "hello world"`,
    `chunks[-1].usage.model == "ollama.chat"`, `fallback_used is True`, `luna.request_count() == 1`,
    lignes du meter `[("failed","lunaroute.chat","invalid_response"),("ok","ollama.chat",None)]`.
  - `test_empty_chat_reply_falls_back` (tâche `proc.gen`, mêmes asserts).
- VALIDATE : `python -m pytest modules/inference/tests/test_guarantees.py -x -q`
- Commit : `inference: the chain falls back on a textless stream (#243)`

### U3 — vérification globale

- VALIDATE : `python -m pytest modules/inference -x -q` puis `lint-imports` (aucun import nouveau,
  contrôle de non-régression).
- `AFI_TESTS_FORBID_SKIPS=1` : aucun skip ajouté.

## Règles / calculs introduits

Une seule règle : « texte truthy yieldé = succès ». Frontières testées : 0 caractère (échec) /
1 caractère (succès), flux et non-stream ; delta vide puis texte (succès) ; usage seul après du
texte (succès, usage conservé).

## Interdit par les règles d'or

- Aucun fait, seuil ou score produit par un LLM : le contrôle est du code déterministe sur le texte
  reçu.
- Pas de `min_length` sur `GenerateResult.text` ni de validation sur `StreamChunk.text` (le chunk
  `done` porte `text=""` par conception) : le contrat public ne change pas.
- Ne pas masquer l'échec en réutilisant l'usage facturé ; ne pas journaliser le contenu des prompts
  ou des réponses dans l'erreur (données confidentielles/personnelles) : message d'erreur générique.
- Aucune clé API, aucune donnée de `data/rassed/raw/`.

## Ce qui pourrait casser silencieusement

- Appelants qui supposaient un `GenerateResult.text` vide possible : ils verront désormais le repli
  au lieu du vide.
- Toute la chaîne textless : `NoModelAvailable` au lieu d'une réponse vide (comportement voulu).
- Compteur meter : les tokens facturés d'un flux textless ne sont plus comptés (ligne `failed` à 0,
  comme les autres échecs).
- Modèles « reasoning » dont le budget est consommé par la réflexion : passeront en repli ;
  surveiller le taux de repli.
- Branche #16 non fusionnée : son adaptateur Anthropic fige le même bug. À aligner dans #16 avec la
  même garde `has_text` ; cette branche n'est pas modifiée ici.
