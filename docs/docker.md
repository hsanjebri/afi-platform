# Pile Docker

Ce document décrit la pile Compose complète (base, Redis, API, worker, voix, web, Fuseki), les images, la
commande unique de chargement des données, les contrôles de santé, les scripts de construction et de test,
et les limites connues. Aucune donnée AFI et aucun secret ne se trouvent dans les images ni dans ce document.

## Démarrer depuis une machine propre

```bash
cp .env.example .env
docker compose up -d --wait
```

`--wait` rend la main quand tous les services de longue durée sont sains. Services démarrés :

| Service | Rôle | Port publié (hôte) |
| --- | --- | --- |
| `postgres` | PostgreSQL + pgvector (image `afi-postgres`) | 5433 |
| `redis` | Redis (événements, Celery) | 6379 |
| `fuseki` | Apache Jena Fuseki, graphe de l'ontologie Dalila (réseau interne `semantic`, voir plus bas) | aucun |
| `migrate` | exécute les migrations puis s'arrête (une fois) | aucun |
| `api` | API FastAPI | 8000 |
| `worker` | Celery avec le planificateur (alertes à 07:00, heure de Tunis) | aucun |
| `voice` | ébauche du point d'entrée voix | aucun |
| `web` | interface Next.js | 3000 |

Le service `load` n'est pas démarré par `up` : il appartient au profil `tools` et se lance à la demande.

Adresses : interface web http://localhost:3000, API http://localhost:8000 (`/health`, `/ready`).

La pile atteint l'état sain **sans aucune clé de fournisseur de modèle** : `LUNAROUTE_API_KEY` et les autres
variables d'inférence restent vides dans `.env.example`. Sans fournisseur, les fonctions qui demandent un
modèle de langage (formulation des réponses, explications en langage naturel) ne sont pas disponibles.
Les calculs (délais, pénalités, risques) viennent du code et fonctionnent sans modèle. Sans super
administrateur (`IDENTITY_SUPERADMIN_EMAIL` et `IDENTITY_SUPERADMIN_PASSWORD` vides), personne ne peut se
connecter tant que ces deux variables ne sont pas renseignées dans `.env`.

Arrêt :

```bash
docker compose down
docker compose down -v
```

