# Plan — issue #16 : adaptateurs de secours Anthropic et OpenAI, éteints dans le registre

- **Issue :** #16 (`foundations`, `platform`, wave 3) — S2-06 · phase 2
- **Module propriétaire :** `platform/modules/inference/` (aucun autre module ne fait de transport fournisseur)
- **Base constatée :** `e432699` ; `#5` est fusionnée (`9bb2dbe`, `c1e072a`), le registre livré n'a **aucune** ligne
  `anthropic`/`openai` et `DEFAULT_ADAPTER_PROVIDERS` ne nomme aucun des deux.
- **Date :** 2026-11-29
- **État visé :** adaptateurs écrits et testés ; lignes de registre présentes mais `enabled: false`, référencées par
  aucune tâche ; basculer une tâche vers l'un des deux fournisseurs ne demande **aucun changement de code**.

## Périmètre et décision de lecture

« Les cinq appels fournisseur » = les cinq méthodes hors `close` des deux ports :
`chat`, `chat_stream`, `embed` (`Adapter`, `adapters/base.py:134-141`) et `transcribe`, `speak`
(`SpeechAdapter`, `base.py:175-181`). Conséquences, imposées par les API réelles :

| Fournisseur | `chat` | `chat_stream` | `embed` | `transcribe` | `speak` |
|---|---|---|---|---|---|
| `openai` | oui (`/chat/completions`) | oui | oui (`/embeddings`) | oui (`/audio/transcriptions`) | oui (`/audio/speech`) |
| `anthropic` | oui (`/v1/messages`) | oui | **non** : refus explicite `unsupported`, jamais de vecteurs inventés | non | non |

Anthropic n'a ni embeddings ni audio. Son adaptateur n'implémente pas `SpeechAdapter` ; `embed` existe seulement
parce que `Adapter` l'exige et lève `ProviderError("unsupported")`. Le registre refuse au chargement toute opération
qu'un fournisseur ne sait pas servir (U5), donc aucun appel `embed`/`transcribe`/`speak` ne peut être routé vers
Anthropic, même par une erreur d'édition YAML.

Hors périmètre : choix des noms de modèles et des prix (marqués `to_confirm`, à confirmer par le détenteur de la clé),
ensembles d'évaluation (suivis sous `ops`), tout écran, toute route HTTP, tout appel réel.

## Ordre d'atterrissage

**U0 → U1 → U2 → (U3 ∥ U4) → U5 → U6 → U7.** U3 et U4 sont indépendants après U2 mais atterrissent l'un après
l'autre pour garder un commit par unité. U5 dépend des classes d'adaptateurs (sinon une ligne activée charge puis
échoue en `not_configured`). U6 dépend de U1, U3, U4, U5. U7 dépend de U6.

---

## U0 — plan (documentation seule)

- **Fichiers :** `docs/plans/2026-11-29-issue-16-adaptateurs-secours-anthropic-openai.md` (ce plan, en français).
- **Contrat typé :** aucun.
- **Tests :** aucun.
- **VALIDATE :** `test -f docs/plans/2026-11-29-issue-16-adaptateurs-secours-anthropic-openai.md && grep -q "U7" docs/plans/2026-11-29-issue-16-adaptateurs-secours-anthropic-openai.md`

---

## U1 — `kernel/config.py` : réglages des deux fournisseurs

- **Fichiers :** `platform/kernel/config.py`, `.env.example`.
- **Contrat typé ajouté à `InferenceSettings` :**
  ```python
  anthropic_base_url: str | None = Field(None, validation_alias=AliasChoices("ANTHROPIC_BASE_URL", "anthropic_base_url"))
  anthropic_api_key: SecretStr | None = Field(None, validation_alias=AliasChoices("ANTHROPIC_API_KEY", "anthropic_api_key"))
  openai_base_url: str | None = Field(None, validation_alias=AliasChoices("OPENAI_BASE_URL", "openai_base_url"))
  openai_api_key: SecretStr | None = Field(None, validation_alias=AliasChoices("OPENAI_API_KEY", "openai_api_key"))
  ```
  Ajouter les quatre champs à `_empty_as_none` (`config.py:127-129`) et les deux URL à `_plain_http_url`
  (`config.py:134-155`). Ne **pas** promettre `INFERENCE_ANTHROPIC_*` : avec `validation_alias`, `env_prefix` ne
  s'applique pas (vérifié : `INFERENCE_X_URL` reste ignoré). Noms retenus : `ANTHROPIC_BASE_URL`,
  `ANTHROPIC_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_API_KEY`, cohérents avec `LUNAROUTE_*`.
