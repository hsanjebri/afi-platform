# inference

Tout appel à un modèle d'IA, pour les deux produits (Rassed et Dalila), passe par ce module, par
**nom de tâche** (`proc.legal_qa`, `dalila.route`), jamais par nom de modèle. Le module applique en
un seul endroit les règles de protection des données : une donnée confidentielle ne part jamais vers
un modèle externe, une donnée sans étiquette compte comme confidentielle, et un modèle ne produit
jamais une échéance, une pénalité, un seuil ou un score de risque.

Ce qui est construit : `generate`, `stream`, `decide`, `embed`, `list_tasks`, `list_models`, `health`.
La parole passe par les tâches `voice.transcribe` et `voice.speak`, sur Azure (`to_confirm`) avec, pour
`voice.speak`, le repli des voix derja Tapra (`tapra.tts`) ; l'audio est régi par son niveau déclaré et
n'est jamais mis en cache.

## Les cinq étapes d'un appel

1. **Barrière de politique** (`gate.py`), calcul pur sans entrée-sortie : tâche inconnue
   (`UnknownTask`), opération incorrecte (`OperationMismatch`), niveau de la requête (sans étiquette =
   confidentiel), puis la **chaîne éligible** : modèles actifs, qui supportent l'opération et dont
   l'**habilitation effective** admet le niveau. Aucun modèle habilité : `PolicyBlocked`. Les données
   `personal` sont refusées par toute habilitation.
2. **Cache** : lecture et écriture seulement pour un niveau `public` ou `internal`, et pour `generate`
   à température 0, `decide` ou `embed` ; jamais pour `stream`. Sinon l'objet cache n'est pas touché.
3. **Routeur** : le registre `registry.yaml`, chargé une fois par processus.
4. **Résilience** : reprise et repli par tâche, dans le budget de la classe de priorité (`live` ou
   `background`). L'échéance de l'appel entier démarre à l'entrée dans le service.
5. **Compteur** : une ligne par tentative dans `inference.calls` (tâche, modèle, jetons, coût, latence,
   issue). Aucune ligne ne contient de texte.

## Changer de modèle

Éditer `registry.yaml` (modèle, repli, habilitation, activation) puis **redémarrer** le processus : le
registre est lu une fois. Aucun changement de code. `INFERENCE_REGISTRY_FILE` désigne un autre fichier.
Avant tout changement du registre, produire un rapport de rejeu (`python -m app.replay`, voir plus bas) : la CI l'exige.
Chaque modèle livré est marqué `to_confirm` (noms et prix à confirmer avec le détenteur de la clé).

### Fournisseurs de secours Anthropic et OpenAI (#16)

Les adaptateurs existent (`adapters/anthropic.py`, `adapters/openai.py`) et le registre livré contient cinq
lignes **désactivées** (`enabled: false`) et **citées par aucune tâche** : `anthropic.chat`, `openai.chat`,
`openai.embed`, `openai.stt`, `openai.tts`. Un test le garde (`test_shipped_registry_has_anthropic_and_openai_rows_disabled_and_unreferenced`).
Basculer une tâche vers l'un d'eux se fait **par la configuration seule** :

