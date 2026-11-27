# Rassed — co-pilote marchés publics de l'AFI

Assistant interne pour les équipes de l'AFI (Agence Foncière Industrielle) : il suit chaque appel d'offres,
alerte avant l'expiration des offres (J120), calcule les pénalités avec leur source et utilise la
recherche opérationnelle pour dire à la Direction générale **quoi traiter en premier**.

Projet du hackathon Agentic (cas d'usage 2). Monolithe modulaire Python 3.12 / FastAPI.

> **Règles d'or**
> - Les faits viennent du code, les choix des modèles de décision, les mots du LLM. Délais, pénalités,
>   seuils et scores de risque ne sont **jamais** produits par un LLM.
> - L'agent prépare, l'humain décide : aucune attribution, approbation, signature, notification ou
>   paiement sans confirmation humaine explicite (BF18). L'API ne fait que des calculs.
> - Chaque résultat porte sa formule, sa source et son statut (`active`, `to_confirm`, `inactive`) ;
>   les résultats bâtis sur peu de données sont étiquetés **« simulé »**.
> - Les données confidentielles (offres, rapports d'évaluation, soumissionnaires, estimations) ne sont
>   jamais envoyées à un modèle externe, **ni versionnées dans ce dépôt**.

## État

| Module | Contenu | État |
| --- | --- | --- |
| `proc_importers` | Import des fichiers Excel AFI (suivi des AO, plan prévisionnel) vers PostgreSQL | ✅ |
| `proc_contracts` | AO / lots, schéma `proc_contracts`, dépôts SQL et JSON | ✅ (minimal) |
| `proc_rules` | Catalogue YAML : jalons J120, jours restants, pénalités de retard (plafond 5 %), seuils art. 50 | ✅ |
| `proc_or` | Chemin critique, risque d'expiration Monte Carlo, ordonnanceur CP-SAT, simulateur « et si » | ✅ |
| API | `/tenders`, `/tenders/{n}/risk`, `/or/schedule`, `/or/what-if`, `/rules/penalty` | ✅ |
| `proc_legal`, `insights`, agents LangGraph, interface Next.js | — | à venir |

## Architecture

```
platform/                 # racine des sources (pas un package : éviterait l'ombre sur le module stdlib `platform`)
  app/
    api/main.py           # FastAPI : monte les routeurs des modules
    worker/celery_app.py  # worker Celery (Redis)
    cli.py, demo.py       # commandes `rassed import-afi`, `rassed or-demo`
  kernel/                 # configuration (.env), base de données, enveloppe de résultat RuleResult
  modules/
    <module>/contract.py  # API publique typée (modèles Pydantic + fonctions)
    <module>/service.py   # implémentation
    <module>/api.py       # routeur FastAPI
    <module>/tests/
afi_data/
  rules/rules_draft.yaml  # catalogue de règles (versionné)
  scripts/                # prototypes d'import (versionnés)
  raw/, clean/            # données AFI : NON versionnées (voir « Données »)
scripts/or_demo.py        # démo RO pour les AO 10, 11 et 12
docker-compose.yml        # PostgreSQL 16 + pgvector, Redis
```

Un module n'importe un autre module que par son `contract.py`. Chaque module possède son schéma
PostgreSQL (`proc_contracts` pour les AO et le plan).

## Démarrage rapide

Prérequis : Python 3.12 (ou [uv](https://docs.astral.sh/uv/)), Docker.

```bash
uv venv --python 3.12
uv pip install -e ".[dev]"
source .venv/bin/activate            # Windows : .venv\Scripts\activate

cp .env.example .env                 # adapter le mot de passe ; aucune clé d'API dans le dépôt
docker compose up -d --wait          # PostgreSQL sur le port hôte 5433, Redis sur 6379
```

Puis, une fois les données AFI en place (section suivante) :

```bash
rassed import-afi                    # charge afi_data/clean dans PostgreSQL (schéma proc_contracts)
rassed import-afi --from-raw         # régénère d'abord clean/ depuis les Excel de raw/
rassed or-demo 10 11 12              # chemin critique, risque, planning et « et si » (ajouter --json sans base)
uvicorn app.api.main:app --app-dir platform --reload   # API sur http://localhost:8000/docs
pytest                               # tests unitaires
```

`RASSED_AS_OF=2026-11-27` fige la date de calcul (démo et tests reproductibles).
`RASSED_TENDER_SOURCE=json` lit les AO directement dans `afi_data/clean` sans base de données.

## Données

Les fichiers de l'AFI sont **confidentiels et exclus de git** (`.gitignore`) ; ils sont partagés au sein
de l'équipe. Pour travailler avec, placer :

```
afi_data/raw/suivi_ao_2026.xlsx           # tableau de suivi des AO 2026
afi_data/raw/plan_previsionnel_2026.xlsx  # plan prévisionnel annuel
afi_data/raw/penalites_retard.docx        # note sur les pénalités de retard
afi_data/clean/tenders_2026.json          # produit par l'import (une ligne par lot)
afi_data/clean/plan_2026.json
afi_data/DATA_NOTES.md                    # signification des colonnes, constats, données manquantes
```

Sans ces fichiers, le code et les tests unitaires fonctionnent : les tests marqués `afi_data`
(qui vérifient les chiffres réels) sont simplement ignorés. `afi_data/raw/` n'est jamais modifié.

## API

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/tenders?status=` | Lots d'AO (statut optionnel : `under_evaluation`, `at_commission`, …) |
| GET | `/tenders/{n}/risk` | Risque d'expiration des offres par lot (Monte Carlo) + chemin critique |
| POST | `/or/schedule` | Proposition d'affectation aux séances de commission et de CA (CP-SAT) |
| POST | `/or/what-if` | Mêmes données, paramètres modifiés : risques avant / après, AO sauvés |
| GET | `/rules/penalty` | Pénalité de retard avec formule, plafond et source |

```bash
curl "localhost:8000/rules/penalty?amount_excl_vat=100000&daily_rate=1/600&days_late=31"
# -> value "5000.000" (plafond 5 % atteint), details.uncapped "5166.667", flags [human_validation_required, …]

curl -X POST localhost:8000/or/what-if -H "content-type: application/json" -d '{
  "changes": {"evaluation_max_days": 30,
              "extra_board_sessions": [{"date": "2026-12-11", "capacity": 10}]}}'
```

Documentation interactive : `/docs`.

## Règles (`proc_rules`)

Source : `afi_data/rules/rules_draft.yaml`. Chaque fonction renvoie un `RuleResult`
(`value`, `formula`, `inputs`, `source`, `kind` légal / contractuel / interne / recommandation, `status`, `flags`).

- **Jalons J120** : ouverture + 61 (J60), + 76 (J120 − 45), + 91 (J90), + 121 jours (J120), comme dans les formules AFI.
- **Pénalité de retard** : `min(montant HT × taux journalier × jours de retard, 5 % × montant final HT)`,
  en fractions exactes, arrondie au millime ; validation humaine obligatoire.
- **Article 50** : position d'une valeur estimée TTC par rapport aux seuils de la procédure simplifiée ;
  statut `to_confirm`, bornes signalées (l'inclusivité reste à confirmer). La catégorie est toujours
  fournie explicitement, jamais déduite d'un intitulé.
- **Objectif d'évaluation 15 jours** : règle interne AFI, calculée mais `inactive` jusqu'à la note de la DG.

Tests aux limites : plafond exactement atteint (1/600 × 30 j, 1/1000 × 50 j, 1/400 × 20 j), juste
au-dessus, seuils min − 1 / min / max / max + 1 pour chaque catégorie.

## Recherche opérationnelle (`proc_or`)

Étapes suivies : insertion TUNEPS → ouverture → envoi en évaluation → rapport → commission → CA → signature.

- **Durées observées** : une observation par AO (lots dédupliqués) ; les durées négatives (incohérences
  de saisie) sont exclues et signalées dans `data_anomalies`.
- **Risque d'expiration (Monte Carlo)** : 10 000 tirages, graine fixe ; probabilité que la signature
  tombe après J120. L'étape en cours est conditionnée au temps déjà écoulé ; si elle dure déjà plus que
  tous les cas observés, le reste est tiré entre 0 et la médiane (signalé `beyond_observed_history`).
  Commission et CA se calent sur les calendriers de séances.
- **Chemin critique** (networkx) : projection médiane, marge par rapport à J120 et date au plus tard
  de chaque étape restante (passe avant / arrière).
- **Ordonnanceur** (OR-Tools CP-SAT) : affecte les lots en attente de commission ou de CA aux séances
  futures, sous contraintes de capacité et de délais. Objectif lexicographique pondéré par le montant :
  d'abord minimiser les offres expirées, puis le total des jours d'attente.
- **Et si** : mêmes tirages aléatoires (nombres aléatoires communs) pour comparer deux paramétrages ;
  renvoie risques avant / après, expirations attendues et AO sauvés.

**Hypothèses** (paramètres de `ORSettings`, listées dans chaque résultat, à confirmer avec l'AFI) :
délai de signature après CA uniforme 3–15 jours (aucune date de signature dans les données) ;
séances de commission tous les 14 jours (capacité 5) ; CA tous les 28 jours à partir de la dernière
séance observée (capacité 10) ; 3 jours minimum entre rapport et commission, 7 entre commission et CA.

## Conventions

- Code et identifiants en anglais ; textes destinés aux utilisateurs en français et en arabe (RTL) ;
  documentation en français.
- Chaque règle et chaque calcul a un test unitaire, limites comprises.
- Petits commits, un module par personne, fusions fréquentes. Jamais de clé d'API ni de données AFI dans git.