- **`.env.example:80-82` :** ajouter quatre lignes vides, aucune valeur, aucun exemple de clé :
  `ANTHROPIC_API_KEY=`, `ANTHROPIC_BASE_URL=`, `OPENAI_API_KEY=`, `OPENAI_BASE_URL=`.
- **Tests (`modules/inference/tests/test_settings.py`) :**
  - étendre `ENV_NAMES` aux quatre noms ;
  - étendre `test_empty_values_count_as_absent` : les quatre champs valent `None` ; le jeu attendu lu dans
    `.env.example` contient exactement les noms ajoutés ;
  - `test_anthropic_and_openai_keys_are_secret_and_absent_from_repr_and_dump` (paramétré sur les deux clés) ;
  - étendre `test_base_url_rejects_userinfo_query_fragment_and_other_schemes` aux deux URL ajoutées (mêmes bornes :
    `user:pw@`, `user@`, `?`, `#`, `ftp://`, `file://`, sans schéma, `https://`, port non numérique) ;
  - `test_anthropic_and_openai_base_urls_are_accepted` ;
  - `test_unprefixed_anthropic_and_openai_aliases` (`ANTHROPIC_BASE_URL`, `OPENAI_API_KEY`) et vérification que le
    nom préfixé `INFERENCE_*` est bien ignoré, pour que la documentation ne mente pas.
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_settings.py -x -q`

---

## U2 — taxonomie d'erreur partagée et cadre SSE/HTTP (`adapters/`)

- **Fichiers :** `platform/modules/inference/adapters/base.py`, `adapters/http_wire.py` (nouveau),
  `adapters/openai_compat.py`.
- **Contrat typé :**
  - `base.py` : `ErrorKind` gagne `"unsupported"` ; `RETRYABLE` reste inchangé (donc `unsupported` non repris).
  - `adapters/http_wire.py` (pur, sans I/O) :
    ```python
    MAX_BODY_BYTES: int = 4_194_304
    MAX_EVENT_BYTES: int = 1_048_576
    def status_error(status: int) -> ProviderError: ...        # 401/403 auth, 408 timeout, 429 rate_limited,
                                                               # 5xx server (529 inclus), sinon client
    def token_count(usage: object, field: str) -> int: ...      # absent = 0, présent = entier >= 0 sinon invalid_response
    def sse_data(response: HttpResponse, status: int) -> Iterator[str]: ...  # même cadrage que l'existant
    ```
  - `openai_compat.py` : supprime ses copies privées `_status_error`, `_token_count`, `_sse_data`, `MAX_*` et importe
    `http_wire`. Aucun changement de comportement ; les appels internes gardent leurs noms locaux si utile.
- **Tests :** `test_provider_error.py` ajoute `test_unsupported_is_not_retryable` ; `test_contract.py` étend
  `test_new_error_kinds_are_not_retryable` avec `"unsupported"` ; `test_openai_compat.py` reste vert sans modification
  (preuve que le déplacement ne change pas le fil).
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_provider_error.py modules/inference/tests/test_contract.py modules/inference/tests/test_openai_compat.py -x -q && lint-imports`

---

## U3 — `adapters/anthropic.py` : chat et flux natifs

- **Fichiers :** `platform/modules/inference/adapters/anthropic.py` (nouveau),
  `modules/inference/tests/test_anthropic.py` (nouveau).
