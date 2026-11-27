# Module `retrieval`

## Objet

Trouver un passage et dire d'où il vient. Les documents sont découpés en morceaux, vectorisés par
le module `inference` (tâche `retrieval.embed`, BGE-M3 servi localement par Ollama), stockés dans
PostgreSQL avec pgvector, puis recherchés par une recherche hybride : similarité cosinus et texte
intégral PostgreSQL (configuration `simple`), fusionnés par *reciprocal rank fusion* (RRF).
Chaque résultat (`Hit`) porte la source et les métadonnées de citation du document.

Le module ne génère jamais de texte : il ne fait aucun appel `generate`. Les extraits sont
renvoyés comme des données.

## Règles

- **Niveau de donnée.** Chaque document porte un niveau ; sans niveau, il est `confidential`.
  Les morceaux sont vectorisés au niveau du document, sans mélange de niveaux dans une requête.
  Un document `personal` est refusé : les données personnelles sont retirées avant l'indexation.
  Une requête est vectorisée au niveau le plus élevé de la collection (l'appelant peut seulement
  l'élever avec `level`). Une collection vide renvoie `[]` sans appel au modèle.
- **Pas de repli externe.** `retrieval.embed` n'a que le modèle local `ollama.bge-m3` : aucun texte
  de document ne quitte la plateforme par cette tâche.
- **Citations.** `source` est obligatoire ; `source`, `title` et `citation` sont copiés tels quels
  dans chaque morceau et chaque `Hit`. Un morceau ne chevauche jamais deux documents.
- **Référence du modèle.** Chaque morceau stocke (id du registre, nom chez le fournisseur,
  dimensions). Une collection n'a qu'une seule référence ; l'indexation ou la recherche avec une
  autre référence est refusée (`EmbeddingModelMismatch`), jamais mélangée.
- **Ré-indexation.** Indexer à nouveau le même `(collection, id)` remplace ses morceaux dans une
  seule transaction ; en cas d'échec, les anciens morceaux restent.
- **Instantané.** La recherche lit profil, candidats et passages dans une transaction en lecture
  seule `REPEATABLE READ`. Aucune transaction n'attend un appel au modèle.
- **Déterminisme.** À entrées et contenu égaux, le résultat est identique (égalités départagées par
  `(document_id, chunk_index)`).
- **Rien du contenu dans les erreurs.** Les erreurs et les journaux ne portent ni texte, ni titre,
  ni source, ni citation, ni requête : seulement des identifiants, positions, compteurs, noms
  d'opération et noms de classes d'exception. Les paramètres SQL ne sont pas journalisés.

## Table

`retrieval.chunks` (clé `collection, document_id, chunk_index`) : `source`, `title`, `level`,
`citation` (jsonb), `metadata` (jsonb, filtre par égalité exacte), `excerpt`, `embedding`
(`vector` sans dimension fixe), `model_id`, `model_name`, `dimensions`, `tsv` (colonne générée,
index GIN). Pas d'index approximatif (HNSW) : la recherche vectorielle est un parcours exact,
déterministe.

## Contrat (`contract.py`)

- `index(documents) -> IndexReport`
- `search(query, collection, k=5, filters=None, level=None) -> list[Hit]`
- `delete_documents(collection, document_ids) -> int`
- `health()` : lit seulement le registre, n'ouvre aucune connexion à la base.

## Déploiement : Ollama et bge-m3

1. Installer Ollama sur la machine (ou le service) qui sert les embeddings.
2. `ollama pull bge-m3`.
3. Renseigner `OLLAMA_BASE_URL` avec le préfixe compatible OpenAI `/v1`, par exemple
   `http://localhost:11434/v1`.
4. Si Ollama tourne sous un nom de service Compose, ajouter `INFERENCE_LOCAL_HOSTS=<hôte>`.
   Sans destination locale, toute vectorisation confidentielle est refusée par la porte
   d'`inference` (`PolicyBlocked`).

Changer de modèle d'embedding (id ou nom dans le registre) impose de ré-indexer tous les documents
de chaque collection, ou de les supprimer avec `delete_documents`, avant de pouvoir rechercher.

## Limites

- **Pas de racinisation.** La configuration `simple` ne fait aucune racinisation : en arabe, une
  forme avec préfixe attaché (و, ال) ne correspond pas à sa forme nue dans la moitié texte
  intégral de la recherche. La moitié vectorielle couvre le sens.
- Pas de reranking ni d'index approximatif ; la qualité avec le vrai BGE-M3 est mesurée ailleurs
  (jeux d'évaluation), pas par les tests du module (embedder factice déterministe).
- Pas de route HTTP : elle viendra avec le premier consommateur, qui décidera des droits d'accès.
- Le corpus juridique n'est pas dans ce module (`proc_legal`).
