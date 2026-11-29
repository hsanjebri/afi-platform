# dalila_semantic : compréhension des mots du visiteur

Ce module relie les mots d'un visiteur aux concepts de l'ontologie Dalila, exécute des requêtes SPARQL validées
(committées) et cherche dans la base de connaissances par le sens. Il possède une table (schéma `dalila_semantic`,
l'état de l'index des concepts). Les autres modules le lisent uniquement par `modules.dalila_semantic.contract`.
Les faits viennent du code, les choix d'un modèle de décision, les mots du vocabulaire validé.

## Les cinq fonctions

- `map_concepts(text, *, variety=None)` : relie le texte à des concepts (étape de compréhension).
- `zones_for(features)` : codes des zones qui portent tous les équipements demandés, par un modèle de requête
  SPARQL committé exécuté par `dalila_ontology`. Aucun modèle n'écrit de SPARQL.
- `search_knowledge(question, *, k=5)` : recherche par le sens dans la collection `dalila_sources` seulement. La table de
  connaissances du dump (`chatbot_knowledge`) est hors périmètre : elle est traitée dans la demande #171. Les extraits
  sont des données non fiables : à envelopper avant tout modèle.
- `sync_concepts(*, force=False)` : indexe les concepts de l'ontologie chargée dans la collection `dalila_concepts`
  de `retrieval`, puis enregistre la version (l'état en dernier).
- `health()` : une lecture bornée de la table d'état ; `degraded` si elle est illisible, ne lève jamais.

## Pipeline de `map_concepts`

1. Préparation du texte : retrait des caractères de contrôle et des substituts isolés ; les mots gardent leurs signes
   combinants (arabe vocalisé, accents décomposés) et les chiffres arabizi.
2. Lecture encadrée par deux `version()` de l'ontologie : catalogue, passe exacte, état de l'index, recherche. Une
   relecture si les versions diffèrent, sinon `unavailable` avec `ontology_changed`.
3. Passe exacte (code, sans modèle) : n-grammes de 1 à 3 mots, 64 recherches au plus, par `match_label`.
4. Passe sémantique : recherche d'embeddings (BGE-M3, local) seulement si l'index est à la version lue ; liste
   restreinte de 8 concepts au plus.
5. Décision à choix fermé : 2 tours au plus de la tâche `dalila.concept_decide`, option « aucun de ces concepts »
   comprise. Un choix n'est retenu qu'à 0,5 de probabilité ou plus.
6. Suggestions (3 au plus) quand la décision ne peut pas conclure, pour une question à boutons côté agent.

## Commande

```
python -m modules.dalila_semantic sync [--force]
```

L'étape est chaînée après la reconstruction de l'ontologie dans `docker/dalila/rebuild.sh`, en avertissement seulement :
un échec n'altère pas le code de sortie de l'import. Sans index à la version courante, la passe sémantique est
sautée et seule la passe exacte répond.

## Règles

- R1 Aucun choix hors de la liste fermée : option offerte, pas « aucun », probabilité d'au moins 0,5.
- R2 Aucune donnée personnelle ne part vers un modèle : chaque chaîne envoyée (requêtes, libellés et titres indexés,
  consigne, message du visiteur, options) passe par `guards.redact_personal_data` en dernière étape ; si le retrait
  échoue, aucun appel n'est fait.
- R3 Modèles locaux seulement : le texte du visiteur est envoyé au niveau `confidential`.
- R4 Jamais d'exception pour une panne de fournisseur : seul `InputRefused` pour une entrée invalide ;
  `zones_for` lève `SemanticUnavailable(reason)`.
- R5 Une seule version de l'ontologie par réponse, une relecture, puis `ontology_changed`.
- R6 L'état est écrit en dernier ; une seule synchronisation à la fois (verrou consultatif PostgreSQL), sinon `busy`.
- R7 Appels bornés : 2 tentatives, 2 appels d'embedding et 2 appels de décision au plus par message.
- R8 Aucun texte de visiteur, libellé, option ou extrait dans les journaux : des comptes et des codes de raison.
- R9 Sortie déterministe : mêmes entrées et mêmes réponses des fournisseurs, même résultat.

## Codes de raison

`ontology_unavailable`, `ontology_not_loaded`, `ontology_changed`, `concept_index_stale`, `index_unavailable`,
`embedding_unavailable`, `redaction_failed`, `query_refused`, `text_truncated`, `decision_unavailable`,
`decision_uncertain`, `lookups_capped`.

## Tâches d'inférence et pannes

- `retrieval.embed` (modèle local `ollama.bge-m3`) : passe par `retrieval`. Sans modèle d'embedding, la passe
  sémantique est sautée (`embedding_unavailable`) et les correspondances exactes répondent.
- `dalila.concept_decide` (opération `decide`, `ollama.chat`, aucun repli, local seulement, niveau `confidential`) :
  sans modèle de décision, la liste restreinte devient des suggestions (`decision_unavailable`).
- La tâche `dalila.route` n'est pas utilisée ici : son modèle principal est externe, inadapté au texte brut d'un visiteur.

## Connaissances du dump (#177)

La base de questions et réponses de l'ancien chatbot de l'AFI est indexée dans la collection `dalila_knowledge`, au
niveau `confidential` (code en dur, jamais lu depuis l'entrée), donc jamais envoyée à un modèle externe.

- `python -m modules.dalila_semantic sync-knowledge [--force] [--json]` lit `dalila_data.list_knowledge_redacted()`,
  qui ne livre que les lignes actives, expurgées et **relues par une personne** (fichier `knowledge_review.json` de
  `dalila_data`). Fichier vide : rien n'est indexé (`indexed`, `documents: 0`).
- Chaque document est expurgé une seconde fois sur le texte exact qui est embarqué. Citation : `table`, `id`,
  `import_run_id`, `content_sha256`, `reviewed_on` et `kind: internal` (anciennes réponses de l'AFI, ni loi ni
  contrat). Jamais `source_log_id` ni `created_by`.
- Les lignes qui sortent de l'export (devenues inactives, non relues, modifiées, retirées) sont supprimées de
  l'index (`deleted`). État dans `dalila_semantic.knowledge_index`, verrou propre ; l'état est écrit en dernier.
  Après une remise à zéro de cette table, relancer avec `--force`.
- `search_knowledge` cherche d'abord `dalila_sources`, puis `dalila_knowledge`, en alternance. Chaque passage porte son
  `level` : un passage `confidential` ne va qu'à un modèle local (à respecter par #30).
- Codes de raison : `source_unavailable`, `redaction_failed`, `embedding_unavailable`, `index_unavailable`,
  `state_unavailable`. Codes de sortie : 0 `indexed` ou `up_to_date` ; 1 `not_imported`, `busy`, `failed`.
