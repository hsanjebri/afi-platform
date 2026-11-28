# dalila_ontology : Ontologie Dalila

Ce module construit le graphe des concepts de Dalila (RDF/OWL/SKOS), le vérifie avec le raisonneur HermiT, puis le
charge dans Fuseki. Il ne possède aucune table (`SCHEMA = None`). Les autres modules le lisent uniquement par
`modules.dalila_ontology.contract`. Aucun modèle n'est appelé ici : les faits viennent du code, les mots du vocabulaire
validé et de la base importée.

## Contenu du graphe

- Le T-box et le vocabulaire (`vocabulary/tbox.ttl`, `vocabulary/labels.yaml`) : mots génériques de chaque langue et
  dialecte (arabizi, français, anglais, arabe), en `skos:prefLabel`, `skos:altLabel` et `skos:hiddenLabel` normalisé.
- La partie générée au chargement, depuis `dalila_data` : zones visibles, leurs noms et les libellés de leurs
  commodités. Ces mots ne sont jamais committés. Les lots, surfaces, prix et titulaires n'entrent pas dans le graphe.
- Les neuf classes, deux à deux disjointes : `Zone`, `Lot`, `Governorate`, `Infrastructure`, `Utility`, `Service`,
  `ActivitySector`, `Incentive`, `Procedure`.
- La version du graphe (`owl:versionInfo`, SHA-256 déterministe) et le numéro d'import source (`dal:sourceImportRun`).

## Commandes

```
python -m modules.dalila_ontology rebuild [--json]
python -m modules.dalila_ontology check [--json]
python -m modules.dalila_ontology verify
python -m modules.dalila_ontology reasoner-selftest
```

- `rebuild` : lit les faits, construit le graphe, le fait vérifier par HermiT, puis remplace le graphe nommé en une
  seule requête.
- `check` : comme `rebuild` sans rien écrire ; sort en 1 si le graphe est incohérent.
- `verify` : une requête SPARQL doit relier les mots arabizi, français, anglais et arabe d'un lot au même concept.
- `reasoner-selftest` : lance le vrai raisonneur sur la sonde cohérente (`probes/consistent.ttl`), sur la sonde
  incohérente (`probes/inconsistent.ttl`) et sur le graphe complet assemblé depuis l'entrée synthétique
  (`probes/synthetic_abox.json`, valeurs inventées). Il réussit seulement si les réponses sont cohérent,
  incohérent, cohérent.

### Codes de sortie

| Code | Sens |
| --- | --- |
| 0 | succès |
| 1 | échec (erreur, graphe incohérent, `verify` faux, auto-test faux) ; la sortie donne le nom de l'exception et son code de raison, jamais un libellé |
| 2 | mauvaise utilisation de la ligne de commande |

## Règles

- R1 Cohérent ou rien : rien n'est écrit sans que HermiT ait jugé le graphe complet cohérent.
- R2 Remplacement du graphe entier en une seule requête.
- R3 Lecture seule : seuls SELECT et ASK, sans `SERVICE`, sans clause de jeu de données, 20 000 caractères au plus.
- R4 Appels bornés : délais, pas de redirection, 8 MiB de réponse, 1 000 lignes au plus pour `select`.
- R5 Aucun mot AFI dans git, aucune zone masquée dans le graphe.
- R6 Libellés bien formés : pas de doublon de libellé normalisé entre ressources du vocabulaire.
- R7 Version déterministe : mêmes données, même version.
- R8 Aucun appel de modèle, aucun texte de libellé ou de requête dans les journaux.
- R9 Un seul import par graphe : lecture bornée par deux `last_import()`, une relecture, sinon `ImportChanged`.
- R10 Énumération complète : `concepts()` pagine sans jamais tronquer.

## Raisonneur

HermiT tourne uniquement dans l'image Docker de la plateforme (elle contient Java), dans un processus fils tué après
`REASONER_TIMEOUT_S`. Aucun test ne lance Java : les tests utilisent un faux raisonneur. Le vrai passe par l'étape
« ontology » du smoke de l'image, qui exécute `reasoner-selftest`.

## Dialectes

Les libellés de dialecte (arabizi, darija) attendent la relecture d'un locuteur avant d'être considérés comme
validés.
