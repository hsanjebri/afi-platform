# inference

Tout appel à un modèle d'IA, pour les deux produits (Rassed et Dalila), passe par ce module, par
**nom de tâche** (`proc.legal_qa`, `dalila.route`), jamais par nom de modèle. Le module applique en
un seul endroit les règles de protection des données : une donnée confidentielle ne part jamais vers
un modèle externe, une donnée sans étiquette compte comme confidentielle, et un modèle ne produit
jamais une échéance, une pénalité, un seuil ou un score de risque.

Ce qui est construit : `generate`, `stream`, `decide`, `embed`, `list_tasks`, `list_models`, `health`.
**La parole n'est pas construite** : `transcribe` et `speak` lèvent `NotImplementedError` (liste dans
`health().details["not_built"]`).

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
Chaque modèle livré est marqué `to_confirm` (noms et prix à confirmer avec le détenteur de la clé).

## Configuration (variables d'environnement, dans `.env`, jamais dans le dépôt)

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `LUNAROUTE_BASE_URL` | URL de base du fournisseur LunaRoute (suppose le format OpenAI-compatible) | vide |
| `LUNAROUTE_API_KEY` | clé du fournisseur (secret) | vide |
| `OLLAMA_BASE_URL` | URL de base d'un serveur Ollama local | vide |
| `INFERENCE_LOCAL_HOSTS` | noms d'hôtes locaux autorisés, séparés par des virgules | vide |
| `INFERENCE_REGISTRY_FILE` | registre à utiliser | `registry.yaml` du module |
| `INFERENCE_ALLOW_FAKE` | autorise le fournisseur `fake` (tests uniquement) | `false` |
| `INFERENCE_CACHE_ENABLED`, `_TTL_S`, `_TIMEOUT_S`, `_BREAKER_S` | cache Redis, durée de vie, borne par opération, pause après échec | `true`, 86400, 0,2, 30 |
| `INFERENCE_METER` | `sql`, `memory` ou `off` | `sql` |
| `INFERENCE_METER_QUEUE_MAX`, `_FLUSH_INTERVAL_S`, `_STATEMENT_TIMEOUT_MS` | file, rythme d'écriture, délai SQL | 10000, 1, 2000 |
| `INFERENCE_LIVE_*`, `INFERENCE_BACKGROUND_*` | `CONNECT_S`, `READ_S`, `ATTEMPT_S`, `CALL_S`, `MAX_ATTEMPTS`, `BACKOFF_S` | live : 3, 20, 25, 60, 2, 0,25 ; background : 5, 90, 120, 600, 3, 2 |

Un fournisseur sans URL, ou sans clé quand elle est requise, n'est pas une erreur au démarrage : ses
appels échouent avec le type `not_configured`, sans résolution de nom ni connexion, et le repli prend
le relais. Un fournisseur sans adaptateur ne peut figurer dans le registre que désactivé.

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

## Garanties (G1 à G13) et leurs tests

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

`test_guarantees.py` n'a besoin ni de PostgreSQL ni de Redis (faux serveurs sur `127.0.0.1`) : il
tourne en CI. `test_guarantees_sql.py` est marqué `integration`. La suite complète :
`cd platform && pytest modules/inference -rs`.

## Limites connues

- **Format LunaRoute non vérifié.** Aucune documentation ni clé n'était disponible à l'écriture.
  L'adaptateur est écrit contre le format **OpenAI-compatible** (`/chat/completions`, `/embeddings`,
  `logprobs`, flux SSE avec usage, en-tête `Authorization: Bearer`, en-tête de priorité `X-AFI-Priority`)
  et n'a été exercé que contre de faux serveurs locaux. Contrôle à faire par le détenteur de la clé :
  la forme des requêtes et réponses (URL de base se terminant par `/v1` ?), la prise en charge de
  `logprobs` (sinon `decide_mode: verbalized` dans le registre, sans changement de code), le flux avec
  usage, les embeddings et leur dimension, l'en-tête de priorité, les noms de modèles et les prix.
- **Journalisation des bibliothèques tierces.** Le module ne peut pas contrôler la configuration de
  journalisation des bibliothèques tierces dans le processus. Son propre code n'émet aucun message,
  option, réponse ni clé, et les appels confidentiels ou personnels ne touchent jamais le cache ; mais
  la journalisation `DEBUG` du client Redis **doit rester désactivée en production**.
- **La parole n'est pas construite** (`transcribe`, `speak`).
- Pas de prise en charge d'un proxy ; HTTP/1.1 seulement, une connexion par requête.
- Les budgets de temps sont des estimations, réglables par les variables `INFERENCE_LIVE_*` et
  `INFERENCE_BACKGROUND_*`.
- Les textes générés et les probabilités d'une décision sont des sorties de modèle : jamais une
  échéance, une pénalité, un montant, un seuil ni un score de risque, et un choix ne remplace jamais la
  confirmation d'une personne.
- **Une future route HTTP ne doit jamais renvoyer le corps de la requête dans une réponse d'erreur de
  validation (422).** Les modèles de requête masquent leur entrée pour cette raison (une erreur de
  validation ne contient ni le message, ni les options, ni le texte soumis) ; un gestionnaire d'erreur
  qui réinjecterait le corps reçu défairait cette protection.
