# Plan #23 : plafond d'appels simultanés et vue des coûts (module `inference`)

Issue : « Concurrency limits and cost dashboard per task and model ». Critère : **les tâches de nuit ne
prennent jamais une place prioritaire**. Dépend de #5 (registre, adaptateur LunaRoute, repli, cache, mesure).

## Décisions

- **D1 Plafond par modèle** (`ModelEntry.max_concurrent`, arbitrage du répartiteur). Une tâche partage le
  plafond du modèle qu'elle atteint ; il n'y a pas de plafond par tâche (l'issue dit « par tâche » : écart
  assumé, la vue des coûts, elle, est bien par tâche et par modèle).
- **D2 Tâche de nuit = `priority: background`.** Réserve ferme `live_reserve` (1 par défaut). Limite de
  l'arrière-plan = `max_concurrent - live_reserve` (peut valoir 0 : jamais sur ce modèle). Limite du direct =
  `max_concurrent`. Les deux classes comptent dans le même total : l'arrière-plan ne peut donc jamais occuper
  la place réservée. Le direct n'est jamais mis en file ni évincé ; le refus est immédiat.
- **D3 Refus = « busy »** : `ProviderError("busy")`, non réessayable, `run_chain` passe au modèle suivant sans
  attente. Ligne de mesure `outcome="busy"`, `attempt=0`, ni jetons ni coût ; `busy` n'est pas dans
  `FAILURE_OUTCOMES`. Pas de migration (`String(16)`).
- **D4 La place couvre l'appel au fournisseur seulement** : prise juste avant l'envoi, rendue dans `finally`,
  jamais pendant une attente de backoff. Pour `stream` : rendue à `close()`, à l'interruption, à l'épuisement
  et si le premier événement échoue.
- **D5 Deux magasins derrière une interface `Limiter`** : `MemoryLimiter` (par processus) et `RedisLimiter`
  (partagé api / worker / voice). Bail = ZSET Redis par `modèle:classe` (score = expiration, heure Redis ;
  membre = jeton aléatoire). Les clés ne contiennent que l'identifiant du modèle et la classe.
- **D6 Arbitrages du répartiteur (tous obligatoires)**
  1. Clé d'époque : si elle manque à l'acquisition (Redis redémarré ou vidé), elle est recréée avec l'heure
     Redis ; pendant `grace_s = plus grand délai d'appel + marge de bail`, **aucun arrière-plan** n'est admis
     sur un modèle limité ; le direct l'est jusqu'à `max_concurrent`.
  2. Un processus qui détient un bail Redis n'utilise jamais le repli mémoire (et inversement : pas de
     bascule vers Redis tant qu'un bail mémoire est détenu). Échec Redis avec bail détenu => « busy », direct
     compris.
  3. Toute opération Redis tient dans le budget restant de la tentative (fil borné, disjoncteur, comme
     `cache.py`). Échec ou délai => « busy » ; une libération tardive est avalée (expiration par score).
- **D7 Vue des coûts** : `cost_report()` dans le contrat, route en lecture seule `GET /inference/costs`, pas
  d'écran. Coût calculé par le code (`Decimal`), jamais par un modèle. Prix à zéro ou « à confirmer » =>
  `price_confirmed = False` (« prix non confirmé »).

## Unités

U1 registre + réglages · U2 limiteur mémoire · U3 limiteur Redis · U4 câblage (`service.py`, `runtime.py`)
· U5 rapport de coûts · U6 route API · U7 passe finale.

## Plan de QA

1. Plafond 2, réserve 1 : deux appels de nuit simultanés, le second est refusé (« busy »), un appel direct
   passe encore.
2. Plafond 1 : un appel direct occupe la place, un second direct est refusé et le modèle de repli sert.
3. Flux `stream` abandonné sans lecture : la place revient à `close()` (et au ramasse-miettes).
4. Redis arrêté en plein appel : plus de bascule mémoire tant qu'un bail Redis est tenu ; « busy » partout.
5. Redis vidé pendant qu'un appel de nuit tourne : aucun second appel de nuit avant la fin de la grâce.
6. `GET /inference/costs` sans session : refusé ; avec `since` : seules les lignes à partir de cette date.
7. Tous les prix à 0 : chaque ligne porte « prix non confirmé » et un coût nul.