1. passer `enabled: true` sur la ligne visée, et y mettre le vrai nom de modèle (aujourd'hui `to-confirm-*`) ;
2. changer le champ `model:` de la tâche (une ligne de tâche) ;
3. renseigner `ANTHROPIC_BASE_URL` et `ANTHROPIC_API_KEY` (ou `OPENAI_*`) dans `.env`, puis redémarrer.

Aucun code ne change. Ce basculement est une édition faite par une personne : rien ne s'active seul. Ces deux
fournisseurs sont **externes** : le registre et la porte les plafonnent à `internal`, donc un appel
`confidential` ou `personal` est refusé (`PolicyBlocked`) avant tout envoi.

Le registre refuse au chargement une opération que le fournisseur ne sait pas servir
(`PROVIDER_OPERATIONS` dans `registry.py`). Anthropic n'a ni embeddings ni audio : `embed`, `transcribe` et
`speak` y sont refusés (au chargement, et par l'adaptateur avec le type `unsupported`, non réessayable, sans
aucune requête). Une demande de `top_logprobs` à Anthropic est refusée de la même façon : `decide_mode:
verbalized`.

### Options de requête par modèle (`request_options`)

Champ optionnel d'un modèle : des paires clé/valeur ajoutées au corps JSON des appels `generate`,
`stream` et `decide` (pas `embed`), par exemple `request_options: {reasoning_effort: "none"}` sur
`lunaroute.chat` (désactive le raisonnement). Le registre refuse au chargement toute clé hors liste
blanche (aujourd'hui `reasoning_effort` seul) et toute valeur non scalaire (texte, nombre ou booléen
seulement). L'adaptateur ne laisse jamais une option remplacer `model`, `messages`, `max_tokens`,
`temperature`, `logprobs`, `top_logprobs`, `stream` ni `stream_options`. Sans le champ, le corps envoyé
est inchangé. Pour accepter une nouvelle clé, l'ajouter à `ALLOWED_REQUEST_OPTIONS` dans `registry.py`.

`lunaroute.chat` est en `decide_mode: verbalized` : les modèles de chat de la passerelle émettent
`</think>` comme premier jeton même sans raisonnement, donc les logprobs du premier jeton noteraient le
mauvais jeton. Une réponse verbalisée qui commence par `</think>` est lue après ce marqueur. Le prix par
jeton de `lunaroute.chat` reste à confirmer (`to_confirm`).

## Enregistrement, rejeu et comparaison (#21)

**Enregistrement.** Actif par défaut (`INFERENCE_RECORDING_ENABLED`), dans la base d'AFI uniquement
(table `inference.recordings`, 30 jours). Chaque `generate`, `decide` et `stream` réussi et non servi par le
cache est capté **avant** `protection.restore` (la réponse brute de l'adaptateur) puis rédigé dans un thread
dédié : `guards.redact` avec toutes les valeurs connues de l'appel, puis `guards.scan`. L'enregistreur échoue
fermé : il jette la capture et compte la raison (`known_value_too_short`, `personal_data_found`, `scan_failed`,
`redact_refused`, `queue_full`, `error`) ; aucune exception ne remonte à l'appel. Le niveau stocké ne fait
que monter. `embed`, `transcribe` et `speak` ne sont pas enregistrés. La purge quotidienne
(`inference.purge_recordings`, 03 h 15) tourne même si l'enregistrement est coupé.

**Rejeu.** `python -m app.replay [--ids ...] [--limit N] [--registry fichier] [--json] [--no-save]` rejoue
des enregistrements contre un registre candidat par la porte ordinaire (gate, guards, localité) : un
enregistrement confidentiel n'atteint jamais un modèle externe. Le cache et l'enregistrement sont coupés
et le compteur du rejeu ne jette aucune ligne ; une tentative échouée qui a pu être facturée compte dans
`spend_unknown`. Le rejeu est pour la ligne de commande : il installe le runtime candidat pour tout le processus.

**Comparaison.** Calculée par le code, jamais par un modèle : accord de décision, similarité de mots,
nombres conservés, coût, jetons, latence. Un prix nul est signalé `cost_known = false`, jamais « vert ».
Le rapport ne contient que des nombres, des empreintes et des codes (aucune réponse, option ou invite).

**Porte.** Les rapports forment une chaîne numérotée sans trou (`platform/reports/replay/`). La CI
(`platform/scripts/check_registry_reports.py`) échoue si `registry.yaml` change sans que le dernier rapport
porte sur l'empreinte du registre de la révision de base. Le rapport de référence `0001` a `recordings: 0` :
aucune qualité n'est mesurée tant qu'aucun appel réel n'est enregistré. Changer le registre reste un geste
humain, seulement précédé d'un rapport.

## Configuration (variables d'environnement, dans `.env`, jamais dans le dépôt)

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `LUNAROUTE_BASE_URL` | URL de base du fournisseur LunaRoute (suppose le format OpenAI-compatible) | vide |
| `LUNAROUTE_API_KEY` | clé du fournisseur (secret) | vide |
| `OLLAMA_BASE_URL` | URL de base d'un serveur Ollama local | vide |
| `ANTHROPIC_BASE_URL` | origine seule de l'API Anthropic, **sans `/v1`** (l'adaptateur ajoute `/v1/messages`) | vide |
| `ANTHROPIC_API_KEY` | clé Anthropic (secret), envoyée seulement dans `x-api-key` | vide |
| `OPENAI_BASE_URL` | URL de base OpenAI, **se terminant par `/v1`** comme celle de LunaRoute | vide |
| `OPENAI_API_KEY` | clé OpenAI (secret), envoyée seulement dans `Authorization: Bearer` | vide |
| `INFERENCE_LOCAL_HOSTS` | noms d'hôtes locaux autorisés, séparés par des virgules | vide |
| `INFERENCE_REGISTRY_FILE` | registre à utiliser | `registry.yaml` du module |
| `INFERENCE_ALLOW_FAKE` | autorise le fournisseur `fake` (tests uniquement) | `false` |
| `INFERENCE_CACHE_ENABLED`, `_TTL_S`, `_TIMEOUT_S`, `_BREAKER_S` | cache Redis, durée de vie, borne par opération, pause après échec | `true`, 86400, 0,2, 30 |
| `INFERENCE_METER` | `sql`, `memory` ou `off` | `sql` |
| `INFERENCE_METER_QUEUE_MAX`, `_FLUSH_INTERVAL_S`, `_STATEMENT_TIMEOUT_MS` | file, rythme d'écriture, délai SQL | 10000, 1, 2000 |
| `INFERENCE_LIVE_*`, `INFERENCE_BACKGROUND_*` | `CONNECT_S`, `READ_S`, `ATTEMPT_S`, `CALL_S`, `MAX_ATTEMPTS`, `BACKOFF_S` | live : 3, 20, 25, 60, 2, 0,25 ; background : 5, 90, 120, 600, 3, 2 |
| `INFERENCE_BACKEND_CONCURRENCY` | appels simultanés par serveur (une clé fournisseur = un serveur) ; `0` = illimité (comportement d'avant) | `0` |
| `INFERENCE_BACKEND_CONCURRENCY_OVERRIDES` | limite par fournisseur, JSON, valeurs ≥ 1 (ex. `{"ollama": 1}`) | `{}` |
| `INFERENCE_QUEUE_WAIT_MAX_S` | attente maximale d'un appel `live` pour une place, puis `busy` (modèle suivant) | 5 |
| `INFERENCE_BACKGROUND_HOLD_MAX_S` | plafond d'une tentative `background` sur un serveur limité dont l'adaptateur ne sait pas abandonner | 30 |
| `TAPRA_API_KEY` | clé Tapra (secret), pour le contrôle réel des voix derja seulement | vide |

Un fournisseur sans URL, ou sans clé quand elle est requise, n'est pas une erreur au démarrage : ses
appels échouent avec le type `not_configured`, sans résolution de nom ni connexion, et le repli prend
le relais. Un fournisseur sans adaptateur ne peut figurer dans le registre que désactivé.

## Limite de concurrence par serveur (#245)

Sans limite, un appel `background` en cours peut retarder une réponse `live` quand les deux partagent un
serveur (un Ollama local qui traite une requête à la fois, par exemple). Avec
`INFERENCE_BACKEND_CONCURRENCY` (ou une limite par fournisseur), `inference` garde un compteur par clé
fournisseur et sert le `live` avant le `background`, avec trois règles (`limiter.py`) :

1. **Deux files.** Une place libérée va d'abord à l'appel `live` en attente ; un appel `background` n'est admis
   que si aucun `live` n'attend. Une file seule ne suffit pas : avec une limite de 1 et un `background` déjà en
   cours, le `live` attendrait quand même.
2. **Préemption.** Un `live` qui trouve le serveur plein de `background` fait abandonner le `background` le plus
   récent (un par `live` en attente, via `Budget.abort`). Le client HTTP le voit en moins de 20 ms, ferme la
   connexion et l'appel s'arrête en `preempted`. Il est remis en file **sans consommer une tentative**, dans son
   délai global `INFERENCE_BACKGROUND_CALL_S` ; un flux `live` continu peut donc le faire finir en `busy`.
3. **Adaptateur sans abandon** (tout adaptateur hors `openai_compat` et `fake`, c'est-à-dire sans
   `supports_abort`) : la préemption n'a pas d'effet, l'appel `background` est donc borné par
   `INFERENCE_BACKGROUND_HOLD_MAX_S`. L'attente d'un `live` vaut au plus cette borne, et jamais plus que
   `INFERENCE_QUEUE_WAIT_MAX_S`.

L'attente d'une place est décomptée du délai de l'appel (`*_CALL_S`) : le budget d'une tentative est calculé
**après** l'attente. Une attente sans place est une erreur `busy`, non réessayée : le modèle suivant prend le
relais, comme pour toute autre erreur non réessayable. Une place est rendue dans tous les cas (erreur, exception
quelconque) ; pour un flux, elle est gardée jusqu'à la fin, la fermeture ou la suppression du flux, jamais rendue
au premier morceau.

**Limite : l'état est par processus.** `api`, `worker` et `voice` ne se voient pas : avec trois processus et une
limite de 1, un serveur peut recevoir trois appels. Un compteur partagé (Redis) est hors périmètre. Deux
fournisseurs qui pointent vers le même hôte ne partagent pas non plus de limite. `health()` expose, par
fournisseur limité, `running`, `waiting_live` et `waiting_background` (des compteurs, jamais un texte).

## Voix derja Tapra (#197)

`voice.speak` a deux modèles : `azure.tts` (principal) puis `tapra.tts` (repli derja). Tapra reçoit
un corps `multipart/form-data` sur `https://api.tapra.tn/v1/audio/speech` : `input` (1 à 5 000
caractères), `model` (`tapra-speak-v1`, `to_confirm`), `voice`, `language=aeb`, `numbers=derja`,
`response_format=wav`, `sample_rate=16000`. La voix de chaque fournisseur vient de la table
`voice/voices.yaml` (`provider_voices: {tapra: youssef}`) et le service la choisit par fournisseur,
jamais par une traduction de nom Azure. `SpeechAdapter.check_speak` refuse une locale ou une voix non
servie **avant** toute trace d'égress et tout envoi.

Codes : 401/403 `auth`, 402 `quota` (solde épuisé, non repris), 413 `client`, 429 `rate_limited`
avec `Retry-After` (secondes seulement) et 5xx `server`. Un 429 dont le délai dépasse le temps restant
passe au modèle suivant sans dormir. Une réponse 2xx doit être un WAV mono 16 bits à 16 000 Hz.

Le coût et le solde (`X-Tapra-Cost-Tnd`, `X-Tapra-Balance-Tnd`) sont lus dans l'adaptateur et écrits
en une ligne de métrique `speak_cost task=… model=… cost_tnd=… balance_tnd=…` sur le logger
`modules.inference.metrics` ; jamais le texte, jamais la voix. Ce canal installe son propre handler
(stderr, niveau `INFO`) : la ligne sort même là où rien ne configure le logging, la racine restant à
`WARNING` par défaut dans `api` et `worker`. Un 2xx facturé dont le WAV est illisible (`invalid_response`)
garde son coût et son solde sur l'erreur, et la ligne de métrique est écrite quand même. Le compteur
`inference.calls` garde `cost_usd` à 0 pour la parole : persister le TND demande une migration
séparée.

Décisions ouvertes (une personne tranche) : l'habilitation reste `internal` le temps de connaître la
conservation et l'usage d'entraînement de Tapra ; l'ordre reste Azure puis Tapra ; l'absence de clé
laisse le repli indisponible (`not_configured`). Contrôle réel manuel, jamais lancé par pytest :
`TAPRA_API_KEY=… python platform/scripts/tapra_live_check.py` (Azure éteint, phrase derja publique).

## Règle de destination locale

« Local » est une propriété de la **destination**, jamais du nom du fournisseur.

- Une habilitation au-dessus de `internal` n'est accordée que si l'adresse réellement utilisée est
  locale : boucle locale (`127.0.0.1`, `::1`, `localhost`) ou un hôte de `INFERENCE_LOCAL_HOSTS` (vide par
  défaut). Toute autre destination est plafonnée à `internal`, quelle que soit la valeur du registre.
- Le contrôle se fait deux fois : par la barrière, sur la configuration et sans entrée-sortie ; puis
  par le client HTTP, sur les **adresses résolues**, avant toute connexion. La connexion se fait vers
  l'adresse contrôlée (pas de seconde résolution). Pour un hôte autorisé, les adresses doivent être de
  boucle locale ou privées (RFC 1918, `fc00::/7`), jamais link-local, non spécifiées, multicast ni
  publiques.
- **`http` seulement vers une adresse de boucle locale vérifiée**, pour tout appel, quel que soit son
  niveau ; sinon l'appel est refusé avant l'envoi de la clé. Conséquence : un serveur de modèles joint par
  un nom Compose (hôte autorisé, adresse privée) doit être servi en **`https`**. En `http`, il est refusé.
- TLS : certificat et nom d'hôte vérifiés contre l'hôte de l'URL configurée (SNI compris). Aucune
  redirection suivie, aucun proxy, aucune variable d'environnement lue, une connexion par requête.
- En cas de doute, l'appel est refusé, pas envoyé.

## Garde des sorties (guards)

Le module `guards` est appelé **uniquement** par `modules.guards.contract`, par `protection.py`.

**Destination non locale** (par exemple LunaRoute) : pour chaque appel, dans l'ordre
1. **pré-contrôle**, avant tout accès au cache : rédaction des données personnelles du texte de
   l'appelant, et scan de ce qui serait envoyé ;
2. **pseudonymisation**, seulement pour une tâche qui la demande ;
3. **scan de ce qui est envoyé** (voir ci-dessous) ;
4. **enregistrement dans le journal des sorties** (`guards.egress_log` : fournisseur, modèle, niveau,
   nombre de valeurs remplacées, empreinte HMAC, jamais le texte), **avant** l'envoi ;
5. envoi ; 6. restitution de la réponse, pour une tâche qui pseudonymise.

Un enregistrement par envoi, reprises comprises : une tentative qui n'est pas partie n'en écrit pas.
Si l'enregistrement échoue ou dépasse son délai, **rien n'est envoyé** à cette destination.

**Destination locale** (voir la règle ci-dessus) : rien. Ni rédaction, ni scan, ni enregistrement,
puisque rien ne sort d'AFI. Une réponse d'un modèle local n'est jamais restituée et ne touche pas guards.

**Le scan porte sur ce qui est envoyé**, pas sur ce que l'appelant a fourni : les chaînes finales
remises à l'adaptateur (chaque message, y compris le système et l'instruction de `decide`, chaque option
rendue, chaque entrée d'`embed`) sont scannées **chacune seule**, puis **toutes jointes avec une espace**
et **toutes jointes sans rien** (les deux jointures), plus chaque source de l'appelant seule. Ce sont les
mêmes objets que l'adaptateur reçoit : aucun écart entre le contrôle et l'envoi. Une valeur coupée entre
deux messages ou deux entrées d'`embed` est donc attrapée.

**Taille.** Aucune chaîne jointe ne peut dépasser 200 000 caractères (borne de guards), mesurée sur la
**requête d'origine** : une requête trop grande n'est pas sauvée par une rédaction qui la raccourcirait.

**Refus du scan.** Un refus (niveau au-dessus de l'habilitation, donnée personnelle) retire cette
destination, comme un modèle sans habilitation : la chaîne bascule sur un modèle local, sinon l'appel est
refusé (`PolicyBlocked`). Un refus sans pseudonymisation ne fait aucune entrée-sortie réseau, cache ni base.

**Une panne de guards n'envoie jamais et ne perd jamais une réponse locale.** Une panne avant la chaîne
(délai, saturation, disjoncteur ouvert, refus de la rédaction, code d'échec du scan : trop grand, trop
complexe, erreur du scanner) retire tous les modèles non locaux pour cet appel, saute le cache et écrit
une ligne du compteur de type fixe (`guard_unavailable` ou `guard_refused`) ; les modèles locaux servent
encore, et s'il n'en reste aucun l'appel est refusé. Un code d'échec rencontré dans la chaîne fait sauter
les modèles non locaux suivants (`guard_skipped`, sans ligne du compteur). Une panne de guards après qu'un
modèle local a répondu ne change pas cette réponse.

**Pseudonymisation par tâche** (`pseudonymise: true` dans le registre ; **désactivée par défaut**).
Le texte pseudonymisé déclare au moins `internal` (plancher), un texte confidentiel reste confidentiel,
`personal` est toujours refusé et le scan tourne quand même. Seule la réponse d'un modèle à qui le texte
pseudonymisé a été envoyé est restituée, avec les marqueurs émis pour cette tentative. **Pas de `stream`
pour l'instant** : `stream` sur une tâche qui pseudonymise lève `OperationMismatch` avant toute
entrée-sortie. Un appel rédigé ou pseudonymisé ne lit ni n'écrit jamais le cache.

**Cache (K1).** La décision de cache se prend sur le niveau du pré-contrôle (ce qui serait envoyé) : un
texte que le scan élève à confidentiel ou personnel ne touche jamais le cache, même servi par un modèle local.

**Étiquettes de `decide`.** Les options sont rendues `[A]`, `[B]`, ... et non `A.` : une lettre
majuscule suivie d'un point, répétée, ressemblait à un nom de personne pour le détecteur et faisait
refuser des décisions légitimes de 13 options ou plus.

**Délai.** Chaque attente de guards est bornée à **la moitié du temps restant** de l'appel : un repli
local garde toujours du temps pour s'exécuter. Les calculs de guards comptent dans l'échéance de l'appel.

### Nouveaux réglages

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `INFERENCE_GUARDS_TIMEOUT_S` | délai d'une opération de guards (borné aussi à la moitié du temps restant) | 2 |
| `INFERENCE_GUARDS_BREAKER_S` | pause des appels à guards après un échec (0 : jamais de pause) | 30 |
| `INFERENCE_GUARDS_WORKERS` | fils dédiés aux appels à guards (1 à 32) | 4 |

Nouveaux types d'erreur : `scan_refused`, `guard_refused`, `guard_unavailable`, `guard_skipped`. Aucun ne
contient de texte.

### Limites connues de la garde

- Un nom de soumissionnaire n'est reconnu que si l'appelant le passe (`known.bidders`).
- Une valeur coupée entre **deux options de `decide`** est attrapée : les options telles qu'envoyées (sans
  étiquette) sont aussi scannées, jointes par une espace et jointes sans rien, et un résultat refuse la
  destination. Coupée entre deux messages ou deux entrées d'`embed`, elle l'est aussi (jointures du jeu scanné).
- Le journal des sorties peut **sur-déclarer** après un délai dépassé (l'enregistrement a pu aboutir sans
  que l'envoi ait lieu), **jamais sous-déclarer** : il est écrit avant l'envoi.
- La règle « suite de chiffres » des identifiants de modèle (5 chiffres ou plus refusés dans un id de
  modèle du journal) est **dupliquée** de `guards` (`registry.py` la contrôle au chargement) : à garder
  alignée à la main.
- La limite de 200 000 caractères s'applique à la requête entière vers une destination externe.

## Cache et compteur

- Le cache ne reçoit jamais un appel confidentiel ou personnel. Chaque lecture et écriture est bornée
  par une limite que le service impose lui-même (pas seulement les délais du client Redis) et qui compte
  dans l'échéance de l'appel. À l'expiration, l'appel continue sans cache, et le cache est contourné
  pendant `INFERENCE_CACHE_BREAKER_S`.
- Le compteur n'ajoute qu'en file (`record` ne bloque ni ne lève) ; un fil d'écriture propre écrit dans
  `inference.calls`, vers notre seule base. File pleine : lignes abandonnées (`dropped`). Base en panne
  ou lente : lignes perdues (`lost`). Les deux sont comptées, journalisées en `WARNING` (nom de classe
  seulement) et visibles dans `health()`. Un appel refusé écrit une ligne `blocked` (tentative 0, sans
  fournisseur ni modèle) **après** la levée de l'exception.

## Garanties (G1 à G13 et garde des sorties) et leurs tests

| | Garantie | Tests principaux |
| --- | --- | --- |
| G1 | Un refus ne fait aucune entrée-sortie réseau ni appel au cache ; un fournisseur non configuré n'envoie rien | `test_guarantees.py::test_refusal_path_is_free_of_network_io`, `::test_unconfigured_provider_makes_no_network_request`, `test_guarantees_sql.py` |
| G2 | Au-dessus de `internal`, destination locale seulement ; `http` seulement vers la boucle locale ; pas de redirection | `test_locality.py`, `test_http_client.py`, `test_guarantees.py` (4 tests de destination) |
| G3 | TLS vérifié contre le nom configuré | `test_http_client_tls.py` |
| G4 | Une panne du principal bascule sur le repli sans erreur pour l'appelant | `test_guarantees.py::test_provider_failure_falls_back_without_error` |
| G5 | Jamais de cache pour un appel confidentiel ou personnel | `test_cache.py`, `test_service.py`, `test_cache_redis.py` |
| G6 | Une décision est une des options, probabilités de somme 1, choix calculé par le code | `test_decisions.py`, `test_service.py` |
| G7 | Un appel rend la main avant son échéance plus 1 s, quoi qu'il arrive | `test_http_client*.py`, `test_cache.py`, `test_guarantees.py` |
| G8 | Un flux peut basculer jusqu'au premier événement texte | `test_openai_compat.py`, `test_guarantees.py` |
| G9 | Aucun message, option, réponse, en-tête ni clé dans les journaux et les erreurs | `test_guarantees.py::test_no_payload_prompt_or_key_in_logs_or_errors`, `test_validation_privacy.py` |
| G10 | Le compteur n'affaiblit jamais un appel | `test_meter.py`, `test_guarantees.py::test_database_down_does_not_delay_or_fail_calls` |
| G11 | Une tâche change de modèle par la configuration seule | `test_guarantees.py::test_task_changes_model_by_configuration_only` |
| G12 | `stream()` lève sur l'appel lui-même, avant l'itération | `test_stream.py` |
| G13 | Le compteur ne contient aucun texte | `test_meter_sql.py` |
| L1 | Un texte non scanné n'atteint qu'une destination vérifiée locale à la connexion | `test_guards_wiring.py::test_local_by_name_resolving_remote_sends_nothing_even_when_public` |
| S1 | Toute chaîne envoyée à une destination non locale a été scannée | `test_guards_wiring.py::test_sent_strings_are_exactly_the_scanned_strings` |
| S2 | Aucun marqueur n'atteint le fournisseur (generate, decide, embed, stream, reprise, repli) | `test_guards_wiring.py::test_markers_never_reach_the_provider` |
| S3 | Le scan porte sur ce qui est envoyé, chaînes seules et deux jointures | `test_protection.py::test_split_values_are_refused`, `test_guards_wiring.py::test_adapter_receives_the_scanned_string_objects` |
| S4 | Un code d'échec (hors constat) vaut échec du pré-contrôle ; taille mesurée sur l'original | `test_guards_wiring.py::test_request_over_the_size_limit_is_f1_even_if_redaction_shrinks_it` |
| D1 | Les étiquettes de `decide` ne ressemblent à aucun détecteur | `test_decisions.py::test_instruction_renders_bracketed_labels` |
| E1 | Un enregistrement par envoi, avant l'envoi, aucun pour un appel non parti | `test_guards_wiring.py::test_one_record_per_send`, `test_guards_wiring_sql.py::test_done_when_one_record_for_a_call_that_left` |
| E2 | Un enregistrement en échec ou lent n'envoie rien | `test_guards_wiring.py::test_record_failure_sends_nothing` |
| E3 | Aucun enregistrement ne contient de texte | `test_guards_wiring_sql.py::test_egress_rows_hold_no_marker` |
| T1 | Le travail de guards est dans l'échéance de l'appel | `test_guards_wiring.py::test_slow_guards_are_bounded_by_the_call_deadline` |
| T2 | Une attente de guards prend au plus la moitié du temps restant | `test_protection.py::test_runner_limit_is_half_the_remaining_call_time` |
| G1b | Un refus du scan ne fait aucune entrée-sortie, cache activé | `test_guards_wiring.py::test_scan_refusal_with_cache_enabled_does_no_io`, `test_guards_wiring_redis.py::test_scan_refusal_with_redis_does_no_network_io` |
| K1 | Le cache se décide sur le niveau du pré-contrôle | `test_guards_wiring.py::test_text_raised_by_screen_is_never_cached_even_when_local_serves`, `test_guards_wiring_redis.py::test_text_raised_by_the_screen_is_not_written_to_redis` |
| K2 | Le pré-contrôle scanne exactement ce qui serait envoyé | `test_protection.py::test_screen_equals_sent_scan_on_13_capitalised_options` |
| F1 | Une panne avant la chaîne retire les modèles non locaux, saute le cache | `test_guards_wiring.py::test_preflight_failure_drops_external_models_and_skips_cache`; base de guards injoignable : `test_guards_wiring_sql.py::test_unreachable_guards_database_sends_nothing_external_and_local_still_serves` |
| R1 | Seule la réponse d'un modèle à qui le texte pseudonymisé a été envoyé est restituée | `test_protection.py::test_restore_uses_the_attempts_own_issues`, `test_guards_wiring_sql.py::test_pseudonymised_call_restores_through_the_real_store` |
| P1 | Plancher `internal`, `personal` refusé, pas de `stream` sur une tâche qui pseudonymise | `test_protection.py::test_declared_level_floor_is_internal`, `test_gate.py::test_stream_on_pseudonymising_task_is_refused` |

`test_guarantees.py` n'a besoin ni de PostgreSQL ni de Redis (faux serveurs sur `127.0.0.1`) : il
tourne en CI. `test_guarantees_sql.py` et `test_guards_wiring_sql.py` (vraie base de guards, un processus fils par scénario) sont marqués `integration` ; `test_guards_wiring_redis.py` a besoin de Redis (marqueur `redis`). La suite complète :
`cd platform && pytest modules/inference -rs`.

## Lecture d'image (`read_image`)

`read_image` lit le texte d'une page numérisée (PNG ou JPEG) par un modèle de vision. Règles :

- **Public seulement.** Une image n'est jamais analysée par la garde de sortie (elle ne lit que du texte) :
  elle n'est admise que si son niveau déclaré est `public`. Tout autre niveau (sans étiquette, interne,
  confidentiel, personnel) est refusé par la barrière avant tout modèle, et de nouveau par la tentative
  elle-même (`scan_refused`) avant l'envoi. Le registre n'accepte qu'un modèle de vision habilité `public`.
- **Empreinte, jamais les octets.** La clé de cache est construite sur l'empreinte SHA-256 de l'image (et
  la langue, le type, `max_tokens`), jamais sur ses octets ; l'enregistrement de sortie d'un envoi non local
  ne contient que le condensé à clé de la description canonique (type, taille, empreinte), écrit avant
  l'envoi ; une destination locale n'écrit aucun enregistrement. L'image n'apparaît dans aucun journal,
  ligne du compteur, erreur ni `repr`.
- **Désactivé par défaut.** La tâche `ocr.read_page` existe dans `registry.yaml`, mais ses modèles
  (`lunaroute.vision`, `ollama.vision`) sont `enabled: false` avec un nom provisoire : sans changement,
  un appel lève `NoModelAvailable` et rien n'est envoyé. L'activer est un changement de registre par une
  personne : un vrai nom de modèle, `enabled: true`, consigné dans la demande de fusion qui le fait.
- Le seul texte envoyé avec l'image est une consigne fixe écrite dans le code (`vision.py`) ; le texte
  lu est une sortie de modèle, donnée non fiable, jamais une instruction.

## Limites connues

- **Format LunaRoute non vérifié.** Aucune documentation ni clé n'était disponible à l'écriture.
  L'adaptateur est écrit contre le format **OpenAI-compatible** (`/chat/completions`, `/embeddings`,
  `logprobs`, flux SSE avec usage, en-tête `Authorization: Bearer`, en-tête de priorité `X-AFI-Priority`)
  et n'a été exercé que contre de faux serveurs locaux. Contrôle à faire par le détenteur de la clé :
  la forme des requêtes et réponses (URL de base se terminant par `/v1` ?), la prise en charge de
  `logprobs` (sinon `decide_mode: verbalized` dans le registre, sans changement de code), le flux avec
  usage, les embeddings et leur dimension, l'en-tête de priorité, les noms de modèles et les prix.
- **Anthropic et OpenAI : formes non vérifiées.** Aucune documentation ni clé n'était disponible à
  l'écriture ; les adaptateurs n'ont été exercés que contre de faux serveurs. Hypothèses à contrôler par le
  détenteur de la clé : Anthropic `POST {base}/v1/messages`, en-têtes `x-api-key` et `anthropic-version:
  2023-06-01`, `max_tokens` toujours envoyé, messages `system` regroupés dans le champ `system`, flux
  `content_block_delta` / `message_delta` / `message_stop` ; OpenAI `/audio/transcriptions` (multipart, champs
  `file`, `model`, `language` seulement s'il tient en deux lettres), `/audio/speech` (JSON, `response_format:
  wav`, texte de 1 à 4096 caractères). Les noms de modèles, les prix et la dimension `1536` d'`openai.embed`
  restent `to_confirm`. La liste des voix OpenAI (`OPENAI_VOICES`) est fermée et `to_confirm` : une voix
  ajoutée par le fournisseur est refusée (`client`) tant que la liste n'est pas mise à jour. Les noms
  d'environnement sont les quatre noms sans préfixe ci-dessus.
- **Journalisation des bibliothèques tierces.** Le module ne peut pas contrôler la configuration de
  journalisation des bibliothèques tierces dans le processus. Son propre code n'émet aucun message,
  option, réponse ni clé, et les appels confidentiels ou personnels ne touchent jamais le cache ; mais
  la journalisation `DEBUG` du client Redis **doit rester désactivée en production**.
- Pas de prise en charge d'un proxy ; HTTP/1.1 seulement, une connexion par requête.
- Les budgets de temps sont des estimations, réglables par les variables `INFERENCE_LIVE_*` et
  `INFERENCE_BACKGROUND_*`.
  Une requête `generate` ou `decide` peut aussi fixer `deadline_s` (0 à 600 s), un plafond sur l'appel entier
  qui ne dépasse jamais le budget de la classe et n'entre pas dans la clé du cache.
- Les textes générés et les probabilités d'une décision sont des sorties de modèle : jamais une
  échéance, une pénalité, un montant, un seuil ni un score de risque, et un choix ne remplace jamais la
  confirmation d'une personne.
- **Une future route HTTP ne doit jamais renvoyer le corps de la requête dans une réponse d'erreur de
  validation (422).** Les modèles de requête masquent leur entrée pour cette raison (une erreur de
  validation ne contient ni le message, ni les options, ni le texte soumis) ; un gestionnaire d'erreur
  qui réinjecterait le corps reçu défairait cette protection.