La seconde forme supprime aussi les volumes (base, Fuseki, et ceux de Langfuse s'il a été démarré) : les données chargées et les traces sont perdues. Profil Langfuse : [docs/langfuse.md](langfuse.md).

## Variables

Toutes sont facultatives ; les valeurs par défaut sont celles de `.env.example`.

| Variable | Défaut | Effet |
| --- | --- | --- |
| `AFI_IMAGE_TAG` | `dev` | étiquette des images construites : `afi-platform`, `afi-postgres`, `afi-web` |
| `COMPOSE_PROJECT_NAME` | nom du dossier | nom du projet Compose (conteneurs, réseau, volumes) |
| `AFI_BIND_ADDRESS` | `127.0.0.1` | adresse d'écoute des ports publiés ; `127.0.0.1` = ce poste seulement |
| `POSTGRES_HOST_PORT` | `5433` | port hôte de PostgreSQL |
| `REDIS_HOST_PORT` | `6379` | port hôte de Redis |
| `API_HOST_PORT` | `8000` | port hôte de l'API |
| `WEB_HOST_PORT` | `3000` | port hôte de l'interface web |
| `AFI_DATA_DIR` | `./data/rassed` | dossier monté en lecture seule dans `load` seulement |
| `AFI_ENV_FILE` | `.env` | fichier de configuration lu à l'exécution par les services de la plateforme |
| `DALILA_DUMP_FILE` | `./data/dalila/afi.sql` | dump Dalila, monté en lecture seule par l'import Dalila seulement ; doit être lisible par l'uid 10001 |
| `DALILA_MARIADB_PASSWORD` | vide | mot de passe de la base jetable de l'import Dalila ; vide = généré à chaque lancement, jamais affiché ; sinon lettres et chiffres seulement |
| `FUSEKI_ADMIN_PASSWORD` | vide | mot de passe admin de Fuseki ; vide = 16 octets aléatoires à chaque démarrage, jamais affichés ; sinon lettres et chiffres seulement |
| `DALILA_ONTOLOGY_STORE` | `fuseki` | magasin de l'ontologie Dalila : `fuseki` (graphe dans Fuseki) ou `memory` (tests) |
| `DALILA_ONTOLOGY_FUSEKI_URL` | `http://fuseki:3030/ds` | jeu de données Fuseki, joignable depuis les conteneurs de la plateforme seulement |
| `DALILA_ONTOLOGY_QUERY_TIMEOUT_S` | `10` | délai d'une requête SPARQL, en secondes |
| `DALILA_ONTOLOGY_LOAD_TIMEOUT_S` | `60` | délai de l'écriture du graphe, en secondes |
| `DALILA_ONTOLOGY_HEALTH_TIMEOUT_S` | `2` | délai du contrôle de santé du magasin, en secondes |
| `DALILA_ONTOLOGY_REASONER_TIMEOUT_S` | `120` | délai du raisonneur HermiT, en secondes ; au-delà, son processus est tué |
| `DALILA_ONTOLOGY_REASONER_MEMORY_MB` | `1024` | mémoire accordée au raisonneur, en Mo |
| `AFI_LOG_LEVEL` | `INFO` | niveau des journaux JSON de la plateforme |
| `AFI_TELEMETRY_TRACES` | `none` | exportateur des traces : `none` (aucun), `console` (sortie standard) ou `otlp` |
| `AFI_TELEMETRY_METRICS` | `none` | exportateur des métriques : `none`, `console` ou `otlp` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://jaeger:4318` | point de terminaison OTLP, utilisé seulement avec `otlp` |
| `JAEGER_UI_HOST_PORT` | `16686` | port hôte de l'interface Jaeger (profil `observability`) |

Les variables `DALILA_ONTOLOGY_*` sont commentées dans `.env.example` ; sans elles, les défauts de la colonne s'appliquent.

Le seul mot de passe par défaut du fichier Compose lui-même est `afi_local` (base locale, port lié à
`127.0.0.1`), utilisé quand `POSTGRES_PASSWORD` n'est pas défini. Mais après `cp .env.example .env`, le mot de
passe PostgreSQL est la valeur d'exemple de ce fichier, `change_me` : un mot de passe de remplissage, à changer
dans `.env` pour tout usage hors d'un poste local.

Régler `AFI_BIND_ADDRESS` sur une adresse autre que de bouclage expose au réseau Redis (qui n'a pas de mot de passe) et PostgreSQL (avec le mot de passe local de remplissage).

### Une étiquette et un nom de projet par copie du dépôt

Avec l'étiquette par défaut `dev`, deux copies du dépôt qui construisent en même temps écrasaient
chacune les images de l'autre. `scripts/docker/checkout-env.sh` affiche une étiquette et un nom de projet
propres à la copie (stables pour elle, distincts entre deux copies) :

```bash
scripts/docker/checkout-env.sh
export $(scripts/docker/checkout-env.sh)
```

Il affiche `AFI_IMAGE_TAG=<nom>-<hash8>` et `COMPOSE_PROJECT_NAME=afi-<nom>-<hash8>`, où `<hash8>` vient du
chemin réel de la copie. Un dossier peut être passé en argument : `scripts/docker/checkout-env.sh <dossier>`.

## Charger les données

Une seule commande :

```bash
docker compose run --rm load
```

Options (ajoutées après `load`) :

| Option | Effet |
| --- | --- |
| `--json` | résultat en JSON : `origin`, `form`, `provenance`, `as_of`, `tender_lots`, `plan_items` |
| `--data-dir <dossier>` | dossier à lire dans le conteneur (défaut : `/srv/afi-data`, où `AFI_DATA_DIR` est monté) |

Exemple : `docker compose run --rm load --json`.

### Ce qui est chargé

La commande charge ce qui existe : le suivi des appels d'offres et le plan annuel de Rassed. `load` ne charge
pas les données de Dalila : voir « Données Dalila » plus bas.

Le dossier monté (`AFI_DATA_DIR`) détermine la forme, d'après les fichiers seulement, dans cet ordre :

1. `clean/tenders_2026.json` et `clean/plan_2026.json` présents : forme **clean**, chargée telle quelle ;
2. sinon `raw/suivi_ao_2026.xlsx` et `raw/plan_previsionnel_2026.xlsx` présents : forme **raw**. Les deux
   classeurs sont copiés dans un dossier temporaire, `clean/` y est régénéré, puis chargé ; le dossier monté
   n'est jamais écrit ;
3. sinon, si un seul de ces quatre fichiers existe : le dossier est **ambigu**, code de sortie 3 ;
4. sinon : un **jeu synthétique** est généré, puis chargé.

L'origine est indépendante de la forme : « synthétique » si le dossier contient `SYNTHETIC.md` ou si le jeu est
généré, « AFI » sinon. Un jeu synthétique est toujours présenté comme « jeu synthétique (simulé), aucune
donnée AFI ». La sortie ne contient que des libellés et des comptes, jamais une ligne de données.

Pour utiliser les fichiers d'AFI, indiquez leur dossier dans `.env` (`AFI_DATA_DIR=<dossier>`) ou dans
l'environnement avant la commande. Le dossier est monté en lecture seule.

### Idempotence

Relancer la commande donne le même état : le chargement remplace les tables en une seule transaction.

### Refus d'une base qui n'est pas celle de la pile

La commande refuse d'écrire dans une base qui n'est pas celle de la pile. Elle le sait grâce à un marqueur
(`afi.stack = 'compose'`) inscrit dans le catalogue de PostgreSQL (`pg_db_role_setting`) par le script
d'initialisation de l'image `afi-postgres`, **une seule fois, à la création du volume**. La commande lit ce
catalogue, jamais un réglage de session, qu'une option de connexion pourrait imiter. Elle refuse aussi toute
option de connexion (`options` ou `service` dans l'URL, `PGOPTIONS`, `PGSERVICE`).

Un volume créé avant l'existence du marqueur est refusé (code 2). Deux issues :

```bash
docker compose exec postgres psql -U afi -d afi -c "ALTER DATABASE afi SET afi.stack = 'compose'"
docker compose down -v
```

La première adopte la base existante, depuis le conteneur de la pile ; la seconde repart d'un volume neuf
(données perdues).

### Codes de sortie

| Code | Sens |
| --- | --- |
| 0 | chargé |
| 1 | erreur (par exemple migrations non faites) |
| 2 | ce n'est pas la base de la pile (marqueur absent) |
| 3 | dossier de données ambigu (un fichier de la paire manque) |
| 4 | options de connexion refusées |

### Données Dalila

Le dump de la base Dalila (confidentiel, jamais modifié) se charge avec une seule commande, depuis la racine du
dépôt. C'est la seule façon prise en charge de l'importer :

```bash
sh docker/dalila/rebuild.sh
```

Elle demande Docker et le dump à son emplacement (`DALILA_DUMP_FILE`, par défaut `./data/dalila/afi.sql`). Deux
étapes : l'étape A (Docker) charge le dump dans une base MariaDB jetable, puis pgloader le copie dans un schéma de
passage ; l'étape B (code Python) contrôle la structure, analyse chaque valeur et remplace les tables typées de
Dalila en une seule transaction.

- Les services de l'étape A sont dans `docker/dalila/import.compose.yml`, un fichier à part : ils sont invisibles
  pour `docker compose up`, qui ne lit que `docker-compose.yml`. Ne les démarrez pas à la main : le script
  prend un verrou et nettoie le schéma de passage.
- Le dump doit être lisible par les autres (`chmod o+r data/dalila/afi.sql`), car l'import s'exécute sous un
  utilisateur sans droits particuliers (uid 10001) et MariaDB lit le fichier sous son propre utilisateur. Sinon le
  script s'arrête avant tout appel à Docker, code 1.
- Le mot de passe de la base jetable est généré à chaque lancement et jamais affiché. Pour en imposer un,
  définissez `DALILA_MARIADB_PASSWORD` avec des lettres et des chiffres seulement ; tout autre mot de passe est
  refusé (code 1).
- Avec une étiquette d'images par copie du dépôt, exportez d'abord l'environnement de la copie, comme
  décrit plus haut : `export $(scripts/docker/checkout-env.sh)`.

Codes de sortie :

| Code | Sens |
| --- | --- |
| 0 | import terminé |
| 1 | échec : les tables Dalila sont inchangées |
| 3 | un autre import est en cours : rien n'a été touché |

Le rapport de l'import (noms de tables et de colonnes, types de problèmes, comptages, jamais une ligne) se lit
avec :

```bash
docker compose run --rm --no-deps api python -m modules.dalila_data report
```

`load` continue de ne charger que les données de Rassed.

## Ce que contiennent les images

- **Aucune donnée AFI et aucun secret**, dans aucune image.
- L'image `afi-platform` contient le code, le **catalogue de règles** (`data/rassed/rules`) et les **jeux
  d'évaluation inventés** (`eval`). Raison : le catalogue est une configuration qui se comporte comme du code,
  interprétée par `proc_rules`, versionnée et testée avec lui ; les jeux d'évaluation sont lus par
  `python -m app.evaluation` et ses tests, et sont inventés.
- Les fichiers d'AFI ne sont montés qu'au service `load`, en lecture seule. Aucun autre service ne monte un
  dossier de l'hôte.
- Chaque contexte de construction (racine pour la plateforme, `web`, `docker/postgres`) a un fichier
  `.dockerignore` en liste d'autorisation : il commence par `*`, admet des chemins nommés, et termine par un
  bloc qui exclut partout les secrets (`.env`, `*.pem`, `*.key`, clés privées, `.git`). Les Dockerfile ne
  copient que des chemins nommés.
- Les images de la plateforme et du web s'exécutent sans être root. La configuration se fait à l'exécution
  (`${AFI_ENV_FILE:-.env}`), jamais à la construction : aucun argument de construction.
- Les images externes (Redis, Fuseki) sont figées par condensat (digest).
- **Java** (`default-jre-headless`) n'est présent que dans l'image `afi-platform`, pour le raisonneur HermiT du
  module `dalila_ontology`. Aucun Java n'est requis sur l'hôte : le vrai raisonneur tourne dans l'image de la
  plateforme, et les tests Python n'en lancent aucun.

## Santé des services

`/health` et `/ready` ont deux sens :

- `GET /health` : l'API répond, avec le détail de chaque module ; toujours 200.
- `GET /ready` : l'API est prête à servir. Sans session. Réponse 200 `{"ready": true, "failed": []}` ou
  503 `{"ready": false, "failed": [...]}`, avec des noms pris dans `database`, `migrations`, `redis`,
  `modules`, `timeout`. Il vérifie : la base répond ; les migrations de chaque propriétaire sont à la
  dernière révision ; Redis répond ; aucun module n'est en état `down`. Les contrôles sont bornés dans le temps
  et un résultat est réutilisé 2 secondes.

Ce que vérifie chaque service :

| Service | Contrôle |
| --- | --- |
| `postgres` | `pg_isready` par TCP (l'initialisation n'écoute que sur le socket, elle ne passe donc pas) |
| `redis` | `redis-cli ping` |
| `fuseki` | `/$/ping` |
| `api` | `python -m app.healthcheck api` : `/ready` répond 200 |
| `worker` | `python -m app.healthcheck worker` : une tâche vide envoyée au worker revient avec « pong », et la base répond ; un simple ping de contrôle Celery n'est pas utilisé car il répond même quand le worker ne consomme plus |
| `voice` | `python -m app.healthcheck voice` : `GET http://127.0.0.1:8001/health` répond 200 en 3 secondes au plus (sans suivre de redirection), puis Redis répond à un `PING` (1 seconde de délai) ; il n'interroge ni la base ni les modules |
| `web` | `/api/health` répond 200 seulement si `/ready` de l'API répond 200 |

`migrate` et `load` n'ont pas de contrôle de santé : ce sont des commandes qui se terminent.

## Observabilité

Aucun exportateur n'est actif par défaut : sans réglage, rien ne quitte les conteneurs, et les journaux JSON
vont sur la sortie d'erreur. Le service `jaeger` appartient au profil `observability` : `docker compose up`
ne le démarre pas, rien ne dépend de lui et il n'a pas de volume (les traces sont perdues à l'arrêt). Son image
est figée par condensat. Pour l'utiliser :

```bash
AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d
```

puis ouvrir http://localhost:16686 (port `JAEGER_UI_HOST_PORT`, lié à `AFI_BIND_ADDRESS`). Détails, règles de
confidentialité et limites : `docs/observability.md`.

## Fuseki

Volume `fusekidata`, aucun port publié. Le module `dalila_ontology` y charge l'ontologie Dalila. Son image vient
d'un éditeur tiers (`secoresearch/fuseki`), figée par condensat. Le mot de passe admin est
`FUSEKI_ADMIN_PASSWORD`, ou un mot de passe aléatoire non affiché ; il ne protège que l'administration (`/$/**`),
pas les points d'accès du jeu de données.

- **Jeu de données** `ds`. Le graphe nommé `https://afi-platform.invalid/dalila/graph/ontology` contient
  l'ontologie ; les lectures passent par `/ds/sparql`.
- **Écriture activée, Update désactivé.** `ENABLE_DATA_WRITE` est `true` : une reconstruction remplace tout le
  graphe nommé par une seule requête `PUT /ds/data?graph=...`. SPARQL Update reste désactivé (`ENABLE_UPDATE` n'est
  pas défini). Le délai d'une requête est de 10 secondes (`QUERY_TIMEOUT`).
- **Réseau `semantic`**, déclaré `internal: true` : sans accès à l'extérieur ni à l'hôte. Fuseki est sur ce réseau
  seulement. Les services de la plateforme (`migrate`, `api`, `worker`, `voice`, `load`) sont sur `default` et
  `semantic` ; `web`, `postgres` et `redis` restent sur `default` seulement. Seuls les conteneurs de la plateforme
  atteignent donc Fuseki, jamais l'hôte ni `web`. Comme les points d'accès du jeu de données n'exigent pas
  d'identifiant, cette frontière réseau est la protection de l'écriture : seuls les conteneurs qui détiennent déjà
  les identifiants de la base peuvent écrire.
- **Chargement.** Un import Dalila réussi (`sh docker/dalila/rebuild.sh`) se termine par
  `python -m modules.dalila_ontology rebuild` : le graphe est construit, vérifié par HermiT, puis écrit.
  Un graphe incohérent n'est jamais écrit. Commandes : `rebuild [--json]`, `check [--json]`, `verify`,
  `reasoner-selftest` (lancées dans un conteneur de la plateforme, par exemple
  `docker compose run --rm api python -m modules.dalila_ontology rebuild`).

## Construire et tester

```bash
scripts/docker/build-images.sh
scripts/docker/build-images.sh --print-tag
scripts/docker/smoke.sh
scripts/docker/smoke.sh --no-build
```

- `scripts/docker/build-images.sh` : vérifie les contextes, construit les trois images
  (`afi-platform`, `afi-postgres`, `afi-web`), puis les inspecte : utilisateur non root, `/srv/data` ne contient
  que `rassed/rules`, aucun `.env*`, `*.pem` ou `*.key` sous `/srv` ou `/app`, aucun mot de secret dans
  l'historique des couches. Options : `--tag <étiquette>`, `--print-tag` (affiche l'étiquette et sort sans
  appeler Docker). Codes : 0 conforme, 1 échec, 4 Docker indisponible.
- `scripts/docker/check-contexts.sh` : la vérification des contextes. Elle construit, dans un dossier
  temporaire à côté du dépôt, un squelette avec les vrais fichiers `.dockerignore` et Dockerfile et un leurre
  à chaque chemin de `scripts/docker/context-probe-paths.txt`. Elle garantit qu'aucun chemin interdit (secrets
  imbriqués, données AFI, état local) n'entre dans un contexte et que les chemins attendus y entrent (preuve
  que le contrôle n'est pas vide). Le dépôt réel n'est jamais envoyé au constructeur, et le contenu de `data/`
  n'est jamais lu. Codes : 0 conforme, 1 violation, 4 Docker indisponible.