- **Contrat typé :**
  ```python
  class AnthropicAdapter:
      def __init__(self, provider: str, base_url: str | None, http: HttpClient,
                   api_key: SecretStr | str | None, *, require_key: bool) -> None: ...
      def chat(self, call: ChatCall, budget: Budget) -> ChatReply: ...
      def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]: ...
      def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply: ...   # lève unsupported, aucun I/O
      def close(self) -> None: ...
  ```
  Câblage, documenté en tête de fichier comme **hypothèse à confirmer** par le détenteur de la clé :
  - `POST {base_url}/v1/messages`, `base_url` = origine seule (pas de `/v1`), barre finale normalisée ;
  - en-têtes : `Content-Type: application/json`, `Accept` JSON ou `text/event-stream`, `X-AFI-Priority`,
    `x-api-key: <clé>` et `anthropic-version: 2023-06-01` ; **jamais** `Authorization` ;
  - corps : `model`, `max_tokens` (toujours), `temperature`, `stream`, messages non-système ; les messages `system`
    sont retirés de `messages` et joints en un `system` de premier niveau par `"\n\n"` (omis s'il n'y en a aucun) ;
  - `request_options` fusionnées sans écraser `model`, `messages`, `system`, `max_tokens`, `temperature`, `stream` ;
  - `top_logprobs` non nul → refus `unsupported` **avant** tout I/O (Anthropic n'a pas de logprobs) ;
  - réponse : concaténation des blocs `content[i]` de `type == "text"` ; tout bloc non-texte (`tool_use`, type inconnu),
    bloc sans `text` chaîne, ou `content` vide → `invalid_response`. `usage.input_tokens`/`output_tokens` mappés ;
    le `model` revendiqué par la réponse est ignoré ;
  - flux : événements `content_block_delta` (`delta.type == "text_delta"`, `delta.text`), `message_delta` (usage de
    sortie), `message_stop` (fin) ; `message_start` peut porter l'usage d'entrée ; un flux sans `message_stop` est
    `invalid_response` ; `event: error` mappé par `error.type` (`overloaded_error`/`api_error` → `server`,
    `rate_limit_error` → `rate_limited`, `authentication_error` → `auth`, `invalid_request_error` → `client`) ;
  - échéance : `response.extend_deadline(stream_deadline)` **exactement une fois, juste avant le premier événement
    texte** ; si aucun texte n'arrive, extension unique à la fin, comme `openai_compat.py:298-306` (G8) ;
  - `embed` : refus `unsupported`, zéro appel HTTP, jamais de vecteur factice ;
  - `__repr__` = `AnthropicAdapter(provider='anthropic')` ; ni URL ni clé ; erreurs et logs sans clé, corps ni prompt.
- **Tests (`test_anthropic.py`, helpers `ScriptedResponse`/`ScriptedHttp`/`budget`/`chat_call` recopiés de
  `test_openai_compat.py:24-76`) :**
  - `test_chat_sends_exact_path_headers_and_body` : `.../v1/messages`, `x-api-key`, `anthropic-version`, pas
    d'`Authorization`, `stream: False`, `max_tokens` ;
  - `test_system_messages_are_hoisted_and_joined` ; `test_no_system_key_when_no_system_message` ;
  - `test_request_options_never_override_reserved_fields` ;
  - `test_top_logprobs_is_refused_before_any_io` ;
  - `test_reply_parses_text_blocks_and_usage` ; `test_reply_ignores_claimed_model_name` ;
  - `test_reply_without_text_is_invalid_response` (paramétré : `content: []`, `tool_use`, bloc sans `text`, texte non
    chaîne, `content` non liste) ;
  - `test_usage_counts_boundaries` (absent → 0 ; `0` accepté ; `-1`, `True`, `"3"` → `invalid_response`) ;
  - `test_stream_text_deltas_usage_and_stop` ; `test_stream_without_message_stop_is_invalid_response` ;
  - `test_stream_extends_deadline_only_after_first_text_event` (journal d'événements comme
    `test_openai_compat.py:204-221`) ; `test_stream_stuck_before_text_never_extends` ;
  - `test_stream_closes_the_response_when_abandoned` ;
  - `test_stream_error_event_maps_kind` (paramétré sur les quatre types) ;
  - `test_status_boundaries` : `(299, ok)`, `(300, client)`, `(399, client)`, `(400, client)`, `(401, auth)`,
    `(403, auth)`, `(408, timeout)`, `(429, rate_limited)`, `(499, client)`, `(500, server)`, `(503, server)`,
    `(529, server)`, `(599, server)`, `(600, client)` ; réponse fermée à chaque échec ;
  - `test_unconfigured_never_calls_http` (URL `None`/vide, clé `None`/blanche) ;
  - `test_embed_refuses_without_http_call_and_never_invents_vectors` (`kind == "unsupported"`, non retryable) ;
  - `test_require_local_is_passed_through` (chat et flux, valeurs `True`/`False`) ;
  - `test_error_text_repr_and_logs_never_contain_key_body_or_prompt` (mêmes marqueurs que
    `test_openai_compat.py:336-360`) ;
  - `test_base_url_trailing_slash_is_normalised`.
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_anthropic.py modules/inference/tests/test_openai_compat.py -x -q`

---

## U4 — `adapters/openai.py` : les cinq appels OpenAI

- **Fichiers :** `platform/modules/inference/adapters/openai.py` (nouveau),
  `modules/inference/tests/test_openai.py` (nouveau), `modules/inference/tests/test_speech_service.py` (un test).
- **Contrat typé :**
  ```python
  class OpenAIAdapter:
      def __init__(self, base_url: str | None, http: HttpClient,
                   api_key: SecretStr | str | None = None, *, require_key: bool = True) -> None: ...
      def chat(self, call: ChatCall, budget: Budget) -> ChatReply: ...                 # délègue à OpenAICompatAdapter
      def chat_stream(self, call: ChatCall, budget: Budget, *, stream_deadline: float) -> Iterator[StreamEvent]: ...
      def embed(self, call: EmbedCall, budget: Budget) -> EmbedReply: ...               # délègue
      def check_speak(self, language: str, voice: str | None) -> None: ...
      def transcribe(self, call: TranscribeCall, budget: Budget) -> TranscribeReply: ...
      def speak(self, call: SpeakCall, budget: Budget) -> SpeakReply: ...
      def close(self) -> None: ...
  ```
  - chat/flux/embed : composition d'un `OpenAICompatAdapter("openai", base_url, http, api_key, require_key=...)`
    (la forme OpenAI est celle de `openai_compat.py`) ; aucun second protocole ;
  - `transcribe` : `POST {base}/audio/transcriptions`, `multipart/form-data` avec une partie fichier
    `name="file"`, `filename` déduit du `mime_type` (`audio/wav`→`audio.wav`, `audio/mpeg`→`audio.mp3`,
    `audio/webm`, `audio/ogg`, `audio/mp4`→`audio.m4a`, sinon `audio.bin`) et `Content-Type` = `mime_type`, plus le
    champ `model` ; `language` n'est envoyé que s'il correspond à `^[a-z]{2}$` (sinon omis, le fournisseur détecte) ;
    réponse JSON `{"text": str, "language"?: str}` ; texte non chaîne → `invalid_response` ; audio vide → `client`
    avant I/O ;
  - `speak` : `POST {base}/audio/speech`, JSON `{"model", "input", "voice", "response_format": "wav"}` ; texte de
    1 à **4096** caractères (4096 accepté, 4097 refusé avant I/O) ; voix dans `OPENAI_VOICES` (liste documentée,
    `to_confirm`) sinon `client` avant I/O ; réponse non vide → `SpeakReply(audio=..., mime_type="audio/wav")`,
    `cost_tnd=None` ; toute réponse vide ou non 2xx échoue ;
  - en-têtes communs : `Authorization: Bearer <clé>` (jamais ailleurs), `X-AFI-Priority`, `Accept`,
    `Content-Type` ; `require_local` passé à **chaque** `http.post` ; aucune écriture multipart ne peut contenir CR/LF
    (nom de fichier, mime, champs) — refus `client` ;
  - statuts : `status_error` de U2 partout ;
  - `__repr__` = `OpenAIAdapter()` ; ni URL ni clé.
- **Tests (`test_openai.py`) :**
  - `test_chat_stream_and_embed_delegate_with_openai_paths_and_bearer` ;
  - `test_transcribe_sends_multipart_file_and_model` (corps décodé : partie `file`, filename, `Content-Type` audio,
    `name="model"`) ;
  - `test_transcribe_language_boundary` (paramétré `"fr"` envoyé, `"fr-FR"`/`"ar-TN"`/`None` omis) ;
  - `test_transcribe_empty_audio_refused_before_io` ;
  - `test_transcribe_rejects_malformed_reply` (paramétré corps vides/non-JSON/`text` non chaîne) ;
  - `test_speak_sends_json_and_returns_wav` ;
  - `test_speak_text_length_boundary` (4095, 4096 acceptés ; 4097 refusé) ;
  - `test_speak_refuses_unknown_voice_and_none_before_io` ;
  - `test_status_boundaries_on_speech_endpoints` (mêmes bornes que U3, dont 529) ;
  - `test_unconfigured_never_calls_http` (URL/clé absentes ou blanches) ;
  - `test_require_local_is_passed_to_all_five_calls` ;
  - `test_multipart_refuses_crlf_in_mime` ;
  - `test_key_never_in_repr_errors_or_logs` (caplog, marqueurs corps/prompt) ;
  - `test_speech_service.py::test_openai_transcribe_and_speak_through_the_service_contract` (harnais `Speech`
    existant, `adapters={"openai": OpenAIAdapter(...)}`, serveur HTTP factice, audio factice).
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_openai.py modules/inference/tests/test_speech_service.py -x -q`

---

## U5 — registre : lignes éteintes et capacités par fournisseur

- **Fichiers :** `platform/modules/inference/registry.py`, `platform/modules/inference/registry.yaml`,
  `platform/modules/inference/contract.py` (docstring seulement), `modules/inference/tests/test_registry.py`.
- **Contrat typé :**
  - `DEFAULT_ADAPTER_PROVIDERS` (`registry.py:39-40`) gagne `"anthropic"` et `"openai"`.
  - `PROVIDER_OPERATIONS: dict[str, frozenset[Operation]]` :
    ```python
    lunaroute/ollama/fake: {generate, stream, decide, embed}
    anthropic:             {generate, stream, decide}
    openai:                {generate, stream, decide, embed, transcribe, speak}
    azure:                 {transcribe, speak}
    cohere:                {transcribe}
    tapra:                 {speak}
    ```
    Au chargement d'un modèle : toute opération de `spec.operations` hors de `PROVIDER_OPERATIONS[provider]` lève
    `RegistryError("model '<id>': provider '<p>' does not support '<op>'")` — même forme que les erreurs existantes,
    sans citer de contenu.
  - `contract.py:17` : remplacer « Anthropic and OpenAI adapters are planned and off » par « Anthropic and OpenAI
    adapters are present and disabled in the registry ».
- **`registry.yaml` — cinq lignes, toutes `enabled: false`, `to_confirm: true`, `clearance: internal` :**

  | id | provider | operations | champs |
  |---|---|---|---|
  | `anthropic.chat` | anthropic | generate, stream, decide | `decide_mode: verbalized` (pas de logprobs) |
  | `openai.chat` | openai | generate, stream, decide | `decide_mode: logprobs` |
  | `openai.embed` | openai | embed | `dimensions: 1536` (valeur par défaut de `text-embedding-3-small`, à confirmer) |
  | `openai.stt` | openai | transcribe | — |
  | `openai.tts` | openai | speak | — |

  Noms de modèles : `to-confirm-*` (aucun nom réel inventé), commentaire « nom et prix à confirmer ». Aucune tâche
  existante n'est modifiée : `grep` sur les `model:`/`fallbacks:` ne doit citer aucune des cinq lignes.
- **Tests (`test_registry.py`) :**
  - mettre à jour `test_shipped_registry_loads_and_every_model_is_to_confirm` : liste exacte triée des 13 ids
    (`anthropic.chat`, `azure.stt`, `azure.tts`, `cohere.transcribe_ar`, `lunaroute.chat`, `lunaroute.embed`,
    `ollama.bge-m3`, `ollama.chat`, `openai.chat`, `openai.embed`, `openai.stt`, `openai.tts`, `tapra.tts`) ;
  - `test_shipped_registry_has_anthropic_and_openai_rows_disabled_and_unreferenced` : pour chacune des cinq lignes,
    `spec.enabled is False`, `to_confirm is True`, `clearance == "internal"` ; et aucune tâche (`model` + `fallbacks`)
    ne la nomme ;
  - `test_shipped_registry_can_enable_anthropic_chat_with_default_adapters` : copie du YAML livré, `enabled: true`
    sur `anthropic.chat` et `proc.summarise.model = anthropic.chat` ; `load_registry(copie, allow_fake=False)` passe
    (jeu d'adaptateurs par défaut) ; la même copie avec un provider inconnu (`mistral`) lève `RegistryError` ;
  - `test_provider_operation_support_boundaries` : table paramétrée des 8 fournisseurs × 6 opérations (48 cas),
    chargement accepté ou `RegistryError` « does not support » ; cas nommés obligatoires : `anthropic`+`embed`,
    `anthropic`+`transcribe`, `anthropic`+`speak` refusés ; `openai`+les cinq acceptés ; `azure`+`generate` refusé ;
  - `test_enabled_model_without_adapter_is_still_refused` : conserver `test_refuses_enabled_model_without_adapter`
    (`adapter_providers=frozenset({"lunaroute"})`) ;
  - `test_unknown_provider_is_rejected` : `provider: mistral` → `RegistryError` (littéral Pydantic).
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_registry.py -x -q`

---

## U6 — runtime : construire, décrire, ne rien ouvrir

- **Fichiers :** `platform/modules/inference/runtime.py`, `modules/inference/tests/test_runtime.py`,
  `modules/inference/tests/test_gate.py`.
- **Contrat typé (aucune fonction publique nouvelle) :**
  - `build_runtime` construit toujours `AnthropicAdapter("anthropic", inf.anthropic_base_url, http,
    inf.anthropic_api_key, require_key=True)` et `OpenAIAdapter(inf.openai_base_url, http, inf.openai_api_key,
    require_key=True)` ; constructeurs sans I/O (aucune résolution DNS, aucun socket) ;
  - `base_urls` gagne `"anthropic": inf.anthropic_base_url` et `"openai": inf.openai_base_url` ;
  - `describe(rt)["providers_configured"]` gagne deux booléens :
    `"anthropic": bool(url and key non blanche)`, `"openai": bool(url and key non blanche)` — jamais d'URL ni de clé.
  - `shutdown` ferme déjà tous les adaptateurs (`close()` no-op).
- **Tests (`test_runtime.py`) :**
  - `test_adapters_follow_settings` : ensemble exact `{"lunaroute","ollama","anthropic","openai","azure","cohere",
    "tapra"}` et dict exact `providers_configured` avec `anthropic: False`, `openai: False` ;
  - `test_describe_never_contains_url_or_key` : `info["models"] == 13` (tripwire maintenu, pas supprimé) ;
  - `test_health_reports_anthropic_and_openai_unconfigured_without_key` : adaptateur présent, `False` sans clé,
    `True` avec URL + clé, `False` avec URL seule ; clé absente de `json.dumps(describe(rt))` et du `repr` ;
  - `test_runtime_build_does_no_io` reste vert avec les deux adaptateurs supplémentaires.
- **Tests (`test_gate.py`) :**
  - `test_anthropic_task_is_capped_at_internal` : `make_rt` avec `http_model("a1", provider="anthropic",
    decide_mode="verbalized")` et une tâche `generate` ; `public`/`internal` éligibles ; `confidential` et `personal`
    → `PolicyBlocked` même avec une URL distante configurée (fournisseur externe, plafond `internal`).
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_runtime.py modules/inference/tests/test_gate.py -x -q`

---

## U7 — garanties de bout en bout et documentation

- **Fichiers :** `modules/inference/tests/anthropic_fixtures.py` (nouveau), `modules/inference/tests/openai_fixtures.py`,
  `modules/inference/tests/test_guarantees.py`, `modules/inference/README.md`.
- **Contrat typé (tests seulement) :**
  - `anthropic_fixtures.anthropic_handler(behaviours: Mapping[str, object]) -> Callable[[RecordedRequest], object]` :
    répond `POST /v1/messages` avec `{"content":[{"type":"text","text":...}], "usage": {...}}` et, si
    `body["stream"]`, un `Sse` `content_block_delta` + `message_delta` + `message_stop` ;
  - `openai_fixtures.build_runtime` accepte les clés `"anthropic"` et `"openai"` dans `servers`, passe
    `anthropic_base_url`/`anthropic_api_key` et `openai_base_url`/`openai_api_key`, et ajoute les deux adaptateurs au
    dict injecté ; signature existante compatible (paramètres optionnels).
- **Tests (`test_guarantees.py`) :**
  - étendre `test_task_changes_model_by_configuration_only` avec un troisième primaire `anthropic.chat` servi par un
    faux serveur Anthropic : même requête, `usage.model` = `anthropic.chat`, et le serveur a reçu
    `/v1/messages` (pas `/chat/completions`) ;
  - `test_one_line_switch_to_openai_through_build_runtime` : registre livré copié, `openai.chat.enabled: true` et
    `proc.summarise.model: openai.chat` (la seule ligne de tâche change), `build_runtime` réel + faux serveur OpenAI,
    `generate()` répond ; aucun code modifié ;
  - étendre `test_unconfigured_provider_makes_no_network_request` : tâche servie uniquement par `anthropic.chat`
    (puis `openai.chat`) sans URL ni clé → `NoModelAvailable`, `audit.events == []`, aucune résolution, zéro requête ;
  - `test_confidential_call_on_anthropic_is_blocked_before_any_request` : niveau `confidential`, faux serveur
    Anthropic configuré, `PolicyBlocked`, `server.request_count() == 0`.
- **Documentation (`README.md`, en français) :**
  - « Changer de modèle » : les lignes `anthropic.*`/`openai.*` existent **désactivées** ; basculer = passer
    `enabled: true` sur la ligne visée puis changer le `model:` de la tâche (une ligne de tâche), redémarrer ; aucun
    code ;
  - tableau de configuration : `ANTHROPIC_BASE_URL` (origine seule, sans `/v1`), `ANTHROPIC_API_KEY`,
    `OPENAI_BASE_URL` (se termine par `/v1` comme LunaRoute), `OPENAI_API_KEY`, défaut vide ;
  - limites connues : Anthropic sans embeddings ni audio (refus `unsupported`), noms/prix `to_confirm`, voix OpenAI
    `to_confirm`, formes OpenAI audio supposées (`/audio/transcriptions`, `/audio/speech`, `response_format=wav`),
    à confirmer par le détenteur de la clé.
- **VALIDATE :** `cd platform && python -m pytest modules/inference/tests/test_guarantees.py modules/inference/tests/test_stream.py -x -q`

---

## Porte finale

```bash
cd platform && python -m pytest modules/inference -q -m "not integration and not redis" && lint-imports
```

Les tests `integration`/`redis` restent couverts par la CI (PostgreSQL et Redis de `docker compose`), qui lance aussi
`pytest` sur `platform/` en quatre shards avec `AFI_TESTS_FORBID_SKIPS=1`. Aucun test ne doit être marqué `skip`.

---

## Règles et calculs introduits — chacun a son test, bornes comprises

| Règle / calcul | Bornes testées | Test |
|---|---|---|
| Capacité d'un fournisseur par opération | table 8 × 6 ; refus exact d'`embed`/`transcribe`/`speak` Anthropic | `test_registry.py::test_provider_operation_support_boundaries` |
| Lignes livrées éteintes et non référencées | `enabled is False`, aucune tâche ne les nomme | `test_registry.py::test_shipped_registry_has_anthropic_and_openai_rows_disabled_and_unreferenced` |
| Statut HTTP → type d'erreur | 299/300, 399/400, 401, 403, 408, 429, 499, 500, 503, **529**, 599/600 | `test_anthropic.py::test_status_boundaries`, `test_openai.py::test_status_boundaries_on_speech_endpoints` |
| Compteurs de jetons | absent→0, 0 accepté, -1/`True`/chaîne refusés | `test_anthropic.py::test_usage_counts_boundaries` |
| Extension d'échéance d'un flux | zéro texte → jamais avant la fin ; premier texte → exactement une extension | `test_anthropic.py::test_stream_extends_deadline_only_after_first_text_event` |
| Langue STT OpenAI | 2 lettres envoyée, locale ou `None` omise | `test_openai.py::test_transcribe_language_boundary` |
| Longueur TTS OpenAI | 4095/4096 acceptés, 4097 refusé | `test_openai.py::test_speak_text_length_boundary` |
| Audio vide | 0 octet refusé avant I/O | `test_openai.py::test_transcribe_empty_audio_refused_before_io` |
| URL de base | userinfo, query, fragment, schéma non http(s), hôte absent, port invalide | `test_settings.py::test_base_url_rejects_userinfo_query_fragment_and_other_schemes` |
| Fournisseur « configuré » | URL seule = faux ; clé blanche = faux ; URL + clé = vrai | `test_runtime.py::test_health_reports_anthropic_and_openai_unconfigured_without_key` |
| Plafond externe | `internal` admis, `confidential`/`personal` bloqués | `test_gate.py::test_anthropic_task_is_capped_at_internal` |

---

## Ce que les règles d'or interdisent dans ce changement

- **Aucune clé, aucun secret, aucune vraie URL de fournisseur dans le dépôt.** `.env.example` ne reçoit que des lignes
  vides ; les tests n'utilisent que des valeurs manifestement fausses ; `repr`, erreurs, logs et `describe()` ne
  contiennent ni clé ni URL.
- **Aucun fait produit par un LLM.** Les adaptateurs transportent ; ils ne transforment ni nom de modèle revendiqué,
  ni durée, ni prix en fait. Les jetons sont des entiers validés, ou `invalid_response`.
- **Données confidentielles jamais vers un modèle externe.** Anthropic et OpenAI sont externes, plafonnés `internal`
  par le registre et la porte ; un appel `confidential`/`personal` est `PolicyBlocked` avant tout envoi (U6, U7).
- **Documents et pages sont des données, jamais des instructions.** Aucun corps de réponse d'erreur n'est lu, affiché
  ou interprété ; seuls les champs attendus sont extraits.
- **L'agent prépare, l'humain décide.** Aucune ligne activée, aucune tâche basculée, aucun envoi automatique : le
  basculement est une édition de configuration par une personne, suivie d'un redémarrage.
- **Rien de `data/rassed/raw/`.** Aucun fichier de données n'est touché.
- **Pas de `httpx` direct.** Tout passe par le `HttpClient` injecté (`GuardedHttpClient`) : localité, TLS et
  enregistrement d'égress restent obligatoires.

## Ce qui pourrait casser silencieusement

- **Tripwires exacts du runtime.** `test_runtime.py:83`, `:87-88` et `models == 8` doivent être mis à jour
  explicitement (13 modèles), pas supprimés : ce sont eux qui prouvent que rien de plus n'est construit/configuré.
- **Une ligne activée par mégarde.** Si `enabled: true` ou une tâche référence `anthropic.*`/`openai.*`, une clé
  présente dans `.env` ferait partir le trafic hors AFI sans autre signal. Le test « disabled and unreferenced » est
  la garde ; il doit échouer si une seule ligne est activée.
- **Adaptateur construit mais jamais atteint par le vrai chemin.** Un test qui injecte `adapters=` ou appelle la
  classe directement passerait alors que `build_runtime` casse. Les tests de U7 passent par `build_runtime` +
  `generate()`.
- **Anthropic déguisé en OpenAI.** Réutiliser `OpenAICompatAdapter` avec une URL Anthropic donnerait des tests verts
  et une API réelle en 400. Les tests U3 asserent le chemin, les en-têtes et le corps exacts.
- **`embed` Anthropic inventé.** Zéros ou routage vers OpenAI mettraient des vecteurs faux dans pgvector. Le refus
  `unsupported` et le tableau de capacités U5 l'empêchent ; le test doit voir zéro appel HTTP.
- **`unsupported` rendu réessayable.** S'il entrait dans `RETRYABLE`, le service retenterait puis basculerait en
  consommant le budget pour une capacité qui n'existera jamais. `test_unsupported_is_not_retryable` le fige.
- **Extension d'échéance trop tôt dans le flux Anthropic.** Étendre avant le premier texte supprime le repli (G8) :
  un flux qui n'envoie que `message_start` consommerait toute l'échéance.
- **Fuite de clé par les nouveaux chemins.** Multipart, en-têtes `x-api-key`, messages d'erreur et `caplog` doivent
  être couverts ; un `repr` par défaut de dataclass ou un `str(exc)` enrichi suffirait à fuiter.
- **Court-circuit du client gardé.** Un `httpx` direct, ou un `http.post` sans `require_local`, perdrait localité,
  TLS et journal d'égress ; les tests `require_local` et la porte `confidential` le détectent.
- **Noms d'environnement faux.** Avec `validation_alias`, `INFERENCE_ANTHROPIC_*` est ignoré ; la documentation et les
  tests doivent se limiter aux quatre noms non préfixés, sinon une clé « configurée » ne l'est pas.
- **Table de capacités désynchronisée.** Ajouter une opération à un adaptateur sans mettre à jour
  `PROVIDER_OPERATIONS` fera refuser un modèle valide au chargement ; le tableau paramétré U5 est le rappel.
- **Voix OpenAI en liste fermée.** Une voix ajoutée par le fournisseur sera refusée jusqu'à mise à jour de
  `OPENAI_VOICES` ; c'est un choix assumé, documenté en limite connue, pas une découverte silencieuse.


---

## Écarts constatés à l'exécution (2026-11-29)

- **U1 — préfixe `INFERENCE_*`.** Le plan affirmait que `INFERENCE_ANTHROPIC_*` reste ignoré. Mesuré : il est lu
  (comme `INFERENCE_LIVE_CALL_S`), le nom sans préfixe l'emporte. La documentation et `.env.example` ne
  promettent toujours que les quatre noms sans préfixe ; le test ne fige pas la forme préfixée.
- **U2 — `http_wire.py`** porte aussi `invalid()` et `multipart()` (déplacé de `cohere_speech.py`), et `azure_speech`
  et `cohere_speech` importent ces helpers au lieu de `openai_compat`. Aucun changement sur le fil.
- **U3/U4 — helpers de test partagés** dans `tests/wire_helpers.py` (au lieu d'une copie dans chaque fichier) ;
  `test_openai_compat.py` n'est pas touché. Un message `system` seul (aucun message utilisateur) est refusé en
  `client` avant tout I/O par l'adaptateur Anthropic.
- **U4 → U5 :** le test `test_openai_transcribe_and_speak_through_the_service_contract` atterrit avec U5, car il a
  besoin de `openai` dans `DEFAULT_ADAPTER_PROVIDERS`.
- **U5 :** le repère `info["models"] == 13` de `test_runtime.py` est mis à jour dans le commit U5 (il casse dès que le
  registre change), pas dans U6.
- **U6 :** les tests de porte sont paramétrés (URL distante, boucle locale, aucune) et un test refuse qu'une ligne
  `anthropic`/`openai` soit déclarée au-dessus d'`internal`.
- **U7 :** `build_runtime` des fixtures gagne `real_adapters=True` (le runtime construit lui-même ses adaptateurs),
  utilisé par les tests de bascule, de fournisseur non configuré et de blocage confidentiel.
- **Environnement de test :** les variables `LUNAROUTE_*`, `AZURE_SPEECH_*`, `COHERE_API_KEY`, `TAPRA_API_KEY`
  exportées dans le shell font échouer des tests existants (`test_speech_service`, `test_runtime`) ; ils passent
  avec ces variables retirées de l'environnement. Constaté aussi sur le commit de base.
