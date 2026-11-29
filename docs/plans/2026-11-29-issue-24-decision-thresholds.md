# Seuils de confiance des modèles de décision, mesurés

- **Issue :** #24 (PR « Part of #24 » : le passage en direct est une étape opérateur)
- **Statut :** en cours
- **Modules touchés :** `platform/modules/inference`, `platform/modules/language`, `platform/modules/dalila_semantic`, `platform/modules/agent`, `platform/app/evaluation`, `platform/app/tests`
- **Élément du plan :** D2-08 · phase 2 · vague 3
- **Date :** 2026-11-29

## Contexte

Trois consommateurs lisent la probabilité d'une décision de modèle (`language.detect`,
`dalila.concept_decide`, `proc.briefing_route`) et chacun garde une constante provisoire
(`MODEL_ACCEPT_AT`, `MIN_DECISION_PROBABILITY`, aucun plancher pour l'agent). Aucune n'est mesurée.
« Fait quand » : les seuils du registre viennent de résultats mesurés. Règle d'or : un seuil est
calculé par du code à partir d'un jeu d'évaluation, jamais produit par un LLM.

## Conception

- Les seuils vivent dans une table `thresholds:` de premier niveau dans `registry.yaml`, **pas** dans
  `TaskSpec` : `Registry.fingerprint` alimente la clé de cache, et une nouvelle mesure viderait le cache.
- `Decision.choice` reste l'argmax. La barrière appartient aux consommateurs : `p[choix] >= valeur`
  (égalité acceptée, convention du dépôt), via l'unique fonction `meets`.
- Un bloc : `value` (0 < v ≤ 1), `model`, `model_fingerprint`, `request_fingerprint`, `basis`
  (`measured` | `simulated`), `report`, `accepted` (≥ 10).
- Un seuil est **applicable** seulement si `basis == measured` ET les deux empreintes stockées égalent
  les empreintes courantes (modèle : id, fournisseur, nom, `request_options`, `decide_mode` ; requête :
  requête de production sur une sonde fixe). Sinon le consommateur garde sa constante provisoire.
- Les blocs livrés sont `simulated` : comportement inchangé, sauf l'agent (voir risques).
- `decide_on(request, model)` : décision sur un modèle nommé, même barrière de protection (niveau,
  confidentialité, retrait des données personnelles), sans repli, sans cache. Un garde AST interdit son
  usage hors `inference` et `app/evaluation`.
- Dérivation (`app/evaluation/thresholds.py`) : plus petite valeur candidate dont la précision atteint
  la cible (0,90, à confirmer) sur au moins 10 réponses acceptées ; sinon `None`.
- Le banc d'essai construit ses requêtes avec les constructeurs de production
  (`build_decide_request`) : il mesure ce que la production envoie.

Alternatives écartées : barrière dans `service.decide` (change la sémantique de `Decision`) ; constantes
par consommateur (statu quo, non mesuré). Suite possible : calibration (Platt / isotonique), hors périmètre.

## Unités

U0 plan · U1 schéma et chargement · U2 empreintes, applicabilité, `meets` · U3 `decide_on` et garde AST ·
U4 dérivation · U5 constructeurs de requêtes (language, dalila_semantic, agent) · U6 banc d'essai ·
U7 consommateur language · U8 consommateur dalila_semantic · U9 consommateur agent · U10 données du registre.

## Reste après fusion (opérateur)

- Fournir des jeux non synthétiques publics ou internes sans données personnelles et faire évoluer le chargeur,
  qui n'accepte aujourd'hui que des jeux synthétiques ; puis lancer le banc en direct (`--live`). Les jeux
  synthétiques sont refusés avant tout appel et ne peuvent pas produire de seuil `measured`.
- Activer un troisième modèle de décision (`anthropic.chat` / `openai.chat`, déjà déclarés, désactivés).
- Route de l'assistant juridique : issue de suite.

## Risques

- L'agent (U9) change le comportement : une probabilité de 0,34 n'achemine plus en silence, un plancher
  provisoire de 0,5 (`to_confirm`) pose une question de clarification. À valider par un humain.
- Coordination avec #21 : les deux touchent `contract.py`, `service.py`, `registry.yaml` d'inference.

## Plan de test (QA)

Tests unitaires avec bornes (valeur 0, 1, 1+ε ; 9 et 10 acceptées ; précision 0,90 exacte et 0,899 ;
probabilité exactement au seuil et seuil − 1e-4) ; empreintes périmées non applicables ; seuil
`simulated` jamais appliqué ; `decide_on` refuse le confidentiel vers un modèle externe. Commande :
`cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest -q` et `lint-imports`.
