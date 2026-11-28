# Rassed : voix derja Tapra comme repli de `voice.speak`

- **Issue :** #197 (kata « tapra »)
- **Status :** prêt à construire, questions Q1–Q3 laissées à une personne
- **Nature / produit :** features · rassed et dalila (voix partagée)
- **Modules touchés :** `platform/modules/inference` (port d'adaptateur, résilience, adaptateur
  `tapra_speech.py`, contrat, registre, réglages, runtime, service), `platform/modules/voice`
  (table des voix, moteur), `platform/kernel/config.py`, `.env.example`, documentation du module
- **Base :** `main` @ `49cfd8c` (2026-11-28) ; branche
  `issue-197-speech-tapra-derja-voices-as-text-to-spe`
- **Date :** 2026-11-28

## Contexte

Tapra (tapra.tn) est un service tunisien dont les voix prononcent le derja, l'arabizi et le français à
la tunisienne. Il remplace le dernier recours de la spécification (« une voix arabe standard, avec un
avis qu'elle n'est pas tunisienne »). L'API relevée le 28 novembre 2026 : `POST
https://api.tapra.tn/v1/audio/speech` en `multipart/form-data`, en-tête `Authorization: Bearer
tapra_sk_live_…`, champs `input` (5 000 caractères au plus), `model` (`tapra-speak-v1`, ou
`tapra-speak-flash-v1`), `voice`, `language=aeb`, `numbers=derja`, `response_format=wav`,
`sample_rate`. Erreurs `{"error": {...}}` : 402 solde insuffisant, 429 avec `Retry-After`, 413
au-delà de 5 000 caractères ; 300 requêtes par minute et par clé. Chaque réponse porte
`X-Tapra-Cost-Tnd` et `X-Tapra-Balance-Tnd`. Prix TTC : 0,340 TND les 1 000 caractères, 0,150 TND en
Flash, 0,003 TND minimum par requête.

Le chemin vocal existe déjà : `voice.speak` appelle `inference.speak` sur le modèle `azure.tts`, avec
la voix de la table `voices.yaml` (Hedi pour Rassed, Reem pour Dalila), et un repli vide.

## État actuel (corrigé par le rapport de terrain)

- Le repli « voix arabe standard + avis » **n'existe pas** dans le code : il n'y a rien à remplacer.
  `voice.speak` n'a aujourd'hui aucun repli (`registry.yaml:60`).
- **Aucun en-tête de réponse n'est lu** par le client HTTP : `_Response` ne garde que `content-type`.
  Le coût d'un appel `speak` est donc toujours `0.0` dans `inference.calls`.
- Le service n'écrit **aucune métrique de coût** pour la parole ; les seules lignes sont celles du
  compteur (`inference.calls`).
- `ProviderError` ne porte ni délai de reprise ni notion de quota : un 429 est repris avec le backoff
  exponentiel seul, sans lire `Retry-After`.
- `SpeakRequest.voice` est la voix du fournisseur principal ; rien ne permet de nommer la voix d'un
  repli d'un autre fournisseur.

## Décisions

| # | Question | Choix | Alternatives écartées |
|---|---|---|---|
| D1 | Nom de voix reçu par Tapra | La table des voix le porte : `VoiceChoice.provider_voices: {tapra: youssef}` → `SpeakRequest.provider_voices` → le service prend `provider_voices.get(model.provider, request.voice)` à chaque tentative | (a) L'adaptateur traduit `ar-TN-HediNeural` en voix masculine : lie Tapra aux noms Azure et casse en silence si une voix est renommée. (b) Un champ `tapra_voice` : il faudrait un champ par fournisseur |
| D2 | Arrêter les réponses fr/ar/en et les voix inconnues **sans trace d'égress** | Nouveau `SpeechAdapter.check_speak(language, voice)`. Le service l'appelle **avant** `_outbound` (préparer, puis `record_send`). Azure et Fake l'implémentent aussi | Vérifier seulement dans `speak()` : cela arrive après `record_send`, donc le journal d'égress montrerait des envois qui n'ont pas eu lieu |
| D3 | Coût et solde | L'adaptateur lit `X-Tapra-Cost-Tnd` et `X-Tapra-Balance-Tnd` en `Decimal` sur `SpeakReply`. Le service écrit **une** ligne de métrique (nombres, tâche, modèle ; jamais le texte) sur le logger `modules.inference.metrics` | Persister `cost_tnd` dans `inference.calls` demande la migration `inference_0003` et un changement du compteur : meilleure réponse à long terme, mais autre issue (à proposer dans la PR, pas à construire ici) |
| D4 | `Retry-After` d'un 429 | `ProviderError.retry_after_s`. `run_chain` passe au modèle suivant quand `retry_after_s >= temps restant`, sinon dort `max(backoff, retry_after_s)`, plafonné par le temps restant | Ignorer l'en-tête (aujourd'hui) réessaie dans un 429 connu et consomme le budget réel |
| D5 | 402 solde épuisé | Nouvelle valeur `ErrorKind` `"quota"`. Non reprise, donc la chaîne passe au modèle suivant, et `error_kind` dit à l'exploitation ce qui s'est passé | Laisser `client` cache « recharger le compte » derrière une erreur générique |
| D6 | Modèle Tapra | `tapra-speak-v1`, avec `to_confirm: true` | `tapra-speak-flash-v1` est moins cher (0,150 contre 0,340 TND les 1 000 caractères) et plus rapide : une personne tranche, c'est une ligne du registre |
| D7 | Voix | Rassed `youssef` (voix masculine, défaut Tapra), Dalila et l'entrée partagée `aeb` `zeineb` (féminine) | N'importe laquelle des 11 voix ; `voices.yaml` porte déjà `to_confirm: true` |

## Questions laissées à une personne (non tranchées par le code)

1. **Q1 — Habilitation.** La documentation Tapra ne dit rien de la conservation ni de l'usage
   d'entraînement du texte soumis. Proposition : la même habilitation qu'Azure (`internal`), donc
   seules les réponses publiques ou internes l'atteignent. Le registre porte `clearance: internal` et
   `to_confirm: true` ; le plafond externe `internal` s'applique de toute façon.
2. **Q2 — Ordre.** Azure d'abord (offre gratuite), puis Tapra ; ou Tapra d'abord pour son derja. Le
   plan garde Azure en modèle principal et Tapra en repli ; changer l'ordre est une ligne du registre.
3. **Q3 — Montants prononcés.** Question ouverte depuis la PR #129 : une réponse qui contient un
   montant est classée confidentielle par le scan sortant et n'est montrée qu'en texte. Le scan
   s'applique aux deux modèles ; aucun test ne le contourne.

## Unités de travail

### U0. Fichier de plan (ce document), en premier
Commit : `docs: plan for the Tapra speech fallback (#197)`.

### U1. Port d'adaptateur : en-têtes, délai de reprise, quota, contrôle avant envoi
- `base.py` : `ErrorKind` gagne `"quota"` (hors `RETRYABLE`) ; `ProviderError(kind, status, *,
  retry_after_s)` (`__str__` inchangé, le délai n'y figure jamais) ; `HttpResponse.header(name)` ;
  `HttpClient.post(..., read_headers=frozenset())` ; `SpeechAdapter.check_speak(language, voice)` ;
  `SpeakReply.cost_tnd` / `balance_tnd` (`Decimal | None`, `ge=0`).
- `http_client._Response` : garde `content-type` comme aujourd'hui, plus les seuls noms demandés
  dans `read_headers` (minuscules), chacun retenu seulement s'il est ASCII, long d'au plus 64
  caractères et sans CR, LF ni NUL. Les autres en-têtes sont jetés, rien n'est journalisé.
- `azure_speech.py` : les contrôles de voix et de locale passent dans `check_speak`, que `speak`
  appelle : comportement inchangé. `fake.py` : `check_speak` sans effet.
- Tests : noms d'en-têtes demandés seulement, absent si non demandé, 64/65 caractères, non ASCII,
  aucun en-tête lu par défaut ; `check_speak` refuse sans entrée-sortie et accepte une voix Neurale ;
  `quota` non repris ; `retry_after_s` absent de `str`.

### U2. Résilience : honorer `Retry-After`
Après un échec repris, soit `left = deadline - clock()` :
- si `retry_after_s is not None and retry_after_s >= left` : passer au modèle suivant, sans dormir ;
- sinon dormir `min(max(backoff_s * 2**(n-1), retry_after_s or 0), left)`.
Tests : `>`, `==`, juste en dessous, plus court que le backoff, et le backoff exponentiel inchangé
sans en-tête.

### U3. Adaptateur Tapra
Nouveau `adapters/tapra_speech.py` : constantes (URL de base, 5 000 caractères, modèles, 11 voix,
`ar-TN → aeb`, 16 000 Hz, en-têtes lus), `TapraSpeechAdapter` (`check_speak`, `speak`,
`transcribe` refusé, `close`, `__repr__` neutre), `parse_tnd` et `parse_retry_after` purs.

`speak()` vérifie tout avant toute entrée-sortie : clé (absente ou vide → `not_configured`, CR/LF →
`not_configured`), `check_speak`, nom de modèle dans la liste, `1 <= len(texte) <= 5000` ; puis
construit le corps multipart (frontière `secrets.token_hex(16)`, refus si elle apparaît dans le
texte) et envoie sur le client HTTP du module avec `read_headers`. Correspondance des statuts : 2xx ;
401/403 `auth` ; 402 `quota` ; 413 `client` ; 429 `rate_limited` avec `retry_after_s` ; autre 4xx
`client` ; 5xx `server`. Aucun corps d'erreur n'est lu. Un 2xx doit être un WAV mono, 16 bits,
16 000 Hz, d'au plus `MAX_AUDIO_BYTES`, sinon `invalid_response`. Le corps d'erreur n'est jamais une
donnée ni une instruction.

Tests avec un faux serveur HTTP local et le vrai `GuardedHttpClient` : champs multipart documentés,
en-tête Bearer et chemin, succès WAV avec coût et solde, 402/401/413/500, 429 avec secondes et avec
date HTTP, délai dépassé, bornes 5 000/5 001/0 caractères, voix inconnue, nom de voix Azure, locales
refusées, modèle inconnu, clé absente/vide/avec saut de ligne, corps non WAV, mauvaise fréquence,
corps trop gros, bornes de `parse_tnd` et `parse_retry_after`, clé et texte absents des exceptions,
des journaux et des `repr`.

### U4. Câblage inference
- `contract.py` : `Provider` gagne `"tapra"` (jamais dans `LOCAL_PROVIDERS`) ;
  `PROVIDER_VOICE_PATTERN = ^[a-z][a-z0-9_-]{1,31}$` ; `ProviderVoice` ;
  `SpeakRequest.provider_voices: dict[Provider, ProviderVoice]`.
- `registry.py` : `DEFAULT_ADAPTER_PROVIDERS` gagne `tapra`. `registry.yaml` : modèle `tapra.tts`
  (`tapra-speak-v1`, `internal`, `speak`, actif, `to_confirm`), et `voice.speak` avec
  `fallbacks: [tapra.tts]`.
- `kernel/config.py` : `tapra_api_key` (secret, alias `INFERENCE_TAPRA_API_KEY` / `TAPRA_API_KEY`,
  vide → `None`). `.env.example` : ligne vide commentée, pour le contrôle réel seulement.
- `runtime.py` : adaptateur `tapra`, `base_urls["tapra"] = None`, `providers_configured["tapra"]`.
- `service._speak_attempt` : voix par fournisseur, `check_speak` **avant** `_outbound`, puis envoi,
  puis une ligne de métrique si le coût ou le solde est présent. `_Done` et `CallUsage` inchangés.
- Tests : registre livré avec `tapra.tts`, repli de `voice.speak`, habilitation confidentielle
  refusée et interne acceptée, réglages vides/alias, santé sans clé et sans fuite, et dans
  `test_speech_service.py` : Azure non configuré servi par Tapra, égress écrit, voix Tapra reçue
  (pas le nom Azure), contrôle refusé sans égress ni envoi, blocages politiques, montant refusé sur
  les deux modèles, métrique en nombres, quota Tapra sans Azure → `NoModelAvailable`, et le test
  « Done when » de bout en bout (vrai adaptateur Tapra sur le faux serveur, Azure éteint).

### U5. Une voix Tapra par produit
`voices.py` : `VoiceChoice.provider_voices: dict[Provider, ProviderVoice]`. `voices.yaml` : `aeb`
partagé `{tapra: zeineb}`, `rassed.aeb` `{tapra: youssef}`, `dalila.aeb` `{tapra: zeineb}` ; fr/ar/en
aucune. Une surcharge produit remplace tout le choix : elle répète `provider_voices`.
`voice/service._speak` passe `provider_voices`. Tests : voix par produit, aucune pour fr/ar/en,
motif refusé, fournisseur inconnu refusé ; le moteur transmet le dictionnaire, et un refus politique
reste `speech_unavailable` (comportement actuel figé).

### U6. Contrôle réel manuel et documentation
`platform/scripts/tapra_live_check.py`, non collecté par pytest et jamais importé par les tests :
lit `TAPRA_API_KEY` dans l'environnement, sort en 2 sans clé, construit un runtime avec la clé Azure
vide, prononce une phrase derja publique sans montant, écrit le WAV dans `/tmp` et affiche
`served_by`, `fallback_used`, le nombre d'égress et la ligne de métrique. Documentation du module :
ligne Tapra, décisions ouvertes, métrique en TND (pas `cost_usd`).

## Ordre d'atterrissage

U0 → U1 → (U2 ∥ U3) → U4 → U5 → U6. U4 dépend de U1 et U3 ; U5 dépend de `ProviderVoice` (U4).

## Règles et calculs introduits, chacun avec un test de borne

| Règle | Tests de borne |
|---|---|
| Longueur d'entrée 1..5000 caractères | 0, 5000, 5001 (U3) |
| Locale exactement `ar-TN` | `ar-TN` ok ; `ar-tn`, `ar-SA`, `fr-FR`, `en-US` refusés (U3, U4) |
| Voix parmi les 11 de Tapra | `youssef` ok ; `Youssef` et `ar-TN-HediNeural` refusés (U3) |
| En-tête TND `^\d{1,7}(\.\d{1,3})?$` | 3 contre 4 décimales ; 7 contre 8 chiffres ; négatif et exposant refusés (U3) |
| `Retry-After` `^\d{1,5}$` | 99999 contre 100000 ; décimal et date HTTP → rien (U3) |
| `Retry-After` contre temps restant | `>`, `==`, juste en dessous (U2) |
| Valeur d'en-tête ≤ 64 ASCII | 64 contre 65 (U1) |
| WAV de réponse : mono, 16 bits, 16 000 Hz | 8 000 Hz refusé (U3) |
| Plafond d'habilitation externe pour Tapra | `internal` accepté, `confidential` refusé (U4) |

## Ce que les règles d'or interdisent ici

- Aucune valeur de `TAPRA_API_KEY` dans le dépôt, les tests, les journaux, les exceptions, les `repr`
  ou la PR. `.env.example` garde une valeur vide.
- Aucun modèle ni LLM ne choisit la voix, le coût, le solde ou le délai de reprise : tout est lu ou
  calculé par du code.
- Tapra n'est jamais habilité au-dessus de `internal`, jamais dans `LOCAL_PROVIDERS`, jamais marqué
  `public` « pour être sûr ».
- Aucun chemin de parole ne saute `protection.prepare` ni `record_send` pour Tapra. Une donnée
  confidentielle, une offre, une estimation, un nom de soumissionnaire, et toute réponse contenant un
  montant ne vont jamais à Tapra (c'est le scan actuel ; ses tests restent).
- Les données personnelles sont retirées avant l'envoi (`prepare`). Le texte prononcé, les noms de
  voix et les valeurs d'en-tête ne sont jamais journalisés ; la métrique ne porte que des nombres.
- Aucun test automatisé n'appelle `api.tapra.tn` ni ne saute faute de clé (`AFI_TESTS_FORBID_SKIPS=1`
  échouerait).
- L'ordre Azure puis Tapra et `to_confirm` ne changent pas : décisions humaines (Q1, Q2).
- `data/rassed/raw/` n'est pas touché. Les corps d'erreur Tapra ne sont ni lus ni suivis.

## Ce qui pourrait casser en silence

- **Égress avant contrôle :** si `check_speak` passait après `_outbound`, chaque réponse fr/ar/en avec
  Azure éteint écrirait une fausse trace d'égress Tapra. Test dédié en U4.
- **Surcharge de voix sans `provider_voices` :** une surcharge produit remplace tout `VoiceChoice`.
  Oublier le champ dans `rassed.aeb` ferait envoyer `ar-TN-HediNeural` à Tapra, qui le refuse
  (`client`) : la voix se tairait avec Azure éteint. Test par produit en U5.
- **Doubles de `HttpClient.post` :** un double qui n'accepte pas `read_headers` ne casse que quand
  l'adaptateur Tapra l'utilise. La valeur par défaut du protocole évite le reste.
- **`VoiceChoice` gelé avec un champ dictionnaire devient non hachable.** Cela ne casse que si
  quelqu'un le met dans un ensemble ou l'utilise comme clé de cache.
- **Changement `Retry-After` :** il vaut pour tous les fournisseurs (429 de LunaRoute compris). Un
  grand délai saute désormais vers le repli au lieu de dormir ; c'est voulu, et le test sans en-tête
  fige l'ancien chemin.
- **Nouveau type `quota` :** les filtres sur `error_kind` (insights, tableaux de bord) ne le
  connaissent pas. À vérifier chez les lecteurs de `error_kind`.
- **Le coût reste `0.0` dans `inference.calls` :** le TND ne vit que dans la ligne de métrique. La
  suite (`inference_0003`, persistance) doit être ouverte, pas oubliée.
- **Dérive de l'API Tapra :** liste de voix, noms d'en-têtes et codes viennent des documents lus le
  28 novembre 2026. Seul le contrôle réel (U6) la détecte.