- `scripts/docker/smoke.sh` : prouve le chemin d'une machine propre et que les deux produits s'affichent.
  Options : `--no-build` (n'utilise que les images déjà construites, aux mêmes étiquettes que
  `build-images.sh` ; une image absente donne `IMAGE ABSENT: <image>` et le code 1), `--keep` (ne démonte rien
  et affiche la commande de démontage), `--print-tag` et `--print-env` (affichent l'étiquette ou
  l'environnement retenu et sortent sans appeler Docker). Il tourne **dans un projet à lui**
  (`afi-smoke-<8 caractères hexadécimaux aléatoires>`, affiché en premier ; `COMPOSE_PROJECT_NAME` est ignoré),
  avec un **dossier de données vide** à lui, créé à côté du dépôt (`AFI_DATA_DIR` de l'environnement est
  ignoré, `data/rassed` n'est jamais lu), et il refuse de démarrer si ce projet existe déjà. Il ne
  supprime que son propre projet, après avoir vérifié qu'un volume marqueur porte son jeton aléatoire ;
  sinon il affiche `TEARDOWN REFUSED` et ne supprime rien. Étapes (une ligne `PASS <étape>` ou `FAIL <étape>:
  <raison>` chacune) : `images`, `project guard`, `start`, `health`, `published ports`, `load twice`,
  `ontology`, `refusals`, `products`, `logs`. Il démarre la pile avec la configuration vide de `.env.example`, vérifie la
  santé et `/widget.js`, vérifie que les ports publiés sont sur `127.0.0.1`, charge le jeu synthétique
  (21 lots, origine `synthetic`, provenance `generated`) deux fois, puis l'étape `ontology` : dans `api`,
  `python -m modules.dalila_ontology reasoner-selftest` (le vrai HermiT, sur Java dans l'image) doit sortir avec 0,
  `rebuild --json` lancé deux fois doit rendre `loaded: true`, `consistent: true` et la même `version`, et
  `python -m modules.dalila_ontology verify` doit sortir avec 0. Il vérifie le refus d'une base sans marqueur
  (code 2) et celui d'une option de connexion forgée (code 4). Il se connecte ensuite avec un compte qu'il
  crée lui-même : il recrée `api` avec un super administrateur au mot de passe aléatoire, invite
  `smoke-user@example.com` avec un rôle Rassed et un rôle Dalila, accepte l'invitation, se connecte comme cet
  utilisateur et vérifie que `/fr/rassed` (avec ses 21 lots) et `/fr/dalila` s'affichent dans le code rendu,
  et que `/fr/rassed` sans session redirige. Les identifiants ne passent jamais en argument de commande, et les
  journaux sont cherchés pour les deux mots de passe. Les comptes disparaissent avec le projet, et le fichier
  d'environnement temporaire est effacé à la sortie. Dernière ligne : `SMOKE OK` ou `SMOKE KO: <étape>`.
  Codes : 0 conforme, 1 échec, 4 Docker indisponible.
  Sans `--no-build`, le script construit avec l'étiquette par défaut (`dev` si `AFI_IMAGE_TAG` n'est pas défini) et remplace donc les images locales `afi-*:dev`.

## Docker Desktop depuis WSL

Quand le client est `docker.exe` (Docker Desktop appelé depuis WSL), une variable exportée dans le shell
n'atteint Compose que si elle figure dans `WSLENV`. Les scripts de `scripts/docker/` s'en chargent. Pour vos
propres commandes, ajoutez-les, par exemple :

```bash
export WSLENV="${WSLENV:+$WSLENV:}AFI_IMAGE_TAG:COMPOSE_PROJECT_NAME"
```

## Intégration continue

Le job `images` de `.github/workflows/tests.yml` tourne sur chaque pull request et sur `main` :

```yaml
  images:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Build every image (contexts checked on a decoy skeleton, no data, non-root)
        run: scripts/docker/build-images.sh
      - name: Start the stack, load the synthetic set, sign in, check both products, tear down
        run: scripts/docker/smoke.sh --no-build
```

Les deux étapes retiennent la même étiquette (`dev`, la variable étant absente) : le test de fumée essaie
les images qui viennent d'être construites et inspectées.

## Limites connues

- La construction de l'image web demande un accès réseau (npm et polices Google). À l'exécution, le serveur
  n'appelle que `API_URL`.
- Les dépendances Python et un paquet système ne sont pas verrouillés : deux constructions à des dates
  différentes peuvent différer.
- `web/public/widget.js` est le vrai script du widget Dalila (servi à `/widget.js`) ; l'intégration est
  décrite dans `widget/README.md`.
- `load` ne charge que le suivi des appels d'offres et le plan annuel de Rassed ; les données de Dalila
  passent par `sh docker/dalila/rebuild.sh` (voir « Données Dalila »).
- L'application mobile est livrée hors d'une image.
