<div align="center">

# 🏗️ AFI Platform — Rassed &amp; Dalila

**Procurement co-pilot for Tunisia's Agence Foncière Industrielle: track tenders, predict offer expiry, schedule commissions, explain the rules with sources.**

[![Tests](https://github.com/hsanjebri/afi-platform/actions/workflows/tests.yml/badge.svg)](https://github.com/hsanjebri/afi-platform/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-PostGIS%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![OR-Tools](https://img.shields.io/badge/OR--Tools-CP--SAT-4285F4?logo=google&logoColor=white)

</div>

## ✨ At a glance

| | |
|---|---|
| ⏱️ **J120 offer-expiry risk** | Monte Carlo simulation of the critical path warns the Direction générale before an offer lapses. |
| 🧮 **CP-SAT commission scheduler** | Operations research decides which tender to treat first, with "what if" scenarios. |
| 📚 **Rules with sources** | Thresholds, deadlines and penalties live in a versioned YAML catalogue and are cited, never invented by an LLM. |
| 🛡️ **Human in the loop** | The agent prepares, a human decides: no award, approval, signature or payment without explicit confirmation. |
| 🗣️ **Multilingual** | French, English, Arabic, Arabizi and Derja through language detection, rewriting and voice. |
| 🔒 **Privacy by design** | Personal data stripped before any model call; confidential data never leaves for an external model. |

**Golden rule:** facts come from code, choices from decision models, words from the LLM.

## 🧭 Architecture

```mermaid
flowchart LR
  Web[Web - Next.js] --> API
  Mobile[Mobile - Expo] --> API
  Voice[Voice - LiveKit] --> API
  subgraph Platform[Modular monolith - FastAPI]
    API --> Guards[guards]
    Guards --> Inference[inference]
    API --> Proc[proc_contracts / proc_rules / proc_legal]
    Proc --> OR[proc_or - Monte Carlo + CP-SAT]
    API --> Retrieval[retrieval]
  end
  Platform --> PG[(PostgreSQL + PostGIS + pgvector)]
  Platform --> Redis[(Redis)]
  Worker[Celery worker - daily alerts 07:00] --> Redis
  Worker --> PG
```

---

<details>
<summary><b>🇫🇷 Documentation détaillée (cliquer pour ouvrir)</b></summary>

# AFI Platform — Dalila et Rassed

Monorepo de la plateforme commune de l'équipe pour l'AFI (Agence Foncière Industrielle), hackathon
Agentic. Un seul monolithe Python modulaire (`platform/`) sert deux produits :

- **Rassed** : co-pilote marchés publics. Suit chaque appel d'offres, alerte avant l'expiration des
  offres (J120), explique la réglementation avec citations, calcule les pénalités et utilise la
  recherche opérationnelle pour dire à la Direction générale quoi traiter en premier.
- **Dalila** : produit de l'équipe partageant la même plateforme (modules communs ; l'application
  mobile Expo est dans `mobile/`, le widget est développé par les coéquipiers).

> **Règles d'or**
> - Les faits viennent du code, les choix des modèles de décision, les mots du LLM : délais,
>   pénalités, seuils et scores de risque ne sont **jamais** produits par un LLM.
> - L'agent prépare, l'humain décide : aucune attribution, approbation, signature, notification ou
>   paiement sans confirmation humaine explicite (BF18).
> - Les données confidentielles ne partent jamais vers un modèle externe ; les données personnelles
>   sont retirées avant tout appel de modèle ; aucune donnée métier ni clé d'API dans git.

## Arborescence

```
platform/              monolithe Python 3.12 / FastAPI (Dalila + Rassed)
  pyproject.toml       dépendances, tests, règles d'import (import-linter)
  Dockerfile           image commune api + worker
  app/                 points d'entrée : api.py, worker.py, voice.py (+ cli.py : commande `rassed`)
  kernel/              configuration, base de données, bus d'événements, télémétrie, santé
  modules/             un dossier par module (voir « Règles des modules »)
    inference/ voice/ retrieval/ guards/ identity/ audit/ ocr/   modules communs (retrieval construit)
    language/          détection de langue, conversion de l'arabizi, réécriture de réponses
    insights/          vues de tableau de bord (ébauche)
    proc_importers/    import des Excel AFI
    proc_rules/        seuils, délais, pénalités (catalogue YAML)
    proc_legal/        textes juridiques par article et version, recherche avec citations (aucun texte réel livré)
    proc_contracts/    AO, lots, événements, alertes
    proc_watch/        veille réglementaire : lit la liste des avis du portail, propose, un humain décide (désactivée par défaut)
    proc_or/           chemin critique, risque d'expiration (Monte Carlo), ordonnanceur, « et si »
  scripts/or_demo.py   démo RO (AO 10, 11, 12)
web/app/(rassed)/      écrans Next.js de Rassed ; (dalila)/ et (admin)/ réservés
mobile/                application Expo de Dalila (iOS et Android, hors Docker), voir mobile/README.md
widget/                espace réservé (coéquipiers)
data/rassed/           données AFI : rules/ et scripts/ versionnés ; raw/, clean/, DATA_NOTES.md hors git
data/dalila/           espace réservé (hors git)
eval/                  jeux de test et scripts de métriques
docker-compose.yml     PostgreSQL (PostGIS + pgvector, image `docker/postgres`) + Redis + migrate + api + worker
```

## Installation

Prérequis : Python 3.12 (le plus simple avec [uv](https://docs.astral.sh/uv/)), Docker.

```bash
uv venv --python 3.12
uv pip install -e "platform[dev]"
source .venv/bin/activate              # Windows : .venv\Scripts\activate
cp .env.example .env                   # adapter le mot de passe ; aucune clé d'API dans le dépôt
```

## Démarrage

**Tout dans Docker** (base, cache, API, worker) :

```bash
docker compose up -d --build           # API sur http://localhost:8000 (API_HOST_PORT pour changer)
docker compose logs -f api worker
```

**Développement local** (base et cache dans Docker, API sur la machine, rechargement à chaud) :

```bash
docker compose up -d postgres redis    # PostgreSQL sur le port hôte 5433, Redis sur 6379
(cd platform && python -m kernel.migrations upgrade)   # crée les schémas ; voir « Base de données »
uvicorn app.api:app --app-dir platform --reload
```

Puis ouvrir http://localhost:8000 (redirige vers la documentation interactive `/docs`).

| Point d'entrée | Commande |
| --- | --- |
| API | `uvicorn app.api:app --app-dir platform` |
| Worker | `cd platform && celery -A app.worker worker -B` (-B : alertes chaque jour à 07:00, heure de Tunis) ; il journalise chaque événement reçu (nom, identifiant, source) |
| Voix | santé : `uvicorn app.voice:app --app-dir platform --port 8001` ; agent LiveKit : `cd platform && python -m app.voice_agent start` (extra `pip install -e ".[voice]"` ; variables `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `AZURE_SPEECH_REGION`, `AZURE_SPEECH_KEY`, `VOICE_DATA_LEVEL`). La parole en direct reste à confirmer (formes des fournisseurs marquées `to_confirm`) |
| CLI Rassed | `rassed import-afi`, `rassed alerts [--stored]`, `rassed ack`, `rassed record-step`, `rassed or-demo 10 11 12`, `rassed or-backtest` |

## Pile Docker complète

```bash
cp .env.example .env
docker compose up -d --wait
docker compose run --rm load
docker compose down
```

Ordre : démarrer la pile (postgres, redis, fuseki, api, worker, voix, web), charger les données (jeu
synthétique « simulé » si aucun dossier AFI n'est monté), arrêter (`docker compose down -v` efface aussi les
volumes, ceux de Langfuse compris ; voir [docs/langfuse.md](docs/langfuse.md)). L'interface web est sur http://localhost:3000, l'API sur http://localhost:8000. La pile démarre sans
clé de fournisseur de modèle. Détails, santé des services, images et limites : [docs/docker.md](docs/docker.md).

Le dump Dalila se charge à part, avec `sh docker/dalila/rebuild.sh` (voir « Données Dalila » dans [docs/docker.md](docs/docker.md)).

## Bus d'événements

Le code publie et s'abonne sur `kernel.events.bus` ; les modules n'importent que `kernel.events`.
**Les abonnements se font avant que le processus ne commence à consommer** (au démarrage de l'API, du
worker ou de la voix). Un événement reçu avant l'abonnement du gestionnaire est acquitté sans gestionnaire.

Avec `EVENTS_TRANSPORT=redis`, les événements circulent sur le flux Redis `EVENTS_STREAM`, avec un groupe
de consommateurs par rôle (`api`, `worker`, `voice`) : chaque rôle reçoit chaque événement, un seul
consommateur de ce rôle le traite. En mode `memory` (forcé par la suite de tests), les gestionnaires s'exécutent tout de suite
dans le processus de l'appelant.

- **Livraison au moins une fois.** Une entrée est acquittée après le succès de ses gestionnaires ; une
  entrée en échec ou interrompue est rejouée. **Un gestionnaire peut donc voir deux fois le même
  `Event.id` et doit le tolérer.**
- **Lettres mortes.** Après 5 tentatives où un gestionnaire a levé une exception (comptées dans
  `<EVENTS_STREAM>:failures` ; une interruption ne compte pas), ou si l'entrée est illisible, elle passe
  dans `<EVENTS_STREAM>:dead` avec sa raison. Ce flux existe, mais **rien ne le rejoue encore** : il se
  consulte à la main.
- **Redis injoignable à la publication.** L'événement est journalisé (nom et identifiant) et perdu ;
  l'action qui l'a publié n'est pas refusée et l'appelant continue. Les journaux ne portent jamais les
  données (`payload`) d'un événement.
- **Limite de rétention.** Le flux est tronqué à environ `EVENTS_MAXLEN` entrées ; une entrée tronquée avant
  qu'un rôle l'ait acquittée est perdue pour ce rôle (avertissement dans les journaux quand elle est
  remarquée). Limite connue, non corrigée.

La suite de tests tourne en mode `memory` ; les tests Redis (`pytest -m redis`) demandent
`docker compose up -d redis` et sont ignorés sinon.

## Données Rassed

Les fichiers de l'AFI sont **confidentiels et hors git** ; ils se partagent au sein de l'équipe et se
placent ainsi :

```
data/rassed/raw/suivi_ao_2026.xlsx            tableau de suivi des AO 2026
data/rassed/raw/plan_previsionnel_2026.xlsx   plan prévisionnel annuel
data/rassed/raw/penalites_retard.docx         note sur les pénalités de retard
data/rassed/clean/tenders_2026.json           produit par l'import (une ligne par lot)
data/rassed/clean/plan_2026.json
data/rassed/DATA_NOTES.md                     colonnes, constats, données manquantes
```

Avant le premier import, créer les schémas (depuis `platform/`) :

```bash
python -m kernel.migrations upgrade    # un schéma par module + extensions ; ré-exécutable
python -m kernel.migrations current    # révision de chaque schéma
python -m kernel.migrations downgrade  # retour à zéro, dans l'ordre inverse (base locale uniquement)
```

`docker compose up` l'exécute lui-même grâce au service `migrate`.

```bash
rassed import-afi                      # charge data/rassed/clean dans PostgreSQL (schéma proc_contracts)
rassed import-afi --from-raw           # régénère d'abord clean/ depuis les Excel (raw/ n'est jamais modifié)
rassed or-demo 10 11 12                # chemin critique, risque, planning, « et si » (--json : sans base)
rassed alerts --as-of 2026-11-28       # alertes actives (J120, J60 / J120 − 45 / J90, art. 72)
rassed alerts --stored [--status new]  # alertes enregistrées par la synchronisation quotidienne, avec leur statut
rassed ack 12 --by "Responsable achats" --note "rapport relancé"   # prise en compte (rien n'est envoyé)
rassed or-backtest 1 2 3 4 5 --as-of 2026-07-15 [--board-session 2026-09-24]   # rejeu sans regard vers l'avenir
rassed record-step 12 evaluation_report 2026-11-27 --by "Responsable achats" --confirm
```

Dans Docker, `data/rassed` est monté en lecture seule ; l'image ne contient que le catalogue de règles.

## API

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/health` | État global et état de chaque module |
| GET | `/health/<module>` | Santé d'un module (`ok`, `degraded`, `down` ou `stub`) et son schéma |
| GET | `/tenders?status=` | Lots d'AO |
| GET | `/tenders/{n}/risk` | Risque d'expiration des offres (Monte Carlo, « simulé ») et chemin critique |
| POST | `/or/schedule` | Proposition d'affectation aux séances de commission et de CA (CP-SAT) |
| POST | `/or/what-if` | Mêmes données, paramètres modifiés : risques avant / après, AO sauvés |
| GET | `/rules/penalty` | Pénalité de retard : formule, plafond 5 %, source |
| GET | `/alerts?level=&n=&as_of=` | Alertes actives, les plus graves d'abord (information seulement) |
| GET | `/tenders/{n}/alerts` | Alertes d'un AO |
| GET | `/alerts/stored?status=&level=&n=` | Alertes enregistrées avec leur statut (nouvelle, prise en compte, close) |
| GET | `/alerts/{id}/history` | Historique d'une alerte (levée, changement de niveau, prise en compte, clôture) |
| POST | `/alerts/{id}/acknowledge` | Prise en compte par une personne, `{by, note}` ; rien n'est envoyé ni notifié |
| POST | `/lots/{lot_id}/events` | Enregistrer une étape réalisée (`confirmed: true` obligatoire, BF18) |
| GET | `/lots/{lot_id}/events` | Historique des étapes enregistrées d'un lot |
| GET | `/tenders/{n}/save?threshold=0.5` | Ce qui sauverait chaque lot : plus petit ensemble d'actions sous le seuil (propositions) |
| GET | `/or/save?threshold=0.5` | Idem pour tous les lots ouverts au-dessus du seuil |
| GET | `/or/backtest?as_of=&n=&truth_date=` | Rejeu à une date passée : risque prédit, issue réelle, score de Brier |
| GET | `/audit/events?target=&module=&limit=` | Journal d'audit, le plus récent d'abord (lecture seule) |
| GET | `/audit/events/{id}` | Une entrée du journal avec sa ligne lisible |
| GET | `/drafts?status=&kind=&target=` | File des projets à valider (relances, courriers de pénalités), le plus récent d'abord |
| GET | `/drafts/{id}` | Un projet et son historique (créé, modifié, validé, écarté) |
| GET | `/drafts/{id}/document` | Le courrier Word, rempli par le code ; « PROJET À VALIDER » tant qu'il n'est pas validé |
| POST | `/drafts/reminders` | Préparer une relance depuis une alerte enregistrée, `{alert_id}` |
| POST | `/drafts/opening-checklists` | Préparer la liste de contrôle d'ouverture des plis d'un appel d'offres, `{tender_n}` |
| POST | `/drafts/opening-minutes` | Préparer le procès-verbal d'ouverture des plis, `{tender_n}` ; refusé (409) tant que la séance n'a pas eu lieu |
| POST | `/drafts/dg-syntheses` | Préparer la synthèse d'une page pour la Direction générale (lots critiques, alertes, actions recommandées, risques « simulé »), sans corps ; lecture réservée aux profils qui lisent les risques |
| POST | `/drafts/{id}/edit` | Changer la formulation (destinataire, objet, paragraphe) ; les valeurs calculées sont refusées |
| POST | `/drafts/{id}/validate` | Validation par une personne habilitée : prêt à être signé et envoyé par une personne, rien n'est envoyé |
| POST | `/drafts/{id}/discard` | Écarter le projet |
| GET | `/execution/penalties?as_of=` | Pénalités par marché d'exemple : état, jours de retard, montant plafonné, formule (« simulé ») |
| GET | `/execution/exposure?as_of=` | Exposition : total des pénalités courantes (« simulé ») |
| POST | `/execution/contracts/{ref}/deliveries` | Date de livraison constatée par une personne, `{delivered, confirmed: true, note}` |
| GET | `/execution/contracts/{ref}/deliveries` | Historique des dates enregistrées |
| POST | `/execution/contracts/{ref}/penalty-letter` | Préparer le courrier de pénalités dans le sas de confiance (projet à valider) |
| POST | `/execution/contracts/{ref}/formal-notice` | Préparer un projet de mise en demeure depuis l'analyse d'exécution (marché d'exemple non livré, en retard significatif ou critique) ; projet à valider, rien n'est envoyé |
| POST | `/assistant/briefing` | Question du DG ou sujet (`{question, topic, language}`) : réponse dont les chiffres viennent du code ; ou `{reminder_alert_id}` pour préparer une relance (projet à valider, profils habilités) |

```bash
curl "localhost:8000/rules/penalty?amount_excl_vat=100000&daily_rate=1/600&days_late=31"
curl -X POST localhost:8000/or/what-if -H "content-type: application/json" \
  -d '{"changes": {"evaluation_max_days": 30, "extra_board_sessions": [{"date": "2026-12-11", "capacity": 10}]}}'
```

## Tests et frontières

```bash
pytest platform                        # tests unitaires + règles d'import + forme des modules
cd platform && lint-imports            # détail des règles d'import
```

À chaque session, la suite génère dans un dossier temporaire un jeu synthétique, inventé et étiqueté
comme tel (`RASSED_DATA_DIR` est forcé vers ce dossier, jamais vers `data/rassed`). Les tests de
données, d'API, d'alertes et de recherche opérationnelle tournent donc sans les fichiers de l'AFI ;
le marqueur `afi_data` ne garde que les deux vérifications sur les vrais fichiers, ignorées s'ils sont
absents. Les tests `integration` et Redis demandent PostgreSQL et Redis
(`docker compose up -d postgres redis`). Avec `AFI_TESTS_FORBID_SKIPS=1`, tout autre test ignoré fait
échouer la session. La CI GitHub démarre `postgres` et `redis` depuis `docker-compose.yml`, attend
qu'ils répondent, installe les outils OCR avec apt (Tesseract, ses données arabe et français, Poppler, polices), lance `lint-imports` puis `pytest` avec cette variable. L'image de la plateforme porte les mêmes outils ; les tests qui en ont besoin sont les fichiers `*_tools.py` du module `ocr` (ignorés, avec leur raison, sur une machine sans ces outils).

## Règles des modules

Chaque dossier de `platform/modules/` contient :

| Fichier | Rôle |
| --- | --- |
| `__init__.py` | paquet |
| `contract.py` | fonctions typées + modèles Pydantic : **seul fichier importable par les autres modules** ; expose `SCHEMA` et `health()` |
| `service.py` | implémentation |
| `adapters/` | si besoin : HTTP (`http.py`), base (`sql.py`), fichiers, Excel, YAML, solveurs externes |
| `tests/` | tests du module |

- Un schéma PostgreSQL par module (`proc_contracts`, `proc_rules`, …), sans jointure entre schémas.
- Les modules ne se parlent que par `contract.py` ; `kernel` n'importe aucun module ; aucun module
  n'importe `app`. Ces règles sont vérifiées par import-linter (`platform/pyproject.toml`).
- Les routeurs HTTP vivent dans `adapters/http.py` et sont montés par `app/api.py` ; un nouveau
  module s'ajoute aussi à la liste `MODULES` de `app/api.py` (route `/health/<module>`).

**Ajouter un module** : copier la forme d'une ébauche existante (par exemple `modules/identity/`),
déclarer ses fonctions dans `contract.py`, l'ajouter à `MODULES` et au contrat d'indépendance de
`platform/pyproject.toml`.

## État des modules

| Module | État |
| --- | --- |
| `proc_importers`, `proc_rules`, `proc_contracts` (AO, lots), `proc_or` | ✅ opérationnels, testés |
| `proc_contracts` : étapes enregistrées et alertes J120 / art. 72 | ✅ opérationnels, testés |
| `audit` | ✅ opérationnel, testé : journal en ajout seul (`audit.events`), voir ci-dessous |
| `identity` | ✅ opérationnel, testé : comptes, invitations envoyées par e-mail (SMTP), sessions et rôles ; code d'authentification à 6 chiffres obligatoire pour les super administrateurs, blocage après 5 échecs, journal des connexions ; premier super administrateur créé au démarrage depuis `.env` ; réinitialisation de l'authentificateur : `python -m app.cli reset-authenticator --email <adresse>` |
| `retrieval` | ✅ construit : indexation par morceaux, recherche hybride (vecteurs + texte intégral) avec sources, testé |
| `proc_drafts` (sas de confiance, #50) | ✅ opérationnel, testé : projets « projet à valider », validation humaine, courriers Word remplis par le code, voir ci-dessous |
| `proc_execution` (pénalités, #57 #58) | ✅ opérationnel, testé, sur **données d'exemple étiquetées « simulé »** : l'AFI n'a pas fourni de données d'exécution |
| `proc_legal` | ✅ construit, testé : corpus par article et version, consultation exacte, recherche citée ; **aucun texte réel livré** (fixtures fictives), à charger avec `rassed import-legal`, voir `platform/modules/proc_legal/README.md` |
| `proc_assistant` (agent de briefing du DG) | 🚧 en cours : contrat et route `POST /assistant/briefing` en place, réponses rédigées sous contrôle du code ; locales uniquement (données confidentielles) |
| `dalila_data` | ✅ construit et testé ; l'import du dump a besoin de Docker, voir « Données Dalila » ci-dessous |
| `proc_watch` (veille réglementaire) | ✅ construit, testé sur pages fictives ; **désactivée par défaut**, balisage du portail supposé et non confirmé, à activer par une personne ; résumé facultatif par avis, écrit par un modèle local, gardé seulement si le contrôle `grounding` le confirme, étiqueté « à valider » (`WATCH_MAX_SUMMARIES`, `WATCH_SUMMARY_SECONDS`), voir `platform/modules/proc_watch/README.md` |
| `grounding` (contrôle des textes de modèle) | ✅ module pur : contrôle d'une réponse contre des faits (briefing) et d'un texte contre un texte source (résumés de la veille), voir `platform/modules/grounding/README.md` |
| `dalila_sources` (lecteur de sources de Dalila) | ✅ construit, testé hors réseau : sources configurées seulement, barrière anti-injection, retrait des données personnelles avant indexation ; **un passage réel contre les vrais sites reste à faire par une personne** |
| `dalila_activities` (activités autorisées et interdites d'une zone) | ✅ construit, testé sur documents inventés : lecture des cahiers des charges, lignes « à valider », confirmation par un `dalila_admin` au journal d'audit, deux contrôles cités ; **les 25 cahiers des charges ne sont pas dans le dépôt : lecture et vérification à la main par une personne restent à faire** |
| `dalila_semantic` (compréhension des mots du visiteur, requêtes SPARQL validées, recherche de connaissances) | ✅ construit, testé hors modèles réels : index construit par `python -m modules.dalila_semantic sync`, modèles locaux uniquement, données personnelles retirées avant chaque appel de modèle ; la table de connaissances du dump est hors périmètre (#171) |
| `ocr` | contrat typé et santé ; lecture des documents scannés par Tesseract dans la plateforme, arabe et français, dans un processus séparé borné en temps et en mémoire ; seuls les scans déclarés publics passent par un modèle de vision (désactivé par défaut), page par page, avec repli sur Tesseract en cas d'échec ; aucun autre niveau ne quitte la plateforme ; résultats « à vérifier » |
| `dalila_conversation` (conversation guidée de Dalila, #30) | ✅ construit, testé : gouvernorat → zone → surface → trois lots classés, mémoire par appareil, étiquettes et boutons écrits par le code ; le modèle ne rédige qu'une introduction contrôlée. Pas de prix, pas de PDF, pas de question de secteur, voir `platform/modules/dalila_conversation/README.md` |
| `guards`, `insights` | ébauches : contrat typé, `health()` = `stub` |
| `mobile/` (#37) | application Expo de Dalila, iOS et Android, hors Docker : voir `mobile/README.md` |
| `web/`, `widget/` | espaces réservés |

**Données Dalila (`dalila_data`).** Le dump de la base Dalila se reconstruit en une commande, depuis la racine du dépôt :
`sh docker/dalila/rebuild.sh`. Codes de sortie : `0` import terminé, `1` échec et rien n'a changé, `3` un autre import est
en cours. Ses services Docker sont dans un fichier à part, `docker/dalila/import.compose.yml`. Le dump doit être lisible par
les autres (`chmod o+r data/dalila/afi.sql`) : l'import s'exécute sous l'uid 10001 et MariaDB lit le fichier sous son propre
utilisateur. Le reste (rapport, schéma, signalements) est dans `platform/modules/dalila_data/README.md`.

**Journal d'audit.** La table `audit.events` (migration `audit_0002`) est en ajout seul : des déclencheurs
PostgreSQL refusent tout `UPDATE`, `DELETE` et `TRUNCATE` (SQLSTATE `42501`), même sans ligne concernée.
Chaque entrée porte une `dedupe_key` unique : réécrire la même clé renvoie l'entrée déjà stockée et ne
stocke rien. Lecture par l'API (`GET /audit/events`, `GET /audit/events/{id}`) et par la CLI
(`rassed audit`). Les écritures suivent la validation de l'action ; si l'écriture du journal échoue,
l'état reste enregistré et l'entrée manquante est rattrapée par la passe de réparation qui termine
`sync_alerts`, donc par la synchronisation quotidienne, sans doublon. Limite connue : le rôle propriétaire
de la table peut encore désactiver ou supprimer les déclencheurs ; l'empêcher demande un rôle propriétaire
distinct, hors du périmètre actuel.

**Sas de confiance (`proc_drafts`, #50).** Toute action qui sortirait de l'AFI attend dans une file sous forme de
projet marqué « projet à valider » : relance depuis une alerte, courrier de pénalités, liste de contrôle et procès-verbal
d'ouverture des plis (un fait que Rassed ne détient pas, comme les membres ou les plis reçus, reste un blanc à
compléter à la main). Le code remplit chaque projet à partir des faits calculés ailleurs (alertes, pénalités) ; aucun modèle n'est appelé, donc un document
confidentiel est produit sans que rien ne quitte l'AFI. Une personne peut changer la formulation (destinataire,
objet, un paragraphe), jamais les dates, jours, montants ou taux. Un responsable des achats ou le directeur
général valide ou écarte ; le secrétariat de la commission peut formuler mais pas valider. Valider ne fait que
marquer le courrier prêt à être signé et envoyé par une personne : Rassed n'envoie, ne signe, ne notifie, n'attribue
ni ne paie rien (BF18). Chaque création, modification et décision est gardée dans l'historique du projet et écrite
au journal d'audit (sans la formulation ni les notes, qui peuvent contenir des noms).

**Pénalités de bout en bout (`proc_execution`, #57 #58).** L'AFI n'a fourni ni données d'exécution ni taux de
pénalité par marché : six marchés d'exemple, inventés par l'équipe, sont dans
`platform/modules/proc_execution/sample_contracts.yaml` et tout résultat qui en vient porte « simulé ». Les jours de
retard sont des jours calendaires après la date contractuelle, moins les jours de suspension ; la pénalité vient de
`proc_rules` (montant HT × taux journalier × jours, plafond 5 %). Une personne enregistre la date de livraison
constatée (`confirmed: true`) ; tant qu'elle ne l'a pas fait, le retard court jusqu'à la date du calcul. Le courrier
de pénalités est préparé dans le sas de confiance et attend une validation : Rassed n'applique, n'envoie et ne
retient rien.

**Lecteur de sources de Dalila (`dalila_sources`).** Le module lit seulement les pages et PDF listés dans un fichier de
configuration (`DALILA_SOURCES_FILE`, modèle `platform/modules/dalila_sources/sources.example.yaml`), chaque jour à 05:00
(heure de Tunis) ou avec `python -m modules.dalila_sources run`. Une page est une donnée, jamais une instruction : une
barrière de code (pas un modèle) la relit en français, en anglais et en arabe, et une page signalée n'atteint pas la
recherche tant qu'un `dalila_admin` ne l'a pas confirmée (décision au journal d'audit). Les données personnelles sont
retirées avant l'indexation, dans les limites de `guards`. Détails, limites et lecture d'un rapport :
`platform/modules/dalila_sources/README.md`.

**Règles d'activité de Dalila (`dalila_activities`).** Le module lit les cahiers des charges des zones placés dans
`DALILA_ACTIVITIES_DOCUMENTS_DIR` (`python -m modules.dalila_activities extract --zone N`), propose des lignes « à valider »
qui citent la page et la phrase exacte, et ne répond aux contrôles « activité permise ? » et « voisins ? » qu'après la
confirmation du tableau par un `dalila_admin` (décision au journal d'audit). Aucun modèle n'est appelé ; le contrôle de
voisinage répond « indéterminé » tant qu'aucune source non personnelle des activités voisines n'existe. Les 25 cahiers
des charges ne sont pas dans le dépôt. Détails, limites et suites : `platform/modules/dalila_activities/README.md`.

## Variables d'environnement

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL commun (`postgres://` accepté) | `postgresql+psycopg://afi:afi_local@localhost:5433/afi` |
| `REDIS_URL` | Redis (Celery, cache, bus d'événements) | `redis://localhost:6379/0` |
| `AUDIT_STORE` | `db` (table `audit.events`) ou `memory` (un seul processus, tests) | `db` (la suite de tests force `memory`) |
| `EXECUTION_STORE` | `db` (table `proc_execution.deliveries`) ou `memory` (un seul processus, tests) | `db` (la suite de tests force `memory`) |
| `DRAFTS_STORE` | `db` (tables `proc_drafts.drafts` et `draft_events`) ou `memory` (un seul processus, tests) | `db` (la suite de tests force `memory`) |
| `WATCH_ENABLED` | `true` active la veille réglementaire quotidienne (6 h 30, heure de Tunis) ; à ne faire qu'après les vérifications décrites dans `platform/modules/proc_watch/README.md` | `false` |
| `WATCH_LISTING_URL` | adresse https de la liste des avis du portail (sans `?` ni `#`) ; vide = veille inactive | vide |
| `WATCH_PAGE_PARAM` | nom du paramètre de page ajouté à l'adresse | `page` |
| `WATCH_MAX_PAGES` | nombre maximal de pages lues par passage (1 à 20) | `3` |
| `WATCH_RUN_SECONDS` | durée maximale d'un passage, en secondes (jusqu'à 900) | `120` |
| `WATCH_FETCH_SECONDS` | durée maximale d'une page, en secondes (jusqu'à 60) | `20` |
| `WATCH_READ_SECONDS` | durée maximale d'une lecture réseau (jusqu'à 60, au plus `WATCH_FETCH_SECONDS`) | `10` |
| `WATCH_PAGE_BYTES` | taille maximale d'une page, en octets (10 000 à 10 000 000) | `2000000` |
| `WATCH_STALE_HOURS` | au-delà de ce délai sans passage, `/health/proc_watch` est dégradé (1 à 168) | `36` |
| `WATCH_SUMMARY_SECONDS` | attente maximale d'un résumé généré, en secondes (1 à 60) | `20` |
| `WATCH_MAX_SUMMARIES` | nombre maximal de résumés générés par passage (0 à 200) ; `0` = aucun résumé | `20` |
| `WATCH_STORE` | `db` (schéma `proc_watch`) ou `memory` (un seul processus, tests) | `db` (la suite de tests force `memory`) |
| `EVENTS_TRANSPORT` | `redis` (flux partagé entre processus) ou `memory` (un seul processus, tests) | `redis` (la suite de tests force `memory`) |
| `EVENTS_STREAM` | nom du flux Redis du bus ; `<flux>:dead` et `<flux>:failures` en dérivent | `afi:events` |
| `EVENTS_MAXLEN` | taille approximative à laquelle le flux est tronqué | `10000` |
| `AS_OF` | date de calcul figée (démo reproductible) | aujourd'hui |
| `RASSED_TENDER_SOURCE` | `db` ou `json` (lecture directe de `data/rassed/clean`) | `db` |
| `RASSED_DATA_DIR`, `RASSED_RULES_FILE` | emplacements des données Rassed | `data/rassed`, `data/rassed/rules/rules_draft.yaml` |
| `IDENTITY_SUPERADMIN_EMAIL` | e-mail du premier super administrateur, créé au démarrage s'il n'existe aucun compte `super_admin` (vide = pas de création) | vide |
| `IDENTITY_SUPERADMIN_PASSWORD` | mot de passe de ce compte (12 caractères au moins, vérifié seulement à la création) ; jamais versionné, ignoré (même sa longueur) si un compte `super_admin` existe déjà ; l'e-mail est vérifié d'abord, puis la base est lue avant le mot de passe : une base indisponible ou non migrée empêche le démarrage avec sa propre erreur | vide |
| `IDENTITY_SUPERADMIN_NAME` | nom affiché du premier super administrateur | `Super administrateur` |
| `IDENTITY_SESSION_TTL_HOURS` | durée de vie absolue d'une session, en heures (1 à 168) | `12` |
| `IDENTITY_INVITE_TTL_HOURS` | durée de validité d'une invitation, en heures (1 à 720) | `72` |
| `IDENTITY_COOKIE_SECURE` | `true` : cookie de session `Secure` ; `false` seulement en développement local sans HTTPS | `true` |
| `IDENTITY_INVITE_URL` | adresse de la page d'acceptation ; le jeton est ajouté après `#` | `http://localhost:3000/fr/invitation` |
| `IDENTITY_TOTP_KEY` | clé de chiffrement des clés d'authentification des super administrateurs (base64 url-safe de 32 octets ; commande de génération dans `.env.example`) ; jamais versionnée ; absente ou invalide, la connexion d'un super administrateur répond 503, les autres rôles ne sont pas touchés | vide |
| `IDENTITY_LOCKOUT_MINUTES` | durée du blocage d'un compte après 5 échecs consécutifs (mot de passe ou code), en minutes (1 à 1440) | `15` |
| `IDENTITY_CHALLENGE_TTL_MINUTES` | durée de validité de l'étape code ou enrôlement après le mot de passe, en minutes (1 à 15) | `5` |
| `SMTP_HOST` | serveur SMTP d'envoi des invitations (par exemple `smtp.example.test`) ; vide = invitations créées mais non envoyées | vide |
| `SMTP_PORT` | port du serveur SMTP (1 à 65535) | `587` |
| `SMTP_USER` | identifiant SMTP ; vide = pas d'authentification (refusé avec `SMTP_TLS=none`) | vide |
| `SMTP_PASSWORD` | mot de passe SMTP ; jamais versionné | vide |
| `SMTP_FROM` | adresse de l'expéditeur ; vide = invitations non envoyées | vide |
| `SMTP_TLS` | `starttls`, `ssl` ou `none` | `starttls` |
| `SMTP_TIMEOUT_SECONDS` | délai maximal d'une connexion ou d'un envoi, en secondes | `10` |

`RASSED_DATABASE_URL`, `RASSED_REDIS_URL` et `RASSED_AS_OF` restent acceptés mais sont dépréciés ;
le nom neutre l'emporte s'il est aussi défini.

## Base de données

- Un schéma PostgreSQL par module, du nom du module. Un module n'ajoute des tables que par une
  migration dans `platform/modules/<module>/migrations/`, d'identifiants `<module>_000N`.
- Aucun module ne lit le schéma d'un autre : vérifié, dans des limites documentées, par
  `app/tests/test_schema_isolation.py` et les tests d'intégration.
- La base ne contient que ce que les migrations créent (ni table, ni schéma, ni extension faits à la
  main) ; un test d'intégration le vérifie.

**Volume local existant** (créé avec les anciens défauts `rassed`) : le conserver en mettant dans `.env`
`POSTGRES_DB=rassed`, `POSTGRES_USER=rassed` et `POSTGRES_PASSWORD=rassed_local` (un `.env` copié de
l'ancien `.env.example` les a déjà). La nouvelle image lit le même volume PostgreSQL 16, ses scripts
d'initialisation ne s'exécutent pas sur un volume non vide, et la migration de base reprend les tables
créées par l'ancien code. **Ne pas supprimer le volume** (`docker compose down -v`) pour changer de
nom : `proc_contracts.lifecycle_events` contient les étapes saisies et confirmées par les utilisateurs,
qui n'existent que dans la base ; `rassed import-afi` recharge les lots et le plan, pas ces événements.

**Volume existant : reconstruire les index après le changement d'image.** L'image PostgreSQL passe de Debian bookworm à Debian trixie ; la bibliothèque C, et donc l'ordre de tri du texte, change. Après le premier `docker compose up` avec la nouvelle image, lancez une fois :

```bash
docker compose exec postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "REINDEX DATABASE;" -c "ALTER DATABASE \"$POSTGRES_DB\" REFRESH COLLATION VERSION;"'
```

Les données ne bougent pas ; seuls les index sont reconstruits. Un volume neuf n'est pas concerné. Si PostgreSQL signale aussi « collation version mismatch » pour les bases `postgres` ou `template1`, lancez `ALTER DATABASE postgres REFRESH COLLATION VERSION;` et `ALTER DATABASE template1 REFRESH COLLATION VERSION;`.

## Rassed : calculs

- **Règles** (`proc_rules`, catalogue `data/rassed/rules/rules_draft.yaml`) : jalons J60 / J90 /
  J120 − 45 / J120 (ouverture + 121 jours), pénalité `min(montant HT × taux × jours, 5 % × montant final HT)`
  arrondie au millime, seuils de l'article 50 (statut `to_confirm`), objectif interne d'évaluation de
  15 jours (`inactive`). Chaque résultat porte sa formule, sa source et son statut.
  Une règle légale n'est `active` qu'après confirmation par une personne nommée (`rassed confirm-rule ... --by
  "..." --attest`) d'un article présent dans le corpus (`rassed import-legal`) ; aucune n'est confirmée dans le
  catalogue livré. `rassed rules-status` montre ce qui manque. Détail : `platform/modules/proc_rules/README.md`.
- **Délais** (`proc_rules.deadline_for`, #46, #79) : chaque délai du catalogue se calcule dans son type de jours (`day_type`) : calendaires, ou ouvrés (du lundi au vendredi, hors jours fériés tunisiens de `data/rassed/rules/holidays_tn.yaml`, à confirmer ; fêtes religieuses estimées tant que la date officielle n'est pas annoncée). Une suspension ne compte qu'avec un document daté et la personne qui l'a validée. Un délai sans durée uniforme est signalé (`no_uniform_period`), un type de jours absent est compté en jours calendaires et signalé (`day_type_unspecified`).
- **Alertes** (`proc_contracts`, niveaux calculés par `proc_rules`) : rappel de 5 à 1 jour avant (catalogue), échéance le jour même, retard jusqu'à 5 jours, puis escalade à la DG (seuil de 5 jours = hypothèse à confirmer). J120 parcourt les quatre niveaux ; J60, J120 − 45 et J90 sont des jalons (rappel et échéance seulement) ; l'avis de la commission de contrôle (art. 72, 20 jours, `to_confirm`) aussi : les 20 jours courent depuis la date du dossier complet, validée par une personne (`rassed record-step <lot> commission_file_complete <date> --by ... --confirm`, #69) ; tant qu'elle manque, la date de dépôt sert d'estimation et l'alerte le dit (« dossier complet non validé »). Les alertes informent : aucune notification n'est envoyée sans décision humaine.
- **Alertes enregistrées** (#47, #66) : la tâche quotidienne (`proc_contracts.daily_alerts`) appelle `sync_alerts`, qui garde une ligne par lot et par jalon (`proc_contracts.alerts`) et note chaque changement dans `proc_contracts.alert_history` : levée, changement de niveau (rappel → échéance → retard → escalade), réapparition, prise en compte, clôture (contrat signé, étape enregistrée, jalon passé). Relancer la synchronisation le même jour ne change rien ; l'événement `proc_contracts.alert_raised` n'est publié que pour une nouvelle alerte ou un changement de niveau. Une alerte prise en compte qui change de niveau redevient nouvelle. La prise en compte est un geste humain : elle ne change que le statut et l'historique, et n'envoie rien.
- **Étapes** : chaque date d'étape est confirmée par une personne (`recorded_by`, `confirmed`), jamais dans le futur ; une correction exige une note. Le statut et les jalons J sont recalculés et chaque enregistrement est conservé dans `proc_contracts.lifecycle_events` Un nouvel import des Excel AFI remet ces dates sur les lots importés (#65) : la date confirmée dans Rassed l'emporte sur celle du fichier, chaque écart est listé dans le rapport d'import (`conflicts`), ainsi que les lots absents du fichier qui ont des étapes enregistrées (`orphan_events`) ; l'historique n'est jamais effacé.
- **Recherche opérationnelle** (`proc_or`) : durées observées en 2026 ; risque d'expiration par
  Monte Carlo (10 000 tirages, graine fixe, étiqueté « simulé ») ; chemin critique et marge par
  rapport à J120 ; ordonnanceur CP-SAT (d'abord minimiser les offres expirées, puis l'attente, pondérées
  par le montant) ; « et si » à tirages aléatoires communs. Les hypothèses (délai de signature,
  calendriers et capacités des séances) sont des paramètres listés dans chaque résultat, à confirmer
  avec l'AFI.
- **Affichage du risque** : 10 000 tirages ne prouvent ni 0 % ni 100 % ; un risque simulé s'affiche
  « < 1 % (simulé) » sous 1 %, « > 99 % (simulé) » au-dessus de 99 %, sinon en pourcentage entier.
  Seul un fait (offres déjà expirées) s'affiche « 100 % (constaté) ». Champ `risk_display` dans l'API.
- **« Qu'est-ce qui sauverait cet AO ? »** : quatre leviers, du moins au plus coûteux : signer dans les
  K jours suivant le CA, obtenir le rapport d'évaluation avant une date, tenir une séance de commission,
  tenir une séance du CA (préavis minimal de 3 jours, hypothèse). La recherche essaie les combinaisons
  par effort croissant et s'arrête au premier niveau qui fait passer le risque sous le seuil, avec les
  dates les plus tardives possibles. Une option n'est retenue que si son risque, confirmé sur 10 000
  tirages, est sous le seuil d'au moins deux erreurs-types ; une variante « sûre » (< 5 %) est
  ajoutée quand elle existe. Si rien ne suffit, ou si J120 est déjà passé, Rassed propose de vérifier
  avec le juriste la prolongation de validité des offres ou une relance (recommandations à confirmer).
- **Rejeu (backtest)** : refait le calcul à une date passée en ne gardant que ce qui était connu ce
  jour-là (dates, avis, attributaire et montant masqués ; durées observées jusqu'à cette date), puis
  compare à l'issue réelle (score de Brier, alertés / manqués au seuil de 50 %). Rejeu des AO 1 à 5 au
  15 juillet 2026 : avec le calendrier de CA par défaut (tous les 28 jours, aucune séance n'ayant encore
  eu lieu), le modèle annonce moins de 1 % pour les 9 lots qui ont ensuite expiré ; avec la vraie date
  du CA (24 septembre), il les signale tous. Le calendrier réel des séances est donc la donnée décisive
  à obtenir de l'AFI.

## Conventions

- Code et identifiants en anglais ; textes pour les utilisateurs en français et en arabe (RTL) ;
  documentation en français.
- Chaque règle et chaque calcul a un test, limites comprises (dont le plafond de 5 %).
- Une branche par grande fonctionnalité (`feat/...`), petits commits, fusion par pull request.


</details>
