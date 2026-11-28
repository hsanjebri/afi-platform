# dalila_data : Données AFI

Schéma PostgreSQL `dalila_data`. Il contient la copie typée de l'export de la base de l'AFI (zones, lots, contours,
services, commodités, documents, indicateurs, tables du chatbot). Les autres modules Dalila le lisent uniquement par
`modules.dalila_data.contract`.

## Données Dalila

Le dump `data/dalila/afi.sql` est confidentiel : il n'est jamais modifié, jamais copié dans le code, les tests ou la
documentation. Les tests lisent seulement ses définitions de tables (noms, colonnes, types).

### Une seule commande

```
sh docker/dalila/rebuild.sh
```

À lancer depuis la racine du dépôt. Il faut Docker et le dump à son emplacement (`DALILA_DUMP_FILE`, par défaut
`data/dalila/afi.sql`). Deux étapes :

- étape A (Docker, services dans `docker/dalila/import.compose.yml`, images épinglées par empreinte) : MariaDB jetable
  charge le dump sans le modifier, puis pgloader le copie dans le schéma de passage `dalila_data_staging` ;
- étape B (notre code, `python -m modules.dalila_data rebuild`) : contrôle la structure, analyse chaque valeur en
  Python, puis remplace les tables typées dans une seule transaction.

Le mot de passe de la base jetable est généré à chaque lancement et jamais affiché ; une valeur donnée dans
`DALILA_MARIADB_PASSWORD` est gardée si elle ne contient que des lettres et des chiffres, refusée sinon (code 1). Le dump
doit être lisible par les autres (`chmod o+r <dump>`) : l'import s'exécute sous l'uid 10001 et MariaDB lit le fichier
sous son propre utilisateur ; sinon le script s'arrête avant tout appel à Docker (code 1). Avec une étiquette d'images
par copie du dépôt, exporter d'abord `export $(scripts/docker/checkout-env.sh)`.

### Codes de sortie

| Code | Sens |
| --- | --- |
| 0 | les nouvelles données sont validées (commit) |
| 1 | l'import a échoué : les tables Dalila sont inchangées |
| 3 | un autre import est en cours (verrou) : rien n'a été touché |

Après le commit, plus rien ne fait échouer la commande : un nettoyage qui échoue donne un avertissement
(`warning:`), et le lancement suivant retire les restes ; une sortie standard fermée (tube sans lecteur) est ignorée
et le code reste 0. Seule exception : le processus tué entre le commit et la sortie, qui ne rend aucun code.

Limite : `sh docker/dalila/rebuild.sh` est la seule façon prise en charge de lancer un import. Démarrer directement
le service `dalila-import` avec Compose demande les deux fichiers (`-f docker-compose.yml -f docker/dalila/import.compose.yml`)
et `DALILA_MARIADB_PASSWORD`, et saute le verrou du script : l'étape de chargement pourrait vider le schéma de
passage sous un import en cours, qui échouerait alors avec les tables inchangées.

### Garanties

- Atomique (G1) : en cas d'échec avant le commit, tout est annulé ; les lecteurs voient l'ancien état jusqu'au commit.
- Répétable (G3) : deux imports des mêmes données donnent les mêmes tables et le même `content_sha256` ; seule la
  table `import_runs` gagne une ligne.
- Le schéma de passage ne survit pas à la commande (G5) : il est supprimé après succès comme après échec, et
  `rebuild.sh` supprime aussi un reste éventuel avant l'étape A.
- Un seul import à la fois : un second est refusé (code 3), jamais mis en file.

Les géométries illisibles ne sont jamais corrigées ni devinées : elles sont enregistrées avec leur statut et comptées.
Les tables à données personnelles (porteurs de lots, chatbot) ne sont pas exposées par le contrat.

### Rapport

```
python -m modules.dalila_data report
```

Le rapport ne contient que des noms de tables et de colonnes, des types de problèmes et des comptages, jamais le
contenu d'une ligne.

## Tests

- `pytest modules/dalila_data/tests/test_dump_layout.py -rs` : compare les définitions de tables du dump avec
  `STAGING_LAYOUT`. Marqué `dalila_dump` : ignoré (skip accepté) quand le dump est absent, par exemple dans l'image
  Docker.
