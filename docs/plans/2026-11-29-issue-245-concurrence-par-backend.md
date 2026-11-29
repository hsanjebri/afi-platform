# Plan — issue #245 : limite de concurrence par serveur, `live` avant `background` (inference)

- **Issue :** #245 (liée à #43 et #5)
- **État :** implémenté (U1 à U4) ; vérification humaine à faire
- **Module touché :** `platform/modules/inference` (+ `platform/kernel/config.py` pour les réglages)
- **Base :** `0c38e64`
- **Date :** 2026-11-29

## Problème

Le runtime n'a ni limite de concurrence, ni file, ni trace des appels en cours. La priorité `background` ne change
que les délais, les tentatives et un en-tête. Un appel `background` peut donc retarder une réponse `live` quand les
deux partagent un serveur, par exemple un Ollama local qui traite une requête à la fois. Pour #43 (analyse de
conversation Dalila), le risque résiduel est qu'un appel `background` en cours retarde un appel `live` jusqu'à son
délai maximal, et que le visiteur reçoive le texte de secours.

## Décision de design

- **Serveur = clé fournisseur** (`rt.adapters[provider]`). Le limiteur est un `threading.Condition` : pas de thread
  propre (`test_runtime` compte les threads), aucune E/S, aucun appel réseau. Il ne voit ni ne journalise aucun
  prompt, aucune réponse, aucune donnée personnelle : seulement fournisseur, priorité et compteurs.
- **État par processus** (documenté) : `api`, `worker` et `voice` ne se voient pas. Un compteur partagé par Redis est
  hors périmètre.
- **Défaut sans changement** : `INFERENCE_BACKEND_CONCURRENCY=0` (illimité) garde le comportement actuel.

Une simple file prioritaire ne suffit pas (limite 1 et `background` déjà en cours : le `live` attend). Trois règles :

1. **Deux files.** Une place libérée va au `live` en attente avant tout `background` ; un `background` n'est admis que
   si aucun `live` n'attend.
2. **Préemption.** Un `live` qui arrive sur un serveur saturé par du `background` en cours fait abandonner le
   `background` le plus récent (un par `live` en attente, `Budget.abort`, un `threading.Event`). Le `background`
   abandonné lève `ProviderError("preempted")` et est remis en file **sans consommer de tentative**, dans son délai
   `background_call_s`.
3. **Adaptateur sans abandon** : plafond `INFERENCE_BACKGROUND_HOLD_MAX_S` sur la tentative `background` d'un serveur
   limité. L'attente maximale d'un `live` est cette borne (et `INFERENCE_QUEUE_WAIT_MAX_S` si elle est plus petite).

L'attente d'une place est décomptée de `call_s` ; le `Budget` est calculé **après** l'attente. La place est rendue
dans un `finally` (`BaseException` aussi). Pour un flux, la place est gardée jusqu'à la fermeture de `_ChunkStream`
(fin, `close`, erreur, ramasse-miettes), jamais rendue au premier morceau.

## Unités (une par commit)

| Unité | Contenu | Tests |
|---|---|---|
| U1 | `InferenceSettings` (`backend_concurrency`, `backend_concurrency_overrides`, `queue_wait_max_s`, `background_hold_max_s`) ; `ErrorKind` += `busy`, `preempted` ; `Budget.abort` | `test_settings`, `test_provider_error`, `test_meter` |
| U2 | `limiter.py` : `BackendLimiter`, `Limiters`, `Slot`, `LimiterState`, `LimiterBusy` | `test_concurrency_limit.py` |
| U3 | `run_chain(acquire=, adopt=)`, `ClassPolicy.priority`, `_serve` et `stream`, `Runtime.limiters`, client HTTP qui lit `budget.abort`, `supports_abort` (openai_compat, fake), `describe()`/`health()` | `test_concurrency_wiring.py`, `test_concurrency_resilience.py`, `test_http_client.py`, `test_fake_adapter.py` |
| U4 | ce document et le README du module | — |

## Tests (bornes comprises)

Limite 1 ; n-1, n, n+1 appelants ; saturation ; `background` déjà en cours ; délai exactement atteint et déjà
dépassé ; place libre accordée quel que soit le délai ; double `release` ; `BaseException` ; limite 0 ; aucun thread
démarré. **Preuve du ticket** (`test_live_never_queued_behind_background_single_slot`) : un faux serveur à une place,
lent, un `background` en vol : le `live` répond sans attendre la fin du `background`, qui se termine ensuite, une
seule requête `background` aboutissant, jamais deux appels simultanés sur la place.

## Ce qui pourrait casser en silence

- Fuite de place (flux abandonné, `BaseException`) : serveur gelé. Couvert par `test_stream_dropped_releases_slot`,
  `test_slot_released_on_base_exception`.
- Place rendue au premier morceau : limite fausse. Couvert par `test_stream_holds_slot_until_close`.
- `Budget` calculé avant l'attente : délai déjà dépassé. Couvert par `test_wait_counts_against_call_s`.
- Préemption qui boucle : un `live` continu affame le `background`, qui finit en `busy` à `background_call_s`
  (`test_requeue_loop_ends_at_the_call_deadline`, `test_background_wait_ends_busy_at_call_s`).
- Adaptateur sans abandon : l'attente du `live` vaut la borne, pas zéro.
- État par processus seulement ; deux fournisseurs sur un même hôte ne partagent pas de limite.

## Plan de QA

1. Défaut : ne rien régler, vérifier qu'une conversation Dalila et une analyse en arrière-plan se comportent comme avant.
2. `INFERENCE_BACKEND_CONCURRENCY_OVERRIDES={"ollama": 1}` sur un Ollama local : lancer une analyse `background`
   longue, poser une question dans le widget : la réponse arrive sans attendre la fin de l'analyse, qui reprend après.
3. Saturer le serveur avec des appels `live` : le suivant tombe en `busy` après `INFERENCE_QUEUE_WAIT_MAX_S` et le
   modèle de repli (ou le texte de secours) répond.
4. `health()` : `limiters` montre `running`, `waiting_live`, `waiting_background` par fournisseur limité.
5. Lancer `api` et `worker` ensemble avec une limite de 1 : constater qu'ils ne se voient pas (limite par processus).
